#!/usr/bin/env python3
"""LED engine for the caio.thermal-rgb Omarchy plugin.

Turns a source (by default the intake fans' duty) into a colour from a palette
and streams it to the MSI Mystic Light controller, and another source (by
default the GPU curve's duty at the junction temperature) to the Sapphire Nitro
Glow GPU LED. Both go dark while Hyprland has every screen off. Prints one JSON
status line per second, reads JSON commands ({"cmd": "reset"}, {"cmd": "config",
...}, {"cmd": "preview", ...}) from stdin, and exits on EOF. Protocol and
hardware notes: NOTES.md and docs/nitro-glow.md.
"""
import colorsys
import ctypes
import fcntl
import glob
import json
import math
import os
import re
import select
import socket
import subprocess
import sys
import time
import tomllib

SYS = "/sys"
DEV = "/dev"
PROC = "/proc"
COOLERCONTROL_CONFIG = "/etc/coolercontrol/config.toml"
TAU = 1.0     # seconds for the colour to cover 63 % of a change
FPS = 30      # frame rate while the colour is moving
SENSE = 0.25  # sensor read interval, seconds
# Fallbacks when CoolerControl's config can't be read (the points of 2026-11-29).
DEFAULT_FLOOR = 30.0
DEFAULT_GPU_CURVE = [(0.0, 30), (60.0, 30), (75.0, 40), (85.0, 55), (95.0, 80), (100.0, 100)]

HIDIOCSFEATURE = lambda size: (3 << 30) | (size << 16) | (ord("H") << 8) | 0x06  # noqa: E731
USBDEVFS_RESET = (ord("U") << 8) | 20
I2C_SLAVE, I2C_SMBUS = 0x0703, 0x0720  # linux/i2c-dev.h
I2C_SMBUS_READ, I2C_SMBUS_BYTE_DATA = 1, 2
NITRO_BUS = "AMDGPU DM i2c OEM bus"
NITRO_CARD = ("0x1da2", "0xd475")  # PCI subsystem of the RX 7800 XT Nitro+: don't write to another card's chip

SOURCES = ("fans", "gpu-curve", "cpu-temp", "gpu-temp", "cpu-load", "gpu-load")
# shortcut: fixed ranges for the temperature/load sources, make them settings if these don't fit
RANGES = {"cpu-temp": (40, 90), "gpu-temp": (40, 100), "cpu-load": (0, 100), "gpu-load": (0, 100)}
# "hue" is colour() itself; the rest are (position 0..1, (r, g, b)) stops, from omarchy-mystic-sync.
PALETTES = {
    "thermal": [(0.0, (0, 90, 255)), (0.35, (0, 220, 200)), (0.55, (0, 255, 60)),
                (0.75, (255, 200, 0)), (0.88, (255, 90, 0)), (1.0, (255, 0, 0))],
    "ice-fire": [(0.0, (0, 160, 255)), (0.5, (170, 0, 255)), (1.0, (255, 0, 30))],
    "traffic": [(0.0, (0, 255, 40)), (0.6, (255, 210, 0)), (1.0, (255, 0, 0))],
    # Only colours that look the same on both fan models (README, "Mixed fan models").
    "violet": [(0.0, (0, 0, 255)), (0.3, (90, 0, 255)), (0.6, (180, 0, 255)), (0.85, (255, 0, 255)),
               (0.9, (255, 0, 0)), (1.0, (255, 0, 0))],
}
DEFAULT_CONFIG = {"caseSource": "fans", "gpuSource": "gpu-curve", "palette": "hue", "brightness": 100,
                  "palettes": {}}
MAX_PALETTES = 12     # keeps the status line (palettes included) under Service.qml's 8 KB limit
PREVIEW_TTL = 3.0     # Service.qml refreshes a preview every second; a stale one is dropped


def read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def read_int(path):
    try:
        return int(read(path))
    except (TypeError, ValueError):
        return None


def hwmon(name):
    for d in sorted(glob.glob(f"{SYS}/class/hwmon/hwmon*")):
        if read(f"{d}/name") == name:
            return d
    return None


