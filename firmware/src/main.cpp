// SPDX-License-Identifier: GPL-3.0-or-later
//
// Zurvan latency rig firmware for the Raspberry Pi Pico.
//
// The board appears to the PC as a USB keyboard and a USB serial port. In a timed trial it
// presses a key, waits for the test app to report that it submitted the flash frame (the `S`
// byte on the serial port), and waits for the light sensor on the headset lens to see the flash.
// All three times come from the board's microsecond timer.
//
// Serial protocol: one command per line, a letter followed by an optional number. Send `?` for
// the list. Output lines are comma-separated. Trial rows start with the trial number; every other
// line starts with its type (`check`, `cal`, `selftest`, `pong`, `info`, `warning`, `error`) or
// with `#` for text meant for people.

#include <Adafruit_TinyUSB.h>
#include <Arduino.h>
#include <hardware/adc.h>
#include <hardware/timer.h>

namespace {

constexpr char kFirmwareVersion[] = "0.1.0";

// Pins.
constexpr uint kSensorPin = 26;       // ADC0, physical pin 31.
constexpr uint kSensorAdcInput = 0;
constexpr uint kSelfTestLedPin = 15;  // Physical pin 20. External LED facing the sensor.
constexpr uint kIndicatorLedPin = LED_BUILTIN;

// Protocol.
constexpr uint8_t kTriggerKey = HID_KEY_F13;
constexpr char kSubmitByte = 'S';
constexpr char kStopByte = 'x';

// Timing.
constexpr uint32_t kTrialMinWaitMs = 400;
constexpr uint32_t kTrialMaxWaitMs = 900;
constexpr uint64_t kTrialTimeoutUs = 300000;
constexpr uint64_t kSubmitGraceUs = 50000;  // How long to wait for `S` after the flash is seen.
constexpr uint64_t kDarkHoldUs = 20000;     // How long the sensor must stay dark between trials.
constexpr uint64_t kDarkTimeoutUs = 1000000;
constexpr uint64_t kCheckWindowUs = 20000;
constexpr uint64_t kCalibrateDarkUs = 1000000;
constexpr uint64_t kCalibrateFlashUs = 300000;
constexpr uint64_t kKeyReadyTimeoutUs = 5000;

// A flash this many ADC counts above the dark peak is the least that detection can rely on.
constexpr uint16_t kMinContrast = 20;
constexpr uint16_t kAdcMax = 4095;

uint8_t const kHidReportDescriptor[] = {TUD_HID_REPORT_DESC_KEYBOARD()};
Adafruit_USBD_HID usb_hid;

// Time of the most recent serial data from the PC. Written in the USB interrupt.
volatile uint64_t last_rx_us = 0;

uint16_t threshold = 0;  // 0 means not calibrated.

// ---------------------------------------------------------------------------------------------
// Output helpers

// Arduino's Print class and newlib-nano's printf don't reliably handle 64-bit integers.
void printU64(uint64_t value) {
  char buffer[21];
  char *p = buffer + sizeof(buffer) - 1;
  *p = '\0';
  do {
    *--p = static_cast<char>('0' + value % 10);
    value /= 10;
  } while (value != 0);
  Serial.print(p);
}

void printHelp() {
  Serial.println("# Commands:");
  Serial.println("#   c     Show live sensor readings. Send x to stop.");
  Serial.println("#   k     Calibrate: measure dark, press the key, measure the flash.");
  Serial.println("#   h N   Set the detection threshold to N (1-4095).");
  Serial.println("#   t N   Self-test N times with the LED on GP15.");
  Serial.println("#   r N   Run N timed trials. Send x to stop.");
  Serial.println("#   p     Ping. Replies with the board time in microseconds.");
  Serial.println("#   i     Show settings.");
}

void printInfo() {
  Serial.print("info,firmware=");
  Serial.print(kFirmwareVersion);
  Serial.print(",threshold=");
  Serial.print(threshold);
  Serial.println(",key=F13,sensor=GP26,selftest_led=GP15");
}

// ---------------------------------------------------------------------------------------------
// Hardware helpers

uint16_t readSensor() { return adc_read(); }

// Queues a key report. If `sent_us` isn't null, stores the time the report was queued: after the
// HID endpoint became ready, so that waiting for the endpoint isn't counted as latency.
bool sendKey(bool down, uint64_t *sent_us = nullptr) {
  uint8_t keycodes[6] = {0};
  if (down) keycodes[0] = kTriggerKey;
  const uint64_t start = time_us_64();
  while (!usb_hid.ready()) {
    if (time_us_64() - start > kKeyReadyTimeoutUs) return false;
  }
  const uint64_t queued_us = time_us_64();
  if (!usb_hid.keyboardReport(0, 0, keycodes)) return false;
  if (sent_us != nullptr) *sent_us = queued_us;
  return true;
}

// Releases the key, retrying so that a busy endpoint doesn't leave F13 held down on the PC. A held
// key auto-repeats, and the next press wouldn't register as a new key-down.
bool releaseKey() {
  for (int attempt = 0; attempt < 3; ++attempt) {
    if (sendKey(false)) return true;
  }
  return false;
}

void printKeyStuckError() {
  Serial.println("error,The key release didn't send, so F13 may be held down. Reconnect the Pico.");
}

// Reads any pending serial bytes. Returns true if the stop byte arrived. If `submit_us` is not
// null and still 0, records the arrival time of the first submit byte.
bool pollSerial(uint64_t *submit_us) {
  bool stop = false;
  while (Serial.available() > 0) {
    const int c = Serial.read();
    if (c == kStopByte) {
      stop = true;
    } else if (c == kSubmitByte && submit_us != nullptr && *submit_us == 0) {
      *submit_us = last_rx_us;
    }
  }
  return stop;
}

// Waits until the sensor stays below `limit` for kDarkHoldUs. Returns false on timeout.
bool waitForDark(uint16_t limit) {
  const uint64_t start = time_us_64();
  uint64_t dark_since = start;
  while (true) {
    const uint64_t now = time_us_64();
    if (readSensor() >= limit) dark_since = now;
    if (now - dark_since >= kDarkHoldUs) return true;
    if (now - start >= kDarkTimeoutUs) return false;
  }
}

struct SensorStats {
  uint16_t min = kAdcMax;
  uint16_t max = 0;
  uint64_t sum = 0;
  uint32_t count = 0;

