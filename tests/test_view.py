import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))
from outrider_view import layout, network


class DashboardTest(unittest.TestCase):
    def setUp(self):
        self.info = dict(host="demo", uptime_seconds=61, interfaces=[], ssh="active",
                         firmware="UEFI", ram_copy=True, fingerprint="SHA256:" + "a"*43,
                         used_mib=123, memory_mib=456, load=0.1, cpus=2)
        self.disks = dict(blockdevices=[dict(name="vda", type="disk", size=2**30,
                                            ro=True, tran=None, model="x\x1b[2J")] * 8)
        self.state = dict(operation="test", percent=23, phase="running",
                          messages=[dict(time="12:00:00", warning=True, text="x"*240)],
                          request=dict(status="pending", text="z"*160, id="abc",
                                       deadline=time.monotonic()+60))

    def test_resize(self):
        for w in (1, 28, 39, 40, 51, 60, 80, 132):
            for h in range(1, 33):
                rows, visible = layout(self.info, self.disks, self.state, w, h, "dev", True)
                self.assertLessEqual(len(rows), h)
                self.assertTrue(all(len(line) <= max(1, w-1) for line, _ in rows))
                text = "\n".join(line for line, _ in rows)
                self.assertNotIn("\x1b", text)
                if visible:
                    self.assertEqual(text.count("z"), 160)
                    self.assertIn("advisory only", text)
                if w >= 60 and h >= 20:
                    self.assertEqual(visible, "abc")
                    self.assertIn("23%", text)
                    self.assertIn(self.info["fingerprint"], text)
                    self.assertIn("! ", text)

    def test_remote_and_history(self):
        rows, visible = layout(self.info, None, self.state, 80, 24, "dev")
        self.assertIsNone(visible)
        self.assertIn((" Awaiting answer on tty1", "warning"), rows)
        self.assertIn((" Inventory unavailable", "plain"), rows)
        self.state["messages"] *= 20
        rows, _ = layout(self.info, None, self.state, 80, 24, "dev", offset=3)
        self.assertTrue(any("-3 lines" in text for text, _ in rows))

    def test_network(self):
        self.assertIn("unavailable", network({}))
        self.assertIn("No non-loopback", network(self.info))
        self.info["interfaces"] = [dict(name="eth0", state="DOWN", ipv4=[])]
        self.assertIn("eth0 DOWN no IPv4", network(self.info))
        self.info["interfaces"].append(dict(name="eth1", state="UP", ipv4=["192.0.2.3"]))
        self.assertTrue(network(self.info).startswith("eth1 UP 192.0.2.3"))

    def test_running_decision_and_boot_source(self):
        self.disks["boot_media"] = {"status": "ambiguous", "candidates": [
            {"name": "sda"}, {"name": "sdb"}]}
        self.state["operations"] = {"abcdefgh12345678": dict(
            id="abcdefgh12345678", title="Review", phase="running", percent=18,
            text="Checking", decision={"status": "pending"})}
        rows, _ = layout(self.info, self.disks, self.state, 80, 30, "dev")
        self.assertTrue(any("Boot ambiguous sda, sdb" in text for text, _ in rows))
        self.assertTrue(any("abcdefgh" in text and "18%" in text and
                            "[decision pending]" in text and style == "warning"
                            for text, style in rows))

    def test_no_idle_banner_during_independent_work(self):
        self.state.pop("phase")
        self.state["operation"] = "Waiting for instructions"
        self.state["percent"] = None
        self.state["operations"] = {"a": dict(id="a", title="Review", text="Reading",
                                               phase="running", percent=42)}
        for height in (15, 24, 50):
            rows, _ = layout(self.info, self.disks, self.state, 80, height, "dev")
            text = "\n".join(row for row, _ in rows)
            self.assertIn("42%", text)
            self.assertNotIn("Waiting for instructions", text)

    def test_local_profile_header(self):
        self.info.update(label="Site Alpha", ssh="disabled by profile", fingerprint="unavailable")
        rows, _ = layout(self.info, self.disks, self.state, 80, 24, "dev")
        text = "\n".join(row for row, _ in rows)
        self.assertIn("Site Alpha", rows[0][0])
        self.assertIn("SSH disabled by profile", text)
        self.assertNotIn("unavailable", text)

    def test_controller_is_advisory(self):
        self.info["controller"] = dict(id="a"*24, state="paired", purpose="Review backups")
        rows, _ = layout(self.info, self.disks, self.state, 80, 24, "dev")
        text = "\n".join(row for row, _ in rows)
        self.assertIn("Controller paired   " + "a"*24, text)
        self.assertIn("Purpose (advisory) | Review backups", text)

    def test_mdns_hint(self):
        self.info["mdns"] = dict(hostname="field-1234.local", interfaces=None)
        rows, _ = layout(self.info, self.disks, self.state, 80, 24, "dev")
        self.assertIn("field-1234.local   (unconfirmed)", "\n".join(r[0] for r in rows))
        self.info["mdns"]["interfaces"] = ["ens3"]
        rows, _ = layout(self.info, self.disks, self.state, 80, 24, "dev")
        self.assertIn(" mDNS field-1234.local", [r[0] for r in rows])