def sensors():
    """Temps (°C), intake pwm (0-255) and the six fan headers, looked up by hwmon name every call."""
    k, a, n = hwmon("k10temp"), hwmon("amdgpu"), hwmon("nct6687")
    cpu = read_int(f"{k}/temp1_input") if k else None   # Tctl
    gpu = read_int(f"{a}/temp2_input") if a else None   # junction
    stat = (read(f"{PROC}/stat") or "").split("\n")[0].split()[1:]
    stat = [int(v) for v in stat] if len(stat) >= 5 else None
    fans = []
    for i in range(1, 7) if n else ():
        pwm = read_int(f"{n}/pwm{i}")
        fans.append({"label": read(f"{n}/fan{i}_label") or f"Fan {i}",
                     "rpm": read_int(f"{n}/fan{i}_input"),
                     "duty": None if pwm is None else round(pwm * 100 / 255)})
    return {"cpu": None if cpu is None else cpu / 1000,
            "gpu": None if gpu is None else gpu / 1000,
            "intake_pwm": read_int(f"{n}/pwm3") if n else None,
            "gpu_load": read_int(f"{a}/device/gpu_busy_percent") if a else None,
            "cpu_stat": None if stat is None else (stat[3] + stat[4], sum(stat)),  # (idle + iowait, total)
            "fans": fans}


def cpu_load(prev, cur):
    """% busy between two (idle, total) samples of /proc/stat, or None."""
    if prev is None or cur is None or cur[1] <= prev[1]:
        return None
    return 100 * (1 - (cur[0] - prev[0]) / (cur[1] - prev[1]))


def source_level(source, s, floor, gpu_curve):
    """0..1 for a source from a sensors() reading (with "cpu_load" added), or None when unreadable."""
    if source == "fans":
        return None if s["intake_pwm"] is None else level(s["intake_pwm"] * 100 / 255, floor)
    if source == "gpu-curve":
        return None if s["gpu"] is None else level(interp(gpu_curve, s["gpu"]), floor)
    v = s[{"cpu-temp": "cpu", "gpu-temp": "gpu", "cpu-load": "cpu_load", "gpu-load": "gpu_load"}[source]]
    lo, hi = RANGES[source]
    return None if v is None else min(1.0, max(0.0, (v - lo) / (hi - lo)))


def load_curves(path=COOLERCONTROL_CONFIG):
    """(floor, GPU curve) from CoolerControl's config, or None.

    The floor is the lowest duty (%) of the case-fan curves; the GPU curve is p_case_gpu's.
    """
    try:
        with open(path, "rb") as f:
            profiles = {p.get("uid"): p for p in tomllib.load(f).get("profiles", [])}
        gpu = [(float(t), float(d)) for t, d in profiles["p_case_gpu"]["speed_profile"]]
        floor = float(min(d for uid in ("p_case_cpu", "p_case_gpu")
                          for _, d in profiles[uid]["speed_profile"]))
        if len(gpu) < 2 or not 0 <= floor < 100:
            return None
    except (OSError, tomllib.TOMLDecodeError, KeyError, TypeError, ValueError):
        return None
    return floor, gpu


def interp(points, t):
    """Linear interpolation of a [(temp, duty), ...] curve, clamped at both ends."""
    if t <= points[0][0]:
        return points[0][1]
    for (t0, d0), (t1, d1) in zip(points, points[1:]):
        if t <= t1:
            return d0 + (d1 - d0) * (t - t0) / (t1 - t0) if t1 > t0 else d1
    return points[-1][1]


def level(duty, floor):
    """0 at the curve's floor, 1 at 100 % duty."""
    return min(1.0, max(0.0, (duty - floor) / (100 - floor)))


def colour(x):
    """0 -> blue, 1 -> red, along the hue circle with smoothstep easing."""
    s = x * x * (3 - 2 * x)
    return tuple(round(c * 255) for c in colorsys.hsv_to_rgb((1 - s) * 2 / 3, 1, 1))


