# Zurvan

Zurvan measures the display latency of a Meta Quest 3 that streams from a Windows PC. It
compares that latency across ways to connect the headset to the PC, such as Virtual Desktop, Meta
Link, and Steam Link, over Wi-Fi or USB.

Zurvan is in early development. Usage instructions will be added with the tools.

## Set up the development environment

The Python packages and the firmware toolchain install into the project folder. The only tool
that you install system-wide is [uv](https://docs.astral.sh/uv/). uv keeps the Python interpreter
and its download cache in its own folders, outside your system `PATH`.

### Before you begin

- Windows
- Git
- About 2.5 GB of free disk space, mostly for the firmware toolchain

### Install the environment

1. Install uv:

   ```powershell
   winget install --id=astral-sh.uv -e
   ```

   Open a new terminal afterward, so that `uv` is on your `PATH`.

1. Clone the repository and go to its folder:

   ```shell
   git clone https://github.com/JordanMajd/Zurvan.git
   cd Zurvan
   ```

1. Install Python and all dependencies into `.venv`:

   ```shell
   uv sync
   ```

   uv downloads Python 3.12 if it doesn't have it yet, and installs the exact versions listed in
   `uv.lock`.

### Build the firmware

Run the build from the repository root:

```shell
uv run pio run -d firmware
```

The first build downloads the toolchain and the Arduino-Pico core into `firmware/.pio-core`, and
takes a few minutes. The build succeeds when the output ends with `[SUCCESS]`. The firmware image
is `firmware/.pio/build/pico/firmware.uf2`.

### Flash the firmware

1. Hold the **BOOTSEL** button on the Pico while you connect it to the PC with USB.

   The Pico appears as a drive named `RPI-RP2`.

1. Copy `firmware/.pio/build/pico/firmware.uf2` to the `RPI-RP2` drive.

   The Pico restarts with the new firmware, and the drive disappears.

1. To verify, open **Device Manager**. The Pico appears as a **HID Keyboard Device** under
   **Keyboards**, and as a **USB Serial Device** under **Ports (COM & LPT)**. Note the COM port
   number.

### Remove the environment

To remove everything that setup installed, do the following:

1. In the project folder, delete the `.venv`, `firmware/.pio`, and `firmware/.pio-core` folders.
1. Delete `~/.platformio`. PlatformIO keeps a small state file there.
1. Remove the Python interpreter and the download cache that uv manages:

   ```shell
   uv python uninstall 3.12
   uv cache clean
   ```

1. Uninstall uv:

   ```powershell
   winget uninstall astral-sh.uv
   ```

## Firmware reference

The firmware runs timed trials. In each trial, the Pico presses the F13 key, records when the PC
test app reports that it submitted the flash frame, and records when the light sensor on the
headset lens detects the flash. All times come from the Pico's microsecond timer.

### Pins

| Pico pin | Physical pin | Connects to |
|---|---|---|
| GP26 (ADC0) | 31 | Light sensor output |
| GP15 | 20 | Self-test LED (optional) |
| GP14 | 19 | Submit LED (optional). Lights when the `S` byte arrives, for timing with a camera. |
| GP25 | — | Onboard LED. Lights during each trial. |

Wire each external LED in series with a 330 Ω resistor from its pin to a GND pin, for example
physical pin 18.

For wiring diagrams and test results for an LED used as the light sensor, see
[LED light sensor](docs/led-sensor.md).

### Serial commands

Connect to the Pico's COM port with any serial terminal. Send one command per line:

| Command | Action |
|---|---|
| `?` | List the commands. |
| `i` | Show the firmware version and the current threshold. |
| `c` | Show sensor readings every 20 ms: minimum, maximum, and mean ADC counts. Send `x` or close the port to stop. |
| `k` | Calibrate. Measures the dark level for 1 second, presses F13, and measures the flash. Sets the threshold halfway between the dark peak and the flash peak. If the flash is less than 20 counts above the dark peak, reports an error and keeps the previous threshold. |
| `h N` | Set the detection threshold to `N` ADC counts, from 1 to 4095. |
| `t N` | Run `N` self-tests. The Pico flashes the LED on GP15 into the sensor and times its own detection. Stops with an error if the LED reading is less than 20 counts above dark. |
| `r N` | Run `N` timed trials. Send `x`, or close the serial port, to stop after the current trial. |
| `p` | Reply with the Pico's time in microseconds, for measuring serial latency. |

During a trial, a program on the PC sends the single byte `S`, with no line ending, after it
submits the flash frame. The Pico timestamps the byte when its USB transfer arrives, and turns
on the submit LED at the same moment.

### Trial sequence

Each trial in `r N` follows these steps:

1. Wait a random 400–900 ms.
1. Wait until the sensor stays below the threshold for 20 ms. If the sensor isn't dark within
   1 second, stop the run with an error.
1. Press F13. Wait up to 300 ms for the sensor to detect the flash, and up to 50 ms after the
   flash for the `S` byte. When the first `S` of the trial arrives, turn on the submit LED.
1. Release F13, turn off the submit LED, and print the trial row.

Key presses are therefore at least 420 ms apart. The exact spacing depends on how long each flash
and trial take.

### Output format

Each line is comma-separated. Trial rows start with the trial number. In this example, the trial
timed out because no sensor was connected:

```
trial,press_us,submit_us,detect_us,timeout
1,24209287,24210053,,1
```

| Field | Meaning |
|---|---|
| `press_us` | When the Pico sent the F13 key press. |
| `submit_us` | When the `S` byte arrived. Empty if no `S` arrived. |
| `detect_us` | When the sensor reading crossed the threshold. Empty on timeout. |
| `timeout` | `1` if the sensor didn't detect the flash within 300 ms, otherwise `0`. |

Other lines start with their type: `check`, `cal`, `selftest`, `pong`, `info`, `warning`, or
`error`. Lines that start with `#` are messages for people.

## Tools

The `zurvan` package has programs that work with the board over its serial port. `uv sync`
installs them into `.venv`, linked to the source, so code changes take effect without
reinstalling. Run a program with `uv run` from the repository root.

The programs use `COM7` by default. To use a different port, add `--port COMn`, where `n` is the
port number from Device Manager.

Programs that record the sensor append a summary of each recording to
`runs/sensor-readings.csv`, so that you can compare conditions later. To use a different file,
add `--log PATH`. Git ignores the `runs` folder.

### Record the sensor for one condition

Use `record-sensor` to compare sensor readings between conditions, such as covered and lit:

1. Set up the condition, for example, cover the sensor completely. Keep your hands away from the
   wires, because touching them adds electrical noise to the readings.
1. Record the condition and give it a label:

   ```shell
   uv run record-sensor covered
   ```

   To record for longer than the default 5 seconds, add the number of seconds after the label,
   for example `uv run record-sensor covered 10`.

The program prints one summary line:

```
covered: mean 370.0, peak 398 (highest 403), low 114 (lowest 94), 499 windows
```

Each window is 20 ms of readings, in ADC counts. `peak` and `low` are the medians of each
window's highest and lowest readings. Detection uses the peak, so compare peaks between
conditions.

### Test the sensor against the headset display

`display-sweep` shows solid black or solid white in the headset and sweeps between them to test
the sensor. It keeps the headset in one OpenXR session until you quit, so you can set up the
sensor once and sweep as many times as you need. The color fills the whole view and stays in
front of the eyes, even when the headset loses tracking, such as in a dark enclosure.

1. Connect the headset to the PC through Virtual Desktop or Meta Link. The program uses the
   active OpenXR runtime.
1. Cover the headset's proximity sensor, between the lenses, so that the display stays on.
1. Place the light sensor against the center of the left lens.
1. In its own terminal window, start the program. It reads single key presses, so it can't run
   inside another program's command prompt.

   ```shell
   uv run display-sweep
   ```

   The headset shows black.

1. Press a key:

   | Key | Action |
   |---|---|
   | `b` | Show black. |
   | `w` | Show white. |
   | `s` | Sweep. |
   | `q` | Quit. |

A sweep shows black, then white, 3 seconds each, three times, and ignores the first second after
each change while the display catches up. Don't touch the sensor or its wires while it runs. The
program prints a row for each step, then a summary for black and for white, and ends with a
verdict in this form:

```
Typical white peak is N counts above the highest black peak: enough (calibration needs at least 20).
```

`N` is the white peak median minus the highest black peak. If `N` is less than 20, the verdict
says `not enough`. Calibration with `k` subtracts the highest dark reading from the highest flash
reading, so a single bright spike in the dark counts against it. Comparing with the highest black
peak is at least as strict, so a sweep that says `enough` means that calibration should pass too.

If a color wasn't shown in the headset, or the board sent no readings, the sweep says so and
doesn't print a verdict or save the readings.

To change the sweep timing, use `--cycles`, `--seconds`, and `--settle`. For details, run
`uv run display-sweep --help`.

### Run trials with the test app

`test-app` flashes the headset display when the board presses F13, and runs the board's timed
trials. Right after the first white frame of each flash is submitted to the OpenXR runtime, it
sends the `S` byte, which lights the board's submit LED. A camera that films the lens and the
submit LED can then time each flash from submit to the lens.

The program keeps the headset in one OpenXR session until you quit. It shows dark gray, and white
for 100 ms on each flash. It doesn't use a light sensor yet: it sets the board's threshold to
4095, so every trial runs its full 300 ms. When you quit, it restores the previous threshold. If
the board wasn't calibrated, the threshold stays at 4095, so calibrate with `k` before you use a
light sensor.

1. Connect the headset to the PC through Virtual Desktop or Meta Link. The program uses the
   active OpenXR runtime.
1. Cover the headset's proximity sensor, between the lenses, so that the display stays on.
1. In its own terminal window, start the program, and name the setup that you're measuring:

   ```shell
   uv run test-app --setup vd-vdxr-hotspot
   ```

   When the headset shows gray, the program prints `Ready`.

1. Start the camera recording, then press `r` to run 100 trials. To change the number, add
   `--trials N`.
1. When the program prints `Saved`, stop the camera. Press `q` to quit, or `r` to run again.

Each run is saved as `runs/<date>_<time>_<setup>.csv`, with one row per trial:

| Column | Meaning |
|---|---|
| `trial`, `press_us`, `submit_us`, `detect_us`, `timeout` | The board's trial row. See [Output format](#output-format). |
| `frame` | The app's frame number for the flash's first frame. |
| `submit_pc_ns` | When that frame's `xrEndFrame` call returned, from the PC's `time.perf_counter_ns()`. |
| `predicted_display_time_ns` | The runtime's predicted display time for that frame, as an OpenXR `XrTime`. |

Each flash is recorded with the number of the trial in progress, and joined to that trial's row.
A trial without a flash has empty flash columns. After each run, the program prints the number of
trials, how many had no flash and no `S`, and the display's frame rate from the runtime's predicted
display times.

If you press `q` or <kbd>Ctrl</kbd>+<kbd>C</kbd> during a run, or the program stops with an
error, it stops the board after the current trial and saves the trials that finished. If two runs
of a setup end in the same second, the second file gets `_2` added to its name.

### Test the firmware

The hardware tests in `tests/test_firmware.py` check the firmware on a connected board. They
stand in for the test app by watching for the F13 key and sending the `S` byte, so they don't
need the test app or a lit sensor. They run on Windows only.

1. Close any other program that uses the board's serial port.
1. Cover the sensor or keep it dark, and don't press F13 during the tests.
1. Run the tests:

   ```shell
   uv run pytest -v
   ```

   To use a different port, add `--port COMn`.

pytest reports each test as passed or failed. If the port can't be opened, it skips the tests.
To also see the serial round-trip times, add `-s`.

The tests restore the board's detection threshold afterward. If the threshold was never set,
they leave it at 4095, so calibrate with `k` before you run trials.

## License

Zurvan is licensed under the GNU General Public License v3.0 or later. For details, see
[LICENSE](LICENSE).
