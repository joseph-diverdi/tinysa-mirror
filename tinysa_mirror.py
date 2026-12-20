#!/usr/bin/env python3
# ------------------------------
"""
tinysa_mirror.py   v20261219.4

Live mirror of a tinySA screen over USB (macOS, Windows, Linux).

Works with the tinySA Ultra and Ultra+ (480x320) and the tinySA Basic
(320x240): anything whose firmware implements the shell "capture" command.
Frames are requested once per period (--period, default 1 s).

Two capture formats, chosen per frame by the tinySA itself:
  "capture rle"  palette + PackBits-compressed rows (NanoVNA-D RLE8 format).
                 A mostly dark spectrum screen packs to a small fraction of
                 the raw size, so a frame takes a fraction of the raw time.
  "capture"      raw RGB565, 2 bytes per pixel (307 200 bytes for 480x320).
The tinySA answers "capture rle" with raw pixels when the screen has too many
colors for the palette, or when its firmware has no RLE support, so every
frame is checked for the RLE header and decoded either way (--raw forces raw).

The tinySA and the NanoVNA share the USB ID 0483:5740, so the program asks
each candidate port for its "version" and takes the first that answers
"tinySA". A NanoVNA plugged in at the same time is left alone.

The firmware reads the pixels back out of the display while the sweep may be
drawing, so a frame taken mid-redraw can show a half-drawn trace; the next
frame is clean.

Requirements:  Python 3.8+, pyserial, numpy, tkinter (Tk 8.6 for PNG save)
    pip install pyserial numpy

Usage:
    tinysa_mirror.py                       # auto-find the tinySA
    tinysa_mirror.py -p COM5               # Windows, explicit port
    tinysa_mirror.py -p /dev/cu.usbmodem4001 -s 3
    tinysa_mirror.py --period 0.5          # two frames per second

Keys in the window:
    space  pause / resume        s  save screenshot (PNG)
    + / -  change zoom           q  or Esc  quit

Written by Claude (Anthropic) in collaboration with jadv.
Reviewed, validated, and approved by jadv 2026-12-19
"""
# ------------------------------
import argparse
import queue
import struct
import sys
import threading
import time
from datetime import datetime

import numpy as np
import serial
from serial.tools import list_ports
import tkinter as tk
from tkinter import filedialog, messagebox
# ------------------------------
__version__ = "v20261219.4"

USB_VID, USB_PID = 0x0483, 0x5740        # STM32 virtual COM port (tinySA and NanoVNA alike)
PROMPT = b"ch> "
SMALL = (320, 240)                       # tinySA Basic
LARGE = (480, 320)                       # tinySA Ultra, Ultra+
RLE_MAGIC = 0x4D42                       # "BM"
# ------------------------------
def is_tinysa_name(p):
    return "tinysa" in f"{p.description} {p.product}".lower()
# ------------------------------
def candidate_ports():
    """Ports named tinySA, then other ports with the STM32 virtual COM port ID.
    pyserial on macOS reports no USB ID for the tinySA Ultra's composite
    device (serial port + SD card), so its name is the only clue there."""
    ports = [p for p in list_ports.comports() if is_tinysa_name(p) or (p.vid, p.pid) == (USB_VID, USB_PID)]
    return [p.device for p in sorted(ports, key=lambda p: not is_tinysa_name(p))]
# ------------------------------
def unpack_bits(block, n):
    """Expand one PackBits-packed row into n palette indices (bytes)."""
    out = bytearray()
    i, end = 0, len(block)
    while i < end:
        c = block[i]
        i += 1
        if c >= 128:                     # run: next byte repeated 257 - c times
            out += block[i:i + 1] * (257 - c)
            i += 1
        else:                            # literal: next c + 1 bytes
            out += block[i:i + c + 1]
            i += c + 1
    if len(out) != n:
        raise IOError(f"RLE row unpacked to {len(out)} pixels, expected {n}")
    return out
# ------------------------------
def rgb565_to_rgb(px):
    """(h, w) array of RGB565 values -> (h, w, 3) uint8 RGB."""
    r = (px >> 11) & 0x1F
    g = (px >> 5) & 0x3F
    b = px & 0x1F
    rgb = np.empty(px.shape + (3,), np.uint8)
    rgb[..., 0] = (r << 3) | (r >> 2)
    rgb[..., 1] = (g << 2) | (g >> 4)
    rgb[..., 2] = (b << 3) | (b >> 2)
    return rgb