def palette_colour(stops, x):
    """Linear blend between the two stops around x."""
    x = max(0.0, min(1.0, x))
    for (p0, c0), (p1, c1) in zip(stops, stops[1:]):
        if x <= p1:
            f = 0 if p1 == p0 else (x - p0) / (p1 - p0)
            return tuple(round(a + (b - a) * f) for a, b in zip(c0, c1))
    return stops[-1][1]


def paint(x, cfg):
    stops = cfg["palettes"].get(cfg["palette"]) or PALETTES.get(cfg["palette"])
    return colour(x) if stops is None else palette_colour(stops, x)


def parse_config(msg):
    """(config, errors) from the widget's settings; anything invalid falls back to DEFAULT_CONFIG."""
    cfg, errors = dict(DEFAULT_CONFIG, palettes={}), []
    pals = msg.get("palettes", {})
    if not isinstance(pals, dict):
        errors.append("palettes must be a map")
        pals = {}
    for name, st in list(pals.items())[:MAX_PALETTES]:
        ok = (isinstance(name, str) and re.fullmatch(r"[a-z0-9-]{1,24}", name) and name != "hue"
              and name not in PALETTES and isinstance(st, list) and 2 <= len(st) <= 8
              and all(isinstance(s, list) and len(s) == 2 and type(s[0]) in (int, float)
                      and isinstance(s[1], str) and re.fullmatch(r"#[0-9a-fA-F]{6}", s[1]) for s in st))
        if ok and st[0][0] == 0 and st[-1][0] == 1 and [s[0] for s in st] == sorted(s[0] for s in st):
            cfg["palettes"][name] = [(float(p), parse_hex(h)) for p, h in st]
        else:
            errors.append(f"palette {str(name)[:24]!r} ignored")
    for key in ("caseSource", "gpuSource"):
        if key in msg and msg[key] in SOURCES:
            cfg[key] = msg[key]
        elif key in msg:
            errors.append(f"{key} must be one of " + ", ".join(SOURCES))
    if "palette" in msg and (msg["palette"] == "hue" or msg["palette"] in PALETTES or msg["palette"] in cfg["palettes"]):
        cfg["palette"] = msg["palette"]
    elif "palette" in msg:
        errors.append("unknown palette")
    b = msg.get("brightness", 100)
    if type(b) in (int, float) and 0 <= b <= 100:
        cfg["brightness"] = b
    else:
        errors.append("brightness must be 0-100")
    return cfg, errors


