import json
import http.server
import os
import shutil
import socket
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import engine  # noqa: E402

# Frame 31 of docs/usb/mystic2.pcapng: the enable report that made the board take per-LED frames.
CAPTURED_ENABLE = bytes.fromhex(
    "5201000000080000008000010000002a0000008000010000002a00000080000100000029000000800028"
    "010000002900000080002801000000290000008200780100000028000000800025000000a9000000bf00"
    "010000002800000080000100000028000000800001000000280000008000010000002800000080000100"
    "000028000000800001000000280000008000010000002800000080000100000028000000800001000000"
    "280000008000010000002a000000800000")

# Frame 6471 of docs/usb/mystic-layout-resting.pcapng: the report that left the board running its own Rainbow wave
# (checked by eye, 2026-12-04).
CAPTURED_RESTING = bytes.fromhex(
    "521a0000000800000000001a0000002a00000000001a0000002a00000000001a00000029000000000028"
    "1a000000290000000000281a000000290000008200781a0000002800000000001a000000a90000003f00"
    "1a0000002800000000001a0000002800000000001a0000002800000000001a0000002800000000001a00"
    "00002800000000001a0000002800000000001a0000002800000000001a0000002800000000001a000000"
    "2800000000001a0000002a000000000000")


def cc_config(cpu_part, gpu_part):
    """A CoolerControl config.toml shaped like the real one: CPU fan and pump on one curve, intake on the max of a CPU
    and a GPU part, the three exhaust fans on the intake minus 15 %."""
    def graph(uid, points, device, sensor):
        return (f'[[profiles]]\nuid = "{uid}"\nname = "{uid.title()}"\np_type = "Graph"\nspeed_profile = {points}\n'
                f'temp_source = {{ temp_name = "{sensor}", device_uid = "{device}" }}\n')
    headers = {"fan1": "cooler", "fan2": "cooler", "fan3": "intake", "fan4": "exhaust", "fan5": "exhaust", "fan6": "exhaust"}
    return ('[devices]\nboard = "nct6687"\ngpu = "amdgpu"\ncpu = "Test CPU"\n[device-settings.board]\n'
            + "".join(f'{fan} = {{ profile_uid = "{uid}" }}\n' for fan, uid in headers.items())
            + '[device-settings.gpu]\nfan1 = { profile_uid = "0" }\n'
            + graph("cooler", [[30.0, 40], [65.0, 100]], "cpu", "temp1")
            + graph("case_cpu", cpu_part, "cpu", "temp1") + graph("case_gpu", gpu_part, "gpu", "temp2")
            + '[[profiles]]\nuid = "intake"\nname = "Intake"\np_type = "Mix"\n'
              'member_profile_uids = ["case_cpu", "case_gpu"]\nmix_function_type = "Max"\n'
            + '[[profiles]]\nuid = "exhaust"\nname = "Exhaust"\np_type = "Overlay"\n'
              'member_profile_uids = ["intake"]\noffset_profile = [[50, -15]]\n')


def put(root, rel, text):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


class Mapping(unittest.TestCase):
    def test_level_is_clamped_to_the_curve(self):
        self.assertEqual(engine.level(30, 30), 0.0)
        self.assertEqual(engine.level(20, 30), 0.0)
        self.assertEqual(engine.level(65, 30), 0.5)
        self.assertEqual(engine.level(100, 30), 1.0)

    def test_colour_runs_blue_green_red(self):
        self.assertEqual(engine.colour(0.0), (0, 0, 255))
        self.assertEqual(engine.colour(0.5), (0, 255, 0))
        self.assertEqual(engine.colour(1.0), (255, 0, 0))
        self.assertEqual(engine.hexcolour((26, 64, 255)), "#1a40ff")

    def test_interp_follows_the_gpu_curve_and_clamps(self):
        curve = [(0.0, 30), (60.0, 30), (75.0, 40)]
        self.assertEqual(engine.interp(curve, 40), 30)
        self.assertEqual(engine.interp(curve, 67.5), 35)
        self.assertEqual(engine.interp(curve, 75), 40)
        self.assertEqual(engine.interp(curve, 90), 40)


class Packets(unittest.TestCase):
    def test_enable_packet_matches_capture(self):
        self.assertEqual(engine.enable_packet(), CAPTURED_ENABLE)

    def test_resting_packet_matches_capture(self):
        self.assertEqual(engine.resting_packet(), CAPTURED_RESTING)

    def test_resting_looks(self):
        zones = (1, 11, 21, 31, 42, 64, 74, *range(84, 184, 10))
        shift = engine.resting_packet(engine.BOARD_RESTS["color-shift"])
        self.assertEqual({shift[o] for o in (*zones, 53)}, {0x16})
        self.assertFalse(any(shift[o + 8] & 0x80 for o in zones))
        breathe = engine.resting_packet(engine.BOARD_RESTS["breathing"], (10, 20, 30))
        self.assertEqual({bytes(breathe[o + 1:o + 4]) for o in (*zones, 53)}, {bytes((10, 20, 30))})
        self.assertTrue(all(breathe[o + 8] & 0x80 for o in zones))     # the zone's own colour, not rainbow
        self.assertEqual((breathe[74], breathe[184]), (0x02, 0))

    def test_board_info_from_serial_and_firmware_replies(self):
        # The replies to 01 B0 / 01 B6 seen on the MS-7E26 ("firmware query" in mystic-layout-resting.pcapng)
        ap, ld = bytes.fromhex("015a03") + b"\xcc" * 61, bytes.fromhex("015a15") + b"\xcc" * 61
        self.assertEqual(engine.board_info("HID_UNIQ=7E2623032403\n", ap, ld), "MS-7E26 · AP/LD 0.3 / 1.5")
        self.assertEqual(engine.board_info("HID_UNIQ=7E2623032403\n", None, None), "MS-7E26")
        self.assertEqual(engine.board_info("", None, None), "")

    def test_frame_fills_all_240_slots(self):
        f = engine.frame((1, 2, 3))
        self.assertEqual(len(f), 725)
        self.assertEqual(f[:5], bytes((0x53, 0x25, 0x06, 0, 0)))
        self.assertEqual(f[5:], bytes((1, 2, 3)) * 240)