  void add(uint16_t v) {
    if (v < min) min = v;
    if (v > max) max = v;
    sum += v;
    ++count;
  }
  uint16_t mean() const { return count == 0 ? 0 : static_cast<uint16_t>(sum / count); }
};

SensorStats sampleFor(uint64_t duration_us) {
  SensorStats stats;
  const uint64_t start = time_us_64();
  while (time_us_64() - start < duration_us) stats.add(readSensor());
  return stats;
}

uint32_t randomWaitMs(uint32_t min_ms, uint32_t max_ms) {
  return min_ms + rp2040.hwrand32() % (max_ms - min_ms + 1);
}

// Waits for `ms`, reading serial so that a stop request isn't missed. Returns true if stopped.
bool waitOrStop(uint32_t ms) {
  const uint64_t end = time_us_64() + static_cast<uint64_t>(ms) * 1000;
  while (time_us_64() < end) {
    if (pollSerial(nullptr)) return true;
  }
  return false;
}

uint16_t midpoint(uint16_t dark_max, uint16_t flash_peak) {
  return dark_max + (flash_peak > dark_max ? (flash_peak - dark_max) / 2 : 0);
}

uint16_t contrastOf(uint16_t dark_max, uint16_t flash_peak) {
  return flash_peak > dark_max ? flash_peak - dark_max : 0;
}

void printLowContrastError(uint16_t contrast, const char *next_step) {
  Serial.print("error,The flash was only ");
  Serial.print(contrast);
  Serial.print(" counts above dark, too little to detect reliably. ");
  Serial.println(next_step);
}

// ---------------------------------------------------------------------------------------------
// Commands

void runCheck() {
  Serial.println("# Live sensor readings every 20 ms. Send x to stop.");
  Serial.println("check,min,max,mean");
  while (true) {
    const SensorStats stats = sampleFor(kCheckWindowUs);
    Serial.print("check,");
    Serial.print(stats.min);
    Serial.print(',');
    Serial.print(stats.max);
    Serial.print(',');
    Serial.println(stats.mean());
    if (pollSerial(nullptr)) return;
  }
}

void runCalibrate() {
  Serial.println("# Measuring dark for 1 second. Keep the headset still.");
  const SensorStats dark = sampleFor(kCalibrateDarkUs);

  if (!sendKey(true)) {
    Serial.println("error,The key press didn't send. Check the USB connection.");
    return;
  }
  const SensorStats flash = sampleFor(kCalibrateFlashUs);
  if (!releaseKey()) {
    printKeyStuckError();
    return;
  }

  // A failed calibration keeps the previous threshold, so it can't replace a good one.
  const uint16_t contrast = contrastOf(dark.max, flash.max);
  if (contrast >= kMinContrast) threshold = midpoint(dark.max, flash.max);
  Serial.println("cal,dark_mean,dark_max,flash_peak,threshold");
  Serial.print("cal,");
  Serial.print(dark.mean());
  Serial.print(',');
  Serial.print(dark.max);
  Serial.print(',');
  Serial.print(flash.max);
  Serial.print(',');
  Serial.println(threshold);
  if (contrast < kMinContrast) {
    printLowContrastError(contrast,
                          "The threshold didn't change. Check that the test app flashed, then "
                          "move the sensor closer to the lens or block more light.");
  }
}

void setThreshold(long value) {
  if (value < 1 || value > kAdcMax) {
    Serial.println("error,Enter a threshold from 1 to 4095.");
    return;
  }
  threshold = static_cast<uint16_t>(value);
  printInfo();
}

// A trial must start dark. Otherwise the first sensor read crosses the threshold and the trial
// records a latency near zero.
void printNotDarkError(uint32_t trial) {
  Serial.print("error,The sensor wasn't dark before trial ");
  Serial.print(trial);
  Serial.println(". Make sure the flash ends and no other light reaches the sensor.");
}

void printTrialRow(uint32_t trial, uint64_t press_us, uint64_t submit_us, uint64_t detect_us) {
  Serial.print(trial);
  Serial.print(',');
  printU64(press_us);
  Serial.print(',');
  if (submit_us != 0) printU64(submit_us);
  Serial.print(',');
  if (detect_us != 0) printU64(detect_us);
  Serial.print(',');
  Serial.println(detect_us == 0 ? 1 : 0);
}

void runTrials(long count) {
  if (count < 1) {
    Serial.println("error,Enter how many trials to run, for example: r 300");
    return;
  }
  if (threshold == 0) {
    Serial.println("error,Not calibrated. Send k to calibrate, or h N to set a threshold.");
    return;
  }

  Serial.println("trial,press_us,submit_us,detect_us,timeout");
  for (uint32_t trial = 1; trial <= static_cast<uint32_t>(count); ++trial) {
    if (waitOrStop(randomWaitMs(kTrialMinWaitMs, kTrialMaxWaitMs))) break;
    if (!waitForDark(threshold)) {
      printNotDarkError(trial);
      return;
    }

    uint64_t submit_us = 0;
    uint64_t detect_us = 0;
    bool stop = false;

    uint64_t press_us = 0;
    digitalWrite(kIndicatorLedPin, HIGH);
    if (!sendKey(true, &press_us)) {
      digitalWrite(kIndicatorLedPin, LOW);
      Serial.println("error,The key press didn't send. Check the USB connection.");
      return;
    }

    // Timed section: no serial output until the row is printed.
    while (true) {
      const uint64_t now = time_us_64();
      if (detect_us == 0 && readSensor() >= threshold) detect_us = now;
      stop |= pollSerial(&submit_us);
      if (detect_us != 0 && (submit_us != 0 || now - detect_us >= kSubmitGraceUs)) break;
      if (now - press_us >= kTrialTimeoutUs) break;
    }

    const bool released = releaseKey();
    digitalWrite(kIndicatorLedPin, LOW);
    if (!released) {
      printKeyStuckError();
      return;
    }
    printTrialRow(trial, press_us, submit_us, detect_us);
    if (stop) break;
  }
  Serial.println("# Done.");
}

void runSelfTest(long count) {
  if (count < 1) {
    Serial.println("error,Enter how many self-tests to run, for example: t 50");
    return;
  }

  // The self-test LED is much brighter than the headset, so it uses its own threshold.
  const SensorStats dark = sampleFor(200000);
  digitalWrite(kSelfTestLedPin, HIGH);
  const SensorStats lit = sampleFor(50000);
  digitalWrite(kSelfTestLedPin, LOW);
  const uint16_t test_threshold = midpoint(dark.max, lit.max);

  Serial.println("selftest,dark_max,led_peak,threshold");
  Serial.print("selftest,");
  Serial.print(dark.max);
  Serial.print(',');
  Serial.print(lit.max);
  Serial.print(',');
  Serial.println(test_threshold);
  const uint16_t contrast = contrastOf(dark.max, lit.max);
  if (contrast < kMinContrast) {
    printLowContrastError(contrast, "Check that the self-test LED on GP15 faces the sensor.");
    return;
  }

  Serial.println("trial,press_us,submit_us,detect_us,timeout");
  for (uint32_t trial = 1; trial <= static_cast<uint32_t>(count); ++trial) {
    if (waitOrStop(randomWaitMs(50, 150))) break;
    if (!waitForDark(test_threshold)) {
      printNotDarkError(trial);
      return;
    }

    uint64_t detect_us = 0;
    const uint64_t press_us = time_us_64();
    digitalWrite(kSelfTestLedPin, HIGH);
    while (time_us_64() - press_us < kTrialTimeoutUs) {
      if (readSensor() >= test_threshold) {
        detect_us = time_us_64();
        break;
      }
    }
    digitalWrite(kSelfTestLedPin, LOW);
    printTrialRow(trial, press_us, 0, detect_us);
  }
  Serial.println("# Done.");
}

void runPing() {
  const uint64_t rx_us = last_rx_us;
  const uint64_t tx_us = time_us_64();
  Serial.print("pong,");
  printU64(rx_us);
  Serial.print(',');
  printU64(tx_us);
  Serial.println();
}

void handleCommand(const char *line) {
  while (*line == ' ') ++line;
  if (*line == '\0') return;
  const char command = *line;
  const long argument = atol(line + 1);

  switch (command) {
    case '?': printHelp(); break;
    case 'i': printInfo(); break;
    case 'c': runCheck(); break;
    case 'k': runCalibrate(); break;
    case 'h': setThreshold(argument); break;
    case 't': runSelfTest(argument); break;
    case 'r': runTrials(argument); break;
    case 'p': runPing(); break;
    default: Serial.println("error,Unknown command. Send ? to see the commands.");
  }
}

// Collects characters into a line and runs it as a command when the line ends. Submit and stop
// bytes that arrive between runs have no line ending, so they're dropped here instead of being
// glued to the front of the next command.
void readCommands() {
  static char line[32];
  static size_t length = 0;
  while (Serial.available() > 0) {
    const int c = Serial.read();
    if (c == kSubmitByte || c == kStopByte) continue;
    if (c == '\r' || c == '\n') {
      line[length] = '\0';
      length = 0;
      handleCommand(line);
    } else if (length < sizeof(line) - 1) {
      line[length++] = static_cast<char>(c);
    }
  }
}

}  // namespace