# ------------------------------
class TinySA:
    def __init__(self, port, size=None, rle=True, timeout=3.0):
        self.ser = serial.Serial(port, 115200, timeout=timeout)
        self.size = size
        self.rle = rle
        self.mode = "-"                  # format of the last frame: "rle" or "raw"
        self.t_capture = 0.0             # duration of the last capture, s
        self.lock = threading.Lock()
        self.buf = bytearray()           # bytes received but not yet used
        self._sync()
        self.version = self._version()

    def close(self):
        """Close the port, after any capture in progress has finished (at most 5 s),
        so the tinySA is not left sending a frame nobody reads."""
        got = self.lock.acquire(timeout=5.0)
        try:
            self.ser.close()
        except Exception:
            pass
        finally:
            if got:
                self.lock.release()

    def _drain(self, quiet=0.2, limit=5.0):
        """Discard input until the line has been quiet for `quiet` s (at most `limit` s),
        e.g. the rest of a capture left running by a program that quit mid-frame."""
        timeout, self.ser.timeout = self.ser.timeout, quiet
        t_end = time.monotonic() + limit
        while self.ser.read(max(1, self.ser.in_waiting)) and time.monotonic() < t_end:
            pass
        self.ser.timeout = timeout
        self.buf.clear()

    def _sync(self):
        """Get the shell to a known state (fresh prompt, empty buffer)."""
        self._drain()
        self.ser.write(b"\r")
        self.ser.read_until(PROMPT)
        self._drain(quiet=0.05)

    def _version(self):
        """First line of the 'version' reply, e.g. 'tinySA4_v1.4-360-gad5f700'."""
        for attempt in range(2):
            self.ser.write(b"version\r")
            reply = self.ser.read_until(PROMPT).decode("ascii", "replace")
            lines = [s.strip() for s in reply.splitlines()]
            lines = [s for s in lines if s and s != "version" and not s.startswith("ch>")]
            if lines and lines[0].isprintable():
                return lines[0]
            self._sync()                 # leftover binary data: clear it and ask again
        return lines[0] if lines else ""

    def _fill(self, n):
        """Read into self.buf until it holds at least n bytes, taking all that has arrived."""
        while len(self.buf) < n:
            chunk = self.ser.read(max(n - len(self.buf), self.ser.in_waiting))
            if not chunk:
                raise IOError(f"timeout: got {len(self.buf)} of {n} bytes")
            self.buf += chunk

    def _read_exact(self, n):
        self._fill(n)
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out

    def _read_until(self, marker):
        """Bytes up to and including marker; on timeout, what was received."""
        while True:
            i = self.buf.find(marker)
            if i >= 0:
                return self._read_exact(i + len(marker))
            try:
                self._fill(len(self.buf) + 1)
            except IOError:
                return self._read_exact(len(self.buf))

    def capture(self):
        """Return one frame as an (h, w, 3) uint8 RGB array."""
        with self.lock:
            t0 = time.monotonic()
            cmd = b"capture rle" if self.rle else b"capture"
            self.ser.write(cmd + b"\r")
            echo = self._read_until(cmd + b"\r\n")
            if not echo.endswith(cmd + b"\r\n"):
                self._sync()
                raise IOError("no response to 'capture' (unsupported firmware?)")
            head = self._read_exact(10)
            rle = self._rle_header(head)
            if rle:
                px, done = self._read_rle(*rle), False
                self.mode = "rle"
            else:
                px, done = self._read_raw(head)
                self.mode = "raw"
            if not done:
                self._read_until(PROMPT)
            self.t_capture = time.monotonic() - t0
            return rgb565_to_rgb(px)

    def _rle_header(self, head):
        """(width, height, palette bytes) if head starts an RLE8 capture, else None."""
        if not self.rle:
            return None
        magic, w, h, bpp, comp, psize = struct.unpack("<HHHBBH", head)
        ok = (magic == RLE_MAGIC and bpp == 8 and comp == 1 and (w, h) in (SMALL, LARGE)
              and 0 < psize <= 512 and psize % 2 == 0)
        return (w, h, psize) if ok else None

    def _read_rle(self, w, h, psize):
        # Palette entries are pixels as the LCD sends them: big-endian like raw captures.
        palette = np.zeros(256, np.uint16)
        palette[:psize // 2] = np.frombuffer(self._read_exact(psize), ">u2")
        rows = bytearray()
        for _ in range(h):
            n = struct.unpack("<H", self._read_exact(2))[0]
            rows += unpack_bits(self._read_exact(n), w)
        self.size = (w, h)
        return palette[np.frombuffer(bytes(rows), np.uint8).reshape(h, w)]

    def _read_raw(self, head):
        """Pixels and whether the closing prompt has already been read."""
        n_small = SMALL[0] * SMALL[1] * 2
        data = head + self._read_exact(n_small - len(head))
        if self.size is None:
            # Small screen: prompt follows immediately. Large: more pixels.
            tail = self._read_exact(4)
            if tail == PROMPT:                 # prompt already read
                self.size = SMALL
                return np.frombuffer(data, ">u2").reshape(SMALL[1], SMALL[0]), True
            data += tail + self._read_exact(LARGE[0] * LARGE[1] * 2 - n_small - 4)
            self.size = LARGE
        else:
            w, h = self.size
            data += self._read_exact(w * h * 2 - n_small)
        w, h = self.size
        return np.frombuffer(data, ">u2").reshape(h, w), False
# ------------------------------
def open_tinysa(port, size, rle):
    """Open port (or the first tinySA found) and return a TinySA; exits on failure."""
    ports = [port] if port else candidate_ports()
    if not ports:
        fail("No tinySA found (USB VID 0483, PID 5740).\nPlug it in and switch it on, then start again.")
    notes = []
    for p in ports:
        try:
            dev = TinySA(p, size, rle)
        except serial.SerialException as exc:
            notes.append(f"{p}: cannot open ({exc})")
            continue
        if dev.version.lower().startswith("tinysa"):
            return dev
        notes.append(f"{p}: answers {dev.version or 'nothing'!r}, not a tinySA")
        dev.close()
    fail("No tinySA found.\n" + "\n".join(notes) + "\n(Close tinySA-App or QtTinySA first.)")
# ------------------------------
def to_ppm(rgb, scale=1):
    if scale > 1:
        rgb = np.repeat(np.repeat(rgb, scale, axis=0), scale, axis=1)
    h, w, _ = rgb.shape
    return b"P6 %d %d 255\n" % (w, h) + rgb.tobytes()
# ------------------------------
class MirrorApp:
    def __init__(self, sa, scale, period):
        self.sa, self.scale, self.period = sa, scale, period
        self.frames = queue.Queue(maxsize=1)
        self.paused = threading.Event()
        self.stop = threading.Event()
        self.last = None
        self.t_prev, self.fps = time.time(), 0.0

        self.root = tk.Tk()
        self.root.title(f"tinySA mirror  {__version__}")
        self.root.configure(bg="black")
        self.img = tk.PhotoImage(width=480 * scale, height=320 * scale)
        self.label = tk.Label(self.root, image=self.img, bd=0, bg="black")
        self.label.pack()
        self.status = tk.Label(self.root, anchor="w", fg="#bbb", bg="black", font=("TkFixedFont", 10))
        self.status.pack(fill="x")

        b = self.root.bind
        b("<space>", lambda e: self.toggle_pause())
        b("s", lambda e: self.save())
        b("+", lambda e: self.rescale(+1))
        b("=", lambda e: self.rescale(+1))
        b("-", lambda e: self.rescale(-1))
        b("q", lambda e: self.quit())
        b("<Escape>", lambda e: self.quit())
        self.root.protocol("WM_DELETE_WINDOW", self.quit)

        threading.Thread(target=self.worker, daemon=True).start()
        self.root.after(20, self.poll)

    # --- capture thread -------------------------------------------------
    def worker(self):
        while not self.stop.is_set():
            if self.paused.is_set():
                self.stop.wait(0.05)
                continue
            t0 = time.monotonic()
            try:
                frame = self.sa.capture()
            except Exception as exc:          # keep going after glitches
                self.post(("error", str(exc)))
                self.stop.wait(1.0)
                continue
            self.post(("frame", frame))
            # Throttle: one capture per period, measured start to start.
            # stop.wait() returns at once on quit, so the window closes promptly.
            self.stop.wait(max(0.0, self.period - (time.monotonic() - t0)))

    def post(self, item):
        try:
            self.frames.get_nowait()
        except queue.Empty:
            pass
        self.frames.put(item)

    # --- GUI thread -----------------------------------------------------
    def poll(self):
        try:
            kind, payload = self.frames.get_nowait()
        except queue.Empty:
            kind = None
        if kind == "frame":
            self.last = payload
            self.show()
            t = time.time()
            self.fps = 0.8 * self.fps + 0.2 / max(t - self.t_prev, 1e-3)
            self.t_prev = t
            self.update_status()
        elif kind == "error":
            self.status.configure(text=f"error: {payload}")
        if not self.stop.is_set():
            self.root.after(20, self.poll)

    def show(self):
        if self.last is None:
            return
        h, w, _ = self.last.shape
        W, H = w * self.scale, h * self.scale
        if (self.img.width(), self.img.height()) != (W, H):
            # A Tk photo keeps its declared size, so resize it to the frame
            # (grow or shrink) and clear it before loading the new pixels.
            self.img.blank()
            self.img.configure(width=W, height=H)
        self.img.configure(data=to_ppm(self.last, self.scale), format="PPM")

    def update_status(self):
        w, h = self.sa.size or LARGE
        state = "PAUSED" if self.paused.is_set() else f"{self.fps:4.1f} frame/s"
        self.status.configure(
            text=f" {self.sa.version.split('-g')[0]}  {self.sa.ser.port}  {w}x{h}  x{self.scale}  {state}"
                 f"  {self.sa.mode} {1000 * self.sa.t_capture:.0f} ms"
                 "   [space] pause  [s] save  [+/-] zoom")

    def toggle_pause(self):
        if self.paused.is_set():
            self.paused.clear()
        else:
            self.paused.set()
        self.update_status()

    def rescale(self, d):
        self.scale = min(6, max(1, self.scale + d))
        self.show()
        self.update_status()

    def save(self):
        if self.last is None:
            return
        name = datetime.now().strftime("tinysa_%Y%m%d_%H%M%S")
        png_ok = float(self.root.tk.call("info", "patchlevel")[:3]) >= 8.6
        ext = ".png" if png_ok else ".ppm"
        path = filedialog.asksaveasfilename(
            initialfile=name + ext, defaultextension=ext,
            filetypes=[("PNG", "*.png")] if png_ok else [("PPM", "*.ppm")])
        if not path:
            return
        if png_ok:
            tmp = tk.PhotoImage(data=to_ppm(self.last, 1), format="PPM")
            tmp.write(path, format="png")
        else:
            with open(path, "wb") as f:
                f.write(to_ppm(self.last, 1))
        self.status.configure(text=f" saved {path}")

    def quit(self):
        self.stop.set()
        self.root.after(100, self.root.destroy)

    def run(self):
        self.root.mainloop()
# ------------------------------
def fail(msg):
    """Report a fatal error and exit. A double-clicked app has no terminal, so also show a dialog."""
    if sys.stderr:
        print(msg, file=sys.stderr)
    if getattr(sys, "frozen", False):                  # running as a PyInstaller build
        try:
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror("tinySA mirror", msg)
            root.destroy()
        except tk.TclError:                            # no display available
            pass
    sys.exit(1)
# ------------------------------
def main():
    ap = argparse.ArgumentParser(description="Live mirror of a tinySA screen.")
    ap.add_argument("-p", "--port", help="serial port (default: auto-detect)")
    ap.add_argument("-s", "--scale", type=int, default=2, help="integer zoom (default 2)")
    ap.add_argument("-r", "--period", type=float, default=1.0,
                    help="time between frame requests, s (default 1.0; 0 = as fast as possible)")
    ap.add_argument("--raw", action="store_true", help="always use raw captures, no RLE compression")
    ap.add_argument("--size", choices=["320x240", "480x320"],
                    help="force screen size instead of auto-detecting")
    ap.add_argument("--list", action="store_true", help="list serial ports and exit")
    ap.add_argument("--version", action="version", version=__version__)
    a, _ = ap.parse_known_args()                       # ignore extra args from app launchers

    if a.list:
        for p in list_ports.comports():
            if is_tinysa_name(p):
                tag = "  <-- tinySA"
            elif (p.vid, p.pid) == (USB_VID, USB_PID):
                tag = "  <-- tinySA or NanoVNA"
            else:
                tag = ""
            print(f"{p.device:28s} {p.description}{tag}")
        return

    size = tuple(int(v) for v in a.size.split("x")) if a.size else None
    sa = open_tinysa(a.port, size, not a.raw)
    try:
        MirrorApp(sa, max(1, a.scale), max(0.0, a.period)).run()
    finally:
        sa.close()
# ------------------------------
if __name__ == "__main__":
    main()
# ------------------------------
