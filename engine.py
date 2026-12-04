#!/usr/bin/env python3
"""LED engine for the caio.thermal-rgb Omarchy plugin.

Turns a source (by default the intake fans' duty) into a colour from a palette
and streams it to the MSI Mystic Light board, and another source (by
default the GPU curve's duty at the junction temperature) to the Sapphire Nitro
Glow GPU LED. Supports OKLCH/HSV/RGB palettes, live Omarchy theme sync, gamma
brightness + Nitro+ hardware brightness, and going dark with the screens
(Hyprland DPMS). Protocol and hardware notes: NOTES.md and docs/nitro-glow.md.
"""
import colorsys
import ctypes
import fcntl
import glob
import itertools
import json
import math
import os
import queue
import re
import select
import signal
import socket
import subprocess
import sys
import threading
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import ClassVar

SYS = "/sys"
DEV = "/dev"
PROC = "/proc"
COOLERCONTROL_CONFIG = "/etc/coolercontrol/config.toml"
COOLERCONTROL_MODES = "/etc/coolercontrol/modes.json"
COOLERCONTROL_CALIBRATIONS = "/etc/coolercontrol/calibrations.json"
COOLERCONTROL_API = "http://127.0.0.1:11987"
CC_TOKEN = os.path.expanduser("~/.config/caio.thermal-rgb/coolercontrol-token")  # outside the plugin folder
CC_STATE = os.path.expanduser("~/.local/state/caio.thermal-rgb")
IDENTIFY_SECONDS = 4  # how long Identify runs a fan flat out
GAME_LINGER = 30      # seconds the game Mode stays after the last game window closes
# The board's headers by what they cool, as CoolerControl's profile generator names the kinds. fan6 (System #4, exhaust)
# sits in line behind the cooler's two fans (push-pull-push), so it runs the cooler's curve. fan4 (System #2) is empty:
# in no role, so it is no fan (role_of), and the fan list and the stall check leave it out.
ROLES = {"cpu": ("fan1", "fan2", "fan6"), "intake": ("fan3", "fan5")}
ROLE_KINDS = {"cpu": "CpuCooler", "intake": "CaseIntake"}
ROLE_LABELS = {"cpu": "CPU cooler", "intake": "Intake"}   # in copied profile names
PRESETS = ("Silent", "Balanced", "Performance")
# What one FAN PRESETS row sets: the cooler line together, each intake header alone. GENERATED_NAMES is the name the
# generator gives a kind's profile, "CPU Cooler (Balanced, Calibrated)" (profile_generation/mod.rs, profile_name, 5.1.1).
PRESET_GROUPS = {"cpu": ROLES["cpu"], **{fan: (fan,) for fan in ROLES["intake"]}}
GENERATED_NAMES = {"cpu": "CPU Cooler", "intake": "Case Airflow"}
# The Function fields a role's tuning sets: (type, lowest, highest); bool fields have no range.
TUNE_FIELDS = {"response_delay": (int, 0, 60), "deviance": (float, 0, 10), "only_downward": (bool,),
               "duty_maximum": (int, 1, 100), "step_size_min_decreasing": (int, 0, 100),
               "step_size_max_decreasing": (int, 0, 100),   # both 0: down steps mirror up (CoolerControl's rule)
               "bypass_min_at_extremes": (bool,)}
STANDARD_FIELDS = ("response_delay", "deviance", "only_downward")
TAU_RISE = 0.07  # seconds for the colour to cover 63 % of a rise: heat shows at once (mystic-sync's 0.5 a tick at 20 Hz)
TAU_FALL = 1.0   # ... and of a fall: cooling drifts (mystic-sync's 0.05 a tick)
FPS = 30      # frame rate while the colour or effect is moving
SENSE = 0.25  # sensor read interval, seconds
GAMMA = 2.2   # perceptual brightness curve for Mystic Light LEDs
STALL_DUTY = 30  # with no curves to read, a fan driven at this duty or more should be spinning

HIDIOCSFEATURE = lambda size: (3 << 30) | (size << 16) | (ord("H") << 8) | 0x06
USBDEVFS_RESET = (ord("U") << 8) | 20
I2C_SLAVE, I2C_SMBUS = 0x0703, 0x0720  # linux/i2c-dev.h
I2C_SMBUS_READ, I2C_SMBUS_BYTE_DATA = 1, 2
NITRO_BUS = "AMDGPU DM i2c OEM bus"
NITRO_CARD = ("0x1da2", "0xd475")  # PCI subsystem of the RX 7800 XT Nitro+: don't write to another card's chip

SOURCES = ("fans", "cpu-fans", "gpu-curve", "cpu-temp", "gpu-temp", "cpu-load", "gpu-load", "hottest", "busiest", "off")
FAN_HEADERS = {"fans": "fan3", "cpu-fans": "fan1"}   # the header whose duty each one follows
EFFECTS = ("solid", "gauge")
GAUGE_LEDS = 8   # gauge fills LEDs 1-8 of every fan (slots 2-9; fans 1-3 also have LEDs 9-12, kept lit)
SPACES = ("oklch", "hsv", "rgb")
RANGES = {"cpu-temp": (40, 90), "gpu-temp": (40, 100), "cpu-load": (0, 100), "gpu-load": (0, 100)}
# The board's own effects for when the engine steps back: MSI_MODE_* values from OpenRGB 1.1's MSIMotherboardCommon.h.
# OpenRGB offers breathing and static with a per-LED colour only, so those take the theme accent.
BOARD_RESTS = {"rainbow-wave": 0x1A, "color-shift": 0x16, "breathing": 0x02, "static": 0x01}
COLOURED_RESTS = ("breathing", "static")
# The Nitro chip's own modes, as register writes: its speed registers first with TRIXX's defaults, which a power
# cut probably resets too, then the mode (docs/nitro-glow.md).
GPU_RESTS = {"rainbow": ((0x15, 100), (0x10, 0)), "runway": ((0x11, 30), (0x12, 1), (0x10, 1)),
             "color-cycle": ((0x13, 2), (0x10, 2)), "off": ((0x10, 7),)}
SCREENSAVER_COMM = "omarchy-screens"  # /usr/lib/omarchy-screensaver/omarchy-screensaver, cut to 15 characters
STALL_TICKS = 3  # status seconds at 0 rpm before a driven fan counts as stopped, so a spin-up isn't flagged
LAG_POINTS, LAG_TICKS = 10, 10  # duty points off target, for this many status seconds: "Auto Fan" unwinds slowly
CPU_CRIT, CRIT_TICKS = 95.0, 10  # AMD's Tjmax for the 7600X, held this many status seconds: Zen 4 boosts until it gets there
GPU_CRIT = 110.0  # junction, for a card that doesn't report temp2_crit (this one does: 110 °C)

# Built-in stop lists (kept as lists for compatibility); blend spaces are in PALETTE_SPACES.
PALETTES = {
    # The hue circle from blue to red, eased (smoothstep) at both ends: colour shows small changes near the middle.
    "hue": [(0.0, (0, 0, 255)), (0.167, (0, 76, 255)), (0.333, (0, 255, 246)), (0.5, (0, 255, 0)),
            (0.667, (246, 255, 0)), (0.833, (255, 76, 0)), (1.0, (255, 0, 0))],
    "thermal": [(0.0, (0, 90, 255)), (0.35, (0, 220, 200)), (0.55, (0, 255, 60)),
                (0.75, (255, 200, 0)), (0.88, (255, 90, 0)), (1.0, (255, 0, 0))],
    "ice-fire": [(0.0, (0, 160, 255)), (0.5, (170, 0, 255)), (1.0, (255, 0, 30))],
    "traffic": [(0.0, (0, 255, 40)), (0.6, (255, 210, 0)), (1.0, (255, 0, 0))],
    # Only colours that look the same on both fan models (README, "Mixed fan models").
    "violet": [(0.0, (0, 0, 255)), (0.3, (90, 0, 255)), (0.6, (180, 0, 255)), (0.85, (255, 0, 255)),
               (0.9, (255, 0, 0)), (1.0, (255, 0, 0))],
}
PALETTE_SPACES = {"hue": "hsv", "thermal": "oklch", "ice-fire": "oklch", "traffic": "oklch", "violet": "rgb", "omarchy": "oklch"}
DEFAULT_THEME_STOPS = [(0.0, (51, 204, 255)), (0.6, (196, 163, 90)), (1.0, (255, 68, 68))]
BUILTIN_NAMES = ("hue", "omarchy", *(name for name in PALETTES if name != "hue"))

DEFAULT_CONFIG = {
    "enabled": True,
    "caseSource": "fans",
    "gpuSource": "gpu-curve",
    "palette": "hue",
    "gpuPalette": "",
    "effect": "solid",
    "brightness": 100,
    "lightsOff": False,
    "gameMode": "",   # the uid of the CoolerControl Mode for games, or none
    "palettes": {},
    "ranges": {k: list(v) for k, v in RANGES.items()},
    "scenes": {},
    "restBoard": "rainbow-wave",
    "restGpu": "rainbow",
}
MAX_PALETTES = 12     # custom ones: the panel's picker shows them all
MAX_SCENES = 8
SCENE_KEYS = ("caseSource", "gpuSource", "palette", "gpuPalette", "effect", "brightness")   # what a scene saves
# What the panel offers, sent once per start so it keeps no copies (engine.py is the one list).
LISTS = {"sources": SOURCES, "effects": EFFECTS, "palettes": BUILTIN_NAMES, "board_rests": tuple(BOARD_RESTS),
         "gpu_rests": tuple(GPU_RESTS), "max_palettes": MAX_PALETTES, "max_scenes": MAX_SCENES,
         "roles": tuple(ROLES), "presets": PRESETS}
PREVIEW_TTL = 3.0     # Service.qml refreshes a preview every second; a stale one is dropped
SWEEP_DURATION = 4.0  # seconds for a 0 -> 1 -> 0 composer sweep test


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


def modified(path):
    try:
        return os.stat(path).st_mtime
    except OSError:
        return None


def hwmons():
    """Map of hwmon name -> sysfs directory in a single scan."""
    found = {}
    for d in sorted(glob.glob(f"{SYS}/class/hwmon/hwmon*")):
        name = read(f"{d}/name")
        if name and name not in found:
            found[name] = d
    return found


def hwmon(name):
    return hwmons().get(name)


def sensors(cal=None):
    """Temps (°C) and the six fan headers, looked up by hwmon name in one scan. A header calibrated in cal
    (load_calibrations) reports its duty on CoolerControl's true-duty scale, the one its curves use."""
    h = hwmons()
    k, a, n = h.get("k10temp"), h.get("amdgpu"), h.get("nct6687")
    cpu = read_int(f"{k}/temp1_input") if k else None   # Tctl
    gpu = read_int(f"{a}/temp2_input") if a else None   # junction
    stat = (read(f"{PROC}/stat") or "").split("\n")[0].split()[1:]
    stat = [int(v) for v in stat] if len(stat) >= 5 else None
    fans = []
    for i in range(1, 7) if n else ():
        pwm = read_int(f"{n}/pwm{i}")
        fans.append({"label": read(f"{n}/fan{i}_label") or f"Fan {i}",
                     "rpm": read_int(f"{n}/fan{i}_input"),
                     "duty": None if pwm is None else true_duty((cal or {}).get(f"fan{i}"), round(pwm * 100 / 255))})
    gpu_pwm = read_int(f"{a}/pwm1") if a else None   # the card's firmware curve drives it; read-only here
    gpu_fan = None if not a else {"label": "GPU Fan", "rpm": read_int(f"{a}/fan1_input"),
                                  "duty": None if gpu_pwm is None else round(gpu_pwm * 100 / 255)}
    return {"cpu": None if cpu is None else cpu / 1000,
            "gpu": None if gpu is None else gpu / 1000,
            "gpu_load": read_int(f"{a}/device/gpu_busy_percent") if a else None,
            "cpu_stat": None if stat is None else (stat[3] + stat[4], sum(stat)),  # (idle + iowait, total)
            "fans": fans, "gpu_fan": gpu_fan}


def cpu_load(prev, cur):
    """% busy between two (idle, total) samples of /proc/stat, or None."""
    if prev is None or cur is None or cur[1] <= prev[1]:
        return None
    return 100 * (1 - (cur[0] - prev[0]) / (cur[1] - prev[1]))


