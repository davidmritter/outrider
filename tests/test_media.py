import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))
from outrider_media import identify


class BootMediaTest(unittest.TestCase):
    def test_partition_and_duplicates(self):
        disk = dict(name="sda", type="disk", serial="demo", children=[
            {"maj:min": "8:1", "uuid": "abc", "label": "LIVE"}])
        mount = "42 23 8:1 / /run/archiso/bootmnt ro - iso9660 /dev/sda1 ro"
        cmd = "archisosearchuuid=abc"
        self.assertEqual(identify([disk], "", "")["status"], "unknown")
        self.assertEqual(identify([disk], cmd, "")["status"], "candidate")
        result = identify([disk], "archisolabel=LIVE", mount)
        self.assertEqual(result["status"], "mounted")
        self.assertEqual(result["candidates"][0]["serial"], "demo")
        self.assertEqual(result["candidates"][0]["evidence"], ["label", "mount"])
        clone = dict(name="sr0", type="rom", uuid="abc")
        result = identify([clone, disk], cmd, mount)
        self.assertEqual(result["status"], "ambiguous")
        self.assertEqual(len(result["candidates"]), 2)
