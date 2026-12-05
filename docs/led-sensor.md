# LED light sensor

An LED makes a small current when light hits it, so the Pico's ADC can read it as a light
sensor. This page describes how to wire one, check it, and mount it on the headset. An optional
second LED lets the Pico test its own detection without the headset.

> **Status:** In tests on 2026-12-04, the LED sensor didn't respond to the headset display, and
> responded only weakly to a phone flashlight held against it. It isn't usable for measurements.
> For the results, see [Test results](#test-results).

## Wiring

![Pico top view with USB at the top. The sensor LED's anode connects to pin 31, GP26, and its
cathode to pin 33, AGND. A 1 megohm resistor is across the LED, and the LED dome rests against
the Quest's left lens. The optional self-test LED connects from pin 20, GP15, through a
330 ohm resistor, with its cathode to pin 18, GND.](images/led-sensor-wiring.svg)

Orange is the sensor signal, violet is the self-test signal, and the other wires are ground.
Gray lines are the parts' own legs.

| Part | Connects to |
|---|---|
| Sensor LED anode | GP26 / ADC0, physical pin 31. The anode is the longer leg. |
| Sensor LED cathode | AGND, physical pin 33. The cathode is the shorter leg, on the flat side of the rim. |
| 1 MΩ resistor | Across the LED: one end to pin 31, the other to pin 33, either way round. |
| Self-test LED (optional) | GP15, physical pin 20 → 330 Ω resistor → self-test LED anode. Self-test LED cathode → GND, physical pin 18. |

Physical pins count down the left side from 1 at the USB end to 20, then up the right side from
21 to 40. Pin 31 is the tenth pad from the top on the right.

### Parts

- **Sensor:** one water-clear 5 mm LED, red or green. Tinted, diffused, and white LEDs pick up
  much less light.
- **Resistor:** 1 MΩ, banded brown, black, green.
- **Wires:** two short jumpers, twisted together. Long loose wires pick up noise.
- **Self-test (optional):** any LED and a 330 Ω resistor, banded orange, orange, brown.
- **Mounting:** foam or black tape, and a piece of tape for the headset's proximity sensor.

### Schematic

![Schematic: the LED, anode at the top, and the 1 megohm resistor are connected in parallel
between GP26 on the top wire and AGND on the bottom wire. Light arrows point into the
LED.](images/led-sensor-schematic.svg)

Light makes the LED produce a small current. The resistor turns that current into a voltage on
GP26, and drains it again between flashes so that the reading falls back to dark.

## Check the wiring

Compare the sensor covered and lit with `record-sensor`. For how it works, see
[Record the sensor for one condition](../README.md#record-the-sensor-for-one-condition).

1. Cover the LED completely, then record:

   ```shell
   uv run record-sensor covered
   ```

1. Hold a phone flashlight against the LED's dome, then record:

   ```shell
   uv run record-sensor flashlight
   ```

1. Compare the two `peak` values. The flashlight peak should be well above the covered peak.
   Calibration needs a flash at least 20 counts above dark, and the headset display is much
   dimmer than a flashlight.
1. If you wired the self-test LED, open the board's COM port in a serial terminal and send
   `t 50`. Each row's `detect_us` minus `press_us` should be well under 1 ms, with no timeouts.

To test the sensor against the headset display, use `display-sweep`. For details, see
[Test the sensor against the headset display](../README.md#test-the-sensor-against-the-headset-display).

## Mount it on the headset

- Put the LED dome against the center of the left lens, pointing straight in.
- Hold it with foam, and cover the face opening with black tape so that room light can't reach
  the lens.
- Tape over the proximity sensor between the lenses, so that the headset stays on without a face
  in it.

## Troubleshooting

These readings are from a 1 MΩ resistor on the board used in the tests.

| What you see | What to do |
|---|---|
| About 840 to 951 counts, barely changing with light | GP26 isn't connected. Check the wire to pin 31. |
| About 366 to 370 counts, the same covered and lit | The resistor is connected, but the LED adds nothing. Check that both legs make contact and that the long leg goes to pin 31. |
| A rise of only a few counts with a flashlight | The LED is too weak a sensor. Use a water-clear red LED. |

## Test results

### Test conditions

- **Board:** Raspberry Pi Pico, firmware 0.1.0. Sensor on GP26 / ADC0, 1 MΩ resistor across
  the LED.
- **Recording:** `record-sensor` and `display-sweep`, one sensor window every 20 ms. Values are
  medians over all windows, in ADC counts (0 to 4095).
- **Desk tests:** sensor on a desk in room light, 10 s per condition. "Flashlight" is a phone
  flashlight held against the LED's dome.
- **Headset tests:** Quest 3 through Virtual Desktop, LED against the left lens. Each sweep
  counts 6 s per color.

### Observations

| LED | Condition | Mean | Peak |
|---|---|---|---|
| None, GP26 unconnected | room light | 840 to 951 (range of readings) | — |
| White, small, water-clear | covered | 366.0 | 380 |
| White, small, water-clear | room light | 366.0 | 382 |
| White, small, water-clear | flashlight | 369.0 | 386 |
| Red, 5 mm, diffused | covered | 370.0 | 398 |
| Red, 5 mm, diffused | flashlight | 395.0 | 418 |
| Red, 5 mm, diffused, after rewiring | covered | 370.0 | 406 |
| Red, 5 mm, diffused, after rewiring | flashlight | 369.0 | 405 |
| Red, after rewiring, legs swapped | covered | 370.0 | 402 |
| Red, after rewiring, legs swapped | flashlight | 371.0 | 403 |

In four black-and-white headset sweeps with the red LED against the lens, the black and white
peaks were equal in every sweep, at 408 to 412 counts. Some of these sweeps used an earlier
version of the program, which drew nothing while the headset had lost tracking. It isn't known
whether the red LED still responded to light during the sweeps: in the next desk test, it no
longer responded to the flashlight.

### Interpretation

- The flashlight raised the mean by 3 counts with the white LED and by 25 counts with the red
  LED. The headset display is much dimmer than a flashlight held against the LED, so a usable
  signal from the display is unlikely with either LED.
- With 1 MΩ connected, the reading stays near 366 to 370 counts in the dark. With nothing
  connected, it reads 840 to 951. The ADC input itself pulls a high-resistance source toward a
  fixed level, which reduces the small signal from the LED further. A sensor with its own
  amplifier, such as the OPT101, avoids this.
- After rewiring, the red LED no longer responded in either direction. The cause wasn't found.