def source_level(source, s, ranges=RANGES, chains=None):
    """0..1 for a source from a sensors() reading (with "cpu_load" added), or None when unreadable or off. A fan
    source spans its own curves' range (fan_span), and is None while CoolerControl's curves can't be read."""
    chains = chains or {}
    if source in FAN_HEADERS or source == "gpu-curve":
        rng = fan_span(source, chains)
        if rng is None:
            duty = None
        elif source == "gpu-curve":
            duty = None if s["gpu"] is None else interp(gpu_curve(chains), s["gpu"])
        else:
            duty = s["fans"][int(FAN_HEADERS[source][3:]) - 1]["duty"] if len(s["fans"]) == 6 else None
        return None if duty is None else min(1.0, max(0.0, (duty - rng[0]) / max(1.0, rng[1] - rng[0])))
    if source == "off":
        return None
    if source in ("hottest", "busiest"):  # whichever of CPU and GPU is further into its range
        pool = ("cpu-temp", "gpu-temp") if source == "hottest" else ("cpu-load", "gpu-load")
        levels = [v for p in pool if (v := source_level(p, s, ranges)) is not None]
        return max(levels, default=None)
    v = s[{"cpu-temp": "cpu", "gpu-temp": "gpu", "cpu-load": "cpu_load", "gpu-load": "gpu_load"}[source]]
    lo, hi = ranges[source]
    return None if v is None else min(1.0, max(0.0, (v - lo) / (hi - lo)))


def smooth(x, target, dt):
    """One easing step toward target, fast while it rises and slow while it falls; the first sample is taken as is."""
    if x is None:
        return target
    return x + (target - x) * (1 - math.exp(-dt / (TAU_RISE if target > x else TAU_FALL)))


def widen(seen, s):
    """The lowest and highest value of each ranged reading so far, for the composer's "Use seen range"."""
    out = dict(seen)
    for src, key in (("cpu-temp", "cpu"), ("gpu-temp", "gpu"), ("cpu-load", "cpu_load"), ("gpu-load", "gpu_load")):
        if (v := s[key]) is not None:
            lo, hi = out.get(src, (v, v))
            out[src] = [min(lo, v), max(hi, v)]
    return out


def stalled(fans, counts, floor, floors=None):
    """Labels of fans at 0 rpm for STALL_TICKS calls in a row while driven at their curve's floor or more (a fan at 0 %
    duty may be stopped on purpose): floors by label (each fan's lowest duty), else floor. counts carries the runs
    between calls."""
    for f in fans:
        driven = f["rpm"] == 0 and f["duty"] and f["duty"] >= (floors or {}).get(f["label"], floor)
        counts[f["label"]] = counts.get(f["label"], 0) + 1 if driven else 0
    return [label for label, n in counts.items() if n >= STALL_TICKS]


def resolve_chains(config, cpu_model=None):
    """What drives each nct6687 header in a parsed CoolerControl config: {"fan1": chain, ...}. A chain is the header's
    profile name and uid, the headers sharing it, its overlay offset ((duty, offset) points) and the graphs under it,
    each with its source: "cpu" (Tctl on the device named cpu_model), "gpu" (amdgpu junction) or None."""
    names = config.get("devices", {})
    profiles = {p.get("uid"): p for p in config.get("profiles", [])}
    board = next((uid for uid, name in names.items() if name == "nct6687"), None)
    assigned = {fan: s.get("profile_uid") for fan, s in config.get("device-settings", {}).get(board, {}).items()}
    sensors = {c.get("id"): c for c in config.get("custom_sensors", [])}

    def graphs(uid, depth=0):
        p = profiles.get(uid, {})
        if p.get("p_type") == "Graph":
            src = smoothed_source(p.get("temp_source", {}), names, sensors)
            sensor = (names.get(src.get("device_uid")), src.get("temp_name"))
            source = "gpu" if sensor == ("amdgpu", "temp2") else "cpu" if sensor == (cpu_model, "temp1") else None
            return [{"source": source, "points": [(float(t), float(d)) for t, d in p["speed_profile"]]}]
        if p.get("p_type") in ("Mix", "Overlay") and depth < 4:   # a member may itself be a Mix or an Overlay
            return [g for m in p.get("member_profile_uids", []) for g in graphs(m, depth + 1)]
        return []

    def mix(uid, depth=0):   # the mix function under an overlay too: an Overlay offsets a Mix, which mixes its parts
        p = profiles.get(uid, {})
        if p.get("p_type") == "Mix":
            return p.get("mix_function_type")
        if p.get("p_type") == "Overlay" and depth < 4:
            return next((m for u in p.get("member_profile_uids", []) if (m := mix(u, depth + 1))), None)
        return None

    chains = {}
    for fan, uid in assigned.items():
        p = profiles.get(uid, {})
        offset = p.get("offset_profile") if p.get("p_type") == "Overlay" else None
        chains[fan] = {"profile": p.get("name", ""), "uid": uid,
                       "shared_with": [f for f, u in assigned.items() if u == uid and f != fan],
                       "offset": None if offset is None else [(float(d), float(o)) for d, o in offset],
                       "mix": mix(uid), "graphs": graphs(uid)}
    return chains


def smoothed_source(src, names, sensors):
    """The sensor a curve reads through a smoothing custom sensor (EMA or time average of one source), else src."""
    if names.get(src.get("device_uid")) != "Custom Sensors":
        return src
    c = sensors.get(src.get("temp_name"), {})
    srcs = c.get("sources", [])
    if c.get("cs_type") in ("ExponentialMovingAvg", "TimeAverage") and len(srcs) == 1 and "temp_source" in srcs[0]:
        return srcs[0]["temp_source"]
    return src


def chain_range(chain):
    """(lowest, highest) duty a chain can ask for: its curves' ends, mixed by Max, then its overlay offset; or None."""
    if not chain or not chain["graphs"]:
        return None
    lo = max(min(d for _, d in g["points"]) for g in chain["graphs"])
    hi = max(max(d for _, d in g["points"]) for g in chain["graphs"])
    if chain["offset"]:
        lo, hi = (min(100.0, max(0.0, d + interp(chain["offset"], d))) for d in (lo, hi))
    return lo, hi


def gpu_curve(chains):
    """The GPU-sourced curve under the intake header, as (temp, duty) points, or None."""
    chain = chains.get(FAN_HEADERS["fans"])
    return next((g["points"] for g in chain["graphs"] if g["source"] == "gpu"), None) if chain else None


def fan_span(source, chains):
    """(lowest, highest) duty a fan source runs over, or None: its header's curves (chain_range), or for gpu-curve the
    GPU curve's ends. So every palette reaches its top colour under any preset or edit."""
    if source == "gpu-curve":
        points = gpu_curve(chains)
        return (min(d for _, d in points), max(d for _, d in points)) if points else None
    return chain_range(chains.get(FAN_HEADERS.get(source)))


def role_settings(config, cpu_model=None):
    """What each role runs by, for the fan view's FAN TUNING: {role: {"function": its TUNE_FIELDS, "smoothing": EMA seconds
    or 0, "range": [lowest, highest] duty, "profile"}}, from its first header's first curve."""
    names = config.get("devices", {})
    profiles = {p.get("uid"): p for p in config.get("profiles", [])}
    functions = {f.get("uid"): f for f in config.get("functions", [])}
    sensors = {c.get("id"): c for c in config.get("custom_sensors", [])}
    chains = resolve_chains(config, cpu_model)

    def first_graph(uid, depth=0):
        p = profiles.get(uid, {})
        if p.get("p_type") == "Graph" or depth >= 4:
            return p
        return next((g for m in p.get("member_profile_uids", []) if (g := first_graph(m, depth + 1)).get("p_type") == "Graph"), {})

    out = {}
    for role, fans in ROLES.items():
        chain = chains.get(fans[0])
        if not chain:
            continue
        graph = first_graph(chain["uid"])
        fn = functions.get(graph.get("function_uid"), {})
        src = graph.get("temp_source", {})
        ema = sensors.get(src.get("temp_name"), {}) if smoothed_source(src, names, sensors) is not src else {}
        rng = chain_range(chain)
        out[role] = {"function": {k: fn.get(k) for k in TUNE_FIELDS},
                     "smoothing": ema.get("time_window_seconds", 0) if ema.get("cs_type") == "ExponentialMovingAvg" else 0,
                     "range": list(rng) if rng else None, "profile": chain["profile"]}
    return out

def preset_status(chains):
    """For FAN PRESETS: {group: {"role", "fans", "preset"}}, the preset each PRESET_GROUPS entry runs, read from its
    headers' profile names, or "" when they differ or one runs anything else (a tuned copy, another kind's)."""
    out = {}
    for group, fans in PRESET_GROUPS.items():
        role = role_of(fans[0])
        pattern = re.escape(GENERATED_NAMES[role]) + rf" \(({'|'.join(PRESETS)})(?:, Calibrated)?\)"
        found = {m.group(1) if (m := re.fullmatch(pattern, chains.get(fan, {}).get("profile", ""))) else "" for fan in fans}
        out[group] = {"role": role, "fans": list(fans), "preset": found.pop() if len(found) == 1 else ""}
    return out


def draft_level(chain, graphs, offset, source, temps, fan):
    """The 0..1 a LED following source would show at temps if header fan ran these curves instead, or None when that
    LED doesn't read fan (Apply gives another header of the role its own copy) or the draft can't be read."""
    follows = {"fans": FAN_HEADERS["fans"], "gpu-curve": FAN_HEADERS["fans"], "cpu-fans": FAN_HEADERS["cpu-fans"]}.get(source)
    if follows != fan:
        return None
    try:
        draft = dict(chain, graphs=[dict(g, points=[(float(t), float(d)) for t, d in pts])
                                    for g, pts in zip(chain["graphs"], graphs, strict=True)],
                     offset=None if offset is None else [(float(d), float(o)) for d, o in offset])
        lo, hi = chain_range(draft)
    except (TypeError, ValueError):
        return None
    if source == "gpu-curve":
        gpu = next((g["points"] for g in draft["graphs"] if g["source"] == "gpu"), None)
        if gpu is None or temps["gpu"] is None:
            return None
        duty, lo, hi = interp(gpu, temps["gpu"]), min(d for _, d in gpu), max(d for _, d in gpu)
    else:
        duty = chain_duty(draft, temps)
    if duty is None:
        return None
    return min(1.0, max(0.0, (duty - lo) / max(1.0, hi - lo)))


def load_cc(cpu_model, path=COOLERCONTROL_CONFIG, held=None):
    """(resolve_chains, role_settings) from one read of CoolerControl's config, or ({}, {}) when it can't be read. held
    maps each held header to the profile it had ({fan: uid}, from hold.json), so a held fan still shows the curve its
    Release brings back."""
    try:
        with open(path, "rb") as f:
            config = tomllib.load(f)
        board = next((uid for uid, name in config.get("devices", {}).items() if name == "nct6687"), None)
        for fan, uid in (held or {}).items():
            config.setdefault("device-settings", {}).setdefault(board, {})[fan] = {"profile_uid": uid}
        return resolve_chains(config, cpu_model), role_settings(config, cpu_model)
    except (OSError, tomllib.TOMLDecodeError, KeyError, TypeError, ValueError, AttributeError):
        return {}, {}

def load_calibrations(config=COOLERCONTROL_CONFIG, path=COOLERCONTROL_CALIBRATIONS):
    """The board's headers CoolerControl calibrated with a smooth curve, {"fan1": calibration}, from its world-readable
    calibrations.json (the board's uid from config); {} when unreadable. A calibrated header's curves and fixed speeds
    are on the true-duty scale (1 % is the fan's lowest steady speed), while its hwmon pwm keeps the chip's duty."""
    try:
        with open(config, "rb") as f:
            board = next(uid for uid, name in tomllib.load(f)["devices"].items() if name == "nct6687")
        with open(path) as f:
            entries = json.load(f)["calibrations"]
        cals = {e["channel_name"]: e["calibration"] for e in entries
                if e["device_uid"] == board and e["calibration"]["curve_kind"] == "Smooth"}
        for c in cals.values():   # a field CoolerControl renamed fails here, not in sensors() every tick
            true_duty(c, 99)        # 99: past any knee, so it reads every field, rpm_max too
        return cals
    except (OSError, tomllib.TOMLDecodeError, ValueError, KeyError, TypeError, AttributeError, StopIteration):
        return {}