// Called by TinyUSB in the USB interrupt when serial data arrives from the PC. Recording the time
// here, instead of when the main loop reads the byte, keeps the submit timestamp independent of
// what the loop is doing.
extern "C" void tud_cdc_rx_cb(uint8_t itf) {
  (void)itf;
  last_rx_us = time_us_64();
}

void setup() {
  usb_hid.setBootProtocol(HID_ITF_PROTOCOL_KEYBOARD);
  usb_hid.setPollInterval(1);
  usb_hid.setReportDescriptor(kHidReportDescriptor, sizeof(kHidReportDescriptor));
  usb_hid.setStringDescriptor("Zurvan trigger");
  usb_hid.begin();

  // The core starts USB before setup() runs. Re-enumerate so the PC sees the keyboard interface.
  if (TinyUSBDevice.mounted()) {
    TinyUSBDevice.detach();
    delay(10);
    TinyUSBDevice.attach();
  }

  pinMode(kIndicatorLedPin, OUTPUT);
  digitalWrite(kIndicatorLedPin, LOW);
  pinMode(kSelfTestLedPin, OUTPUT);
  digitalWrite(kSelfTestLedPin, LOW);

  adc_init();
  adc_gpio_init(kSensorPin);
  adc_select_input(kSensorAdcInput);
}

void loop() {
  // Greet whoever opens the serial port, so a person knows the board is ready.
  static bool was_connected = false;
  const bool connected = Serial;
  if (connected && !was_connected) {
    Serial.print("# Zurvan firmware ");
    Serial.print(kFirmwareVersion);
    Serial.println(". Send ? to see the commands.");
  }
  was_connected = connected;

  readCommands();
}