class Config(unittest.TestCase):
    def write(self, text):
        f = tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False)
        f.write(text)
        f.close()
        self.addCleanup(os.unlink, f.name)
        return f.name

    def test_floor_and_gpu_curve_come_from_the_case_parts(self):
        path = self.write(cc_config([[0.0, 35], [90.0, 100]], [[0.0, 30], [100.0, 100]]))
        self.assertEqual(engine.load_curves(path), (30.0, [(0.0, 30.0), (100.0, 100.0)]))

    def test_curves_no_header_uses_are_ignored(self):  # the p_case_* profiles stayed behind when the fans moved on
        path = self.write(cc_config([[0.0, 40], [72.0, 100]], [[40.0, 40], [72.0, 100]])
                          + '[[profiles]]\nuid = "p_case_gpu"\np_type = "Graph"\nspeed_profile = [[0.0, 30], [100.0, 100]]\n')
        self.assertEqual(engine.load_curves(path), (40.0, [(40.0, 40.0), (72.0, 100.0)]))

    def test_chains_follow_each_header_to_its_curves(self):
        with open(self.write(cc_config([[30.0, 40], [65.0, 100]], [[40.0, 40], [72.0, 100]])), "rb") as f:
            chains = engine.resolve_chains(engine.tomllib.load(f), "Test CPU")
        self.assertEqual(chains["fan1"], {"profile": "Cooler", "uid": "cooler", "shared_with": ["fan2"], "offset": None,
                                          "mix": None,
                                          "graphs": [{"source": "cpu", "points": [(30.0, 40.0), (65.0, 100.0)]}]})
        self.assertEqual(([g["source"] for g in chains["fan3"]["graphs"]], chains["fan4"]["mix"]), (["cpu", "gpu"], "Max"))
        self.assertEqual((chains["fan4"]["offset"], chains["fan4"]["shared_with"], chains["fan4"]["graphs"]),
                         ([(50.0, -15.0)], ["fan5", "fan6"], chains["fan3"]["graphs"]))
        self.assertNotIn("fan7", chains)

    def chains(self):
        with open(self.write(cc_config([[40.0, 40], [72.0, 100]], [[40.0, 40], [72.0, 100]])), "rb") as f:
            return engine.resolve_chains(engine.tomllib.load(f), "Test CPU")

    def test_target_is_the_max_of_the_parts_then_the_offset(self):
        chains = self.chains()
        duties = [engine.chain_duty(chains[f"fan{i}"], {"cpu": 56.0, "gpu": 40.0}) for i in (1, 3, 4)]
        self.assertEqual([round(d, 1) for d in duties], [84.6, 70.0, 55.0])
        self.assertIsNone(engine.chain_duty(chains["fan3"], {"cpu": 56.0, "gpu": None}))  # one part unreadable

    def test_a_fan_lags_only_after_ten_seconds_off_target(self):
        chains, counts = self.chains(), {}
        fans = [{"label": f"F{i}", "rpm": 900, "duty": 40} for i in range(1, 7)]
        for _ in range(9):
            out = engine.fan_status(fans, chains, {"cpu": 56.0, "gpu": 40.0}, counts)
        self.assertEqual(out[2], dict(fans[2], channel="fan3", profile="Intake", target=70, lagging=False, shared_with=[],
                                      graphs=chains["fan3"]["graphs"], offset=None))
        out = engine.fan_status(fans, chains, {"cpu": 56.0, "gpu": 40.0}, counts)
        self.assertEqual([f["lagging"] for f in out], [True, True, True, True, True, True])
        self.assertEqual(out[3]["shared_with"], ["F5", "F6"])
        out = engine.fan_status(fans, chains, {"cpu": 30.0, "gpu": 30.0}, counts)  # on target clears at once
        self.assertEqual([f["lagging"] for f in out], [False, False, False, True, True, True])  # exhaust asks for 25

    def test_bad_or_missing_config_gives_none(self):
        self.assertIsNone(engine.load_curves("/nonexistent/config.toml"))
        self.assertIsNone(engine.load_curves(self.write("not = [toml")))
        self.assertIsNone(engine.load_curves(self.write('[[profiles]]\nuid = "p_case_cpu"\n')))
        self.assertIsNone(engine.load_curves(self.write(
            '[[profiles]]\nuid = "p_case_cpu"\nspeed_profile = [[0.0, 100]]\n'
            '[[profiles]]\nuid = "p_case_gpu"\nspeed_profile = [[0.0, 100]]\n')))


