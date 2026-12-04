import http.client
import http.server
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from typing import ClassVar

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import engine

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
    """A CoolerControl config.toml shaped like the real one: CPU fan and pump on one curve, both intake headers on the max
    of a CPU and a GPU part, System #4 on the intake minus 15 % (as before a preset moves it onto the cooler's curve),
    and the empty header unmanaged."""
    def graph(uid, points, device, sensor):
        return (f'[[profiles]]\nuid = "{uid}"\nname = "{uid.title()}"\np_type = "Graph"\nspeed_profile = {points}\n'
                f'temp_source = {{ temp_name = "{sensor}", device_uid = "{device}" }}\n')
    headers = {"fan1": "cooler", "fan2": "cooler", "fan3": "intake", "fan4": "0", "fan5": "intake", "fan6": "exhaust"}
    return ('[devices]\nboard = "nct6687"\ngpu = "amdgpu"\ncpu = "Test CPU"\n[device-settings.board]\n'
            + "".join(f'{fan} = {{ profile_uid = "{uid}" }}\n' for fan, uid in headers.items())
            + '[device-settings.gpu]\nfan1 = { profile_uid = "0" }\n'
            + '[[profiles]]\nuid = "0"\nname = "Unmanaged"\np_type = "Default"\n'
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
    def test_hue_runs_blue_green_red(self):   # a stop palette since 2026-12-04, so the panel draws what the LEDs show
        hue = lambda x: engine.paint(x, engine.parse_config({})[0], "hue")
        self.assertEqual((hue(0.0), hue(0.5), hue(1.0)), ((0, 0, 255), (0, 255, 0), (255, 0, 0)))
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
        f = engine.frame_slots([(1, 2, 3)] * 240)
        self.assertEqual(len(f), 725)
        self.assertEqual(f[:5], bytes((0x53, 0x25, 0x06, 0, 0)))
        self.assertEqual(f[5:], bytes((1, 2, 3)) * 240)


class Config(unittest.TestCase):
    def write(self, text):
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as f:
            f.write(text)
        self.addCleanup(os.unlink, f.name)
        return f.name

    def test_one_read_gives_the_chains_and_the_roles(self):
        path = self.write(cc_config([[0.0, 35], [90.0, 100]], [[0.0, 30], [100.0, 100]]))
        chains, roles = engine.load_cc("Test CPU", path)
        self.assertEqual((engine.gpu_curve(chains), roles["intake"]["range"]), ([(0.0, 30.0), (100.0, 100.0)], [35.0, 100.0]))

    def test_curves_no_header_uses_are_ignored(self):  # the p_case_* profiles stayed behind when the fans moved on
        path = self.write(cc_config([[0.0, 40], [72.0, 100]], [[40.0, 40], [72.0, 100]])
                          + '[[profiles]]\nuid = "p_case_gpu"\np_type = "Graph"\nspeed_profile = [[0.0, 30], [100.0, 100]]\n')
        self.assertEqual(engine.gpu_curve(engine.load_cc("Test CPU", path)[0]), [(40.0, 40.0), (72.0, 100.0)])

    def test_chains_follow_each_header_to_its_curves(self):
        with open(self.write(cc_config([[30.0, 40], [65.0, 100]], [[40.0, 40], [72.0, 100]])), "rb") as f:
            chains = engine.resolve_chains(engine.tomllib.load(f), "Test CPU")
        self.assertEqual(chains["fan1"], {"profile": "Cooler", "uid": "cooler", "shared_with": ["fan2"], "offset": None,
                                          "mix": None,
                                          "graphs": [{"source": "cpu", "points": [(30.0, 40.0), (65.0, 100.0)]}]})
        self.assertEqual(([g["source"] for g in chains["fan3"]["graphs"]], chains["fan6"]["mix"]), (["cpu", "gpu"], "Max"))
        self.assertEqual((chains["fan6"]["offset"], chains["fan3"]["shared_with"], chains["fan6"]["graphs"]),
                         ([(50.0, -15.0)], ["fan5"], chains["fan3"]["graphs"]))
        self.assertNotIn("fan7", chains)

    def chains(self):
        with open(self.write(cc_config([[40.0, 40], [72.0, 100]], [[40.0, 40], [72.0, 100]])), "rb") as f:
            return engine.resolve_chains(engine.tomllib.load(f), "Test CPU")

    def test_target_is_the_max_of_the_parts_then_the_offset(self):
        chains = self.chains()
        duties = [engine.chain_duty(chains[f"fan{i}"], {"cpu": 56.0, "gpu": 40.0}) for i in (1, 3, 6)]
        self.assertEqual([round(d, 1) for d in duties], [84.6, 70.0, 55.0])
        self.assertIsNone(engine.chain_duty(chains["fan3"], {"cpu": 56.0, "gpu": None}))  # one part unreadable

    def test_a_fan_lags_only_after_ten_seconds_off_target(self):
        chains, counts = self.chains(), {}
        fans = [{"label": f"F{i}", "rpm": 900, "duty": 40} for i in range(1, 7)]
        for _ in range(9):
            out = engine.fan_status(fans, chains, {"cpu": 56.0, "gpu": 40.0}, counts)
        self.assertEqual(out[2], dict(fans[2], channel="fan3", profile="Intake", target=70, lagging=False, shared_with=["F5"],
                                      graphs=chains["fan3"]["graphs"], offset=None))
        out = engine.fan_status(fans, chains, {"cpu": 56.0, "gpu": 40.0}, counts)
        self.assertEqual([f["lagging"] for f in out], [True, True, True, True, True])
        self.assertEqual(out[3]["shared_with"], ["F3"])
        out = engine.fan_status(fans, chains, {"cpu": 30.0, "gpu": 30.0}, counts)  # on target clears at once
        self.assertEqual([f["lagging"] for f in out], [False, False, False, False, True])  # exhaust asks for 25

    def test_the_empty_header_is_no_fan_so_it_never_stalls(self):
        chains, counts = self.chains(), {}
        fans = [{"label": f"F{i}", "rpm": 0 if i == 4 else 900, "duty": 43} for i in range(1, 7)]
        for _ in range(engine.STALL_TICKS):   # the firmware drives System #2 with nothing on it
            out = engine.fan_status(fans, chains, {"cpu": 56.0, "gpu": 40.0}, {})
            stopped = engine.stalled(out, counts, engine.STALL_DUTY)
        self.assertEqual(([f["channel"] for f in out], stopped), (["fan1", "fan2", "fan3", "fan5", "fan6"], []))

    def test_a_held_fan_keeps_its_curve_and_is_not_lagging(self):
        path = self.write(cc_config([[40.0, 40], [72.0, 100]], [[40.0, 40], [72.0, 100]])
                          .replace('fan1 = { profile_uid = "cooler" }', "fan1 = { speed_fixed = 60 }"))
        chains = engine.load_cc("Test CPU", path, held={"fan1": "cooler"})[0]
        self.assertEqual(chains["fan1"]["profile"], "Cooler")
        fans, counts = [{"label": f"F{i}", "rpm": 900, "duty": 60} for i in range(1, 7)], {}
        for _ in range(engine.LAG_TICKS):
            out = engine.fan_status(fans, chains, {"cpu": 30.0, "gpu": 30.0}, counts, {"fan1": 60})
        self.assertEqual((out[0]["held"], out[0]["lagging"], out[1]["lagging"], "held" in out[1]), (60, False, True, False))

    def test_curves_leave_the_fans_and_go_out_only_when_they_change(self):
        fans = [{"label": "CPU Fan", "rpm": 900, "duty": 40, "channel": "fan1", "profile": "Cooler", "target": 41,
                 "lagging": False, "shared_with": [], "graphs": [{"points": [[40, 40]]}], "offset": None}]
        live, curves = engine.split_curves(fans)
        self.assertEqual(live, [{"label": "CPU Fan", "rpm": 900, "duty": 40, "target": 41, "lagging": False}])
        self.assertEqual(curves, {"CPU Fan": {"channel": "fan1", "profile": "Cooler", "shared_with": [],
                                              "graphs": [{"points": [[40, 40]]}], "offset": None}})
        sent = {}
        self.assertEqual(engine.only_changed({"curves": curves, "lists": engine.LISTS}, sent),
                         {"curves": curves, "lists": engine.LISTS})
        self.assertEqual(engine.only_changed({"curves": engine.split_curves(fans)[1], "lists": engine.LISTS}, sent), {})
        fans[0]["profile"] = "Cooler (Silent)"
        self.assertEqual(list(engine.only_changed({"curves": engine.split_curves(fans)[1]}, sent)), ["curves"])

    def test_a_stalled_fan_or_heat_raises_an_alert_that_flashes_red(self):
        fans = [{"label": "CPU Fan", "rpm": 0, "duty": 60}, {"label": "System Fan #2", "rpm": 700, "duty": 40}]
        stall, hot = {}, {}
        for _ in range(engine.STALL_TICKS):
            alerts = engine.alerts_now(engine.overheated({"cpu": 70.0, "gpu": 111.0}, hot, 110.0),
                                       engine.stalled(fans, stall, engine.STALL_DUTY))
        self.assertEqual(alerts, ["gpu", "fan:CPU Fan"])
        self.assertEqual(engine.alerts_now([], [], testing=True), ["test"])
        self.assertEqual([engine.alert_colour(t) for t in (100.0, 100.49, 100.5, 100.99)],
                         [(255, 0, 0), (255, 0, 0), (0, 0, 0), (0, 0, 0)])

    def test_too_hot_is_the_cpu_for_ten_seconds_or_the_gpu_at_its_limit(self):
        ticks = {}
        for _ in range(engine.CRIT_TICKS - 1):
            self.assertEqual(engine.overheated({"cpu": 96.0, "gpu": 60.0}, ticks, 110.0), [])
        self.assertEqual(engine.overheated({"cpu": 96.0, "gpu": 110.0}, ticks, 110.0), ["cpu", "gpu"])
        self.assertEqual(engine.overheated({"cpu": 94.0, "gpu": None}, ticks, 110.0), [])   # a dip starts over

    def test_bad_or_missing_config_gives_nothing(self):   # so every fan source holds its colour and health says why
        self.assertEqual(engine.load_cc("Test CPU", "/nonexistent/config.toml"), ({}, {}))
        self.assertEqual(engine.load_cc("Test CPU", self.write("not = [toml")), ({}, {}))
        self.assertEqual(engine.load_cc("Test CPU", self.write('[[profiles]]\nuid = "p_case_cpu"\n')), ({}, {}))
        self.assertIsNone(engine.source_level("gpu-curve", {"gpu": 60.0}, engine.RANGES, {}))

    def test_cc_state_reads_each_part_from_the_files(self):   # engine.py --cc-state: no token, nothing written
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        paths = [os.path.join(root, p) for p in ("config.toml", "modes.json", "calibrations.json", "state")]
        self.assertEqual(engine.cc_state("Test CPU", *paths), {"headers": {}, "presets": {}, "tuning": {}, "modes": [],
                                                             "calibrations": {}, "restore": {}, "held": {}})
        put(root, "config.toml", cc_config([[40.0, 40], [72.0, 100]], [[40.0, 40], [72.0, 100]]))
        put(root, "modes.json", json.dumps({"current_active_mode": "m1", "modes": [{"uid": "m1", "name": "Quiet", "all_device_settings": {
            "board": {"fan1": {"profile_uid": "cooler"}, "fan6": {"profile_uid": "gone"}}}}]}))
        put(root, "calibrations.json", json.dumps({"calibrations": [
            {"device_uid": "board", "channel_name": "fan3", "calibration": FAN3_CALIBRATION},
            {"device_uid": "board", "channel_name": "fan4", "calibration": dict(FAN3_CALIBRATION, curve_kind="Stepped", rpm_max=0)},
            {"device_uid": "board", "channel_name": "fan1", "calibration": None},
            {"device_uid": "gpu", "channel_name": "fan1", "calibration": FAN3_CALIBRATION}]}))
        put(root, "state/cc-snapshot.json", json.dumps({"profiles": [{"uid": "old", "name": "Old"}], "assigned": {"fan1": "old"},
                                                     "mode": "m1", "created": {"profiles": ["a", "b"], "modes": []}}))
        put(root, "state/hold.json", json.dumps({"cpu": {"duty": 60}}))
        state = engine.cc_state("Test CPU", *paths)
        self.assertEqual((state["headers"]["fan6"]["profile"], state["headers"]["fan6"]["role"]), ("Exhaust", "cpu"))
        self.assertEqual(state["presets"]["fan3"], {"role": "intake", "fans": ["fan3"], "preset": ""})
        self.assertEqual(state["tuning"]["cpu"]["profile"], "Cooler")
        self.assertEqual(state["modes"], [{"name": "Quiet", "active": True, "headers": {"fan1": "Cooler", "fan6": "gone"}}])
        self.assertEqual(state["calibrations"], {   # a Stepped one too: CoolerControl found no fan there
            "fan3": {"curve_kind": "Smooth", "rpm_max": 1951, "min_stable_duty": None, "timestamp": None},
            "fan4": {"curve_kind": "Stepped", "rpm_max": 0, "min_stable_duty": None, "timestamp": None}})
        self.assertEqual(state["restore"], {"headers": {"fan1": "Old"}, "mode": "Quiet", "taken": None,
                                            "deletes": {"profiles": 2, "modes": 0}})
        self.assertEqual(state["held"], {"cpu": {"duty": 60}})
        put(root, "modes.json", json.dumps({"modes": []}))   # the snapshot's Mode is gone: Restore skips it
        self.assertIsNone(engine.cc_state("Test CPU", *paths)["restore"]["mode"])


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
        self.assertEqual((s["cpu"], s["gpu"]), (61.5, 55.0))
        self.assertEqual(s["fans"][2], {"label": "System Fan #1", "rpm": 903, "duty": 50})
        self.assertEqual(s["fans"][0]["label"], "Fan 1")

    def test_missing_hwmon_reads_as_none(self):
        s = engine.sensors()
        self.assertEqual((s["cpu"], s["gpu"], s["fans"]), (None, None, []))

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
    S: ClassVar[dict] = {"fans": [{"duty": 100}] * 6, "gpu": 70.0, "cpu": 65.0, "cpu_load": 25.0, "gpu_load": None}

    def test_each_source_maps_to_a_level(self):
        chains = {"fan3": {"graphs": [{"source": "cpu", "points": [(0.0, 30), (90.0, 100)]},
                                      {"source": "gpu", "points": [(0.0, 30), (60.0, 30), (80.0, 65)]}], "offset": None}}
        level = lambda src: engine.source_level(src, self.S, engine.RANGES, chains)
        self.assertEqual(level("fans"), 1.0)
        self.assertEqual(level("gpu-curve"), 0.5)   # 47.5 % at 70 °C, halfway along the GPU curve's 30-65 %
        self.assertEqual(level("cpu-temp"), 0.5)
        self.assertEqual(level("gpu-temp"), 0.5)
        self.assertEqual(level("cpu-load"), 0.25)
        self.assertIsNone(level("gpu-load"))

    def test_fan_sources_reach_the_top_of_a_curve_that_stops_below_100(self):   # Silent's intake tops out at 70 %
        silent = [(50.0, 20.0), (65.0, 40.0), (78.0, 70.0)]
        chains = {"fan3": {"graphs": [{"source": "cpu", "points": silent}, {"source": "gpu", "points": silent}],
                           "offset": None}}
        s = dict(self.S, fans=[{"duty": 70}] * 6, gpu=78.0)
        self.assertEqual([round(engine.source_level(src, s, engine.RANGES, chains), 2) for src in ("fans", "gpu-curve")],
                         [1.0, 1.0])
        self.assertEqual({src: engine.fan_span(src, chains) for src in ("fans", "gpu-curve", "cpu-fans")},
                         {"fans": (20.0, 70.0), "gpu-curve": (20.0, 70.0), "cpu-fans": None})

    def test_ranges_hottest_busiest_and_off(self):
        ranges = {"cpu-temp": [60, 70], "gpu-temp": [60, 70], "cpu-load": [0, 100], "gpu-load": [0, 100]}
        level = lambda src: engine.source_level(src, self.S, ranges)
        self.assertEqual(level("cpu-temp"), 0.5)
        self.assertEqual(level("hottest"), 1.0)          # GPU 70 °C is at the top of its range
        self.assertEqual(level("busiest"), 0.25)         # GPU load unreadable: CPU alone
        self.assertIsNone(engine.source_level("busiest", dict(self.S, cpu_load=None), ranges))
        self.assertIsNone(level("off"))

    def test_seen_range_widens_with_each_reading(self):
        seen = engine.widen({}, self.S)
        seen = engine.widen(seen, dict(self.S, cpu=48.2, gpu=None))
        self.assertEqual(seen["cpu-temp"], [48.2, 65])
        self.assertEqual(seen["gpu-temp"], [70, 70])
        self.assertEqual(seen["cpu-load"], [25, 25])
        self.assertNotIn("gpu-load", seen)              # never readable


# System Fan #1's calibration from coolercontrold 5.1.1 on this machine (2026-12-04), the fields true_duty reads.
FAN3_CALIBRATION = {"curve_kind": "Smooth", "min_sustain_duty": 4, "rpm_max": 1951, "down_curve": [
    {"duty": d, "rpm": r} for d, r in ((0, 530), (2, 530), (4, 529), (6, 528), (8, 533), (10, 532), (15, 610), (20, 702),
                                       (25, 803), (30, 906), (35, 983), (40, 1076), (45, 1165), (50, 1248), (55, 1321),
                                       (60, 1410), (65, 1472), (70, 1542), (75, 1619), (80, 1687), (85, 1756), (90, 1809),
                                       (95, 1920), (100, 1948))]}


class Calibration(unittest.TestCase):
    def test_chip_duty_reads_as_coolercontrols_true_duty(self):
        # CoolerControl's /status showed 24, 29 and 31 % while the chip held 28, 32 and 34 %.
        self.assertEqual([engine.true_duty(FAN3_CALIBRATION, d) for d in (28, 32, 34)], [24, 29, 31])
        self.assertEqual([engine.true_duty(FAN3_CALIBRATION, d) for d in (0, 2, 4, 10, 100)], [0, 0, 1, 1, 100])
        self.assertEqual(engine.true_duty(FAN3_CALIBRATION, 32.16), 29)   # a pwm reading, 82 * 100 / 255
        self.assertEqual(engine.true_duty(None, 32.16), 32.16)
        self.assertIsNone(engine.true_duty(FAN3_CALIBRATION, None))

    def test_only_the_boards_smooth_calibrations_load(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        config, path = os.path.join(root, "config.toml"), os.path.join(root, "calibrations.json")
        put(root, "config.toml", '[devices]\nboard = "nct6687"\ngpu = "amdgpu"\n')
        stepped = dict(FAN3_CALIBRATION, curve_kind="Stepped")
        with open(path, "w") as f:
            json.dump({"calibrations": [{"device_uid": "board", "channel_name": "fan3", "calibration": FAN3_CALIBRATION},
                                        {"device_uid": "board", "channel_name": "fan7", "calibration": stepped},
                                        {"device_uid": "gpu", "channel_name": "fan1", "calibration": FAN3_CALIBRATION}]}, f)
        self.assertEqual(engine.load_calibrations(config, path), {"fan3": FAN3_CALIBRATION})
        self.assertEqual(engine.load_calibrations(config, os.path.join(root, "missing.json")), {})
        renamed = {k: v for k, v in FAN3_CALIBRATION.items() if k != "min_sustain_duty"}
        with open(path, "w") as f:   # a later CoolerControl renaming a field: raw duty, not a crash per tick
            json.dump({"calibrations": [{"device_uid": "board", "channel_name": "fan3", "calibration": renamed}]}, f)
        self.assertEqual(engine.load_calibrations(config, path), {})
        put(root, "config.toml", '[devices]\ngpu = "amdgpu"\n')
        self.assertEqual(engine.load_calibrations(config, path), {})   # no board, nothing to match

    def test_sensors_and_the_fans_source_use_the_curves_scale(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        engine.SYS = root
        self.addCleanup(setattr, engine, "SYS", "/sys")
        put(root, "class/hwmon/hwmon4/name", "nct6687\n")
        for i in range(1, 7):
            put(root, f"class/hwmon/hwmon4/pwm{i}", "82\n")
        s = engine.sensors({"fan3": FAN3_CALIBRATION})
        self.assertEqual([f["duty"] for f in s["fans"]], [32, 32, 29, 32, 32, 32])
        chains = {"fan3": {"graphs": [{"source": "cpu", "points": [(40.0, 19.0), (80.0, 39.0)]}], "offset": None}}
        self.assertEqual(engine.source_level("fans", s, engine.RANGES, chains), 0.5)


class Smoothing(unittest.TestCase):
    def run_for(self, x, target, seconds):
        for _ in range(round(seconds * engine.FPS)):
            x = engine.smooth(x, target, 1 / engine.FPS)
        return x

    def test_heat_shows_at_once_and_cooling_drifts(self):
        self.assertGreater(self.run_for(0.0, 1.0, 0.25), 0.95)
        self.assertGreater(self.run_for(1.0, 0.0, 0.25), 0.7)
        self.assertEqual(engine.smooth(None, 0.4, 0.1), 0.4)


class Manifest(unittest.TestCase):
    def test_the_settings_form_offers_what_the_engine_takes(self):   # the manifest is a copy that drifted once
        with open(os.path.join(os.path.dirname(__file__), "..", "manifest.json")) as f:
            bar = json.load(f)["barWidget"]
        options = {e["key"]: tuple(e["options"]) for e in bar["schema"] if e["type"] == "enum"}
        self.assertEqual(options, {"caseSource": engine.SOURCES, "gpuSource": engine.SOURCES, "effect": engine.EFFECTS,
                                   "restBoard": tuple(engine.BOARD_RESTS), "restGpu": tuple(engine.GPU_RESTS)})
        plain = {k: v for k, v in engine.DEFAULT_CONFIG.items() if k not in ("palettes", "ranges")}
        self.assertEqual(bar["defaults"], plain)


NIGHT = {"caseSource": "cpu-temp", "gpuSource": "off", "palette": "dusk", "gpuPalette": "", "effect": "gauge",
         "brightness": 40}

class Scenes(unittest.TestCase):

    def test_a_scene_keeps_the_six_lighting_settings(self):
        cfg, errors = engine.parse_config({"palettes": {"dusk": [[0, "#0000ff"], [1, "#ff0000"]]},
                                           "scenes": {"night": NIGHT}})
        self.assertEqual((cfg["scenes"], errors), ({"night": NIGHT}, []))
        self.assertEqual(engine.parse_config({})[0]["scenes"], {})

    def test_a_scene_with_a_bad_name_value_or_key_is_ignored(self):
        bad = {"Night": NIGHT, "x": dict(NIGHT, palette="nope"), "y": dict(NIGHT, brightness=True),
               "z": {k: v for k, v in NIGHT.items() if k != "effect"}, "w": dict(NIGHT, enabled=False)}
        cfg, errors = engine.parse_config({"palettes": {"dusk": [[0, "#0000ff"], [1, "#ff0000"]]}, "scenes": bad})
        self.assertEqual(cfg["scenes"], {})
        self.assertEqual(len(errors), 5)
        self.assertEqual(engine.parse_config({"scenes": []})[1], ["scenes must be a map"])

    def test_at_most_eight_scenes(self):
        scenes = {f"s{i}": dict(NIGHT, palette="hue") for i in range(engine.MAX_SCENES + 1)}
        cfg, errors = engine.parse_config({"scenes": scenes})
        self.assertEqual((len(cfg["scenes"]), errors), (engine.MAX_SCENES, ["at most 8 scenes allowed"]))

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
        cfg, errors = engine.parse_config({"gpuPalette": "violet", "effect": "solid", "lightsOff": True})
        self.assertEqual(errors, [])
        self.assertEqual((cfg["gpuPalette"], cfg["effect"]), ("violet", "solid"))
        _, bad = engine.parse_config({"gpuPalette": "nope", "effect": "rainbow", "brightness": 200})
        self.assertEqual(len(bad), 3)

    def test_settings_of_cut_features_fall_back(self):   # effects, sources and keys removed on 2026-12-04
        cfg, errors = engine.parse_config({"effect": "wave", "caseSource": "max-fans", "gpuSource": "exhaust-fans",
                                           "headers": {"JRAINBOW1": "gpu"}, "nightDim": True, "mediaDim": True})
        self.assertEqual((cfg["effect"], cfg["caseSource"], cfg["gpuSource"], len(errors)), ("solid", "fans", "gpu-curve", 3))
        self.assertNotIn("headers", cfg)

    def test_lights_off_setting(self):
        cfg, errors = engine.parse_config({"lightsOff": True})
        self.assertEqual(errors, [])
        self.assertTrue(cfg["lightsOff"])
        cfg, errors = engine.parse_config({"lightsOff": "yes"})
        self.assertFalse(cfg["lightsOff"])
        self.assertEqual(errors, ["lightsOff must be a boolean"])

    def test_enabled_and_ranges(self):
        cfg, errors = engine.parse_config({"enabled": False, "ranges": {"cpu-temp": [50, 80]}})
        self.assertEqual(errors, [])
        self.assertFalse(cfg["enabled"])
        self.assertEqual(cfg["ranges"], dict(engine.DEFAULT_CONFIG["ranges"], **{"cpu-temp": [50, 80]}))
        cfg, bad = engine.parse_config({"enabled": "no",
                                        "ranges": {"cpu-temp": [80, 50], "fans": [0, 1], "gpu-load": [0, 150]}})
        self.assertEqual(len(bad), 4)
        self.assertEqual((cfg["enabled"], cfg["ranges"]), (True, engine.DEFAULT_CONFIG["ranges"]))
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

    def test_intake_copies_its_mix_and_the_changed_part_only(self):  # fan5 and, through Exhaust, fan6 reach Intake too
        ops = self.plan("fan3", [[(40.0, 40), (72.0, 100)], [(45.0, 40), (72.0, 100)]])
        self.assertEqual([(op[0], op[1]["uid"] if op[0] != "assign" else op[2]) for op in ops],
                         [("post", "new0"), ("post", "new1"), ("assign", "new1")])
        self.assertEqual(ops[1][1]["member_profile_uids"], ["case_cpu", "new0"])  # the CPU part is shared, unchanged

    def test_an_offset_edit_copies_the_overlay_and_keeps_following_intake(self):
        self.assigned["fan4"] = "exhaust"   # a second fan on the overlay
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
        path = Config().write(cc_config([[40.0, 40], [72.0, 100]], [[40.0, 40], [72.0, 100]])
                              .replace('fan4 = { profile_uid = "0" }', 'fan4 = { profile_uid = "exhaust" }'))   # a second fan on the overlay
        self.addCleanup(os.unlink, path)
        labels = {f"fan{i}": f"F{i}" for i in range(1, 7)}
        same = [[(40.0, 40), (72.0, 100)]] * 2
        self.assertEqual(engine.describe_plan(path, "fan6", same, [(50.0, -10.0)], labels),
                         {"fan": "fan6", "copies": ["Exhaust"], "edits": [], "others": ["F4"], "error": ""})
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


def tuned_config():
    """cc_config with CoolerControl's functions: the cooler and both case parts on one shared function, as generated."""
    with open(Config().write(cc_config([[40.0, 40], [72.0, 100]], [[40.0, 40], [72.0, 100]])), "rb") as f:
        cfg = engine.tomllib.load(f)
    os.unlink(f.name)
    for p in cfg["profiles"]:
        p["function_uid"] = "auto" if p["p_type"] == "Graph" else "0"
    cfg["devices"]["sensors"] = "Custom Sensors"
    cfg["functions"] = [{"uid": "0", "name": "Default Function", "f_type": "Identity", "duty_minimum": 1,
                         "duty_maximum": 100, "step_size_min_decreasing": 0, "step_size_max_decreasing": 0,
                         "threshold_hopping": True, "bypass_min_at_extremes": False},
                        {"uid": "auto", "name": "Auto Fan (Performance)", "f_type": "Standard", "duty_minimum": 2,
                         "duty_maximum": 100, "step_size_min_decreasing": 0, "step_size_max_decreasing": 0,
                         "threshold_hopping": True, "bypass_min_at_extremes": False, "deviance": 1.0,
                         "only_downward": True, "response_delay": 1}]
    cfg["custom_sensors"] = []
    return cfg


class Roles(unittest.TestCase):
    """The fan roles: what range each curve spans, the LED sources that follow them, and per-role tuning."""
    def setUp(self):
        self.cfg = tuned_config()
        self.cfg["device-settings"]["board"]["fan6"]["profile_uid"] = "cooler"   # on the cooler line, as a preset puts it
        self.chains = engine.resolve_chains(self.cfg, "Test CPU")
        self.uids = iter(f"new{i}" for i in range(20))

    def test_each_role_spans_its_curve(self):
        self.assertEqual({r: engine.chain_range(self.chains[f[0]]) for r, f in engine.ROLES.items()},
                         {"cpu": (40.0, 100.0), "intake": (40.0, 100.0)})

    def test_fan_presets_read_each_group_from_its_profile_names(self):
        chains = {f: {"profile": "CPU Cooler (Balanced, Calibrated)"} for f in ("fan1", "fan2")}
        chains.update(fan6={"profile": "Case Exhaust (Balanced, Calibrated)"}, fan3={"profile": "Case Airflow (Silent)"},
                      fan5={"profile": "Case Airflow (Performance, Calibrated) · Intake"})
        self.assertEqual(engine.preset_status(chains),
                         {"cpu": {"role": "cpu", "fans": ["fan1", "fan2", "fan6"], "preset": ""},   # fan6 not on the cooler's
                          "fan3": {"role": "intake", "fans": ["fan3"], "preset": "Silent"},
                          "fan5": {"role": "intake", "fans": ["fan5"], "preset": ""}})   # a tuned copy is no preset
        chains["fan6"] = chains["fan1"]
        del chains["fan3"]   # CoolerControl's config unread: no curve
        self.assertEqual([g["preset"] for g in engine.preset_status(chains).values()], ["Balanced", "", ""])

    def test_led_sources_follow_a_role_across_its_range(self):
        duties = [70, 70, 40, 55, 55, 55]   # over cpu 40-100 % and intake 40-100 %
        s = {"fans": [{"duty": d} for d in duties], "gpu": None}
        level = lambda src: engine.source_level(src, s, engine.RANGES, self.chains)
        self.assertEqual((level("cpu-fans"), level("fans")), (0.5, 0.0))
        s["fans"][0]["duty"] = None
        self.assertEqual(level("cpu-fans"), None)

    def test_role_settings_read_the_function_and_smoothing(self):
        roles = engine.role_settings(self.cfg, "Test CPU")
        self.assertEqual(roles["cpu"]["function"], {"response_delay": 1, "deviance": 1.0, "only_downward": True,
                                                    "duty_maximum": 100, "step_size_min_decreasing": 0, "step_size_max_decreasing": 0,
                                                    "bypass_min_at_extremes": False})
        self.assertEqual((list(roles), roles["cpu"]["smoothing"], roles["intake"]["range"]), (["cpu", "intake"], 0, [40.0, 100.0]))
        self.assertNotIn("offset", roles["cpu"])   # its one reader, Pressure, went with the exhaust role

    def plan(self, role, fields, smoothing=None):
        profiles = {p["uid"]: p for p in self.cfg["profiles"]}
        assigned = {f: s["profile_uid"] for f, s in self.cfg["device-settings"]["board"].items()}
        return engine.plan_tune(profiles, {f["uid"]: f for f in self.cfg["functions"]}, {}, assigned,
                                self.cfg["devices"], engine.ROLES[role], fields, smoothing, role.title(),
                                lambda: next(self.uids))

    def test_tuning_a_shared_function_copies_it_for_the_role(self):
        ops = self.plan("cpu", {"response_delay": 4})
        self.assertEqual([(op[0], op[1]["uid"]) for op in ops], [("post_function", "new0"), ("put", "cooler")])
        self.assertEqual((ops[0][1]["response_delay"], ops[0][1]["name"]), (4, "Auto Fan (Performance) · Cpu"))
        self.assertEqual(ops[1][1]["function_uid"], "new0")   # the cooler is only the CPU fans': changed in place

    def test_tuning_intake_leaves_the_cooler_line_on_the_old_function(self):
        ops = self.plan("intake", {"only_downward": False})
        self.assertEqual([(op[0], op[1]["uid"]) for op in ops],
                         [("post_function", "new0"), ("put", "case_cpu"), ("put", "case_gpu")])   # only intake's: in place
        self.assertEqual([ops[1][1]["function_uid"], ops[2][1]["function_uid"]], ["new0", "new0"])

    def test_a_function_only_the_role_uses_is_changed_in_place(self):
        self.cfg["functions"].append(dict(self.cfg["functions"][1], uid="mine", name="Mine"))
        next(p for p in self.cfg["profiles"] if p["uid"] == "cooler")["function_uid"] = "mine"
        ops = self.plan("cpu", {"deviance": 3})
        self.assertEqual([(op[0], op[1]["uid"]) for op in ops], [("put_function", "mine")])
        self.assertEqual(ops[0][1]["deviance"], 3.0)

    def test_smoothing_moves_the_curve_onto_an_ema_sensor_and_back(self):
        ops = self.plan("cpu", {}, 8)
        self.assertEqual([op[0] for op in ops], ["post_sensor", "put"])
        self.assertEqual(ops[0][1], {"id": "Auto EMA temp1 8s", "cs_type": "ExponentialMovingAvg", "metric": "Temp",
                                     "time_window_seconds": 8, "children": [], "parents": [],
                                     "sources": [{"temp_source": {"temp_name": "temp1", "device_uid": "cpu"}, "weight": 1}]})
        self.assertEqual(ops[1][1]["temp_source"], {"temp_name": "Auto EMA temp1 8s", "device_uid": "sensors"})
        self.cfg["custom_sensors"].append(ops[0][1])
        cooler = next(p for p in self.cfg["profiles"] if p["uid"] == "cooler")
        cooler["temp_source"] = ops[1][1]["temp_source"]
        self.assertEqual(engine.resolve_chains(self.cfg, "Test CPU")["fan1"]["graphs"][0]["source"], "cpu")
        self.assertEqual(engine.role_settings(self.cfg, "Test CPU")["cpu"]["smoothing"], 8)
        profiles = {p["uid"]: p for p in self.cfg["profiles"]}
        assigned = {f: s["profile_uid"] for f, s in self.cfg["device-settings"]["board"].items()}
        back = engine.plan_tune(profiles, {f["uid"]: f for f in self.cfg["functions"]},
                                {c["id"]: c for c in self.cfg["custom_sensors"]}, assigned, self.cfg["devices"],
                                engine.ROLES["cpu"], {}, 0, "Cpu", lambda: "x")
        self.assertEqual([(op[0], op[1]["temp_source"]) for op in back], [("put", {"temp_name": "temp1", "device_uid": "cpu"})])

    def test_an_offset_only_its_fan_uses_changes_in_place(self):
        profiles = {p["uid"]: p for p in self.cfg["profiles"]}
        assigned = dict({f: s["profile_uid"] for f, s in self.cfg["device-settings"]["board"].items()}, fan6="exhaust")
        ops = engine.plan_change(profiles, assigned, ["fan6"], lambda p: p, [(50, -5)], "Fan", lambda: "x")
        self.assertEqual([(op[0], op[1]["uid"], op[1]["offset_profile"]) for op in ops], [("put", "exhaust", [[50, -5]])])

    def test_a_draft_shows_on_the_leds_that_read_its_header(self):
        temps = {"cpu": 56.0, "gpu": 50.0}
        intake = self.chains["fan3"]
        same = [g["points"] for g in intake["graphs"]]
        self.assertEqual(engine.draft_level(intake, same, None, "fans", temps, "fan3"), 0.5)   # max(70 % at 56 °C CPU, 59 % at 50 °C GPU) over 40-100 %
        hotter = [same[0], [(30.0, 40), (50.0, 100)]]
        self.assertEqual(engine.draft_level(intake, hotter, None, "gpu-curve", temps, "fan3"), 1.0)
        self.assertEqual(engine.draft_level(intake, same, None, "cpu-fans", temps, "fan3"), None)
        self.assertEqual(engine.draft_level(intake, [same[0]], None, "fans", temps, "fan3"), None)   # a curve short
        # Apply gives fan5 (or fan2) its own copy, and the LED keeps reading fan3 (or fan1): no preview it won't show.
        self.assertEqual([engine.draft_level(intake, same, None, src, temps, fan)
                          for src, fan in (("fans", "fan5"), ("gpu-curve", "fan5"), ("cpu-fans", "fan2"))], [None, None, None])

    def test_each_header_is_in_one_role_and_the_empty_one_in_none(self):   # the fan list leaves a header in none out
        self.assertEqual([engine.role_of(f) for f in ("fan1", "fan2", "fan3", "fan4", "fan5", "fan6", None)],
                         ["cpu", "cpu", "intake", None, "intake", "cpu", None])   # System #4: push-pull-push with the cooler

    def test_game_mode_starts_with_a_game_and_ends_thirty_seconds_after_the_last(self):
        self.assertEqual(engine.game_job(True, False, 0, "loud"), "start")
        self.assertEqual(engine.game_job(True, False, 0, ""), None)           # no Mode chosen
        self.assertEqual(engine.game_job(True, True, 0, "loud"), None)        # on already
        self.assertEqual(engine.game_job(False, True, engine.GAME_LINGER - 1, "loud"), None)
        self.assertEqual(engine.game_job(False, True, engine.GAME_LINGER, "loud"), "end")
        self.assertEqual(engine.game_job(False, True, engine.GAME_LINGER, ""), "end")   # cleared mid-game: still back

    def test_the_modes_are_read_from_modes_json_in_one_go(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"modes": [{"uid": "m1", "name": "Quiet", "all_device_settings": {}}, "junk", {"uid": "m2", "name": "Loud"}],
                       "current_active_mode": "m2"}, f)
        self.addCleanup(os.unlink, f.name)
        self.assertEqual(engine.cc_modes(f.name), ("Loud", [{"uid": "m1", "name": "Quiet"}, {"uid": "m2", "name": "Loud"}]))
        with open(f.name, "w") as g:
            json.dump({"modes": [{"uid": "m1", "name": "Quiet"}], "current_active_mode": None}, g)
        self.assertEqual(engine.cc_modes(f.name), ("", [{"uid": "m1", "name": "Quiet"}]))
        self.assertEqual(engine.cc_modes(f.name + ".missing"), ("", []))

    def test_bad_tuning_is_refused(self):
        for fields in ({"response_delay": -1}, {"deviance": 50}, {"duty_maximum": 0}, {"colour": 1}, {"only_downward": 2}):
            with self.assertRaises(ValueError):
                self.plan("cpu", fields)
        with self.assertRaises(ValueError):
            self.plan("cpu", {}, 400)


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
        for path, key, store in (("/functions", "uid", cc.functions), ("/custom-sensors", "id", cc.sensors)):
            if self.path == path and self.command == "GET":
                return self.reply(200, {path[1:].replace("-", "_"): list(store.values())})
            if self.path == path and self.command in ("POST", "PUT"):
                store[body[key]] = body
                return self.reply(200, None)
            if self.command == "DELETE" and self.path.startswith(path + "/"):
                del store[urllib.parse.unquote(self.path[len(path) + 1:])]
                return self.reply(200, None)
        if (self.command, self.path) == ("POST", "/profiles/generate"):   # a list: one proposal per run, in order
            return self.reply(200, cc.proposal.pop(0) if isinstance(cc.proposal, list) else cc.proposal)
        if (self.command, self.path) == ("GET", "/modes"):
            return self.reply(200, {"modes": cc.modes})
        if (self.command, self.path) == ("GET", "/modes-active"):
            return self.reply(200, {"current_mode_uid": cc.active, "previous_mode_uid": None})
        if (self.command, self.path) == ("POST", "/modes"):   # from the current settings, and made active
            cc.modes.append({"uid": f"mode{len(cc.modes)}", "name": body["name"], "settings": dict(cc.assigned)})
            cc.active = cc.modes[-1]["uid"]
            return self.reply(200, {"uid": cc.active, "name": body["name"], "device_settings": []})
        if self.path.startswith("/modes"):
            mode = next((m for m in cc.modes if m["uid"] == self.path.split("/")[2]), None)
            if mode and self.command == "POST" and self.path.startswith("/modes-active/"):
                cc.assigned.update(mode["settings"])
                cc.active = mode["uid"]   # after the headers it set
                return self.reply(200, None)
            if mode and self.command == "PUT" and self.path.endswith("/settings"):
                mode["settings"] = dict(cc.assigned)
                cc.active = mode["uid"]   # and makes it the active Mode again
                return self.reply(200, None)
            if mode and self.command == "DELETE":
                cc.modes.remove(mode)
                cc.active = None if cc.active == mode["uid"] else cc.active
                return self.reply(200, None)
        if (self.command, self.path) == ("GET", "/profiles"):
            return self.reply(200, {"profiles": list(cc.profiles.values())})
        if (self.command, self.path) == ("GET", "/devices"):
            return self.reply(200, {"devices": [{"uid": "gpu", "name": "amdgpu", "type": "GPU"},
                                                {"uid": "board", "name": "nct6687", "type": "Hwmon"},
                                                {"uid": "cpu", "name": "Test CPU", "type": "CPU"},
                                                {"uid": "sensors", "name": "Custom Sensors", "type": "CustomSensors"}]})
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
            cc.active = None   # coolercontrold clears the active Mode when a header changes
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
        cfg = tuned_config()
        server.cc = self.cc = type("CC", (), {})()
        self.cc.requests, self.cc.token, self.cc.read_only = [], "cc_" + "a" * 32, False
        self.cc.profiles = {p["uid"]: p for p in cfg["profiles"]}
        self.cc.assigned = {fan: s["profile_uid"] for fan, s in cfg["device-settings"]["board"].items()}
        self.cc.functions = {f["uid"]: f for f in cfg["functions"]}
        self.cc.sensors, self.cc.modes, self.cc.active, self.cc.proposal = {}, [], None, None
        self.original = (json.loads(json.dumps(self.cc.profiles)), dict(self.cc.assigned))
        self.token = os.path.join(self.dir, "config", "coolercontrol-token")
        self.client = engine.CoolerControl(f"http://127.0.0.1:{server.server_port}", self.token,
                                           os.path.join(self.dir, "state"), start=False)

    def run_jobs(self):
        """Runs the queued jobs. A job error that a later job hides fails the test; the last job's stays in the state."""
        errors = []
        while not self.client.jobs.empty():
            self.client.work_one()
            errors.append(self.client.state["error"])
        self.assertEqual([e for e in errors[:-1] if e], [], "a job failed, and a later job hid its error")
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

    def test_an_unexpected_error_is_reported_and_the_worker_goes_on(self):
        def surprise(error):
            def job():
                raise error
            return job
        self.client._check = surprise(StopIteration())
        self.client._recover = surprise(http.client.IncompleteRead(b""))
        self.client.submit("check")
        self.assertEqual(self.run_jobs()["error"], "StopIteration")
        self.client.submit("recover")
        self.assertIn("IncompleteRead", self.run_jobs()["error"])
        self.client.submit("identify", "fan9")   # the next job still runs
        self.assertEqual(self.run_jobs()["error"], "unknown fan header")

    def test_identify_gives_back_the_active_mode(self):
        engine.IDENTIFY_SECONDS = 0
        self.addCleanup(setattr, engine, "IDENTIFY_SECONDS", 4)
        self.cc.modes, self.cc.active = [{"uid": "m", "name": "Thermal RGB · Test", "settings": dict(self.cc.assigned)}], "m"
        self.client.submit("set_token", self.cc.token)
        self.client.submit("identify", "fan6")
        self.assertEqual(self.run_jobs()["error"], "")
        self.assertEqual((self.cc.active, self.cc.assigned["fan6"]), ("m", "exhaust"))
        self.assertEqual([(m, p) for m, p, b in self.cc.requests if m != "GET"][-1], ("POST", "/modes-active/m"))

    def test_a_failed_recovery_keeps_its_file_for_the_next_try(self):
        os.makedirs(os.path.join(self.dir, "state"))
        path = os.path.join(self.dir, "state", "identify.json")
        with open(path, "w") as f:
            json.dump({"board": "board", "fan": "fan6", "uid": "exhaust", "mode": None}, f)
        self.cc.assigned["fan6"], self.cc.read_only = "manual 100", True
        self.client.submit("set_token", self.cc.token)
        self.client.submit("recover")
        self.assertIn("403", self.run_jobs()["error"])
        self.assertTrue(os.path.exists(path))
        self.cc.read_only = False
        self.client.submit("recover")
        self.run_jobs()
        self.assertEqual(self.cc.assigned["fan6"], "exhaust")
        self.assertFalse(os.path.exists(path))

    def test_a_pending_hand_back_runs_before_another_identify(self):   # its record used to be written over
        engine.IDENTIFY_SECONDS = 0
        self.addCleanup(setattr, engine, "IDENTIFY_SECONDS", 4)
        os.makedirs(os.path.join(self.dir, "state"))
        path = os.path.join(self.dir, "state", "identify.json")
        with open(path, "w") as f:
            json.dump({"board": "board", "fan": "fan6", "uid": "exhaust", "mode": None}, f)
        self.cc.assigned["fan6"], self.cc.read_only = "manual 100", True
        self.client.submit("set_token", self.cc.token)
        self.client.submit("identify", "fan5")   # CoolerControl still refuses: nothing else runs, the record stays
        self.assertIn("403", self.run_jobs()["error"])
        self.assertEqual((self.cc.assigned["fan6"], self.cc.assigned["fan5"], os.path.exists(path)),
                         ("manual 100", "intake", True))
        self.cc.read_only, self.cc.requests = False, []
        self.client.submit("identify", "fan5")
        self.assertEqual(self.run_jobs()["error"], "")
        self.assertEqual((self.cc.assigned["fan6"], self.cc.assigned["fan5"], os.path.exists(path)),
                         ("exhaust", "intake", False))
        puts = [p for m, p, b in self.cc.requests if m == "PUT"]
        self.assertEqual(puts, ["/devices/board/settings/fan6/profile", "/devices/board/settings/fan5/manual",
                                "/devices/board/settings/fan5/profile"])

    def test_a_hand_back_whose_curve_was_deleted_lets_go(self):   # else it would hold up every write for good
        engine.IDENTIFY_SECONDS = 0
        self.addCleanup(setattr, engine, "IDENTIFY_SECONDS", 4)
        os.makedirs(os.path.join(self.dir, "state"))
        path = os.path.join(self.dir, "state", "identify.json")
        with open(path, "w") as f:
            json.dump({"board": "board", "fan": "fan6", "uid": "deleted", "mode": None}, f)
        self.cc.assigned["fan6"] = "manual 100"
        self.client.submit("set_token", self.cc.token)
        self.client.submit("identify", "fan5")
        self.assertIn("fan6 stays flat out", self.run_jobs()["error"])
        self.assertEqual((self.cc.assigned["fan6"], self.cc.assigned["fan5"], os.path.exists(path)),
                         ("manual 100", "intake", False))
        self.client.submit("identify", "fan5")   # the next write runs
        self.assertEqual(self.run_jobs()["error"], "")
        self.assertIn(("PUT", "/devices/board/settings/fan5/manual"), [(m, p) for m, p, b in self.cc.requests])


class CoolerControlRoles(unittest.TestCase):
    """Presets, per-role tuning and holding a fixed speed, all undone by one Restore."""
    run_jobs = CoolerControlClient.run_jobs
    def everything(self):
        return json.loads(json.dumps((self.cc.profiles, self.cc.assigned, self.cc.functions, self.cc.sensors, self.cc.modes)))

    def setUp(self):
        CoolerControlClient.setUp(self)
        self.before = self.everything()
        self.client.submit("set_token", self.cc.token)
        self.run_jobs()

    def silent_cpu(self):   # CoolerControl's run for the cooler line on Silent
        return {"custom_sensors": [{"id": "Auto EMA temp1 8s", "cs_type": "ExponentialMovingAvg", "time_window_seconds": 8,
                                    "sources": [{"temp_source": {"temp_name": "temp1", "device_uid": "cpu"}, "weight": 1}]}],
                "functions": [{"uid": "f1", "name": "Auto Fan (Silent)", "f_type": "Identity"}],
                "profiles": [{"uid": "p1", "name": "CPU Cooler (Silent)", "p_type": "Graph", "function_uid": "f1",
                              "speed_profile": [[45.0, 20], [85.0, 100]],
                              "temp_source": {"temp_name": "Auto EMA temp1 8s", "device_uid": "sensors"}}],
                "assignments": [{"device_uid": "board", "channel_name": f, "profile_uid": "p1"} for f in ("fan1", "fan2", "fan6")]}

    @staticmethod
    def run_of(*pairs):   # a run whose profiles exist already: CoolerControl reuses them by name
        return {"custom_sensors": [], "functions": [], "profiles": [],
                "assignments": [{"device_uid": "board", "channel_name": f, "profile_uid": u} for f, u in pairs]}

    def test_a_preset_is_generated_kept_as_a_mode_and_restore_removes_it(self):
        self.cc.proposal = [self.silent_cpu(), self.run_of(("fan3", "intake"), ("fan5", "intake"))]
        self.client.submit("preset", {"cpu": "Silent", "fan3": "Performance", "fan5": "Performance"})
        state = self.run_jobs()
        self.assertEqual((state["error"], state["mode"]), ("", "Thermal RGB · CPU Silent · Intake Performance"))
        temps = {"cpu": {"temp_name": "temp1", "device_uid": "cpu"}, "gpu": {"temp_name": "temp2", "device_uid": "gpu"}}
        self.assertEqual([b for m, p, b in self.cc.requests if p == "/profiles/generate"], [   # one run per preset in use
            {"assignments": [{"device_uid": "board", "channel_name": f, "kind": "CpuCooler"} for f in ("fan1", "fan2", "fan6")],
             "key_temps": temps, "global_preset": "Silent"},
            {"assignments": [{"device_uid": "board", "channel_name": f, "kind": "CaseIntake"} for f in ("fan3", "fan5")],
             "key_temps": temps, "global_preset": "Performance"}])
        self.assertEqual((self.cc.assigned["fan1"], self.cc.assigned["fan6"], self.cc.assigned["fan3"], list(self.cc.sensors),
                          self.cc.active), ("p1", "p1", "intake", ["Auto EMA temp1 8s"], "mode0"))
        puts = [p for m, p, b in self.cc.requests if m == "PUT" and p.startswith("/devices/")]
        self.assertEqual(puts, [f"/devices/board/settings/{f}/profile" for f in ("fan1", "fan2", "fan6")])   # intake already ran it
        self.cc.proposal = self.run_of(*[(f, "cooler") for f in ("fan1", "fan2", "fan6")], ("fan3", "intake"), ("fan5", "intake"))
        self.client.submit("preset", {"cpu": "Performance", "fan3": "Performance", "fan5": "Performance"})
        self.assertEqual(self.run_jobs()["mode"], "Thermal RGB · CPU Performance · Intake Performance")
        self.assertEqual((self.cc.assigned["fan1"], self.cc.assigned["fan6"]), ("cooler", "cooler"))
        generated = len([p for m, p, b in self.cc.requests if p == "/profiles/generate"])
        self.assertEqual(generated, 3)   # one preset in use: one run
        self.client.submit("preset", {"cpu": "Silent", "fan3": "Performance", "fan5": "Performance"})   # made before: switched to
        self.run_jobs()
        self.assertEqual((self.cc.assigned["fan1"], self.cc.active), ("p1", "mode0"))
        self.assertEqual(len([p for m, p, b in self.cc.requests if p == "/profiles/generate"]), generated)
        self.client.submit("restore")
        self.assertEqual(self.run_jobs()["snapshot"], False)
        self.assertEqual(self.everything(), self.before)

    def test_each_intake_header_takes_its_own_preset(self):
        self.cc.proposal = [self.run_of(("fan3", "intake")), self.run_of(*[(f, "cooler") for f in ("fan1", "fan2", "fan6")]),
                            self.run_of(("fan5", "cooler"))]
        self.client.submit("preset", {"cpu": "Balanced", "fan3": "Silent", "fan5": "Performance"})
        state = self.run_jobs()
        self.assertEqual((state["error"], state["mode"]), ("", "Thermal RGB · CPU Balanced · Intake Silent / Performance"))
        runs = [(b["global_preset"], [a["channel_name"] for a in b["assignments"]])
                for m, p, b in self.cc.requests if p == "/profiles/generate"]
        self.assertEqual(runs, [("Silent", ["fan3"]), ("Balanced", ["fan1", "fan2", "fan6"]), ("Performance", ["fan5"])])
        self.assertEqual([self.cc.assigned[f] for f in ("fan4", "fan5", "fan6")], ["0", "cooler", "cooler"])   # never fan4

    def test_unknown_preset_names_and_missing_fans_are_refused(self):
        self.client.submit("preset", {"cpu": "Loud", "fan3": "Silent", "fan5": "Silent"})
        self.assertIn("Silent, Balanced or Performance", self.run_jobs()["error"])
        self.client.submit("preset", {"cpu": "Silent"})
        self.assertIn("Silent, Balanced or Performance", self.run_jobs()["error"])
        self.assertEqual([p for m, p, b in self.cc.requests if m != "GET"], [])

    def test_tuning_a_role_and_restore(self):
        self.client.submit("tune", "cpu", {"response_delay": 4}, 8)
        self.assertEqual(self.run_jobs()["error"], "")
        cooler = self.cc.profiles["cooler"]
        self.assertEqual((self.cc.functions[cooler["function_uid"]]["response_delay"], cooler["temp_source"]["temp_name"]),
                         (4, "Auto EMA temp1 8s"))
        self.assertEqual(self.cc.functions["auto"]["response_delay"], 1)   # the case curves keep theirs
        self.client.submit("restore")
        self.run_jobs()
        self.assertEqual(self.everything(), self.before)

    def test_a_hold_pins_a_role_until_released(self):
        self.client.submit("hold", "intake", 60)
        state = self.run_jobs()
        self.assertEqual((state["hold"], self.cc.assigned["fan4"], self.cc.assigned["fan3"], self.cc.assigned["fan5"]),
                         ({"intake": 60}, "0", "manual 60", "manual 60"))
        self.assertEqual(engine.CoolerControl(self.client.api, self.token, os.path.join(self.dir, "state"),
                                              start=False).state["hold"], {"intake": 60})   # kept across restarts
        self.client.submit("apply", "fan1", [[(30.0, 35), (65.0, 100)]], None, "Fan")
        self.assertIn("release", self.run_jobs()["error"])
        self.client.submit("release", "intake")
        state = self.run_jobs()
        self.assertEqual((state["hold"], self.cc.assigned["fan3"], self.cc.assigned["fan5"]), ({}, "intake", "intake"))
        self.client.submit("hold", "cpu", 10)
        self.assertIn("20-100", self.run_jobs()["error"])
        self.client.submit("hold", "exhaust", 60)   # no such role any more: System #4 is on the cooler line
        self.assertIn("unknown fan role", self.run_jobs()["error"])

    def test_holds_keep_the_mode_until_the_last_release(self):
        self.cc.modes, self.cc.active = [{"uid": "m", "name": "Thermal RGB · Test", "settings": dict(self.cc.assigned)}], "m"
        self.client.submit("hold", "intake", 60)
        self.client.submit("hold", "cpu", 50)   # the first hold cleared the Mode: the second keeps the first one's
        self.client.submit("release", "intake")
        self.assertEqual(self.run_jobs()["error"], "")
        self.assertEqual((self.cc.active, self.cc.assigned["fan1"], self.cc.assigned["fan6"]), (None, "manual 50", "manual 50"))
        self.client.submit("release", "cpu")
        self.run_jobs()
        self.assertEqual((self.cc.active, self.cc.assigned["fan1"], self.cc.assigned["fan3"], self.cc.assigned["fan6"]),
                         ("m", "cooler", "intake", "exhaust"))

    def modes(self):
        quiet = dict(self.cc.assigned)
        loud = dict(quiet, fan1="manual 100")
        self.cc.modes = [{"uid": "quiet", "name": "Quiet", "settings": quiet}, {"uid": "loud", "name": "Loud", "settings": loud}]
        self.cc.active = "quiet"

    def test_a_game_switches_to_the_game_mode_and_back(self):
        self.modes()
        self.client.submit("game_start", "loud")
        self.client.submit("game_start", "loud")   # another game window: already on
        self.assertEqual((self.run_jobs()["error"], self.cc.active, self.cc.assigned["fan1"]), ("", "loud", "manual 100"))
        self.client.submit("game_end")
        self.run_jobs()
        self.assertEqual((self.cc.active, self.cc.assigned["fan1"]), ("quiet", "cooler"))
        self.assertFalse(os.path.exists(self.client.game_path))

    def test_a_mode_picked_during_a_game_stays_after_it(self):
        self.modes()
        self.cc.modes.append({"uid": "mine", "name": "Mine", "settings": dict(self.cc.assigned, fan3="manual 70")})
        self.client.submit("game_start", "loud")
        self.run_jobs()
        self.cc.active = "mine"   # picked in CoolerControl while the game runs
        self.client.submit("game_end")
        self.run_jobs()
        self.assertEqual((self.cc.active, os.path.exists(self.client.game_path)), ("mine", False))

    def test_a_game_started_with_no_active_mode_puts_the_headers_back(self):
        self.modes()
        self.cc.active, self.cc.assigned["fan3"] = None, "exhaust"   # set in CoolerControl's UI: no Mode active
        before = dict(self.cc.assigned)
        self.client.submit("game_start", "loud")
        self.run_jobs()
        self.assertEqual((self.cc.active, self.cc.assigned["fan1"], self.cc.assigned["fan3"]), ("loud", "manual 100", "intake"))
        self.client.submit("game_end")
        self.assertEqual(self.run_jobs()["error"], "")
        self.assertEqual((self.cc.assigned, self.cc.active, os.path.exists(self.client.game_path)), (before, None, False))

    def test_a_profile_deleted_during_the_game_is_reported_and_the_rest_put_back(self):
        self.modes()
        self.cc.profiles["mine"] = dict(self.cc.profiles["intake"], uid="mine")
        self.cc.active, self.cc.assigned["fan3"], self.cc.assigned["fan6"] = None, "mine", "intake"
        self.client.submit("game_start", "loud")
        self.run_jobs()
        del self.cc.profiles["mine"]   # deleted in CoolerControl while the game runs
        self.client.submit("game_end")
        self.assertIn("fan3", self.run_jobs()["error"])
        self.assertEqual((self.cc.assigned["fan1"], self.cc.assigned["fan3"], self.cc.assigned["fan6"],
                          os.path.exists(self.client.game_path)), ("cooler", "intake", "intake", False))

    def test_a_game_leaves_held_fans_and_missing_modes_alone(self):
        self.modes()
        self.client.submit("game_start", "gone")
        self.assertIn("gone", self.run_jobs()["error"])
        self.client.submit("hold", "cpu", 60)
        self.client.submit("game_start", "loud")
        self.assertIn("release the held fans first", self.run_jobs()["error"])
        self.assertEqual((self.cc.assigned["fan1"], os.path.exists(self.client.game_path)), ("manual 60", False))

    def test_a_mode_switched_to_is_not_undone_by_a_pending_hand_back(self):
        self.modes()
        os.makedirs(os.path.dirname(self.client.identify_path), exist_ok=True)
        with open(self.client.identify_path, "w") as f:   # fan6's hand-back failed while "quiet" was active
            json.dump({"board": "board", "fan": "fan6", "uid": "exhaust", "mode": "quiet"}, f)
        self.cc.assigned["fan6"], self.cc.active = "manual 100", None
        self.client.submit("game_start", "loud")
        self.client.submit("recover")   # the 60 s retry, after the switch
        self.assertEqual(self.run_jobs()["error"], "")
        self.assertEqual((self.cc.active, self.cc.assigned["fan1"], self.cc.assigned["fan6"]), ("loud", "manual 100", "exhaust"))

    def test_the_cpu_cooler_is_never_held_below_its_curve(self):
        self.client.submit("hold", "cpu", 40, 55)
        self.assertIn("55 %", self.run_jobs()["error"])
        self.assertEqual(self.cc.assigned["fan1"], "cooler")
        self.client.submit("hold", "cpu", 60, 55)
        self.assertEqual((self.run_jobs()["hold"], self.cc.assigned["fan1"]), ({"cpu": 60}, "manual 60"))

    def test_the_restore_dialog_knows_what_restore_deletes(self):
        self.assertIsNone(self.client.state["snapshot_info"])
        self.cc.proposal = self.silent_cpu()
        self.client.submit("preset", {"cpu": "Silent", "fan3": "Silent", "fan5": "Silent"})   # one run
        info = self.run_jobs()["snapshot_info"]
        self.assertAlmostEqual(info.pop("taken"), time.time(), delta=60)
        self.assertEqual(info, {"profiles": 1, "functions": 1, "sensors": 1, "modes": 1})

    def test_restore_also_lets_go_of_a_hold(self):
        self.client.submit("tune", "cpu", {"deviance": 2.0}, None)
        self.client.submit("hold", "cpu", 50)
        self.client.submit("restore")
        state = self.run_jobs()
        self.assertEqual((state["hold"], self.everything()), ({}, self.before))

    def test_an_edit_under_a_thermal_rgb_mode_is_saved_into_it(self):
        self.cc.proposal = self.silent_cpu()
        self.client.submit("preset", {"cpu": "Silent", "fan3": "Silent", "fan5": "Silent"})   # one run
        self.client.submit("apply", "fan3", [[(40.0, 40), (72.0, 100)], [(45.0, 40), (72.0, 100)]], None, "Intake")
        self.run_jobs()
        self.assertEqual(self.cc.modes[0]["settings"]["fan3"], self.cc.assigned["fan3"])
        self.assertNotEqual(self.cc.assigned["fan3"], "intake")
        self.assertEqual(self.cc.active, self.cc.modes[0]["uid"])


class Outputs(unittest.TestCase):
    def test_the_gpu_led_gets_its_own_colour(self):
        self.assertEqual(engine.gpu_output((0, 0, 255), False, None), (0, 0, 255))

    def test_brightness_dark_and_preview(self):
        # Case LED uses gamma=2.2 scaling; GPU keeps full RGB and uses hardware register 0x3E
        self.assertEqual(engine.gamma_scale((255, 0, 0), 50), (55, 0, 0))
        self.assertEqual(engine.gamma_scale((255, 0, 0), 5), (1, 0, 0))  # dim non-zero channel preserved
        self.assertEqual(engine.gpu_output((0, 0, 255), True, ("gpu", (1, 2, 3))), (0, 0, 0))
        self.assertEqual(engine.gpu_output((0, 0, 255), False, ("gpu", (0, 255, 0))), (0, 255, 0))
        self.assertEqual(engine.gpu_output((0, 0, 255), False, ("both", (10, 20, 30))), (10, 20, 30))
        self.assertEqual(engine.gpu_output((0, 0, 255), False, ("case", (10, 20, 30))), (0, 0, 255))
        self.assertEqual(engine.gpu_output((0, 0, 255), False, ("gpu", (9, 9, 9), 0.5)), (9, 9, 9))   # a sweep

    def test_case_effects_render_240_slots(self):
        solid = engine.render_case_slots("solid", (255, 0, 0), 0.5, 100, False)
        self.assertEqual(len(solid), 240)
        self.assertEqual(solid[0], (255, 0, 0))
        dark = engine.render_case_slots("solid", (255, 255, 255), 1.0, 100, True)
        self.assertEqual(dark, [(0, 0, 0)] * 240)

    def test_gauge_fills_leds_one_to_eight_up_to_the_level(self):
        red, off = (255, 0, 0), (0, 0, 0)
        empty = engine.render_case_slots("gauge", red, 0.0, 100, False)
        self.assertEqual((empty[:2], empty[2:10], set(empty[10:])), ([red, red], [off] * 8, {red}))
        half = engine.render_case_slots("gauge", red, 0.5, 100, False)
        self.assertEqual((half[2:6], half[6:10], half[10:14]), ([red] * 4, [off] * 4, [red] * 4))
        self.assertEqual(engine.render_case_slots("gauge", red, 1.0, 100, False), [red] * 240)
        part = engine.render_case_slots("gauge", red, 0.5625, 100, False)   # 4.5 LEDs: the fifth at half brightness
        self.assertEqual((part[5], part[6], part[7]), (red, engine.gamma_scale(red, 50), off))

    def test_a_sweep_draws_the_gauge_but_a_colour_preview_lights_every_led(self):
        sweep = engine.render_case_slots("gauge", (0, 0, 255), 0.0, 100, False, ("both", (0, 255, 0), 0.25))
        self.assertEqual(sweep[2:6], [(0, 255, 0)] * 2 + [(0, 0, 0)] * 2)
        self.assertEqual(engine.render_case_slots("gauge", (0, 0, 255), 0.0, 100, False, ("case", (0, 255, 0))),
                         [(0, 255, 0)] * 240)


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

        ev_conn.close()
        self.assertTrue(select.select([dpms.fileno()], [], [], 1.0)[0])
        dpms.on_readable()
        self.assertIsNone(dpms.fileno())

    def test_games_are_counted_as_windows_open_and_close(self):
        runtime = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, runtime)
        inst = os.path.join(runtime, "hypr", "live")
        os.makedirs(inst)
        clients = [[{"class": "kitty", "tags": ["terminal*"]}],
                   [{"class": "kitty", "tags": ["terminal*"]}, {"class": "steam_proton", "tags": ["game*", "x"]}],
                   [{"class": "foot", "tags": ["game"]}], []]   # hyprctl dispatch tagwindow +game: no star
        cmd_srv, ev_srv = socket.socket(socket.AF_UNIX), socket.socket(socket.AF_UNIX)
        for srv, name in ((cmd_srv, ".socket.sock"), (ev_srv, ".socket2.sock")):
            srv.bind(os.path.join(inst, name))
            srv.listen(8)
            self.addCleanup(srv.close)

        def serve_cmd():
            while True:
                conn, _ = cmd_srv.accept()
                with conn:
                    req = conn.recv(64)
                    conn.sendall(json.dumps([] if b"monitors" in req else clients.pop(0)).encode())
        events = []
        threading.Thread(target=serve_cmd, daemon=True).start()
        threading.Thread(target=lambda: events.append(ev_srv.accept()[0]), daemon=True).start()

        hypr = engine.HyprDpms(runtime)
        self.addCleanup(hypr.close)
        self.assertTrue(hypr.ensure_connected(0.0))
        self.assertEqual(hypr.games, 0)
        for _ in range(50):
            if events:
                break
            time.sleep(0.02)
        import select
        for event, games in ((b"openwindow>>55aa,1,steam_proton,Game\n", 1), (b"activewindow>>kitty,x\n", 1),
                             (b"closewindow>>55aa\nopenwindow>>66bb,1,foot,Foot\n", 1), (b"closewindow>>66bb\n", 0)):
            events[0].sendall(event)
            self.assertTrue(select.select([hypr.fileno()], [], [], 1.0)[0])
            hypr.on_readable()
            self.assertEqual(hypr.games, games)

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

    def test_each_fan_is_driven_from_its_own_roles_lowest_duty(self):
        counts = {}
        for _ in range(engine.STALL_TICKS):   # Balanced lets the CPU fans run at 30 %, below the intake's 40 %
            out = engine.stalled(self.fans(0, 35), counts, 40, {"CPU Fan": 30})
        self.assertEqual(out, ["CPU Fan"])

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
            self.board.show_slots([rgb] * 240)
        self.assertEqual(self.colours(), [(0, 222, 199), (0, 220, 199)])
        self.board.show_slots([(0, 221, 199)] * 240)
        self.board.sent_at -= self.board.REFRESH
        self.board.show_slots([(0, 221, 199)] * 240)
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
