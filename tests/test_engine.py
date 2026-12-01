import json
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
        path = self.write('[[profiles]]\nuid = "p_case_cpu"\nspeed_profile = [[0.0, 35], [90.0, 100]]\n'
                          '[[profiles]]\nuid = "p_case_gpu"\nspeed_profile = [[0.0, 30], [100.0, 100]]\n')
        self.assertEqual(engine.load_curves(path), (30.0, [(0.0, 30.0), (100.0, 100.0)]))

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
        many = {f"p{i}": [[i / 7, "#123456"] for i in range(8)] for i in range(20)}
        cfg, _ = engine.parse_config({"palettes": many})
        self.assertEqual(len(cfg["palettes"]), engine.MAX_PALETTES)
        self.assertLess(len(json.dumps(engine.palettes_for_status(cfg))), 4000)


class Outputs(unittest.TestCase):
    def test_each_led_gets_its_own_colour(self):
        self.assertEqual(engine.outputs((255, 0, 0), (0, 0, 255), 100, False, None), ((255, 0, 0), (0, 0, 255)))

    def test_brightness_dark_and_preview(self):
        self.assertEqual(engine.outputs((255, 0, 0), (0, 0, 255), 50, False, None), ((128, 0, 0), (0, 0, 128)))
        self.assertEqual(engine.outputs((255, 0, 0), (0, 0, 255), 100, True, ("gpu", (1, 2, 3))),
                         ((0, 0, 0), (0, 0, 0)))
        self.assertEqual(engine.outputs((255, 0, 0), (0, 0, 255), 100, False, ("gpu", (0, 255, 0))),
                         ((255, 0, 0), (0, 255, 0)))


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

    def test_restore_writes_only_what_a_power_loss_reset(self):
        regs = {0x27: 6, 0x3E: 100}
        self.dev._read = regs.get
        self.assertEqual(self.dev.restore(), [0x27])
        self.assertEqual(self.writes, [bytes((0x27, 36))])
        regs[0x27] = 36
        self.assertEqual(self.dev.restore(), [])


if __name__ == "__main__":
    unittest.main()