class Discovery(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        engine.SYS, engine.DEV = self.root, "/dev"
        self.addCleanup(setattr, engine, "SYS", "/sys")

    def test_sensors_find_hwmon_by_name(self):
        put(self.root, "class/hwmon/hwmon7/name", "k10temp\n")
        put(self.root, "class/hwmon/hwmon7/temp1_input", "61500\n")
        put(self.root, "class/hwmon/hwmon2/name", "amdgpu\n")
        put(self.root, "class/hwmon/hwmon2/temp2_input", "55000\n")
        put(self.root, "class/hwmon/hwmon4/name", "nct6687\n")
        for i in range(1, 7):
            put(self.root, f"class/hwmon/hwmon4/pwm{i}", "128\n")
            put(self.root, f"class/hwmon/hwmon4/fan{i}_input", f"{900 + i}\n")
        put(self.root, "class/hwmon/hwmon4/fan3_label", "System Fan #1\n")
        s = engine.sensors()
        self.assertEqual((s["cpu"], s["gpu"], s["intake_pwm"]), (61.5, 55.0, 128))
        self.assertEqual(s["fans"][2], {"label": "System Fan #1", "rpm": 903, "duty": 50})
        self.assertEqual(s["fans"][0]["label"], "Fan 1")

    def test_missing_hwmon_reads_as_none(self):
        s = engine.sensors()
        self.assertEqual((s["cpu"], s["gpu"], s["intake_pwm"], s["fans"]), (None, None, None, []))

    def test_gpu_fan_is_read_beside_the_board_fans(self):
        self.assertIsNone(engine.sensors()["gpu_fan"])
        put(self.root, "class/hwmon/hwmon2/name", "amdgpu\n")
        put(self.root, "class/hwmon/hwmon2/fan1_input", "1054\n")
        put(self.root, "class/hwmon/hwmon2/pwm1", "63\n")
        self.assertEqual(engine.sensors()["gpu_fan"], {"label": "GPU Fan", "rpm": 1054, "duty": 25})

    def test_board_found_by_usb_id_and_its_usb_node(self):
        usb = "devices/pci0000:00/usb6/6-6"
        put(self.root, f"{usb}/busnum", "6\n")
        put(self.root, f"{usb}/devnum", "5\n")
        put(self.root, f"{usb}/6-6:1.0/0003:0DB0:0076.0001/uevent", "HID_ID=0003:00000DB0:00000076\n")
        put(self.root, "class/hidraw/hidraw1/device/uevent", "HID_ID=0003:0000046D:0000C52B\n")
        os.makedirs(os.path.join(self.root, "class/hidraw/hidraw0"))
        os.symlink(os.path.join(self.root, usb, "6-6:1.0/0003:0DB0:0076.0001"),
                   os.path.join(self.root, "class/hidraw/hidraw0/device"))
        board = engine.MysticLight()
        found = board.find()
        self.assertEqual(os.path.basename(found), "hidraw0")
        self.assertEqual(engine.usb_device(found), "/dev/bus/usb/006/005")

    def bus(self, n, name, subsystem=None):
        """/sys/class/i2c-dev/i2c-N like the kernel's: device -> the adapter under its PCI device."""
        put(self.root, f"class/i2c-dev/i2c-{n}/name", name + "\n")
        if subsystem:
            pci = f"devices/gpu{n}"
            put(self.root, f"{pci}/subsystem_vendor", subsystem[0] + "\n")
            put(self.root, f"{pci}/subsystem_device", subsystem[1] + "\n")
            os.makedirs(os.path.join(self.root, pci, f"i2c-{n}"))
            os.symlink(os.path.join(self.root, pci, f"i2c-{n}"), os.path.join(self.root, f"class/i2c-dev/i2c-{n}/device"))

    def test_gpu_led_bus_found_by_name_and_card(self):
        self.bus(3, "AMDGPU DM i2c hw bus 0", ("0x1da2", "0xd475"))
        self.bus(10, "AMDGPU DM i2c OEM bus", ("0x1da2", "0xd475"))
        self.assertEqual(engine.NitroGlow().find(), "/dev/i2c-10")

    def test_another_cards_oem_bus_is_ignored(self):
        self.bus(4, "AMDGPU DM i2c OEM bus", ("0x1da2", "0xe471"))
        self.bus(5, "AMDGPU DM i2c OEM bus")
        self.assertIsNone(engine.NitroGlow().find())

    def test_cpu_load_and_gpu_busy(self):
        put(self.root, "class/hwmon/hwmon2/name", "amdgpu\n")
        put(self.root, "class/hwmon/hwmon2/device/gpu_busy_percent", "37\n")
        engine.PROC = os.path.join(self.root, "proc")
        self.addCleanup(setattr, engine, "PROC", "/proc")
        put(self.root, "proc/stat", "cpu  100 0 100 700 100 0 0 0 0 0\ncpu0 1 2 3 4 5\n")
        s = engine.sensors()
        self.assertEqual((s["gpu_load"], s["cpu_stat"]), (37, (800, 1000)))
        self.assertAlmostEqual(engine.cpu_load(s["cpu_stat"], (900, 1300)), 200 / 3)
        self.assertIsNone(engine.cpu_load(None, (900, 1300)))


class Sources(unittest.TestCase):
    S = {"intake_pwm": 255, "gpu": 70.0, "cpu": 65.0, "cpu_load": 25.0, "gpu_load": None}

    def test_each_source_maps_to_a_level(self):
        curve = [(0.0, 30), (60.0, 30), (80.0, 65)]
        level = lambda src: engine.source_level(src, self.S, 30, curve)  # noqa: E731
        self.assertEqual(level("fans"), 1.0)
        self.assertEqual(level("gpu-curve"), 0.25)
        self.assertEqual(level("cpu-temp"), 0.5)
        self.assertEqual(level("gpu-temp"), 0.5)
        self.assertEqual(level("cpu-load"), 0.25)
        self.assertIsNone(level("gpu-load"))

    def test_ranges_hottest_busiest_and_off(self):
        ranges = {"cpu-temp": [60, 70], "gpu-temp": [60, 70], "cpu-load": [0, 100], "gpu-load": [0, 100]}
        level = lambda src: engine.source_level(src, self.S, 30, [], ranges)
        self.assertEqual(level("cpu-temp"), 0.5)
        self.assertEqual(level("hottest"), 1.0)          # GPU 70 °C is at the top of its range
        self.assertEqual(level("busiest"), 0.25)         # GPU load unreadable: CPU alone
        self.assertIsNone(engine.source_level("busiest", dict(self.S, cpu_load=None), 30, [], ranges))
        self.assertIsNone(level("off"))

    def test_seen_range_widens_with_each_reading(self):
        seen = engine.widen({}, self.S)
        seen = engine.widen(seen, dict(self.S, cpu=48.2, gpu=None))
        self.assertEqual(seen["cpu-temp"], [48.2, 65])
        self.assertEqual(seen["gpu-temp"], [70, 70])
        self.assertEqual(seen["cpu-load"], [25, 25])
        self.assertNotIn("gpu-load", seen)              # never readable


class Smoothing(unittest.TestCase):
    def run_for(self, x, target, seconds):
        for _ in range(round(seconds * engine.FPS)):
            x = engine.smooth(x, target, 1 / engine.FPS)
        return x

    def test_heat_shows_at_once_and_cooling_drifts(self):
        self.assertGreater(self.run_for(0.0, 1.0, 0.25), 0.95)
        self.assertGreater(self.run_for(1.0, 0.0, 0.25), 0.7)
        self.assertEqual(engine.smooth(None, 0.4, 0.1), 0.4)


class Headers(unittest.TestCase):
    CASE, GPU = [(1, 1, 1)] * 240, [(2, 2, 2)] * 240

    def test_default_routing_keeps_the_case_frame(self):
        self.assertEqual(engine.route_headers(self.CASE, self.GPU, engine.DEFAULT_CONFIG["headers"]), self.CASE)

    def test_each_header_takes_its_own_slots(self):
        out = engine.route_headers(self.CASE, self.GPU,
                                   {"JRGB1": "off", "JRGB2": "case", "JRAINBOW1": "gpu", "JRAINBOW2": "case"})
        self.assertEqual(out[0], (0, 0, 0))
        self.assertEqual(out[1], (1, 1, 1))
        self.assertEqual(out[2:42], [(2, 2, 2)] * 40)
        self.assertEqual(out[42:], [(1, 1, 1)] * 198)


class Palettes(unittest.TestCase):
    def test_stops_blend_and_clamp(self):
        stops = engine.PALETTES["ice-fire"]
        self.assertEqual(engine.palette_colour(stops, 0.25), (85, 80, 255))
        self.assertEqual(engine.palette_colour(stops, -1), (0, 160, 255))
        self.assertEqual(engine.palette_colour(stops, 2), (255, 0, 30))

    def test_paint_uses_hue_builtin_or_custom(self):
        cfg, _ = engine.parse_config({"palette": "dusk", "palettes": {"dusk": [[0, "#0000ff"], [1, "#ff0000"]]}})
        self.assertEqual(engine.paint(0.5, cfg), (128, 0, 128))
        self.assertEqual(engine.paint(0.5, engine.parse_config({})[0]), (0, 255, 0))
        self.assertEqual(engine.paint(1, engine.parse_config({"palette": "violet"})[0]), (255, 0, 0))

    def test_oklch_hsv_and_omarchy_theme_palette(self):
        # Green -> red in HSV and OKLCH passes through bright yellow/orange rather than dim olive (128, 128, 0)
        hsv_mid = engine.blend_colour((0, 255, 0), (255, 0, 0), 0.5, "hsv")
        self.assertEqual(hsv_mid, (255, 255, 0))
        oklch_mid = engine.blend_colour((0, 255, 0), (255, 0, 0), 0.5, "oklch")
        self.assertGreater(oklch_mid[0], 180)
        self.assertGreater(oklch_mid[1], 145)
        # Custom palette dict with explicit space + live omarchy theme stops
        cfg, errors = engine.parse_config({
            "palette": "neon",
            "gpuPalette": "omarchy",
            "palettes": {"neon": {"space": "hsv", "stops": [[0, "#00ff00"], [1, "#ff0000"]]}},
        })
        self.assertEqual(errors, [])
        self.assertEqual(engine.paint(0.5, cfg), (255, 255, 0))
        theme = [(0.0, (0, 0, 255)), (0.6, (0, 255, 0)), (1.0, (255, 0, 0))]
        self.assertEqual(engine.paint(0.0, cfg, "omarchy", theme), (0, 0, 255))
        self.assertEqual(engine.paint(1.0, cfg, "omarchy", theme), (255, 0, 0))


class ConfigCommand(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(engine.parse_config({}), (engine.DEFAULT_CONFIG, []))

    def test_valid_settings_are_taken(self):
        cfg, errors = engine.parse_config({"cmd": "config", "caseSource": "cpu-temp", "gpuSource": "gpu-load",
                                           "brightness": 40, "palette": "traffic"})
        self.assertEqual(errors, [])
        self.assertEqual((cfg["caseSource"], cfg["gpuSource"], cfg["brightness"], cfg["palette"]),
                         ("cpu-temp", "gpu-load", 40, "traffic"))

    def test_bad_settings_fall_back_and_are_reported(self):
        good = [[0, "#000000"], [1, "#ffffff"]]
        cfg, errors = engine.parse_config({
            "caseSource": "nope", "brightness": "60", "palette": "bad name",
            "palettes": {"bad name": good, "thermal": good, "short": [[0, "#000000"]],
                         "unsorted": [[0, "#000000"], [0.7, "#000000"], [0.5, "#000000"], [1, "#ffffff"]],
                         "notcolour": [[0, "red"], [1, "#ffffff"]], "ok": good}})
        self.assertEqual(list(cfg["palettes"]), ["ok"])
        self.assertEqual((cfg["caseSource"], cfg["brightness"], cfg["palette"]), ("fans", 100, "hue"))
        self.assertEqual(len(errors), 8)
        self.assertEqual(engine.parse_config({"palettes": []})[1], ["palettes must be a map"])
        self.assertEqual(engine.parse_config({"brightness": True})[0]["brightness"], 100)

    def test_status_palettes_fit_the_status_line(self):
        many = {f"p{i}": {"space": "oklch", "stops": [[i / 7, "#123456"] for i in range(8)]} for i in range(20)}
        cfg, errors = engine.parse_config({"palettes": many})
        self.assertEqual(len(cfg["palettes"]), engine.MAX_PALETTES)
        self.assertTrue(any("at most" in e for e in errors))
        self.assertLess(len(json.dumps(engine.palettes_for_status(cfg), separators=(",", ":"))), 5000)

    def test_v2_settings_validation(self):
        cfg, errors = engine.parse_config({
            "gpuPalette": "violet", "effect": "wave", "nightDim": True,
            "nightBrightness": 20, "mediaDim": True, "lightsOff": True,
        })
        self.assertEqual(errors, [])
        self.assertEqual((cfg["gpuPalette"], cfg["effect"], cfg["nightDim"], cfg["nightBrightness"], cfg["mediaDim"]),
                         ("violet", "wave", True, 20, True))
        _, bad = engine.parse_config({"gpuPalette": "nope", "effect": "rainbow", "nightDim": "yes", "nightBrightness": 200})
        self.assertEqual(len(bad), 4)

    def test_lights_off_setting(self):
        cfg, errors = engine.parse_config({"lightsOff": True})
        self.assertEqual(errors, [])
        self.assertTrue(cfg["lightsOff"])
        cfg, errors = engine.parse_config({"lightsOff": "yes"})
        self.assertFalse(cfg["lightsOff"])
        self.assertEqual(errors, ["lightsOff must be a boolean"])

    def test_enabled_ranges_and_headers(self):
        cfg, errors = engine.parse_config({"enabled": False, "ranges": {"cpu-temp": [50, 80]},
                                           "headers": {"JRAINBOW1": "gpu", "JRGB2": "off"}})
        self.assertEqual(errors, [])
        self.assertFalse(cfg["enabled"])
        self.assertEqual(cfg["ranges"], dict(engine.DEFAULT_CONFIG["ranges"], **{"cpu-temp": [50, 80]}))
        self.assertEqual(cfg["headers"], dict(engine.DEFAULT_CONFIG["headers"], JRAINBOW1="gpu", JRGB2="off"))
        cfg, bad = engine.parse_config({"enabled": "no", "headers": {"JCORSAIR": "case", "JRAINBOW2": "both"},
                                        "ranges": {"cpu-temp": [80, 50], "fans": [0, 1], "gpu-load": [0, 150]}})
        self.assertEqual(len(bad), 6)
        self.assertEqual((cfg["enabled"], cfg["ranges"], cfg["headers"]),
                         (True, engine.DEFAULT_CONFIG["ranges"], engine.DEFAULT_CONFIG["headers"]))
        self.assertEqual(engine.parse_config({"ranges": 5})[1], ["ranges must be a map"])

    def test_resting_look_settings(self):
        cfg, errors = engine.parse_config({"restBoard": "breathing", "restGpu": "off"})
        self.assertEqual((cfg["restBoard"], cfg["restGpu"], errors), ("breathing", "off", []))
        cfg, errors = engine.parse_config({"restBoard": "disco", "restGpu": 4})
        self.assertEqual((cfg["restBoard"], cfg["restGpu"], len(errors)), ("rainbow-wave", "rainbow", 2))

    def test_names_that_are_not_text_fall_back(self):  # a list or map here used to stop the engine
        cfg, errors = engine.parse_config({"palette": ["x"], "gpuPalette": {}, "restBoard": [], "restGpu": {}})
        self.assertEqual((cfg["palette"], cfg["gpuPalette"], cfg["restBoard"], cfg["restGpu"], len(errors)),
                         ("hue", "", "rainbow-wave", "rainbow", 4))

    def test_refresh_curves_loads_on_first_call_and_caches_by_mtime(self):
        path = Config().write(cc_config([[0.0, 25], [90.0, 100]], [[0.0, 25], [100.0, 100]]))
        self.addCleanup(lambda: os.path.exists(path) and os.unlink(path))
        mtime, floor, curve, ok = engine.refresh_curves(object(), engine.DEFAULT_FLOOR, engine.DEFAULT_GPU_CURVE, False, path)
        self.assertTrue(ok)
        self.assertEqual(floor, 25.0)
        self.assertEqual(curve, [(0.0, 25.0), (100.0, 100.0)])
        # Unchanged mtime returns cached values even if file is gone? No, stat fails -> mtime None -> defaults
        mtime2, floor2, _, ok2 = engine.refresh_curves(mtime, floor, curve, ok, path)
        self.assertEqual((mtime2, floor2, ok2), (mtime, 25.0, True))
        os.unlink(path)
        mtime3, floor3, _, ok3 = engine.refresh_curves(mtime2, floor2, curve, ok2, path)
        self.assertEqual((mtime3, floor3, ok3), (None, engine.DEFAULT_FLOOR, False))


class EditPlan(unittest.TestCase):
    """plan_edit: what an edit to one fan's curves writes to CoolerControl."""
    def setUp(self):
        with open(Config().write(cc_config([[40.0, 40], [72.0, 100]], [[40.0, 40], [72.0, 100]])), "rb") as f:
            cfg = engine.tomllib.load(f)
        os.unlink(f.name)
        self.profiles = {p["uid"]: p for p in cfg["profiles"]}
        self.assigned = {fan: s["profile_uid"] for fan, s in cfg["device-settings"]["board"].items()}
        self.uids = iter(f"new{i}" for i in range(10))

    def plan(self, fan, graphs, offset=None):
        return engine.plan_edit(self.profiles, self.assigned, fan, graphs, offset, "Fan", lambda: next(self.uids))

    def test_a_shared_curve_is_copied_for_the_edited_fan(self):
        ops = self.plan("fan1", [[(30.0, 35), (65.0, 100)]])
        self.assertEqual([op[0] for op in ops], ["post", "assign"])
        self.assertEqual((ops[0][1]["uid"], ops[0][1]["name"], ops[0][1]["speed_profile"]),
                         ("new0", "Cooler · Fan", [[30.0, 35], [65.0, 100]]))
        self.assertEqual(ops[0][1]["temp_source"], self.profiles["cooler"]["temp_source"])
        self.assertEqual(ops[1], ("assign", "fan1", "new0"))

    def test_intake_copies_its_mix_and_the_changed_part_only(self):  # the exhaust fans reach Intake through Exhaust
        ops = self.plan("fan3", [[(40.0, 40), (72.0, 100)], [(45.0, 40), (72.0, 100)]])
        self.assertEqual([(op[0], op[1]["uid"] if op[0] != "assign" else op[2]) for op in ops],
                         [("post", "new0"), ("post", "new1"), ("assign", "new1")])
        self.assertEqual(ops[1][1]["member_profile_uids"], ["case_cpu", "new0"])  # the CPU part is shared, unchanged

    def test_an_offset_edit_copies_the_overlay_and_keeps_following_intake(self):
        ops = self.plan("fan6", [[(40.0, 40), (72.0, 100)]] * 2, [(50.0, -10.0)])
        self.assertEqual([op[0] for op in ops], ["post", "assign"])
        self.assertEqual((ops[0][1]["member_profile_uids"], ops[0][1]["offset_profile"]), (["intake"], [[50, -10]]))

    def test_a_curve_only_this_fan_uses_is_edited_in_place(self):
        self.assigned["fan2"] = "0"
        ops = self.plan("fan1", [[(30.0, 35), (70.0, 100)]])
        self.assertEqual([(op[0], op[1]["uid"]) for op in ops], [("put", "cooler")])
        self.assertEqual((ops[0][1]["temp_min"], ops[0][1]["temp_max"]), (30.0, 70.0))  # spans the points

    def test_no_change_writes_nothing(self):
        self.assertEqual(self.plan("fan1", [[(30.0, 40), (65.0, 100)]]), [])

    def test_the_plan_names_what_is_copied_and_who_keeps_the_original(self):
        path = Config().write(cc_config([[40.0, 40], [72.0, 100]], [[40.0, 40], [72.0, 100]]))
        self.addCleanup(os.unlink, path)
        labels = {f"fan{i}": f"F{i}" for i in range(1, 7)}
        same = [[(40.0, 40), (72.0, 100)]] * 2
        self.assertEqual(engine.describe_plan(path, "fan6", same, [(50.0, -10.0)], labels),
                         {"fan": "fan6", "copies": ["Exhaust"], "edits": [], "others": ["F4", "F5"], "error": ""})
        intake = engine.describe_plan(path, "fan3", [same[0], [(45.0, 40), (72.0, 100)]], None, labels)
        self.assertEqual((intake["copies"], intake["others"]), (["Case_Gpu", "Intake"], ["F4", "F5", "F6"]))
        self.assertIn("rising", engine.describe_plan(path, "fan1", [[(50.0, 40), (40.0, 100)]], None, labels)["error"])

    def test_bad_points_are_refused(self):
        for graphs in ([], [[(30.0, 40)]], [[(50.0, 40), (40.0, 100)]], [[(30.0, 40), (65.0, 120)]],
                       [[(30.0, 40), (65.0, 100)], [(30.0, 40), (65.0, 100)]]):
            with self.assertRaises(ValueError):
                self.plan("fan1", graphs)
        with self.assertRaises(ValueError):
            self.plan("fan6", [[(40.0, 40), (72.0, 100)]] * 2, [(50.0, -150.0)])


class FakeCoolerControl(http.server.BaseHTTPRequestHandler):
    """Answers like coolercontrold for the routes the engine uses, and records every request."""
    def log_message(self, *args):
        pass

    def answer(self):
        cc = self.server.cc
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or "null")
        cc.requests.append((self.command, self.path, body))
        if self.headers.get("Authorization") != "Bearer " + cc.token:
            return self.reply(401, {"error": "Invalid Credentials"})
        if self.command != "GET" and cc.read_only:
            return self.reply(403, {"error": "Insufficient scope"})
        board = "/devices/board/settings"
        if (self.command, self.path) == ("GET", "/profiles"):
            return self.reply(200, {"profiles": list(cc.profiles.values())})
        if (self.command, self.path) == ("GET", "/devices"):
            return self.reply(200, {"devices": [{"uid": "gpu", "name": "amdgpu"}, {"uid": "board", "name": "nct6687"}]})
        if (self.command, self.path) == ("GET", board):
            return self.reply(200, {"settings": [{"channel_name": f, "profile_uid": u} for f, u in cc.assigned.items()]})
        if self.path == "/profiles" and self.command in ("POST", "PUT"):
            cc.profiles[body["uid"]] = body
            return self.reply(200, None)
        if self.command == "DELETE" and self.path.startswith("/profiles/"):
            del cc.profiles[self.path.rsplit("/", 1)[1]]
            return self.reply(200, None)
        if self.command == "PUT" and self.path.startswith(board + "/"):
            fan, what = self.path[len(board) + 1:].split("/")
            cc.assigned[fan] = body["profile_uid"] if what == "profile" else f"manual {body['speed_fixed']}"
            return self.reply(200, None)
        self.reply(404, {"error": "no route"})

    do_GET = do_POST = do_PUT = do_DELETE = answer

    def reply(self, code, data):
        raw = b"" if data is None else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class CoolerControlClient(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        server = http.server.HTTPServer(("127.0.0.1", 0), FakeCoolerControl)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with open(Config().write(cc_config([[40.0, 40], [72.0, 100]], [[40.0, 40], [72.0, 100]])), "rb") as f:
            cfg = engine.tomllib.load(f)
        os.unlink(f.name)
        server.cc = self.cc = type("CC", (), {})()
        self.cc.requests, self.cc.token, self.cc.read_only = [], "cc_" + "a" * 32, False
        self.cc.profiles = {p["uid"]: p for p in cfg["profiles"]}
        self.cc.assigned = {fan: s["profile_uid"] for fan, s in cfg["device-settings"]["board"].items()}
        self.original = (json.loads(json.dumps(self.cc.profiles)), dict(self.cc.assigned))
        self.token = os.path.join(self.dir, "config", "coolercontrol-token")
        self.client = engine.CoolerControl(f"http://127.0.0.1:{server.server_port}", self.token,
                                           os.path.join(self.dir, "state"), start=False)

    def run_jobs(self):
        while not self.client.jobs.empty():
            self.client.work_one()
        return self.client.state

    def test_token_is_saved_private_then_checked(self):
        self.client.submit("set_token", self.cc.token)
        self.assertEqual(self.run_jobs()["auth"], "ok")
        self.assertEqual(os.stat(self.token).st_mode & 0o777, 0o600)
        with open(self.token) as f:
            self.assertEqual(f.read(), self.cc.token)
        self.client.submit("set_token", "not a token")
        self.assertEqual(self.run_jobs()["error"], "that is not a CoolerControl access token (cc_ and 32 hex digits)")

    def test_token_file_behind_a_symlink_is_refused(self):
        os.makedirs(os.path.dirname(self.token))
        os.symlink(os.path.join(self.dir, "elsewhere"), self.token)
        self.client.submit("set_token", self.cc.token)
        self.assertIn("symlink", self.run_jobs()["error"])
        self.assertFalse(os.path.exists(os.path.join(self.dir, "elsewhere")))

    def test_auth_states(self):
        self.client.submit("check")
        self.assertEqual(self.run_jobs()["auth"], "none")  # no token file: nothing is sent
        self.assertEqual(self.cc.requests, [])
        os.makedirs(os.path.dirname(self.token))
        with open(self.token, "w") as f:
            f.write("cc_" + "b" * 32)
        self.client.submit("check")
        self.assertEqual(self.run_jobs()["auth"], "invalid")

    def apply_then_restore(self, fan, graphs, offset=None):
        self.client.submit("set_token", self.cc.token)
        self.client.submit("apply", fan, graphs, offset, "Fan")
        state = self.run_jobs()
        self.assertEqual((state["error"], state["snapshot"]), ("", True))
        return state

    def test_apply_copies_a_shared_curve_and_restore_undoes_it_exactly(self):
        self.apply_then_restore("fan1", [[(30.0, 35), (65.0, 100)]])
        copy = self.cc.assigned["fan1"]
        self.assertEqual((self.cc.profiles[copy]["speed_profile"], self.cc.assigned["fan2"]), ([[30.0, 35], [65.0, 100]], "cooler"))
        self.client.submit("apply", "fan1", [[(30.0, 30), (65.0, 100)]], None, "Fan")  # the copy is fan1's own now
        self.assertEqual(self.run_jobs()["error"], "")
        self.assertEqual((self.cc.assigned["fan1"], self.cc.profiles[copy]["speed_profile"][0]), (copy, [30.0, 30]))
        self.client.submit("restore")
        self.assertEqual(self.run_jobs()["snapshot"], False)
        self.assertEqual((self.cc.profiles, self.cc.assigned), self.original)

    def test_restore_puts_an_in_place_edit_back(self):
        self.cc.assigned["fan2"] = "0"
        self.original = (self.original[0], dict(self.cc.assigned))
        self.apply_then_restore("fan1", [[(30.0, 35), (70.0, 100)]])
        self.assertEqual(self.cc.profiles["cooler"]["speed_profile"], [[30.0, 35], [70.0, 100]])
        self.client.submit("restore")
        self.run_jobs()
        self.assertEqual((self.cc.profiles, self.cc.assigned), self.original)

    def test_a_read_only_token_is_reported_and_nothing_changes(self):
        self.cc.read_only = True
        self.client.submit("set_token", self.cc.token)
        self.client.submit("apply", "fan1", [[(30.0, 35), (65.0, 100)]], None, "Fan")
        state = self.run_jobs()
        self.assertEqual((state["auth"], self.cc.profiles, self.cc.assigned), ("read-only", *self.original))

    def test_identify_runs_the_fan_flat_out_then_puts_its_curve_back(self):
        engine.IDENTIFY_SECONDS = 0
        self.addCleanup(setattr, engine, "IDENTIFY_SECONDS", 4)
        self.client.submit("set_token", self.cc.token)
        self.client.submit("identify", "fan6")
        self.assertEqual(self.run_jobs()["identify"], "")
        puts = [(p, b) for m, p, b in self.cc.requests if m == "PUT"]
        self.assertEqual(puts, [("/devices/board/settings/fan6/manual", {"speed_fixed": 100}),
                                ("/devices/board/settings/fan6/profile", {"profile_uid": "exhaust"})])

    def test_an_identify_cut_short_is_finished_on_the_next_start(self):
        os.makedirs(os.path.join(self.dir, "state"))
        with open(os.path.join(self.dir, "state", "identify.json"), "w") as f:
            json.dump({"board": "board", "fan": "fan6", "uid": "exhaust"}, f)
        self.cc.assigned["fan6"] = "manual 100"
        self.client.submit("set_token", self.cc.token)
        self.client.submit("recover")
        self.run_jobs()
        self.assertEqual(self.cc.assigned["fan6"], "exhaust")
        self.assertFalse(os.path.exists(os.path.join(self.dir, "state", "identify.json")))


class Outputs(unittest.TestCase):
    def test_each_led_gets_its_own_colour(self):
        self.assertEqual(engine.outputs((255, 0, 0), (0, 0, 255), 100, False, None), ((255, 0, 0), (0, 0, 255)))

    def test_brightness_dark_and_preview(self):
        # Case LED uses gamma=2.2 scaling; GPU keeps full RGB and uses hardware register 0x3E
        self.assertEqual(engine.outputs((255, 0, 0), (0, 0, 255), 50, False, None), ((55, 0, 0), (0, 0, 255)))
        self.assertEqual(engine.gamma_scale((255, 0, 0), 5), (1, 0, 0))  # dim non-zero channel preserved
        self.assertEqual(engine.outputs((255, 0, 0), (0, 0, 255), 100, True, ("gpu", (1, 2, 3))),
                         ((0, 0, 0), (0, 0, 0)))
        self.assertEqual(engine.outputs((255, 0, 0), (0, 0, 255), 100, False, ("gpu", (0, 255, 0))),
                         ((255, 0, 0), (0, 255, 0)))
        self.assertEqual(engine.outputs((255, 0, 0), (0, 0, 255), 100, False, ("both", (10, 20, 30))),
                         ((10, 20, 30), (10, 20, 30)))

    def test_case_effects_render_240_slots(self):
        solid = engine.render_case_slots("solid", (255, 0, 0), (0, 0, 255), 0.5, 1.0, 100, False)
        self.assertEqual(len(solid), 240)
        self.assertEqual(solid[0], (255, 0, 0))
        dual = engine.render_case_slots("dual", (255, 0, 0), (0, 0, 255), 0.5, 1.0, 100, False)
        self.assertEqual(dual[:8], [(255, 0, 0)] * 8)
        self.assertEqual(dual[8:], [(0, 0, 255)] * 232)
        wave = engine.render_case_slots("wave", (0, 255, 0), (0, 0, 255), 0.5, 0.3, 100, False)
        self.assertEqual(len(wave), 240)
        self.assertGreater(len(set(wave[:16])), 1)  # ring has varying brightness
        self.assertEqual(wave[:12], wave[12:24])     # one ring per fan of 12 LEDs
        breathe = engine.render_case_slots("breathe", (0, 0, 255), (0, 0, 255), 0.5, 0.0, 100, False)
        self.assertEqual(len(breathe), 240)
        self.assertLess(breathe[0][2], 255)
        dark = engine.render_case_slots("wave", (255, 255, 255), (255, 255, 255), 1.0, 0.5, 100, True)
        self.assertEqual(dark, [(0, 0, 0)] * 240)


class Screens(unittest.TestCase):
    def hypr(self, monitors):
        """Fake Hyprland instance answering one j/monitors request; returns the runtime dir."""
        runtime = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, runtime)
        os.makedirs(os.path.join(runtime, "hypr", "stale"))
        open(os.path.join(runtime, "hypr", "stale", ".socket.sock"), "w").close()  # not a socket: skipped
        os.makedirs(os.path.join(runtime, "hypr", "live"))
        srv = socket.socket(socket.AF_UNIX)
        srv.bind(os.path.join(runtime, "hypr", "live", ".socket.sock"))
        srv.listen(1)

        def serve():
            conn, _ = srv.accept()
            with conn:
                conn.recv(64)
                conn.sendall(json.dumps(monitors).encode())
            srv.close()
        threading.Thread(target=serve, daemon=True).start()
        return runtime

    def test_dark_only_when_every_monitor_is_off(self):
        self.assertTrue(engine.screens_off(self.hypr([{"dpmsStatus": False}, {"dpmsStatus": False}])))
        self.assertFalse(engine.screens_off(self.hypr([{"dpmsStatus": False}, {"dpmsStatus": True}])))
        self.assertFalse(engine.screens_off(self.hypr([])))

    def test_no_hyprland_keeps_lights_on(self):
        runtime = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, runtime)
        self.assertFalse(engine.screens_off(runtime))

    def test_hypr_dpms_listener_reacts_to_dpms_events(self):
        runtime = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, runtime)
        inst = os.path.join(runtime, "hypr", "live")
        os.makedirs(inst)
        state = {"monitors": [{"dpmsStatus": True}], "win": {"fullscreen": 0, "class": "Alacritty"}}

        cmd_srv = socket.socket(socket.AF_UNIX)
        cmd_srv.bind(os.path.join(inst, ".socket.sock"))
        cmd_srv.listen(8)
        self.addCleanup(cmd_srv.close)

        ev_srv = socket.socket(socket.AF_UNIX)
        ev_srv.bind(os.path.join(inst, ".socket2.sock"))
        ev_srv.listen(1)
        self.addCleanup(ev_srv.close)

        def serve_cmd():
            for _ in range(4):
                conn, _ = cmd_srv.accept()
                with conn:
                    req = conn.recv(64)
                    payload = state["monitors"] if b"monitors" in req else state["win"]
                    conn.sendall(json.dumps(payload).encode())

        ev_conn_holder = []

        def serve_ev():
            conn, _ = ev_srv.accept()
            ev_conn_holder.append(conn)

        t_cmd = threading.Thread(target=serve_cmd, daemon=True)
        t_ev = threading.Thread(target=serve_ev, daemon=True)
        t_cmd.start()
        t_ev.start()

        dpms = engine.HyprDpms(runtime)
        self.addCleanup(dpms.close)
        self.assertTrue(dpms.ensure_connected(0.0))
        self.assertIsNotNone(dpms.fileno())
        self.assertFalse(dpms.dark)
        self.assertFalse(dpms.media_fs)
        t_ev.join(timeout=1.0)
        self.assertEqual(len(ev_conn_holder), 1)
        ev_conn = ev_conn_holder[0]
        self.addCleanup(ev_conn.close)

        state["monitors"] = [{"dpmsStatus": False}]
        ev_conn.sendall(b"dpms>>DP-1,0\n")
        import select
        self.assertTrue(select.select([dpms.fileno()], [], [], 1.0)[0])
        dpms.on_readable()
        self.assertTrue(dpms.dark)

        state["win"] = {"fullscreen": 1, "class": "mpv"}
        ev_conn.sendall(b"fullscreen>>1\n")
        self.assertTrue(select.select([dpms.fileno()], [], [], 1.0)[0])
        dpms.on_readable()
        self.assertTrue(dpms.media_fs)

        ev_conn.close()
        self.assertTrue(select.select([dpms.fileno()], [], [], 1.0)[0])
        dpms.on_readable()
        self.assertIsNone(dpms.fileno())

    def test_night_light_detection(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        saved = engine.PROC
        engine.PROC = root
        self.addCleanup(setattr, engine, "PROC", saved)
        self.assertFalse(engine.night_light_active())
        put(root, "1234/comm", "hyprsunset\n")
        self.assertTrue(engine.night_light_active())

    def test_screensaver_detection(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        self.addCleanup(setattr, engine, "PROC", engine.PROC)
        engine.PROC = root
        self.assertFalse(engine.screensaver_active())
        put(root, "77/comm", "omarchy-screens\n")         # the kernel cuts comm to 15 characters
        self.assertTrue(engine.screensaver_active())


class FanStall(unittest.TestCase):
    def fans(self, rpm, duty):
        return [{"label": "CPU Fan", "rpm": rpm, "duty": duty}, {"label": "Pump Fan", "rpm": 1200, "duty": 60}]

    def test_a_driven_fan_at_0_rpm_counts_after_a_few_seconds(self):
        counts = {}
        for _ in range(engine.STALL_TICKS - 1):
            self.assertEqual(engine.stalled(self.fans(0, 60), counts, 30), [])
        self.assertEqual(engine.stalled(self.fans(0, 60), counts, 30), ["CPU Fan"])
        self.assertEqual(engine.stalled(self.fans(900, 60), counts, 30), [])

    def test_stopped_on_purpose_or_unreadable_is_not_a_stall(self):
        counts = {}
        for fans in [self.fans(0, 0), self.fans(0, 20), self.fans(None, 60)] * engine.STALL_TICKS:
            self.assertEqual(engine.stalled(fans, counts, 30), [])


class BoardWrites(unittest.TestCase):
    def setUp(self):
        self.board = engine.MysticLight()
        self.board.fd = 99
        self.sent = []
        self.board._send = self.sent.append
        self.addCleanup(setattr, engine.os, "close", engine.os.close)
        engine.os.close = lambda fd: None

    def colours(self):
        return [tuple(p[5:8]) for p in self.sent]

    def test_rest_hands_the_board_its_rainbow_until_the_next_frame(self):
        self.board.rest()
        self.assertEqual(self.sent, [engine.resting_packet()] * 2)
        self.assertIsNone(self.board.fd)
        self.board.rest()                                # already resting: nothing to send
        self.assertEqual(len(self.sent), 2)

    def test_a_new_resting_look_reopens_the_board(self):
        self.board.rest()
        self.board.open = lambda: setattr(self.board, "fd", 99)
        self.board.look = (engine.BOARD_RESTS["static"], (1, 2, 3))
        self.board.rest()
        self.assertEqual(self.sent[2:], [engine.resting_packet(0x01, (1, 2, 3))] * 2)
        self.assertIsNone(self.board.fd)

    def test_one_step_changes_wait_for_the_refresh(self):
        for rgb in ((0, 222, 199), (0, 221, 199), (0, 222, 199), (0, 220, 199)):
            self.board.show(rgb)
        self.assertEqual(self.colours(), [(0, 222, 199), (0, 220, 199)])
        self.board.show((0, 221, 199))
        self.board.sent_at -= self.board.REFRESH
        self.board.show((0, 221, 199))
        self.assertEqual(self.colours(), [(0, 222, 199), (0, 220, 199), (0, 221, 199)])


class BoardBootReset(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        put(self.root, "sys/kernel/random/boot_id", "boot-a\n")
        self.marker = os.path.join(self.root, "marker")
        self.addCleanup(setattr, engine, "PROC", engine.PROC)
        engine.PROC = self.root
        self.board = engine.MysticLight()
        self.calls, self.reset_ok = [], True
        self.board.reset = lambda: self.calls.append("reset") or self.reset_ok
        self.board.open = lambda: self.calls.append("open")

    def test_resets_once_per_boot(self):
        self.board.boot_reset(self.marker)
        self.board.boot_reset(self.marker)
        self.assertEqual(self.calls, ["reset", "open"])
        put(self.root, "sys/kernel/random/boot_id", "boot-b\n")
        self.board.boot_reset(self.marker)
        self.assertEqual(self.calls, ["reset", "open", "reset"])

    def test_failed_reset_is_retried_on_the_next_start(self):
        self.reset_ok = False
        self.board.boot_reset(self.marker)
        self.board.boot_reset(self.marker)
        self.assertEqual(self.calls, ["reset", "reset"])


class NitroGlowWrites(unittest.TestCase):
    def setUp(self):
        self.dev = engine.NitroGlow()
        self.dev.fd = 99
        self.writes = []
        self.saved = engine.os.write
        engine.os.write = lambda fd, data: self.writes.append(data)
        self.addCleanup(setattr, engine.os, "write", self.saved)

    def test_only_changed_channels_are_written(self):
        self.dev.show((0, 0, 255))
        self.dev.show((0, 0, 255))
        self.dev.show((0, 10, 255))
        self.assertEqual(self.writes, [bytes((0x1A, 0)), bytes((0x1B, 0)), bytes((0x1C, 255)),
                                       bytes((0x1B, 10))])

    def test_hardware_brightness_register_is_written_on_change(self):
        self.dev.show((0, 0, 255), brightness=40)
        self.dev.show((0, 0, 255), brightness=40)
        self.dev.show((0, 0, 255), brightness=2)  # clamped to hardware min 6
        self.assertEqual(self.writes, [bytes((0x3E, 40)), bytes((0x1A, 0)), bytes((0x1B, 0)), bytes((0x1C, 255)),
                                       bytes((0x3E, 6))])

    def test_restore_writes_only_what_a_power_loss_reset(self):
        regs = {0x27: 6, 0x3E: 100}
        self.dev._read = regs.get
        self.assertEqual(self.dev.restore(), [0x27])
        self.assertEqual(self.writes, [bytes((0x27, 36))])
        regs[0x27] = 36
        self.assertEqual(self.dev.restore(), [])

    def test_rest_runs_the_chips_own_rainbow(self):
        self.addCleanup(setattr, engine.os, "close", engine.os.close)
        engine.os.close = lambda fd: None
        self.dev.rest()
        self.assertEqual(self.writes, [bytes((0x15, 100)), bytes((0x10, 0))])
        self.assertIsNone(self.dev.fd)
        self.dev.fd = 99
        self.dev.look = "runway"
        self.dev.rest()
        self.assertEqual(self.writes[2:], [bytes((0x11, 30)), bytes((0x12, 1)), bytes((0x10, 1))])


if __name__ == "__main__":
    unittest.main()
