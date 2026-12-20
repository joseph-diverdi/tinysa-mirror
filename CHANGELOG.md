# Changes

## v20261219.4 (approved by jadv 2026-12-19)
- Fixed: after quitting in the middle of a capture, the next start found
  leftover pixel data instead of a tinySA. Quitting now waits for the
  capture in progress, and startup discards stray data until the line is
  quiet before asking for the version.

## v20261219.3
- Reads everything that has arrived in each call instead of two small
  reads per screen row, to shorten RLE captures.

## v20261219.2
- Fixed: the tinySA Ultra was not found on macOS, where pyserial reports
  no USB ID for its composite device (serial port + SD card). Ports named
  "tinySA" are now candidates too.

## v20261219.1
- First version, adapted from nanovna-mirror v20261119.1.
- Asks for RLE-compressed captures (`capture rle`) and decodes raw ones
  when the tinySA sends those instead; `--raw` turns compression off.
- Auto-detection checks each 0483:5740 port's `version` reply, so a
  NanoVNA on another port is skipped.
- Default time between frames is 1 s.
- Status line shows the firmware version and the format and duration of
  the last capture.
