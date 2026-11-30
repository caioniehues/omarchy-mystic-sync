#!/usr/bin/env python3
"""LED engine for the caio.thermal-rgb Omarchy plugin.

Turns the intake fans' duty into a blue -> green -> yellow -> red colour and
streams it to the MSI Mystic Light controller, and the GPU curve's duty at the
junction temperature to the Sapphire Nitro Glow GPU LED. Prints one JSON status
line per second, reads JSON commands ({"cmd": "reset"}) from stdin, and exits
on EOF. Protocol and hardware notes: NOTES.md.
"""
import colorsys
import fcntl
import glob
import json
import math
import os
import select
import subprocess
import sys
import time
import tomllib

SYS = "/sys"
DEV = "/dev"
COOLERCONTROL_CONFIG = "/etc/coolercontrol/config.toml"
TAU = 1.0     # seconds for the colour to cover 63 % of a change
FPS = 30      # frame rate while the colour is moving
SENSE = 0.25  # sensor read interval, seconds
# Fallbacks when CoolerControl's config can't be read (the points of 2026-11-29).
DEFAULT_FLOOR = 30.0
DEFAULT_GPU_CURVE = [(0.0, 30), (60.0, 30), (75.0, 40), (85.0, 55), (95.0, 80), (100.0, 100)]

HIDIOCSFEATURE = lambda size: (3 << 30) | (size << 16) | (ord("H") << 8) | 0x06  # noqa: E731
USBDEVFS_RESET = (ord("U") << 8) | 20
I2C_SLAVE = 0x0703
NITRO_BUS = "AMDGPU DM i2c OEM bus"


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
    fans = []
    for i in range(1, 7) if n else ():
        pwm = read_int(f"{n}/pwm{i}")
        fans.append({"label": read(f"{n}/fan{i}_label") or f"Fan {i}",
                     "rpm": read_int(f"{n}/fan{i}_input"),
                     "duty": None if pwm is None else round(pwm * 100 / 255)})
    return {"cpu": None if cpu is None else cpu / 1000,
            "gpu": None if gpu is None else gpu / 1000,
            "intake_pwm": read_int(f"{n}/pwm3") if n else None,
            "fans": fans}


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


def i2c_bus(name):
    for d in sorted(glob.glob(f"{SYS}/class/i2c-dev/i2c-*")):
        if read(f"{d}/name") == name:
            return f"{DEV}/{os.path.basename(d)}"
    return None


def hexcolour(rgb):
    return "#%02x%02x%02x" % rgb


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


class NitroGlow:
    """Sapphire Nitro Glow V3 GPU LED (i2c 0x28): mode register, then R/G/B registers."""
    ADDR = 0x28
    REG_MODE = 0x10
    REG_RGB = (0x1A, 0x1B, 0x1C)
    MODE_CUSTOM = 0x06
    RETRY = 2.0

    def __init__(self):
        self.fd, self.last, self.retry_at, self.state = None, None, 0.0, "missing"

    def find(self):
        return i2c_bus(NITRO_BUS)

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
    floor, gpu_curve, curves_ok = DEFAULT_FLOOR, DEFAULT_GPU_CURVE, False
    config_mtime = None
    s, target, x, gpu_target, gx = None, 0.0, None, 0.0, None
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
            if s["intake_pwm"] is not None:
                target = level(s["intake_pwm"] * 100 / 255, floor)
            if s["gpu"] is not None:
                gpu_target = level(interp(gpu_curve, s["gpu"]), floor)
        ease = 1 - math.exp(-dt / TAU)
        x = target if x is None else x + (target - x) * ease
        gx = gpu_target if gx is None else gx + (gpu_target - gx) * ease
        rgb, gpu_rgb = colour(x), colour(gx)
        board.show(rgb)
        gpu_led.show(gpu_rgb)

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
                      "x": round(x, 3),
                      "health": {"fans": "ok" if s["fans"] else "missing",
                                 "coolercontrol": "ok" if cc_ok else "down",
                                 "board": board.state,
                                 "gpu_led": gpu_led.state,
                                 "curves": "ok" if curves_ok else "defaults"}}
            try:
                print(json.dumps(status, separators=(",", ":")), flush=True)
            except BrokenPipeError:
                return

        moving = rgb != colour(target) or gpu_rgb != colour(gpu_target)
        timeout = 1 / FPS if moving else max(0.0, min(sense_at, status_at) - time.monotonic())
        if select.select([0], [], [], timeout)[0]:
            chunk = os.read(0, 4096)
            if not chunk:
                return
            *lines, buf = (buf + chunk).split(b"\n")
            for line in lines:
                try:
                    cmd = json.loads(line).get("cmd")
                except (ValueError, AttributeError):
                    continue
                if cmd == "reset":
                    board.reset()


if __name__ == "__main__":
    main()
