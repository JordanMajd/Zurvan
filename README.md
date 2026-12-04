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

## License

Zurvan is licensed under the GNU General Public License v3.0 or later. For details, see
[LICENSE](LICENSE).
