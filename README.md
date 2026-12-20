# tinySA mirror

A live copy of a tinySA's screen in a window on your computer, over USB.
Runs on macOS, Windows and Linux. A companion to
[nanovna-mirror](https://github.com/joseph-diverdi/nanovna-mirror).

It uses the firmware's `capture` command. Recent tinySA firmware can send
the screen compressed (`capture rle`: a color palette plus run-length
packed rows), which is much smaller than the raw RGB565 pixels for a
mostly dark spectrum display. The program asks for the compressed form and
decodes whichever form arrives; the tinySA falls back to raw pixels when
the screen has too many colors or the firmware has no compression.

| Model | Screen | Raw bytes per capture |
|---|---|---|
| tinySA Basic | 320×240 | 153,600 |
| tinySA Ultra, Ultra+ (ZS405, ZS406, ZS407) | 480×320 | 307,200 |

Tested with a tinySA Ultra running firmware v1.4-360 on macOS.

## Running the ready-made programs

Download the build for your system, if one is provided, and run it:

- **macOS:** unzip and open `tinySA Mirror.app`. The app isn't signed by
  Apple, so the first time macOS will refuse to open it. Click **Done** in
  that message, then open **System Settings → Privacy & Security**, scroll
  down to the note about "tinySA Mirror" being blocked, and click
  **Open Anyway**. After that it opens normally. (On macOS 14 and earlier,
  right-clicking the app and choosing **Open** also works.) A build
  only runs on Macs with the same processor type it was built on
  (Apple silicon `arm64` or Intel `x86_64`); the zip's name says which.
- **Windows:** run `tinySA-Mirror.exe`. Windows SmartScreen may warn about
  an unrecognized app: choose **More info**, then **Run anyway**.
- **Linux:** run `chmod +x tinysa-mirror-linux-x86_64`, then
  `./tinysa-mirror-linux-x86_64` (see the Linux notes below).

Plug in the tinySA and switch it on before starting the program.

## Running from source

Needs Python 3.8 or later with Tk.

    pip install -r requirements.txt
    python3 tinysa_mirror.py

Options:

| Option | Meaning |
|---|---|
| `-p PORT` | serial port, if auto-detection fails (`--list` shows the ports) |
| `-s N` | zoom factor, 1 to 6 (default 2) |
| `-r S` | time between frames, s (default 1; 0 = as fast as possible) |
| `--raw` | always ask for raw pixels, no compression |
| `--size 480x320` | force the screen size instead of detecting it |
| `--list` | list the serial ports and exit |

Keys in the window: **space** pause and resume, **s** save a PNG screenshot,
**+ / -** zoom, **q** or **Esc** quit.

The status line shows the firmware version, port, screen size, zoom, frame
rate, and the format (`rle` or `raw`) and duration of the last capture.

## Behavior to expect

- **Finding the tinySA.** The tinySA and the NanoVNA use the same USB ID
  (0483:5740), so the program asks each such port for its `version` and
  uses the first one that answers "tinySA". A NanoVNA connected at the same
  time is skipped, and `nanovna-mirror` can run alongside on it.
- **Update rate.** A raw 480×320 capture takes about 0.45 s at the
  ~690 kB/s measured on the NanoVNA-H4; a compressed one is much shorter.
  The status line shows the actual time per capture.
- **Occasional half-drawn frame.** The firmware reads the pixels back out
  of the display while the sweep may be drawing, so a frame can catch a
  trace mid-redraw; the next frame is clean.
- **One program at a time.** Close tinySA-App or QtTinySA first; only one
  program can use the serial port.

## Platform notes

- **macOS:** no driver needed; the device appears as `/dev/cu.usbmodem…`.
  Python from python.org or conda includes Tk; with Homebrew's Python also
  run `brew install python-tk`.
- **Windows 10/11:** no driver needed; the device appears as a COM port.
- **Linux:** the device appears as `/dev/ttyACM0`. Add yourself to the
  `dialout` group (`uucp` on Arch) and log in again. Install Tk with
  `sudo apt install python3-tk` (`python3-tkinter` on Fedora). If the first
  capture times out right after plugging in, ModemManager may be probing
  the port; wait a few seconds and try again.

## Building the executables

PyInstaller bundles Python and the program into a single app. Each system's
version has to be built on that system:

- macOS: `./build_macos.sh` → `dist/tinySA Mirror.app` and a zip of it
- Windows: `build_windows.bat` → `dist\tinySA-Mirror.exe`
- Linux: `./build_linux.sh` → `dist/tinysa-mirror`

On GitHub, `.github/workflows/build.yml` builds all three on GitHub's own
machines whenever a version tag (for example `v20261219.1`) is pushed, and
publishes them as a Release on the repository's **Releases** page. The
macOS build is for Apple silicon. The Linux file loses its "executable"
mark on the way; after downloading, run `chmod +x tinysa-mirror-linux-x86_64`.

## License

MIT; see `LICENSE`.

## Credits

Written by Claude (Anthropic) in collaboration with jadv.
