import os
import shutil
import sys
import tempfile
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

    def test_gpu_led_bus_found_by_name(self):
        put(self.root, "class/i2c-dev/i2c-3/name", "AMDGPU DM i2c hw bus 0\n")
        put(self.root, "class/i2c-dev/i2c-7/name", "AMDGPU DM i2c OEM bus\n")
        self.assertEqual(engine.NitroGlow().find(), "/dev/i2c-7")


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


if __name__ == "__main__":
    unittest.main()