def true_duty(cal, duty):
    """A chip duty (0-100) as CoolerControl shows it for a fan with this smooth calibration (coolercontrold 5.1.1,
    calibration/curve.rs device_to_true_duty, rounded the same way); duty unchanged without one."""
    if cal is None or duty is None:
        return duty
    duty = min(100, round(duty))
    if duty in (0, 100):
        return duty
    down, sustain = cal["down_curve"], cal["min_sustain_duty"]
    above = down[next((i for i, p in enumerate(down) if p["duty"] >= sustain), len(down)):]

    def rpm_at(curve, d):   # linear between samples, clamped at both ends
        if not curve:
            return 0
        if d <= curve[0]["duty"]:
            return curve[0]["rpm"]
        if d >= curve[-1]["duty"]:
            return curve[-1]["rpm"]
        hi = next(i for i, p in enumerate(curve) if p["duty"] > d)
        lo, top = curve[hi - 1], curve[hi]
        span = top["duty"] - lo["duty"]
        return lo["rpm"] if span == 0 else lo["rpm"] + max(0, top["rpm"] - lo["rpm"]) * (d - lo["duty"]) // span

    floor = next((p["rpm"] for p in down if p["duty"] == sustain), None)
    floor = rpm_at(down, sustain) if floor is None else floor
    if duty < sustain:   # under the sustain floor CoolerControl counts the fan as stopped
        return 0
    low = rpm_at(above, duty)
    if low <= floor:
        return 1
    mid = (low + max(rpm_at(above, duty + 1), low)) // 2
    if mid >= cal["rpm_max"]:
        return 100
    span = cal["rpm_max"] - floor
    return min(100, max(1, ((mid - floor) * 100 + span // 2) // span))


def cc_modes(path=COOLERCONTROL_MODES):
    """CoolerControl's Modes from its world-readable modes.json, in one read: (the active Mode's name or "", every Mode
    as [{"uid", "name"}] for the game mode picker); ("", []) when unreadable."""
    try:
        with open(path) as f:
            data = json.load(f)
        modes = [{"uid": m["uid"], "name": m.get("name", "")} for m in data.get("modes", []) if isinstance(m, dict) and "uid" in m]
        return next((m["name"] for m in modes if m["uid"] == data.get("current_active_mode")), ""), modes
    except (OSError, ValueError, AttributeError, TypeError):
        return "", []

def cc_state(cpu_model, config=COOLERCONTROL_CONFIG, modes=COOLERCONTROL_MODES, calibrations=COOLERCONTROL_CALIBRATIONS,
             state_dir=CC_STATE):
    """CoolerControl's state as the engine reads it, for `engine.py --cc-state` (read-only, from the world-readable
    files, no token): what drives each header, the FAN PRESETS rows, each role's tuning, every Mode with the headers it
    sets, every calibration of the board's headers (Stepped: no fan found), and what Restore and Release put back. A
    missing file, or one that is not valid TOML or JSON, gives an empty part."""
    def load(path, reader):
        try:
            with open(path, "rb") as f:
                return reader(f)
        except (OSError, ValueError):   # TOMLDecodeError and JSONDecodeError are ValueErrors
            return {}
    chains, tuning = load_cc(cpu_model, config)
    cfg, data, cals = load(config, tomllib.load), load(modes, json.load), load(calibrations, json.load)
    snap, held = load(os.path.join(state_dir, "cc-snapshot.json"), json.load), load(os.path.join(state_dir, "hold.json"), json.load)
    board = next((uid for uid, name in cfg.get("devices", {}).items() if name == "nct6687"), None)
    names = {p.get("uid"): p.get("name", "") for p in cfg.get("profiles", [])}
    snap_names = {p.get("uid"): p.get("name", "") for p in snap.get("profiles", [])}
    mode_names = {m.get("uid"): m.get("name", "") for m in data.get("modes", [])}
    return {"headers": {fan: dict(chain, role=role_of(fan)) for fan, chain in chains.items()},
            "presets": preset_status(chains) if chains else {},
            "tuning": tuning,
            "modes": [{"name": m.get("name", ""), "active": m.get("uid") == data.get("current_active_mode"),
                       "headers": {fan: names.get(s.get("profile_uid"), s.get("profile_uid"))
                                   for fan, s in m.get("all_device_settings", {}).get(board, {}).items()}}
                      for m in data.get("modes", [])],
            "calibrations": {e.get("channel_name"): {k: e["calibration"].get(k) for k in ("curve_kind", "rpm_max", "min_stable_duty", "timestamp")}
                             for e in cals.get("calibrations", []) if e.get("device_uid") == board and e.get("calibration")},
            "restore": snap and {"headers": {fan: snap_names.get(uid, uid) for fan, uid in snap.get("assigned", {}).items()},
                                 "mode": mode_names.get(snap.get("mode")),   # None: none, or gone (Restore skips it)
                                 "taken": snap.get("taken"),
                                 "deletes": {kind: len(uids) for kind, uids in snap.get("created", {}).items()}},
            "held": held}

def game_job(gaming, started, idle_for, mode):
    """What game mode does now: "start" while a game window is open, a Mode is chosen and it hasn't started; "end" once
    it has and no game window was open for GAME_LINGER s; else None."""
    if gaming and mode and not started:
        return "start"
    if started and not gaming and idle_for >= GAME_LINGER:
        return "end"
    return None


def plan_change(profiles, assigned, fans, graph_fn, offset, label, new_uid):
    """The CoolerControl writes that change what some headers run: [("put" | "post", profile, the uid it replaces or
    copies) ..., ("assign", fan, uid) ...]. graph_fn(graph profile) gives each curve under the headers as it should be;
    offset, when not None, is the new (duty, offset) points of the overlay each header is assigned. A profile that
    changes is edited in place when no other header reaches it, else copied for these, members first; a Mix or Overlay
    is copied too when a member it holds was."""
    fans = set(fans)
    users = {}
    for f, uid in assigned.items():
        for u in _reach(profiles, uid):
            users.setdefault(u, set()).add(f)
    ops, done = [], {}

    def rebuild(uid, depth=0):
        if (uid, depth == 0) in done:
            return done[uid, depth == 0]
        p = profiles[uid]
        if p.get("p_type") == "Graph":
            new = graph_fn(p)
        elif p.get("p_type") in ("Mix", "Overlay") and depth < 4:
            new = dict(p, member_profile_uids=[rebuild(m, depth + 1) for m in p["member_profile_uids"]])
            if depth == 0 and p["p_type"] == "Overlay" and offset is not None:
                new["offset_profile"] = [[round(d), round(o)] for d, o in offset]
        else:
            new = p
        out = uid
        if new != p and users.get(uid, set()) <= fans:
            ops.append(("put", new, uid))
        elif new != p:
            new = dict(new, uid=new_uid(), name=f"{p['name']} · {label}")
            ops.append(("post", new, uid))   # with the profile it copies
            out = new["uid"]
        done[uid, depth == 0] = out
        return out

    for fan in sorted(fans):
        top = rebuild(assigned[fan])
        if top != assigned[fan]:
            ops.append(("assign", fan, top))
    return ops


def plan_edit(profiles, assigned, fan, graphs, offset, label, new_uid):
    """plan_change for one header given its curves' points: graphs are its curves in resolve_chains order, offset its
    overlay's (duty, offset) points or None. Raises ValueError for points CoolerControl would refuse."""
    for points in graphs:
        if (len(points) < 2 or any(not 0 <= d <= 100 or not 0 <= t <= 150 for t, d in points)
                or any(b[0] <= a[0] for a, b in itertools.pairwise(points))):
            raise ValueError("a curve needs 2 or more points, rising in temperature, at 0-100 %")
    if offset is not None and (not offset or any(not 0 <= d <= 100 or not -100 <= o <= 100 for d, o in offset)):
        raise ValueError("an offset is 0-100 % against -100 to 100 points")
    unplaced = list(graphs)

    def place(p):
        if not unplaced:
            raise ValueError("more curves under this header than were sent")
        points = [[float(t), round(d)] for t, d in unplaced.pop(0)]
        if points == [[float(t), int(d)] for t, d in p["speed_profile"]]:
            return p
        return dict(p, speed_profile=points, temp_min=min(points[0][0], p.get("temp_min", points[0][0])),
                    temp_max=max(points[-1][0], p.get("temp_max", points[-1][0])))

    ops = plan_change(profiles, assigned, [fan], place, offset, label, new_uid)
    if unplaced:
        raise ValueError("fewer curves under this header than were sent")
    return ops


def plan_tune(profiles, functions, sensors, assigned, devices, fans, fields, smoothing, label, new_uid):
    """The writes that give a role's curves new Function fields (TUNE_FIELDS) and, when smoothing is not None, an EMA
    of that many seconds on the sensor they read (0: the sensor itself). Ops are plan_change's, after any
    ("post_sensor", sensor) and ("put_function" | "post_function", function). A function only these headers use is
    changed in place, else copied. Raises ValueError for values CoolerControl would refuse."""
    for k, v in fields.items():
        spec = TUNE_FIELDS.get(k)
        if spec is None or type(v) not in ((bool,) if spec[0] is bool else (int, float)) or (
                spec[0] is not bool and not spec[1] <= v <= spec[2]):
            raise ValueError(f"{k} must be " + ("true or false" if spec and spec[0] is bool else
                                                f"{spec[1]}-{spec[2]}" if spec else "a known setting"))
    if smoothing is not None and (type(smoothing) is not int or not 0 <= smoothing <= 300):
        raise ValueError("smoothing is 0-300 seconds")
    fans = set(fans)
    graphs, ops = [], []

    def collect(uid, depth=0):
        p = profiles.get(uid, {})
        if p.get("p_type") == "Graph" and uid not in graphs:
            graphs.append(uid)
        for m in p.get("member_profile_uids", []) if depth < 4 else []:
            collect(m, depth + 1)
    for f in sorted(fans):
        collect(assigned[f])
    if not graphs:
        raise ValueError("these fans have no curve to tune")

    fn_uid = None
    base = functions.get(profiles[graphs[0]].get("function_uid", "0"), functions.get("0", {}))
    new = dict(base, **{k: TUNE_FIELDS[k][0](v) for k, v in fields.items()})
    if any(k in fields for k in STANDARD_FIELDS):
        new["f_type"] = "Standard"
    if new != base or any(profiles[g].get("function_uid") != base.get("uid") for g in graphs):
        users = {p["uid"] for p in profiles.values() if p.get("function_uid") == base.get("uid")}
        reached = {f for f, uid in assigned.items() for g in users if g in _reach(profiles, uid)}
        if base.get("uid") not in ("0", None) and reached <= fans and users <= set(graphs):
            if new != base:
                ops.append(("put_function", new, base["uid"]))
        else:
            new = dict(new, uid=new_uid(), name=f"{base.get('name', 'Function')} · {label}")
            ops.append(("post_function", new, base.get("uid")))
            fn_uid = new["uid"]

    cs_device = next((uid for uid, name in devices.items() if name == "Custom Sensors"), None)

    def graph_fn(p):
        out = dict(p) if fn_uid is None else dict(p, function_uid=fn_uid)
        if smoothing is not None:
            src = smoothed_source(p.get("temp_source", {}), devices, sensors)
            if smoothing:
                if cs_device is None:
                    raise ValueError("CoolerControl has no Custom Sensors device to smooth through")
                sid = f"Auto EMA {src['temp_name']} {smoothing}s"
                if sid not in sensors and not any(op[0] == "post_sensor" and op[1]["id"] == sid for op in ops):
                    ops.insert(0, ("post_sensor", {"id": sid, "cs_type": "ExponentialMovingAvg", "metric": "Temp",
                                                   "time_window_seconds": smoothing, "children": [], "parents": [],
                                                   "sources": [{"temp_source": dict(src), "weight": 1}]}, None))
                src = {"temp_name": sid, "device_uid": cs_device}
            out["temp_source"] = dict(src)
        return out

    return ops + plan_change(profiles, assigned, fans, graph_fn, None, label, new_uid)


def _reach(profiles, uid, depth=0):
    """A profile's uid and every member under it, through Mix and Overlay."""
    below = profiles.get(uid, {}).get("member_profile_uids", []) if depth < 4 else []
    return {uid}.union(*(_reach(profiles, m, depth + 1) for m in below))


class CCError(Exception):
    pass


class CoolerControl:
    """CoolerControl's API with a write-access token, one request at a time on a worker thread, so the LED loop never
    waits on it. state is what the status line reports: auth (none | ok | invalid | read-only | throttled | down), busy,
    the last error word for word, whether a snapshot to restore exists, and the fan being identified.
    The first edit saves every profile and header assignment to cc-snapshot.json, and the profiles it creates are
    added there, so restore puts back exactly what was there and deletes only what this plugin made."""

    def __init__(self, api=COOLERCONTROL_API, token_path=CC_TOKEN, state_dir=CC_STATE, start=True):
        self.api, self.token_path = api, token_path
        self.snapshot_path = os.path.join(state_dir, "cc-snapshot.json")
        self.identify_path = os.path.join(state_dir, "identify.json")
        self.hold_path = os.path.join(state_dir, "hold.json")
        self.game_path = os.path.join(state_dir, "game.json")
        self.state = {"auth": "none", "busy": False, "error": "", "identify": "", "mode": "",
                      "snapshot": os.path.exists(self.snapshot_path), "snapshot_info": self.snapshot_info(),
                      "hold": {r: h["duty"] for r, h in self.held().items()}}
        self.jobs = queue.Queue()
        if start:
            threading.Thread(target=self.work, daemon=True).start()

    def submit(self, job, *args):
        self.jobs.put((job, args))

    def work(self):
        while True:
            self.work_one()

    def work_one(self):
        job, args = self.jobs.get()
        self.state = dict(self.state, busy=True, error="")
        try:
            if job not in ("check", "set_token", "recover") and os.path.exists(self.identify_path):
                self._recover()   # a fan an Identify left flat out goes back first: a write would replace its record
            getattr(self, "_" + job)(*args)   # (a second Identify) or be undone by its retry (a Mode)
        except Exception as e:  # noqa: BLE001 - the worker's boundary: one surprise (StopIteration, IncompleteRead) must not end it
            self.state = dict(self.state, error=(str(e) or type(e).__name__)[:200])
        finally:
            self.state = dict(self.state, busy=False, snapshot=os.path.exists(self.snapshot_path),
                              snapshot_info=self.snapshot_info())

    def _set_auth(self, auth):
        self.state = dict(self.state, auth=auth)

    def request(self, method, path, body=None):
        try:
            fd = os.open(self.token_path, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            self._set_auth("none")
            raise CCError("no CoolerControl token yet: add one in the fan view") from None
        with os.fdopen(fd) as f:
            token = f.read().strip()
        req = urllib.request.Request(self.api + path, method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            with e:
                said = e.read().decode(errors="replace")[:200]
            try:
                said = json.loads(said).get("error", said)
            except (ValueError, AttributeError):
                pass
            self._set_auth({401: "invalid", 403: "read-only", 429: "throttled"}.get(e.code, self.state["auth"]))
            raise CCError(f"CoolerControl {method} {path}: {e.code} {said}") from None
        except (urllib.error.URLError, OSError) as e:
            self._set_auth("down")
            raise CCError(f"CoolerControl is not answering: {e}") from None
        self._set_auth("ok")
        return json.loads(raw) if raw else None

    def _check(self):
        if os.path.lexists(self.token_path):
            self.request("GET", "/profiles")
        else:
            self._set_auth("none")

    def _set_token(self, token):
        if not isinstance(token, str) or not re.fullmatch(r"cc_[0-9a-fA-F]{32}", token.strip()):
            raise ValueError("that is not a CoolerControl access token (cc_ and 32 hex digits)")
        folder = os.path.dirname(self.token_path)
        if os.path.islink(folder):
            raise CCError(f"refusing to write the token: {folder} is a symlink")
        os.makedirs(folder, mode=0o700, exist_ok=True)
        try:
            fd = os.open(self.token_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        except OSError as e:
            raise CCError(f"refusing to write the token: {self.token_path} is a symlink ({e.strerror})") from None
        with os.fdopen(fd, "w") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(token.strip())
        self._check()

    def board(self):
        """(board uid, {header: profile uid}) as CoolerControl has them now."""
        uid = next(d["uid"] for d in self.request("GET", "/devices")["devices"] if d["name"] == "nct6687")
        settings = self.request("GET", f"/devices/{uid}/settings")["settings"]
        return uid, {s["channel_name"]: s["profile_uid"] for s in settings if "profile_uid" in s}

    def active_uid(self):
        """The active Mode's uid, or None. Read it before writing: coolercontrold clears it as soon as a header changes."""
        return self.request("GET", "/modes-active").get("current_mode_uid")

    def reactivate(self, uid):
        """Makes a Mode active again after a write cleared it, if it still exists."""
        if uid and uid in {m["uid"] for m in self.request("GET", "/modes")["modes"]}:
            self.request("POST", f"/modes-active/{uid}")

    def save(self, path, data):
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with open(path + ".tmp", "w") as f:
            json.dump(data, f)
        os.replace(path + ".tmp", path)

    def everything(self):
        """CoolerControl's profiles, functions and custom sensors by id, the devices by uid, and the board's headers."""
        board, assigned = self.board()
        return {"board": board, "assigned": assigned,
                "profiles": {p["uid"]: p for p in self.request("GET", "/profiles")["profiles"]},
                "functions": {f["uid"]: f for f in self.request("GET", "/functions")["functions"]},
                "sensors": {c["id"]: c for c in self.request("GET", "/custom-sensors")["custom_sensors"]},
                "devices": self.request("GET", "/devices")["devices"]}

    def held(self):
        try:
            with open(self.hold_path) as f:
                return json.load(f)
        except FileNotFoundError:
            return {}

    def change(self, now, ops, into_mode=True):
        """Runs plan ops, saving the snapshot first (what Restore puts back) and each thing created into it. With
        into_mode, a Thermal RGB Mode that is active takes the new assignments, so switching back to it keeps them."""
        if self.held():
            raise CCError("release the held fans first")
        if not ops:
            return
        fresh = self.snapshot(now)
        active = self.active_uid() if into_mode else None
        routes = {"post_sensor": ("POST", "/custom-sensors", "sensors", "id"),
                  "post_function": ("POST", "/functions", "functions", "uid"), "put_function": ("PUT", "/functions", None, None),
                  "post": ("POST", "/profiles", "profiles", "uid"), "put": ("PUT", "/profiles", None, None)}
        for i, op in enumerate(ops):
            try:
                if op[0] == "assign":
                    self.request("PUT", f"/devices/{now['board']}/settings/{op[1]}/profile", {"profile_uid": op[2]})
                    continue
                method, path, kind, key = routes[op[0]]
                self.request(method, path, op[1])
            except CCError:
                if fresh and i == 0:   # nothing changed: there is nothing to restore
                    os.unlink(self.snapshot_path)
                raise
            if kind:
                self.created(kind, op[1][key])
        with open(self.snapshot_path) as f:
            ours = json.load(f)["created"]["modes"]
        if active in ours:   # saving the headers into it makes it the active Mode again
            self.request("PUT", f"/modes/{active}/settings")

    def created(self, kind, uid):
        with open(self.snapshot_path) as f:
            snap = json.load(f)
        snap["created"][kind].append(uid)
        self.save(self.snapshot_path, snap)

    def _apply(self, fan, graphs, offset, label):
        now = self.everything()
        self.change(now, plan_edit(now["profiles"], now["assigned"], fan, graphs, offset, label, lambda: str(uuid.uuid4())))

    def _tune(self, role, fields, smoothing):
        if role not in ROLES or not isinstance(fields, dict):
            raise ValueError("unknown fan role")
        now = self.everything()
        devices = {d["uid"]: d["name"] for d in now["devices"]}
        self.change(now, plan_tune(now["profiles"], now["functions"], now["sensors"], now["assigned"], devices,
                                   ROLES[role], fields, smoothing, ROLE_LABELS[role], lambda: str(uuid.uuid4())))

    def _preset(self, presets):
        """CoolerControl's own Silent / Balanced / Performance profiles, one preset per PRESET_GROUPS entry ({group:
        preset}), kept as a Mode named for the set: generated and saved the first time, switched to after that. The
        generator takes one preset per kind and run, so each preset in use is a run of its own, one after the other:
        a later run reuses by name what an earlier one made."""
        if (not isinstance(presets, dict) or set(presets) != set(PRESET_GROUPS)
                or any(p not in PRESETS for p in presets.values())):
            raise ValueError("a preset is Silent, Balanced or Performance, one for each FAN PRESETS row")
        if self.held():
            raise CCError("release the held fans first")
        intake = [presets[fan] for fan in ROLES["intake"]]
        name = f"Thermal RGB · CPU {presets['cpu']} · Intake {' / '.join(intake) if len(set(intake)) > 1 else intake[0]}"
        mode = next((m for m in self.request("GET", "/modes")["modes"] if m["name"] == name), None)
        now = self.everything()
        if mode is not None:
            self.snapshot(now)
            self.request("POST", f"/modes-active/{mode['uid']}")
            self.state = dict(self.state, mode=name)
            return
        devices = now["devices"]
        cpu_uid = next(d["uid"] for d in devices if d.get("type") == "CPU")
        gpu_uid = next(d["uid"] for d in devices if d.get("type") == "GPU" and d["name"] == "amdgpu")
        self.snapshot(now)
        for preset in PRESETS:
            fans = [fan for group, members in PRESET_GROUPS.items() if presets[group] == preset for fan in members]
            if not fans:
                continue
            proposal = self.request("POST", "/profiles/generate", {
                "assignments": [{"device_uid": now["board"], "channel_name": f, "kind": ROLE_KINDS[role_of(f)]} for f in fans],
                "key_temps": {"cpu": {"temp_name": "temp1", "device_uid": cpu_uid},
                              "gpu": {"temp_name": "temp2", "device_uid": gpu_uid}},
                "global_preset": preset})
            ops = ([("post_sensor", c, None) for c in proposal["custom_sensors"]]
                   + [("post_function", f, None) for f in proposal["functions"]]
                   + [("post", p, None) for p in proposal["profiles"]]
                   + [("assign", a["channel_name"], a["profile_uid"]) for a in proposal["assignments"]
                      if a["device_uid"] == now["board"] and now["assigned"].get(a["channel_name"]) != a["profile_uid"]])
            self.change(now, ops, into_mode=False)
            now = self.everything()
        made = self.request("POST", "/modes", {"name": name})   # from the settings now, and made active
        self.created("modes", made["uid"])
        self.state = dict(self.state, mode=name)

    def snapshot(self, now):
        """Saves what Restore puts back, unless a snapshot is kept already; True when this made it."""
        if os.path.exists(self.snapshot_path):
            return False
        active = self.active_uid()
        self.save(self.snapshot_path, {"profiles": list(now["profiles"].values()),
                                       "functions": list(now["functions"].values()),
                                       "sensors": list(now["sensors"].values()), "assigned": now["assigned"],
                                       "mode": active, "created": {"profiles": [], "functions": [], "sensors": [], "modes": []},
                                       "taken": time.time()})
        return True

    def snapshot_info(self):
        """For the Restore dialog: when the snapshot was taken (None for one older than this field) and how many of each
        thing Restore deletes, or None without a snapshot."""
        try:
            with open(self.snapshot_path) as f:
                snap = json.load(f)
            return dict({kind: len(uids) for kind, uids in snap["created"].items()}, taken=snap.get("taken"))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def _hold(self, role, duty, minimum=None):
        """Runs a role's fans at a fixed duty until released, kept in hold.json so a restart doesn't lose their curves,
        nor the Mode the first hold cleared. minimum is the duty the CPU cooler's curve asks for now: never less."""
        if role not in ROLES:
            raise ValueError("unknown fan role")
        if type(duty) is not int or not 20 <= duty <= 100:
            raise ValueError("a held speed is 20-100 %")
        if minimum is not None and duty < minimum:
            raise ValueError(f"the CPU cooler needs {minimum} % or more now (its curve), so it can't be held lower")
        board, assigned = self.board()
        held = self.held()
        before = held.get(role, {}).get("fans") or {f: assigned[f] for f in ROLES[role]}
        mode = next((h["mode"] for h in held.values() if h.get("mode")), None) or self.active_uid()
        self.save(self.hold_path, dict(held, **{role: {"board": board, "duty": duty, "fans": before, "mode": mode}}))
        for f in ROLES[role]:
            self.request("PUT", f"/devices/{board}/settings/{f}/manual", {"speed_fixed": duty})
        self.state = dict(self.state, hold={r: h["duty"] for r, h in self.held().items()})

    def _release(self, role):
        held = self.held()
        if role not in held:
            return
        for f, uid in held[role]["fans"].items():
            self.request("PUT", f"/devices/{held[role]['board']}/settings/{f}/profile", {"profile_uid": uid})
        rest = {r: h for r, h in held.items() if r != role}
        if rest:
            self.save(self.hold_path, rest)
        else:
            os.unlink(self.hold_path)
            self.reactivate(held[role].get("mode"))   # with a role still held, the Mode would undo its hold
        self.state = dict(self.state, hold={r: h["duty"] for r, h in rest.items()})

    def _restore(self):
        for role in list(self.held()):
            self._release(role)
        with open(self.snapshot_path) as f:
            snap = json.load(f)
        now = self.everything()
        modes = {m["uid"] for m in self.request("GET", "/modes")["modes"]}
        for kind, path in (("sensors", "/custom-sensors"), ("functions", "/functions"), ("profiles", "/profiles")):
            key = "id" if kind == "sensors" else "uid"
            for item in snap[kind]:
                if item[key] in now[kind] and now[kind][item[key]] != item:
                    self.request("PUT", path, item)
        for fan, uid in snap["assigned"].items():
            if now["assigned"].get(fan) != uid:
                self.request("PUT", f"/devices/{now['board']}/settings/{fan}/profile", {"profile_uid": uid})
        for uid in snap["created"]["modes"]:
            if uid in modes:
                self.request("DELETE", f"/modes/{uid}")
        if snap["mode"] in modes:   # last: setting a header clears the active Mode
            self.request("POST", f"/modes-active/{snap['mode']}")
        # A copied Mix before the copied parts it holds, profiles before the functions and sensors they use.
        for kind, path in (("profiles", "/profiles"), ("functions", "/functions"), ("sensors", "/custom-sensors")):
            for uid in reversed(snap["created"][kind]):
                if uid in now[kind]:
                    self.request("DELETE", f"{path}/{urllib.parse.quote(uid, safe='')}")
        os.unlink(self.snapshot_path)
        self.state = dict(self.state, mode="")

    def _identify(self, fan):
        if not re.fullmatch(r"fan[1-6]", str(fan)):
            raise ValueError("unknown fan header")
        if self.held():
            raise CCError("release the held fans first")
        board, assigned = self.board()
        self.save(self.identify_path, {"board": board, "fan": fan, "uid": assigned[fan], "mode": self.active_uid()})
        try:
            self.request("PUT", f"/devices/{board}/settings/{fan}/manual", {"speed_fixed": 100})
        except CCError:
            os.unlink(self.identify_path)
            raise
        self.state = dict(self.state, identify=fan)
        time.sleep(IDENTIFY_SECONDS)
        self.state = dict(self.state, identify="")
        self._recover()

    def _game_start(self, uid):
        """Switches to the game Mode, keeping the active one in game.json to come back to, or with none active, each
        header's profile."""
        if os.path.exists(self.game_path):
            return
        if self.held():
            raise CCError("release the held fans first: game mode left the fans as they are")
        if uid not in {m["uid"] for m in self.request("GET", "/modes")["modes"]}:
            raise CCError("the game mode's Mode is gone: pick another in the fan view")
        active = self.active_uid()
        self.save(self.game_path, {"mode": active, "game": uid, "assigned": None if active else self.board()[1]})
        self.request("POST", f"/modes-active/{uid}")

    def _game_end(self):
        """Back to the Mode the game started on, or the profiles it started with, unless another Mode became active
        during the game: the user's change wins (a hold or an Identify clears the active Mode, so it counts too). A
        profile deleted meanwhile leaves its header on the game Mode's, and the error says which."""
        if not os.path.exists(self.game_path):
            return
        with open(self.game_path) as f:
            game = json.load(f)
        back, gone = self.active_uid() == game["game"], []
        if back and game["mode"]:
            self.reactivate(game["mode"])
        elif back and game.get("assigned"):   # no Mode was active: the headers
            board, now = self.board()
            profiles = {p["uid"] for p in self.request("GET", "/profiles")["profiles"]}
            gone = [fan for fan, uid in game["assigned"].items() if uid not in profiles]
            for fan, uid in game["assigned"].items():
                if fan not in gone and now.get(fan) != uid:
                    self.request("PUT", f"/devices/{board}/settings/{fan}/profile", {"profile_uid": uid})
        os.unlink(self.game_path)
        if gone:
            raise CCError(f"{', '.join(gone)} stay on the game Mode's profile: the one from before the game is gone "
                          "from CoolerControl")

    def _recover(self):
        """Puts back the curve, and the Mode, of a fan an Identify left flat out (the engine stopped mid-way). A failure
        keeps identify.json, and the engine tries again every minute and before the next write job. A curve deleted
        meanwhile can never come back: the record goes, so it doesn't hold up every write, and the error says why."""
        if not os.path.exists(self.identify_path):
            return
        with open(self.identify_path) as f:
            held = json.load(f)
        if held["uid"] not in {p["uid"] for p in self.request("GET", "/profiles")["profiles"]}:
            os.unlink(self.identify_path)
            raise CCError(f"{held['fan']} stays flat out: the curve Identify was to give back is gone from CoolerControl;"
                          " apply one or Restore")
        self.request("PUT", f"/devices/{held['board']}/settings/{held['fan']}/profile", {"profile_uid": held["uid"]})
        self.reactivate(held.get("mode"))
        os.unlink(self.identify_path)


def describe_plan(path, fan, graphs, offset, labels):
    """What applying these curves to a header would do, from CoolerControl's config.toml, for the confirm dialog:
    {"fan", "copies": profile names copied for it, "edits": names changed in place, "others": the other fans' labels
    that keep a copied original, "error"}."""
    out = {"fan": fan, "copies": [], "edits": [], "others": [], "error": ""}
    try:
        with open(path, "rb") as f:
            config = tomllib.load(f)
        board = next(uid for uid, name in config["devices"].items() if name == "nct6687")
        assigned = {f: s["profile_uid"] for f, s in config["device-settings"][board].items() if "profile_uid" in s}
        profiles = {p["uid"]: p for p in config["profiles"]}
        ops = plan_edit(profiles, assigned, fan, graphs, offset, labels.get(fan, fan), lambda: "")
    except (OSError, tomllib.TOMLDecodeError, KeyError, TypeError, ValueError, StopIteration) as e:
        return dict(out, error=str(e)[:200])
    copied = {op[2] for op in ops if op[0] == "post"}
    for op in ops:
        if op[0] != "assign":
            out["copies" if op[0] == "post" else "edits"].append(profiles[op[2]].get("name", op[2]))
    out["others"] = [labels.get(f, f) for f in sorted(assigned) if f != fan and _reach(profiles, assigned[f]) & copied]
    return out


def chain_duty(chain, temps):
    """The duty a chain asks for at temps ({"cpu": °C, "gpu": °C}): each curve at its sensor, mixed, then offset. None
    when a curve reads a sensor the engine doesn't read, or the parts mix other than by Max (no header does yet)."""
    duties = [None if temps.get(g["source"]) is None else interp(g["points"], temps[g["source"]]) for g in chain["graphs"]]
    if not duties or None in duties or (len(duties) > 1 and chain["mix"] != "Max"):
        return None
    duty = max(duties)
    if chain["offset"]:   # (duty, offset) points; one point is a fixed offset
        duty += interp(chain["offset"], duty)
    return max(0.0, min(100.0, duty))


def role_of(fan):
    """The role a header is in, or None for one with no fan on it (fan4)."""
    return next((role for role, fans in ROLES.items() if fan in fans), None)

def fan_status(fans, chains, temps, counts, held=None):
    """The fans with what drives them: profile, target duty, the fans sharing the profile, and lagging once duty and
    target stay over LAG_POINTS apart for LAG_TICKS calls in a row (counts carries the runs between calls). A held fan
    ({fan: duty}) also carries held, and is never lagging: it runs off its curve on purpose. A header in no role (the
    empty one) is left out."""
    labels = {f"fan{i}": f["label"] for i, f in enumerate(fans, 1)}
    held = held or {}
    out = []
    for i, f in enumerate(fans, 1):
        if role_of(f"fan{i}") is None:
            continue
        chain = chains.get(f"fan{i}")
        target = chain_duty(chain, temps) if chain else None
        off = target is not None and f["duty"] is not None and abs(f["duty"] - target) > LAG_POINTS
        counts[f["label"]] = counts.get(f["label"], 0) + 1 if off and f"fan{i}" not in held else 0
        out.append(dict(f, channel=f"fan{i}", profile=chain["profile"] if chain else "", target=None if target is None else round(target),
                        lagging=counts[f["label"]] >= LAG_TICKS,
                        shared_with=[labels.get(o, o) for o in chain["shared_with"]] if chain else [],
                        graphs=chain["graphs"] if chain else [], offset=chain["offset"] if chain else None,
                        **({"held": held[f"fan{i}"]} if f"fan{i}" in held else {})))
    return out


CURVE_KEYS = ("channel", "profile", "shared_with", "graphs", "offset")

def split_curves(fans):
    """fan_status's fans without what CoolerControl's config decides, and that part by fan label: it changes only when
    the config does, so it goes out with the status line only then."""
    return ([{k: v for k, v in f.items() if k not in CURVE_KEYS} for f in fans],
            {f["label"]: {k: f[k] for k in CURVE_KEYS} for f in fans})

def only_changed(parts, sent):
    """The parts that differ from what was sent last ({} when none), now recorded as sent."""
    out = {k: v for k, v in parts.items() if sent.get(k) != v}
    sent.update(out)
    return out

def alerts_now(hot, stopped, testing=False):
    """What the LEDs flash and Service.qml notifies for: "cpu" and "gpu" too hot (overheated), "fan:<label>" for each
    stalled fan, and "test" while alert_test runs."""
    return hot + [f"fan:{label}" for label in stopped] + ["test"] * testing

def alert_colour(now):
    """The alert flash, 1 Hz: red for the first half of each second, black for the second."""
    return (255, 0, 0) if now % 1.0 < 0.5 else (0, 0, 0)

def overheated(s, ticks, gpu_crit):
    """Which of "cpu" and "gpu" is too hot: the CPU at CPU_CRIT or more for CRIT_TICKS calls in a row (ticks carries
    the run between calls), the GPU junction at its critical temperature at once."""
    ticks["cpu"] = ticks.get("cpu", 0) + 1 if s["cpu"] is not None and s["cpu"] >= CPU_CRIT else 0
    return ["cpu"] * (ticks["cpu"] >= CRIT_TICKS) + ["gpu"] * (s["gpu"] is not None and s["gpu"] >= gpu_crit)


def interp(points, t):
    """Linear interpolation of a [(temp, duty), ...] curve, clamped at both ends."""
    if t <= points[0][0]:
        return points[0][1]
    for (t0, d0), (t1, d1) in itertools.pairwise(points):
        if t <= t1:
            return d0 + (d1 - d0) * (t - t0) / (t1 - t0) if t1 > t0 else d1
    return points[-1][1]



# ---- colour spaces (sRGB, HSV, OKLCH) ----

def _srgb_to_lin(c):
    c /= 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _lin_to_srgb(c):
    c = max(0.0, min(1.0, c))
    v = 12.92 * c if c <= 0.0031308 else 1.055 * (c ** (1.0 / 2.4)) - 0.055
    return max(0, min(255, round(v * 255)))


def _rgb_to_oklab(rgb):
    r, g, b = (_srgb_to_lin(c) for c in rgb)
    l = math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
    m = math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
    s = math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    return (0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
            1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
            0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s)


def _oklab_to_rgb(lab):
    L, a, b = lab
    l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3
    r = +4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s
    g = -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s
    bl = -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s
    return (_lin_to_srgb(r), _lin_to_srgb(g), _lin_to_srgb(bl))


def _lerp_angle(h0, h1, f, period):
    d = (h1 - h0 + period / 2) % period - period / 2
    return (h0 + d * f) % period


def blend_colour(c0, c1, f, space="rgb"):
    if f <= 0:
        return tuple(c0)
    if f >= 1:
        return tuple(c1)
    if space == "hsv":
        h0, s0, v0 = colorsys.rgb_to_hsv(*(c / 255.0 for c in c0))
        h1, s1, v1 = colorsys.rgb_to_hsv(*(c / 255.0 for c in c1))
        if s0 < 1e-4:
            h0 = h1
        elif s1 < 1e-4:
            h1 = h0
        h = _lerp_angle(h0, h1, f, 1.0)
        return tuple(round(c * 255) for c in colorsys.hsv_to_rgb(h, s0 + (s1 - s0) * f, v0 + (v1 - v0) * f))
    if space == "oklch":
        L0, a0, b0 = _rgb_to_oklab(c0)
        L1, a1, b1 = _rgb_to_oklab(c1)
        C0, C1 = math.hypot(a0, b0), math.hypot(a1, b1)
        h0, h1 = math.atan2(b0, a0), math.atan2(b1, a1)
        if C0 < 1e-4:
            h0 = h1
        elif C1 < 1e-4:
            h1 = h0
        L = L0 + (L1 - L0) * f
        C = C0 + (C1 - C0) * f
        h = _lerp_angle(h0, h1, f, 2 * math.pi)
        return _oklab_to_rgb((L, C * math.cos(h), C * math.sin(h)))
    return tuple(round(a + (b - a) * f) for a, b in zip(c0, c1))


def palette_colour(stops, x, space="rgb"):
    """Blend between the two stops around x in the requested colour space."""
    x = max(0.0, min(1.0, x))
    for (p0, c0), (p1, c1) in itertools.pairwise(stops):
        if x <= p1:
            f = 0 if p1 == p0 else (x - p0) / (p1 - p0)
            return blend_colour(c0, c1, f, space)
    return stops[-1][1]


def paint(x, cfg, palette_name=None, theme_stops=None):
    name = cfg["palette"] if palette_name is None else palette_name
    if name == "omarchy":
        return palette_colour(theme_stops or DEFAULT_THEME_STOPS, x, "oklch")
    custom = cfg["palettes"].get(name)
    if custom is not None:
        return palette_colour(custom["stops"], x, custom["space"])
    name = name if name in PALETTES else "hue"
    return palette_colour(PALETTES[name], x, PALETTE_SPACES.get(name, "rgb"))


def led_colour(source, x, cfg, palette, theme_stops):
    """The palette colour at level x, or black for a LED whose source is off."""
    return (0, 0, 0) if source == "off" else paint(x, cfg, palette, theme_stops)


def _parse_stops(st):
    if not (isinstance(st, list) and 2 <= len(st) <= 8):
        return None
    if not all(isinstance(s, list) and len(s) == 2 and type(s[0]) in (int, float)
               and isinstance(s[1], str) and re.fullmatch(r"#[0-9a-fA-F]{6}", s[1]) for s in st):
        return None
    if st[0][0] != 0 or st[-1][0] != 1 or [s[0] for s in st] != sorted(s[0] for s in st):
        return None
    return [(float(p), parse_hex(h)) for p, h in st]


def parse_config(msg):
    """(config, errors) from the widget's settings; anything invalid falls back to DEFAULT_CONFIG."""
    cfg, errors = dict(DEFAULT_CONFIG, palettes={}, ranges=dict(DEFAULT_CONFIG["ranges"]), scenes={}), []
    pals = msg.get("palettes", {})
    if not isinstance(pals, dict):
        errors.append("palettes must be a map")
        pals = {}
    elif len(pals) > MAX_PALETTES:
        errors.append(f"at most {MAX_PALETTES} custom palettes allowed")
    for name, raw in list(pals.items())[:MAX_PALETTES]:
        valid_name = isinstance(name, str) and re.fullmatch(r"[a-z0-9-]{1,24}", name) and name not in BUILTIN_NAMES
        space, st = ("rgb", raw) if isinstance(raw, list) else (
            (raw.get("space", "oklch"), raw.get("stops")) if isinstance(raw, dict) else (None, None))
        parsed = _parse_stops(st) if valid_name and space in SPACES else None
        if parsed is not None:
            cfg["palettes"][name] = {"space": space, "stops": parsed}
        else:
            errors.append(f"palette {str(name)[:24]!r} ignored")
    for key in ("caseSource", "gpuSource"):
        if key in msg and msg[key] in SOURCES:
            cfg[key] = msg[key]
        elif key in msg:
            errors.append(f"{key} must be one of " + ", ".join(SOURCES))
    known = (*BUILTIN_NAMES, *cfg["palettes"])  # a tuple, as SOURCES is: a list or map in a setting is unknown, not a crash
    if "palette" in msg and msg["palette"] in known:
        cfg["palette"] = msg["palette"]
    elif "palette" in msg:
        errors.append("unknown palette")
    if "gpuPalette" in msg:
        gp = msg["gpuPalette"]
        if gp == "" or gp in known:
            cfg["gpuPalette"] = gp
        else:
            errors.append("unknown gpuPalette")
    scenes = msg.get("scenes", {})
    if not isinstance(scenes, dict):
        errors.append("scenes must be a map")
        scenes = {}
    elif len(scenes) > MAX_SCENES:
        errors.append(f"at most {MAX_SCENES} scenes allowed")
    for name, raw in list(scenes.items())[:MAX_SCENES]:   # every key of SCENE_KEYS, each valid as the setting is
        if (isinstance(name, str) and re.fullmatch(r"[a-z0-9-]{1,24}", name) and isinstance(raw, dict)
                and sorted(raw) == sorted(SCENE_KEYS) and raw["caseSource"] in SOURCES and raw["gpuSource"] in SOURCES
                and raw["palette"] in known and (raw["gpuPalette"] == "" or raw["gpuPalette"] in known)
                and raw["effect"] in EFFECTS and type(raw["brightness"]) in (int, float) and 0 <= raw["brightness"] <= 100):
            cfg["scenes"][name] = {key: raw[key] for key in SCENE_KEYS}
        else:
            errors.append(f"scene {str(name)[:24]!r} ignored")
    if "effect" in msg:
        if msg["effect"] in EFFECTS:
            cfg["effect"] = msg["effect"]
        else:
            errors.append("effect must be one of " + ", ".join(EFFECTS))
    for key, looks in (("restBoard", BOARD_RESTS), ("restGpu", GPU_RESTS)):
        if key in msg:
            if msg[key] in tuple(looks):
                cfg[key] = msg[key]
            else:
                errors.append(f"{key} must be one of " + ", ".join(looks))
    if "brightness" in msg:
        b = msg["brightness"]
        if type(b) in (int, float) and 0 <= b <= 100:
            cfg["brightness"] = b
        else:
            errors.append("brightness must be 0-100")
    if "gameMode" in msg:
        if isinstance(msg["gameMode"], str) and len(msg["gameMode"]) <= 64:
            cfg["gameMode"] = msg["gameMode"]
        else:
            errors.append("gameMode must be a Mode's uid")
    for key in ("enabled", "lightsOff"):
        if key in msg:
            if isinstance(msg[key], bool):
                cfg[key] = msg[key]
            else:
                errors.append(f"{key} must be a boolean")
    ranges = msg.get("ranges", {})
    if not isinstance(ranges, dict):
        errors.append("ranges must be a map")
        ranges = {}
    for src, rng in ranges.items():
        top = 100 if src.endswith("load") else 125
        if (src in RANGES and isinstance(rng, list) and len(rng) == 2
                and all(type(v) in (int, float) for v in rng) and 0 <= rng[0] < rng[1] <= top):
            cfg["ranges"][src] = rng
        else:
            errors.append(f"ranges.{src[:16]} ignored")
    return cfg, errors


def parse_hex(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def palettes_for_status(cfg, theme_stops=None):
    """Every palette as {"space": ..., "stops": [[position, "#rrggbb"], ...]} for the popup."""
    out = {}
    for name in BUILTIN_NAMES:
        st = (theme_stops or DEFAULT_THEME_STOPS) if name == "omarchy" else PALETTES[name]
        out[name] = {"space": PALETTE_SPACES.get(name, "rgb"), "stops": [[p, hexcolour(c)] for p, c in st]}
    for name, entry in cfg["palettes"].items():
        out[name] = {"space": entry["space"], "stops": [[p, hexcolour(c)] for p, c in entry["stops"]]}
    return out


def gamma_scale(rgb, brightness):
    """Perceptual gamma-corrected brightness scaling (γ=2.2) preserving dim non-zero channels."""
    if brightness <= 0:
        return (0, 0, 0)
    if brightness >= 100:
        return tuple(rgb)
    scale = (brightness / 100.0) ** GAMMA
    return tuple(0 if c == 0 else max(1, round(c * scale)) for c in rgb)


def gpu_output(gpu_rgb, dark, preview):
    """The GPU LED's colour this tick (dark covers brightness 0; the chip dims it with its own brightness register).
    preview is ("case"|"gpu"|"both", rgb), a sweep's (led, rgb, level), or None."""
    if dark:
        return (0, 0, 0)
    return tuple(preview[1]) if preview and preview[0] in ("gpu", "both") else tuple(gpu_rgb)


def render_case_slots(effect, case_rgb, x, brightness, dark, preview=None):
    """Build 240 per-LED RGB tuples for Mystic Light report 0x53. preview is ("case"|"gpu"|"both", rgb) on every LED,
    or a sweep's (led, rgb, level), drawn as the effect draws a level.

    Every fan gets the same stream from slot 2 (NOTES.md), so gauge's LEDs are slots 2-9 on all six fans at once."""
    if dark or brightness <= 0:
        return [(0, 0, 0)] * 240
    if preview and preview[0] in ("case", "both"):
        if len(preview) < 3:
            return [gamma_scale(preview[1], brightness)] * 240
        case_rgb, x = preview[1], preview[2]
    slots = [gamma_scale(case_rgb, brightness)] * 240
    if effect == "gauge":   # lit up to the level, the last LED partly, the rest of 1-8 off
        slots[2:2 + GAUGE_LEDS] = [gamma_scale(case_rgb, brightness * min(1.0, max(0.0, x * GAUGE_LEDS - i)))
                                   for i in range(GAUGE_LEDS)]
    return slots


def _hypr_sockets(name, runtime=None):
    """Hyprland's sockets called name (.socket.sock for requests, .socket2.sock for events): this session's first."""
    runtime = runtime or os.environ.get("XDG_RUNTIME_DIR", "/tmp")
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    first = [os.path.join(runtime, "hypr", sig, name)] if sig else []
    return first + [p for p in glob.glob(os.path.join(runtime, "hypr", "*", name)) if p not in first]


def _hypr_query(cmd, runtime=None):
    for path in _hypr_sockets(".socket.sock", runtime):
        try:
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(0.5)
                s.connect(path)
                s.sendall(cmd)
                data = b""
                while chunk := s.recv(65536):
                    data += chunk
            return json.loads(data)
        except (OSError, ValueError):
            continue
    return None


def screens_off(runtime=None):
    """True when Hyprland reports every monitor DPMS-off; False when it can't be asked, so the LEDs stay on."""
    monitors = _hypr_query(b"j/monitors", runtime)
    if not isinstance(monitors, list):
        return False
    return bool(monitors) and not any(m.get("dpmsStatus", True) for m in monitors)


def game_windows(runtime=None):
    """How many windows carry Omarchy's game tag (games.lua; a window rule's tag reads "game*"); 0 when Hyprland can't
    be asked."""
    clients = _hypr_query(b"j/clients", runtime)
    if not isinstance(clients, list):
        return 0
    return sum(1 for c in clients if isinstance(c, dict)
               and "game" in (str(t).rstrip("*") for t in c.get("tags") or []))

def screensaver_active():
    """True while Omarchy's screensaver runs (shell.json idle.screensaver)."""
    return running(SCREENSAVER_COMM)


def running(comm):
    return any(read(path) == comm for path in glob.glob(f"{PROC}/[0-9]*/comm"))


class HyprDpms:
    """Listens to Hyprland's event socket (.socket2.sock) for DPMS changes, and for windows opening and closing: games
    counts the windows tagged game."""
    RETRY = 5.0
    DPMS_EVENTS = (b"dpms>>", b"monitoradded>>", b"monitorremoved>>")
    WINDOW_EVENTS = (b"openwindow>>", b"closewindow>>")

    def __init__(self, runtime=None):
        self.runtime = runtime
        self.sock, self.buf, self.dark, self.retry_at, self.games = None, b"", False, 0.0, 0

    def fileno(self):
        return self.sock.fileno() if self.sock is not None else None

    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock, self.buf = None, b""

    def ensure_connected(self, now=None):
        if self.sock is not None:
            return True
        now = time.monotonic() if now is None else now
        if now < self.retry_at:
            return False
        self.retry_at = now + self.RETRY
        for path in _hypr_sockets(".socket2.sock", self.runtime):
            s = socket.socket(socket.AF_UNIX)
            try:
                s.settimeout(0.5)
                s.connect(path)
                s.setblocking(False)
                self.sock, self.buf = s, b""
                self.dark, self.games = screens_off(self.runtime), game_windows(self.runtime)
                return True
            except OSError:
                s.close()
        self.dark, self.games = screens_off(self.runtime), game_windows(self.runtime)
        return False

    def on_readable(self):
        if self.sock is None:
            return
        try:
            chunk = self.sock.recv(4096)
        except BlockingIOError:
            return
        except OSError:
            self.close()
            return
        if not chunk:
            self.close()
            return
        *lines, self.buf = (self.buf + chunk).split(b"\n")
        if len(self.buf) > 4096:
            self.buf = b""
        if any(line.startswith(self.DPMS_EVENTS) for line in lines):
            self.dark = screens_off(self.runtime)
        if any(line.startswith(self.WINDOW_EVENTS) for line in lines):
            self.games = game_windows(self.runtime)


def i2c_bus(name, card):
    """/dev/i2c-N of the bus with this name on the PCI device with this (subsystem vendor, device)."""
    for d in sorted(glob.glob(f"{SYS}/class/i2c-dev/i2c-*")):
        pci = os.path.dirname(os.path.realpath(f"{d}/device"))
        if read(f"{d}/name") == name and (read(f"{pci}/subsystem_vendor"), read(f"{pci}/subsystem_device")) == card:
            return f"{DEV}/{os.path.basename(d)}"
    return None


def hexcolour(rgb):
    return "#{:02x}{:02x}{:02x}".format(*rgb)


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


def resting_packet(effect=BOARD_RESTS["rainbow-wave"], rgb=None):
    """Report 0x52 that leaves every zone on one of the board's own effects, as OpenRGB's SetMode does zone by zone:
    in rainbow colours, or in rgb with each zone's colour flag kept. Byte 184 (save to flash) stays 0."""
    p = bytearray(enable_packet())
    for o in (1, 11, 21, 31, 42, 64, 74, *range(84, 184, 10)):
        p[o] = effect
        if rgb:
            p[o + 1:o + 4] = bytes(rgb)
        else:
            p[o + 8] &= 0x7F                              # colour flag bit 7 off: rainbow, not the zone's colour
    p[53] = effect                                        # JCORSAIR, whose flags sit elsewhere
    if rgb:
        p[54:57] = bytes(rgb)
    return bytes(p)


def board_info(uevent, ap, ld):
    """'MS-7E26 · AP/LD 0.3 / 1.5': the board id that common-PID boards put in their serial (OpenRGB reads it there)
    and the APROM/LDROM version bytes of the replies to 01 B0 and 01 B6."""
    serial = re.search(r"^HID_UNIQ=(\w{4})", uevent, re.MULTILINE)
    parts = [f"MS-{serial.group(1)}"] if serial else []
    if ap and ld:
        parts.append(f"AP/LD {ap[2] >> 4}.{ap[2] & 15} / {ld[2] >> 4}.{ld[2] & 15}")
    return " · ".join(parts)


def frame_slots(slots):
    """Report 0x53 from 240 per-LED (r, g, b) tuples."""
    buf = bytearray((0x53, 0x25, 0x06, 0x00, 0x00))
    for rgb in slots:
        buf.extend(rgb)
    return bytes(buf)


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
    """The MSI Mystic Light board (USB 0db0:0076, the 185-byte protocol) over hidraw."""
    RETRY = 2.0
    SETTLE = 0.1   # the board drops a frame sent right after the enable report (50 ms is enough)
    REFRESH = 1.0  # resend an unchanged frame this often, so a dropped one can't leave the LEDs dark
    # A 1-step (1/255) change is invisible: a slow drift sent 277 such frames in 67 s, 32 of them A-B-A bounces.
    # Smaller changes wait for the next REFRESH, which sends the exact frame.
    MIN_STEP = 2

    def __init__(self):
        self.fd, self.last, self.sent_at, self.retry_at, self.state, self.reset_error = (
            None, None, 0.0, 0.0, "missing", "")
        self.info, self.rested, self.look = "", None, (BOARD_RESTS["rainbow-wave"], None)

    def find(self):
        for d in sorted(glob.glob(f"{SYS}/class/hidraw/hidraw*")):
            if "0DB0:00000076" in (read(f"{d}/device/uevent") or ""):
                return d
        return None

    def open(self):
        self.close()
        self.retry_at = time.monotonic() + self.RETRY
        self.rested = None
        d = self.find()
        if not d:
            self.state = "missing"
            return
        try:
            self.fd = os.open(f"{DEV}/{os.path.basename(d)}", os.O_RDWR)
            self.info = board_info(read(f"{d}/device/uevent") or "", self._query(0xB0), self._query(0xB6))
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

    def _query(self, cmd):
        """Output report 0x01 and the board's 64-byte reply, as OpenRGB's ReadFwVersion; None without a reply."""
        os.write(self.fd, bytes((0x01, cmd)) + b"\xcc" * 62)
        return os.read(self.fd, 64) if select.select([self.fd], [], [], 0.5)[0] else None

    def rest(self):
        """Leave the board on its own effect in self.look, (MSI mode, rgb or None for rainbow colours): paused, screensaver
        or stopping. The next frame re-enables per-LED mode, and a new look reopens the board to send it.

        Sent twice, as MSI's app does and as it was checked on the MS-7E26."""
        if self.rested == self.look:
            return
        if self.fd is None:
            if time.monotonic() < self.retry_at:
                return
            self.open()
            if self.fd is None:
                return
        try:
            for _ in range(2):
                self._send(resting_packet(*self.look))
                time.sleep(0.05)
            self.rested = self.look
        except OSError:
            self.state = "error"
        self.close()
        self.retry_at = 0.0

    def show_slots(self, slots):
        if self.fd is None:
            if time.monotonic() < self.retry_at:
                return
            self.open()
            if self.fd is None:
                return
        pkt = frame_slots(slots)
        if (self.last is not None and time.monotonic() - self.sent_at < self.REFRESH
                and not any(abs(a - b) >= self.MIN_STEP for a, b in zip(pkt, self.last))):
            return
        try:
            self._send(pkt)
            self.last, self.sent_at = pkt, time.monotonic()
        except OSError:
            self.close()
            self.state = "error"

    def reset(self):
        """USB-reset the board (un-wedges it; the user has an ACL on the node), then re-open.

        True when the reset went through."""
        self.reset_error = ""
        d = self.find()
        path = usb_device(d) if d else None
        self.close()
        done = False
        if path:
            try:
                fd = os.open(path, os.O_WRONLY)
                try:
                    fcntl.ioctl(fd, USBDEVFS_RESET, 0)
                    done = True
                finally:
                    os.close(fd)
            except OSError as e:
                self.reset_error = str(e)
                print(f"usb reset failed: {e}", file=sys.stderr, flush=True)
            time.sleep(1.0)  # let the old hidraw node go away before looking again
            for _ in range(20):
                if self.find():
                    break
                time.sleep(0.25)
        self.retry_at = 0.0
        self.open()
        return done

    def boot_reset(self, marker):
        """USB-reset the board once per boot, else just open it.

        A cold boot needs the reset to take the per-LED mode; a shell restart does not, and each reset is a
        kernel `reset ... USB device` line that USB health monitors count. `marker` holds the boot_id of the
        last reset; a failed reset writes none, so the next start retries and its error stays visible."""
        boot = read(f"{PROC}/sys/kernel/random/boot_id")
        if boot and read(marker) == boot:
            self.retry_at = 0.0
            self.open()
            return
        if self.reset() and boot:
            try:
                with open(marker, "w") as f:
                    f.write(boot + "\n")
            except OSError as e:
                print(f"reset marker not written: {e}", file=sys.stderr, flush=True)


class _SMBusArgs(ctypes.Structure):  # struct i2c_smbus_ioctl_data
    _fields_ = [("read_write", ctypes.c_uint8), ("command", ctypes.c_uint8),
                ("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


class NitroGlow:
    """Sapphire Nitro Glow V3 GPU LED (i2c 0x28): mode register, hardware brightness, and R/G/B."""
    ADDR = 0x28
    REG_MODE = 0x10
    REG_RGB = (0x1A, 0x1B, 0x1C)
    REG_BRIGHTNESS = 0x3E
    MODE_CUSTOM = 0x06
    # A full power loss resets these: strip length to 6 LEDs (a third of the bar), brightness to 0.
    SETTINGS: ClassVar[dict[int, int]] = {0x27: 36, 0x3E: 100}
    RETRY = 2.0

    def __init__(self):
        self.fd, self.last, self.last_brightness, self.retry_at, self.state = None, None, 100, 0.0, "missing"
        self.rested, self.look = None, "rainbow"

    def find(self):
        return i2c_bus(NITRO_BUS, NITRO_CARD)

    def open(self):
        self.close()
        self.retry_at = time.monotonic() + self.RETRY
        self.rested = None
        path = self.find()
        if not path:
            self.state = "missing"
            return
        try:
            self.fd = os.open(path, os.O_RDWR)
            fcntl.ioctl(self.fd, I2C_SLAVE, self.ADDR)
            self.restore()
            self._write(self.REG_MODE, self.MODE_CUSTOM)
            self.last_brightness = 100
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
        self.fd, self.last, self.last_brightness = None, None, 100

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

    def rest(self):
        """Leave the GPU LED on the chip's own mode named by self.look (GPU_RESTS); the next show() re-opens it in custom
        mode, and a new look reopens it to write that."""
        if self.rested == self.look:
            return
        if self.fd is None:
            if time.monotonic() < self.retry_at:
                return
            self.open()
            if self.fd is None:
                return
        try:
            for reg, value in GPU_RESTS[self.look]:
                self._write(reg, value)
            self.rested = self.look
        except OSError:
            self.state = "error"
        self.close()
        self.retry_at = 0.0

    def show(self, rgb, brightness=100):
        if self.fd is None:
            if time.monotonic() < self.retry_at:
                return
            self.open()
            if self.fd is None:
                return
        hw_b = max(6, min(100, round(brightness))) if brightness > 0 and rgb != (0, 0, 0) else self.last_brightness
        if rgb == self.last and hw_b == self.last_brightness:
            return
        try:
            if hw_b != self.last_brightness:
                self._write(self.REG_BRIGHTNESS, hw_b)
                self.last_brightness = hw_b
            for i, (reg, value) in enumerate(zip(self.REG_RGB, rgb)):
                if self.last is None or self.last[i] != value:
                    self._write(reg, value)
            self.last = rgb
        except OSError:
            self.close()
            self.state = "error"


def service_active(name):
    try:
        return subprocess.run(["/usr/bin/systemctl", "is-active", "--quiet", name], timeout=5, check=False).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def cpu_model_name():
    """The CPU's model name, which CoolerControl names the CPU's sensor device by; None when unreadable."""
    return next((line.split(":", 1)[1].strip() for line in (read(f"{PROC}/cpuinfo") or "").split("\n")
                 if line.startswith("model name")), None)

def main():
    board, gpu_led = MysticLight(), NitroGlow()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        run(board, gpu_led)
    finally:  # stdin closed, SIGTERM or a crash: hand both LEDs their own animation instead of a frozen frame
        board.rest()
        gpu_led.rest()


def run(board, gpu_led):
    dpms = HyprDpms()
    board.boot_reset(os.path.join(os.environ["XDG_RUNTIME_DIR"], "thermal-rgb-board-reset"))
    # CoolerControl names the CPU's sensor device by the model name.
    cpu_model = cpu_model_name()
    amdgpu = hwmon("amdgpu")
    gpu_crit = ((read_int(f"{amdgpu}/temp2_crit") if amdgpu else None) or GPU_CRIT * 1000) / 1000
    chains, config_mtime, lag_counts, hot_ticks = {}, object(), {}, {}
    roles, mode, modes, cal = {}, "", [], {}
    cc, cc_at, cc_plan = CoolerControl(), 0.0, None
    labels = {}
    cfg, config_errors = parse_config({})
    theme_stops = list(DEFAULT_THEME_STOPS)
    palettes_status = palettes_for_status(cfg, theme_stops)
    sent = {}   # the status line's rarely changing parts, as last sent
    alerts, alert_test_until = [], 0.0
    game_started, game_seen = os.path.exists(cc.game_path), time.monotonic()   # mid-game at a crash: ends after 30 s
    seen, stall_counts, saver_on = {}, {}, False
    s, target, x, gpu_target, gx = None, 0.0, None, 0.0, None
    prev_stat, preview, preview_until, sweep = None, None, 0.0, None
    cc_ok, health_at, saver_at, status_at, sense_at = False, 0.0, 0.0, 0.0, 0.0
    last, boot_last = time.monotonic(), time.clock_gettime(time.CLOCK_BOOTTIME)
    buf = b""
    while True:
        now, boot = time.monotonic(), time.clock_gettime(time.CLOCK_BOOTTIME)
        if (boot - boot_last) - (now - last) > 2:  # the machine slept: the LEDs may have lost their mode
            for dev in (board, gpu_led, dpms):
                dev.close()
                dev.retry_at = 0.0
        dt, last, boot_last = now - last, now, boot

        if now >= health_at:
            cc_ok, health_at = service_active("coolercontrold"), now + 30
        if now >= saver_at:
            saver_on, saver_at = screensaver_active(), now + 5
        if now >= cc_at:   # at start, then again while CoolerControl is down or throttling; a refused token waits
            if os.path.exists(cc.identify_path):   # an Identify the last engine, or a failed recovery, left flat out
                cc.submit("recover")
            if not game_started and os.path.exists(cc.game_path):   # a game end that failed: try again
                cc.submit("game_end")
            if cc_at == 0.0 or cc.state["auth"] in ("down", "throttled"):
                cc.submit("check")
            cc_at = now + 60
        if now >= status_at:
            # CoolerControl rewrites config.toml after every change, calibrations.json after a calibration
            mtime = (modified(COOLERCONTROL_CONFIG), modified(COOLERCONTROL_CALIBRATIONS))
            if mtime != config_mtime:
                held = {fan: uid for h in cc.held().values() for fan, uid in h["fans"].items()}
                (chains, roles), cal, config_mtime = load_cc(cpu_model, held=held), load_calibrations(), mtime
            mode, modes = cc_modes()
        if now >= sense_at:
            s, sense_at = sensors(cal), now + SENSE
            labels = {f"fan{i}": f["label"] for i, f in enumerate(s["fans"], 1)}
            s["cpu_load"], prev_stat = cpu_load(prev_stat, s["cpu_stat"]), s["cpu_stat"]
            seen = widen(seen, s)
            target = (v if (v := source_level(cfg["caseSource"], s, cfg["ranges"], chains)) is not None else target)
            gpu_target = (v if (v := source_level(cfg["gpuSource"], s, cfg["ranges"], chains)) is not None else gpu_target)
            dpms.ensure_connected(now)

        paused = not cfg["enabled"]
        dark = dpms.dark or cfg["lightsOff"] or cfg["brightness"] <= 0
        resting = not dark and (paused or saver_on)  # paused or the screensaver hand over, unless the LEDs should be black
        ambient_dim = "screensaver" if resting and not paused else ""
        x, gx = smooth(x, target, dt), smooth(gx, gpu_target, dt)
        case_pal = cfg["palette"]
        gpu_pal = cfg["gpuPalette"] or case_pal
        rgb = led_colour(cfg["caseSource"], x, cfg, case_pal, theme_stops)
        gpu_rgb = led_colour(cfg["gpuSource"], gx, cfg, gpu_pal, theme_stops)

        active_preview = preview
        if sweep is not None:
            elapsed = now - sweep["start"]
            if elapsed >= SWEEP_DURATION:
                sweep = None
            else:
                phase = elapsed / (SWEEP_DURATION / 2.0)
                pos = phase if phase <= 1.0 else 2.0 - phase
                active_preview = (sweep["led"], palette_colour(sweep["stops"], pos, sweep["space"]), pos)
        elif preview and now > preview_until:
            preview = None
            active_preview = None

        glow_rgb = gpu_output(gpu_rgb, dark, active_preview)
        slots = render_case_slots(cfg["effect"], rgb, x, cfg["brightness"], dark, active_preview)
        board.look = (BOARD_RESTS[cfg["restBoard"]], theme_stops[0][1] if cfg["restBoard"] in COLOURED_RESTS else None)
        gpu_led.look = cfg["restGpu"]  # also what main() leaves them on when the engine stops
        if alerts:   # red at 1 Hz and full brightness, over pause, screensaver, dark and Lights off
            board.show_slots([alert_colour(now)] * 240)
            gpu_led.show(alert_colour(now))
        elif resting:  # no-ops once resting; the next frame after it ends re-enables per-LED mode
            board.rest()
            gpu_led.rest()
        else:
            board.show_slots(slots)
            gpu_led.show(glow_rgb, cfg["brightness"])

        if now >= status_at:
            status_at = now + 1
            temps = [t for t in (s["cpu"], s["gpu"]) if t is not None]
            floors = {labels[fan]: rng[0] for fan in labels if (rng := chain_range(chains.get(fan)))}
            held = {fan: duty for role, duty in cc.state["hold"].items() for fan in ROLES[role]}
            fans = fan_status(s["fans"], chains, {"cpu": s["cpu"], "gpu": s["gpu"]}, lag_counts, held)
            stopped = stalled(fans, stall_counts, STALL_DUTY, floors)
            if dpms.games:
                game_seen = now
            if job := game_job(dpms.games > 0, game_started, now - game_seen, cfg["gameMode"]):
                cc.submit("game_" + job, *([cfg["gameMode"]] if job == "start" else []))
                game_started = job == "start"
            hot = overheated(s, hot_ticks, gpu_crit)
            alerts = alerts_now(hot, stopped, now < alert_test_until)
            if hot and held and cc.jobs.empty() and not cc.state["busy"]:
                for role in cc.state["hold"]:   # too hot to keep a fan off its curve
                    cc.submit("release", role)
            fans, curves = split_curves([dict(f, stalled=f["label"] in stopped) for f in fans])
            status = {"cpu": s["cpu"], "gpu": s["gpu"], "hot": max(temps) if temps else None,
                      "cpu_load": None if s["cpu_load"] is None else round(s["cpu_load"]), "gpu_load": s["gpu_load"],
                      "fans": fans, "gpu_fan": s["gpu_fan"], "cc": dict(cc.state, mode=mode), "cc_plan": cc_plan,
                      "case": hexcolour(rgb), "gpu_led": hexcolour(gpu_rgb),
                      "x": round(x, 3), "gpu_x": round(gx, 3), "enabled": cfg["enabled"],
                      "dark": dark, "screens_off": dpms.dark, "lights_off": cfg["lightsOff"],
                      "brightness": cfg["brightness"], "ambient_dim": ambient_dim,
                      "case_source": cfg["caseSource"], "gpu_source": cfg["gpuSource"],
                      "ranges": cfg["ranges"], "seen": seen,
                      "spans": {src: rng for src in (*FAN_HEADERS, "gpu-curve") if (rng := fan_span(src, chains))},
                      "rest_board": cfg["restBoard"], "rest_gpu": cfg["restGpu"],
                      "palette": case_pal, "gpu_palette": cfg["gpuPalette"],
                      "effect": cfg["effect"], "board_info": board.info, "alert": alerts, "game": game_started,
                      "config_errors": config_errors, "reset_error": board.reset_error,
                      "health": {"fans": "ok" if s["fans"] else "missing",
                                 "stall": ", ".join(stopped) or "ok",
                                 "coolercontrol": "ok" if cc_ok else "down",
                                 "board": board.state,
                                 "gpu_led": gpu_led.state,
                                 "curves": "ok" if chains else "missing"},
                      # Only when they change; Service.qml keeps the last of each. lists goes once per start.
                      **only_changed({"lists": LISTS, "palettes": palettes_status, "roles": roles, "presets": preset_status(chains),
                                      "curves": curves, "scenes": cfg["scenes"], "modes": modes}, sent)}
            try:
                print(json.dumps(status, separators=(",", ":")), flush=True)
            except BrokenPipeError:
                return

        animating = not dark and not resting and sweep is not None
        moving = animating or (not dark and not resting and (
            rgb != led_colour(cfg["caseSource"], target, cfg, case_pal, theme_stops)
            or gpu_rgb != led_colour(cfg["gpuSource"], gpu_target, cfg, gpu_pal, theme_stops)))
        timeout = 1 / FPS if moving else max(0.0, min(sense_at, status_at) - time.monotonic())
        if alerts:   # wake for the flash's next half second
            timeout = min(timeout, 0.5 - now % 0.5)
        watch = [0] + ([fd] if (fd := dpms.fileno()) is not None else [])
        ready = select.select(watch, [], [], timeout)[0]
        if dpms.fileno() in ready:
            dpms.on_readable()
        if 0 in ready:
            chunk = os.read(0, 4096)
            if not chunk:
                return
            *lines, buf = (buf + chunk).split(b"\n")
            if len(buf) > 16384:
                buf = b""
            for line in lines:
                try:
                    msg = json.loads(line)
                    cmd = msg.get("cmd")
                except (ValueError, AttributeError):
                    continue
                if cmd == "reset":
                    board.reset()
                    status_at = 0.0
                elif cmd == "config":
                    cfg, config_errors = parse_config(msg)
                    palettes_status = palettes_for_status(cfg, theme_stops)
                    sense_at = 0.0
                    status_at = 0.0
                elif cmd == "theme":
                    cols = msg.get("colors")
                    if (isinstance(cols, list) and len(cols) == 3
                            and all(isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c) for c in cols)):
                        theme_stops = [(0.0, parse_hex(cols[0])), (0.6, parse_hex(cols[1])), (1.0, parse_hex(cols[2]))]
                        palettes_status = palettes_for_status(cfg, theme_stops)
                        status_at = 0.0
                elif cmd == "preview":
                    sweep = None
                    colour_ = msg.get("color")
                    ok = msg.get("led") in ("case", "gpu", "both") and isinstance(colour_, str) and re.fullmatch(
                        r"#[0-9a-fA-F]{6}", colour_)
                    preview = (msg["led"], parse_hex(colour_)) if ok else None
                    preview_until = time.monotonic() + PREVIEW_TTL
                elif cmd == "cc_token":
                    cc.submit("set_token", msg.get("token"))
                elif cmd in ("cc_apply", "cc_identify") and msg.get("fan") in labels:
                    if cmd == "cc_apply":
                        cc.submit("apply", msg["fan"], msg.get("graphs"), msg.get("offset"), labels[msg["fan"]])
                    else:
                        cc.submit("identify", msg["fan"])
                elif cmd == "cc_plan" and msg.get("fan") in labels:
                    cc_plan = dict(describe_plan(COOLERCONTROL_CONFIG, msg["fan"], msg.get("graphs"), msg.get("offset"),
                                                 labels), id=msg.get("id"))   # so the panel knows its own answer
                    status_at = 0.0
                elif cmd == "cc_restore":
                    cc.submit("restore")
                elif cmd == "cc_preset":
                    cc.submit("preset", msg.get("presets"))
                elif cmd == "cc_tune" and msg.get("role") in ROLES:
                    cc.submit("tune", msg["role"], msg.get("fields") or {}, msg.get("smoothing"))
                elif cmd == "cc_hold" and msg.get("role") in ROLES:
                    need = None   # the CPU cooler never below what its curve asks for now; flat out if that's unknown
                    if msg["role"] == "cpu":
                        chain = chains.get(ROLES["cpu"][0])
                        need = chain_duty(chain, {"cpu": s["cpu"], "gpu": s["gpu"]}) if s and chain else None
                        need = 100 if need is None else math.ceil(need)
                    cc.submit("hold", msg["role"], msg.get("duty"), need)
                elif cmd == "cc_release" and msg.get("role") in ROLES:
                    cc.submit("release", msg["role"])
                elif cmd == "cc_preview" and chains.get(msg.get("fan")) and isinstance(msg.get("graphs"), list):
                    fan = msg["fan"]
                    temps = {"cpu": s["cpu"], "gpu": s["gpu"]} if s else {"cpu": None, "gpu": None}
                    for led, src_key, pal in (("case", "caseSource", cfg["palette"]),
                                              ("gpu", "gpuSource", cfg["gpuPalette"] or cfg["palette"])):
                        lv = draft_level(chains[fan], msg["graphs"], msg.get("offset"), cfg[src_key], temps, fan)
                        if lv is not None:   # the case LED first: one LED previews at a time
                            sweep = None
                            preview = (led, led_colour(cfg[src_key], lv, cfg, pal, theme_stops))
                            preview_until = time.monotonic() + PREVIEW_TTL
                            break
                elif cmd == "alert_test":   # for checking by eye: 5 s of the flash and its notifications
                    alert_test_until, status_at = time.monotonic() + 5, 0.0
                elif cmd == "sweep":
                    parsed = _parse_stops(msg.get("stops"))
                    sp = msg.get("space", "oklch")
                    led = msg.get("led", "both")
                    if parsed is not None and sp in SPACES and led in ("case", "gpu", "both"):
                        preview = None
                        sweep = {"led": led, "stops": parsed, "space": sp, "start": time.monotonic()}


if __name__ == "__main__":
    if sys.argv[1:] == ["--cc-state"]:   # JSON with one line for each header, Mode, calibration...: grep or jq
        def section(v):
            if not v or not isinstance(v, (dict, list)):
                return json.dumps(v, ensure_ascii=False)
            if isinstance(v, dict):
                lines = [f"  {json.dumps(k, ensure_ascii=False)}: {json.dumps(x, ensure_ascii=False)}" for k, x in v.items()]
                return "{\n" + ",\n".join(lines) + "\n }"
            return "[\n" + ",\n".join(f"  {json.dumps(x, ensure_ascii=False)}" for x in v) + "\n ]"
        print("{\n" + ",\n".join(f" {json.dumps(k)}: {section(v)}" for k, v in cc_state(cpu_model_name()).items()) + "\n}")
    elif sys.argv[1:]:
        sys.exit("usage: engine.py [--cc-state]   (no option: the LED engine, which the plugin's service runs)")
    else:
        main()
