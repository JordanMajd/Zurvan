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
| GP25 | — | Onboard LED. Lights during each trial. |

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
| `r N` | Run `N` timed trials. Send `x` to stop after the current trial. |
| `p` | Reply with the Pico's time in microseconds, for measuring serial latency. |

During a trial, a program on the PC sends the single byte `S`, with no line ending, after it
submits the flash frame. The Pico timestamps the byte when its USB transfer arrives.

### Trial sequence

Each trial in `r N` follows these steps:

1. Wait a random 400–900 ms.
1. Wait until the sensor stays below the threshold for 20 ms. If the sensor isn't dark within
   1 second, stop the run with an error.
1. Press F13. Wait up to 300 ms for the sensor to detect the flash, and up to 50 ms after the
   flash for the `S` byte.
1. Release F13 and print the trial row.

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

## License

Zurvan is licensed under the GNU General Public License v3.0 or later. For details, see
[LICENSE](LICENSE).