def parse_hex(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def palettes_for_status(cfg):
    """Every palette as [[position, "#rrggbb"], ...], for the popup to draw; hue as 7 samples."""
    out = {"hue": [[round(i / 6, 3), hexcolour(colour(i / 6))] for i in range(7)]}
    for name, st in [*PALETTES.items(), *cfg["palettes"].items()]:
        out[name] = [[p, hexcolour(c)] for p, c in st]
    return out


def outputs(case_rgb, gpu_rgb, brightness, dark, preview):
    """(board colour, GPU LED colour) for this tick. preview is ("case"|"gpu", rgb) or None."""
    if dark:
        return (0, 0, 0), (0, 0, 0)
    leds = {"case": case_rgb, "gpu": gpu_rgb}
    if preview:
        leds[preview[0]] = preview[1]
    return tuple(tuple(round(c * brightness / 100) for c in leds[k]) for k in ("case", "gpu"))


def screens_off(runtime=None):
    """True when Hyprland reports every monitor DPMS-off; False when it can't be asked, so the LEDs stay on."""
    runtime = runtime or os.environ.get("XDG_RUNTIME_DIR", "/tmp")
    for path in glob.glob(os.path.join(runtime, "hypr", "*", ".socket.sock")):  # stale instances fail to connect
        try:
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(0.5)
                s.connect(path)
                s.sendall(b"j/monitors")
                data = b""
                while chunk := s.recv(65536):
                    data += chunk
            monitors = json.loads(data)
        except (OSError, ValueError):
            continue
        return bool(monitors) and not any(m.get("dpmsStatus", True) for m in monitors)
    return False


def i2c_bus(name, card):
    """/dev/i2c-N of the bus with this name on the PCI device with this (subsystem vendor, device)."""
    for d in sorted(glob.glob(f"{SYS}/class/i2c-dev/i2c-*")):
        pci = os.path.dirname(os.path.realpath(f"{d}/device"))
        if read(f"{d}/name") == name and (read(f"{pci}/subsystem_vendor"), read(f"{pci}/subsystem_device")) == card:
            return f"{DEV}/{os.path.basename(d)}"
    return None


def hexcolour(rgb):
    return "#%02x%02x%02x" % tuple(rgb)


def enable_packet():
    """Report 0x52 that puts the board in per-LED sync mode (OpenRGB's enable_per_led_msg)."""
    p = bytearray(185)
    p[0] = 0x52
    zones = {1: (0x08, 0x80), 11: (0x2A, 0x80), 21: (0x2A, 0x80), 31: (0x29, 0x80), 42: (0x29, 0x80),
             64: (0x28, 0x80), 74: (0xA9, 0xBF), 174: (0x2A, 0x80)}
    zones.update({o: (0x28, 0x80) for o in range(84, 174, 10)})  # on_board_led_1..9
    for o, (speed_flags, colour_flags) in zones.items():
        p[o], p[o + 4], p[o + 8] = 0x01, speed_flags, colour_flags  # effect static + flags
    p[41] = p[52] = 40                                    # JRAINBOW1/2 LED count in the sync layout
    p[53], p[57], p[61], p[63] = 0x01, 0x29, 0x82, 0x78   # JCORSAIR
    p[74] = 0x25                                          # on-board zone effect: direct (per-LED)
    return bytes(p)


def frame(rgb):
    """Report 0x53: the same colour in all 240 per-LED slots."""
    return bytes((0x53, 0x25, 0x06, 0x00, 0x00)) + bytes(rgb) * 240


def usb_device(hidraw_dir):
    """/dev/bus/usb/BBB/DDD of the USB device a hidraw node belongs to."""
    p = os.path.realpath(f"{hidraw_dir}/device")
    while p != "/":
        bus, dev = read_int(f"{p}/busnum"), read_int(f"{p}/devnum")
        if bus is not None and dev is not None:
            return f"{DEV}/bus/usb/{bus:03d}/{dev:03d}"
        p = os.path.dirname(p)
    return None


class MysticLight:
    """MSI Mystic Light 185-byte controller (USB 0db0:0076) over hidraw."""
    RETRY = 2.0
    SETTLE = 0.1   # the board drops a frame sent right after the enable report (50 ms is enough)
    REFRESH = 1.0  # resend an unchanged frame this often, so a dropped one can't leave the LEDs dark

    def __init__(self):
        self.fd, self.last, self.sent_at, self.retry_at, self.state = None, None, 0.0, 0.0, "missing"

    def find(self):
        for d in sorted(glob.glob(f"{SYS}/class/hidraw/hidraw*")):
            if "0DB0:00000076" in (read(f"{d}/device/uevent") or ""):
                return d
        return None

    def open(self):
        self.close()
        self.retry_at = time.monotonic() + self.RETRY
        d = self.find()
        if not d:
            self.state = "missing"
            return
        try:
            self.fd = os.open(f"{DEV}/{os.path.basename(d)}", os.O_RDWR)
            self._send(enable_packet())
            time.sleep(self.SETTLE)
            self.state = "ok"
        except PermissionError:
            self.close()
            self.state = "denied"
        except OSError:
            self.close()
            self.state = "error"

    def close(self):
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
        self.fd, self.last = None, None

    def _send(self, data):
        fcntl.ioctl(self.fd, HIDIOCSFEATURE(len(data)), bytearray(data))

    def show(self, rgb):
        if self.fd is None:
            if time.monotonic() < self.retry_at:
                return
            self.open()
            if self.fd is None:
                return
        if rgb == self.last and time.monotonic() - self.sent_at < self.REFRESH:
            return
        try:
            self._send(frame(rgb))
            self.last, self.sent_at = rgb, time.monotonic()
        except OSError:
            self.close()
            self.state = "error"

    def reset(self):
        """USB-reset the controller (un-wedges it; the user has an ACL on the node), then re-open."""
        d = self.find()
        path = usb_device(d) if d else None
        self.close()
        if path:
            try:
                fd = os.open(path, os.O_WRONLY)
                try:
                    fcntl.ioctl(fd, USBDEVFS_RESET, 0)
                finally:
                    os.close(fd)
            except OSError as e:
                print(f"usb reset failed: {e}", file=sys.stderr, flush=True)
            time.sleep(1.0)  # let the old hidraw node go away before looking again
            for _ in range(20):
                if self.find():
                    break
                time.sleep(0.25)
        self.retry_at = 0.0
        self.open()


class _SMBusArgs(ctypes.Structure):  # struct i2c_smbus_ioctl_data
    _fields_ = [("read_write", ctypes.c_uint8), ("command", ctypes.c_uint8),
                ("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


class NitroGlow:
    """Sapphire Nitro Glow V3 GPU LED (i2c 0x28): mode register, then R/G/B registers."""
    ADDR = 0x28
    REG_MODE = 0x10
    REG_RGB = (0x1A, 0x1B, 0x1C)
    MODE_CUSTOM = 0x06
    # A full power loss resets these: strip length to 6 LEDs (a third of the bar), brightness to 0.
    SETTINGS = {0x27: 36, 0x3E: 100}
    RETRY = 2.0

    def __init__(self):
        self.fd, self.last, self.retry_at, self.state = None, None, 0.0, "missing"

    def find(self):
        return i2c_bus(NITRO_BUS, NITRO_CARD)

    def open(self):
        self.close()
        self.retry_at = time.monotonic() + self.RETRY
        path = self.find()
        if not path:
            self.state = "missing"
            return
        try:
            self.fd = os.open(path, os.O_RDWR)
            fcntl.ioctl(self.fd, I2C_SLAVE, self.ADDR)
            self.restore()
            self._write(self.REG_MODE, self.MODE_CUSTOM)
            self.state = "ok"
        except PermissionError:
            self.close()
            self.state = "denied"
        except OSError:
            self.close()
            self.state = "error"

    def close(self):
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
        self.fd, self.last = None, None

    def _write(self, reg, value):
        os.write(self.fd, bytes((reg, value)))

    def _read(self, reg):
        """SMBus byte-data read, the same transaction as i2cget."""
        data = (ctypes.c_uint8 * 34)()  # union i2c_smbus_data
        fcntl.ioctl(self.fd, I2C_SMBUS, _SMBusArgs(I2C_SMBUS_READ, reg, I2C_SMBUS_BYTE_DATA,
                                                   ctypes.addressof(data)))
        return data[0]

    def restore(self):
        """Write back each of SETTINGS the chip has lost; returns the registers written."""
        wrote = [reg for reg, want in self.SETTINGS.items() if self._read(reg) != want]
        for reg in wrote:
            self._write(reg, self.SETTINGS[reg])
        return wrote

    def show(self, rgb):
        if self.fd is None:
            if time.monotonic() < self.retry_at:
                return
            self.open()
            if self.fd is None:
                return
        if rgb == self.last:
            return
        try:
            for reg, value in zip(self.REG_RGB, rgb):
                if self.last is None or self.last[reg - self.REG_RGB[0]] != value:
                    self._write(reg, value)
            self.last = rgb
        except OSError:
            self.close()
            self.state = "error"


def service_active(name):
    try:
        return subprocess.run(["systemctl", "is-active", "--quiet", name], timeout=5).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def main():
    board, gpu_led = MysticLight(), NitroGlow()
    board.reset()  # the board does not always take the per-LED mode on a cold boot
    floor, gpu_curve, curves_ok = DEFAULT_FLOOR, DEFAULT_GPU_CURVE, False
    config_mtime = None
    cfg, config_errors = parse_config({})
    s, target, x, gpu_target, gx = None, 0.0, None, 0.0, None
    prev_stat, dark, preview, preview_until = None, False, None, 0.0
    cc_ok, health_at, status_at, sense_at = False, 0.0, 0.0, 0.0
    last, boot_last = time.monotonic(), time.clock_gettime(time.CLOCK_BOOTTIME)
    buf = b""
    while True:
        now, boot = time.monotonic(), time.clock_gettime(time.CLOCK_BOOTTIME)
        if (boot - boot_last) - (now - last) > 2:  # the machine slept: the LEDs may have lost their mode
            for dev in (board, gpu_led):
                dev.close()
                dev.retry_at = 0.0
        dt, last, boot_last = now - last, now, boot

        if now >= health_at:
            cc_ok, health_at = service_active("coolercontrold"), now + 30
        if now >= sense_at:
            s, sense_at = sensors(), now + SENSE
            s["cpu_load"], prev_stat = cpu_load(prev_stat, s["cpu_stat"]), s["cpu_stat"]
            target = v if (v := source_level(cfg["caseSource"], s, floor, gpu_curve)) is not None else target
            gpu_target = v if (v := source_level(cfg["gpuSource"], s, floor, gpu_curve)) is not None else gpu_target
            dark = screens_off()
        ease = 1 - math.exp(-dt / TAU)
        x = target if x is None else x + (target - x) * ease
        gx = gpu_target if gx is None else gx + (gpu_target - gx) * ease
        rgb, gpu_rgb = paint(x, cfg), paint(gx, cfg)
        if preview and now > preview_until:
            preview = None
        board_rgb, glow_rgb = outputs(rgb, gpu_rgb, cfg["brightness"], dark, preview)
        board.show(board_rgb)
        gpu_led.show(glow_rgb)

        if now >= status_at:
            status_at = now + 1
            try:
                mtime = os.stat(COOLERCONTROL_CONFIG).st_mtime
            except OSError:
                mtime = None
            if mtime != config_mtime:
                config_mtime, loaded = mtime, load_curves()
                floor, gpu_curve, curves_ok = (loaded[0], loaded[1], True) if loaded else (
                    DEFAULT_FLOOR, DEFAULT_GPU_CURVE, False)
            temps = [t for t in (s["cpu"], s["gpu"]) if t is not None]
            status = {"cpu": s["cpu"], "gpu": s["gpu"], "hot": max(temps) if temps else None,
                      "fans": s["fans"], "case": hexcolour(rgb), "gpu_led": hexcolour(gpu_rgb),
                      "x": round(x, 3), "dark": dark, "palette": cfg["palette"],
                      "palettes": palettes_for_status(cfg), "config_errors": config_errors,
                      "health": {"fans": "ok" if s["fans"] else "missing",
                                 "coolercontrol": "ok" if cc_ok else "down",
                                 "board": board.state,
                                 "gpu_led": gpu_led.state,
                                 "curves": "ok" if curves_ok else "defaults"}}
            try:
                print(json.dumps(status, separators=(",", ":")), flush=True)
            except BrokenPipeError:
                return

        moving = rgb != paint(target, cfg) or gpu_rgb != paint(gpu_target, cfg)
        timeout = 1 / FPS if moving else max(0.0, min(sense_at, status_at) - time.monotonic())
        if select.select([0], [], [], timeout)[0]:
            chunk = os.read(0, 4096)
            if not chunk:
                return
            *lines, buf = (buf + chunk).split(b"\n")
            for line in lines:
                try:
                    msg = json.loads(line)
                    cmd = msg.get("cmd")
                except (ValueError, AttributeError):
                    continue
                if cmd == "reset":
                    board.reset()
                elif cmd == "config":
                    cfg, config_errors = parse_config(msg)
                    status_at = 0.0
                elif cmd == "preview":
                    colour_ = msg.get("color")
                    ok = msg.get("led") in ("case", "gpu") and isinstance(colour_, str) and re.fullmatch(
                        r"#[0-9a-fA-F]{6}", colour_)
                    preview = (msg["led"], parse_hex(colour_)) if ok else None
                    preview_until = time.monotonic() + PREVIEW_TTL


if __name__ == "__main__":
    main()
