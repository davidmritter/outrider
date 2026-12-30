"""Exercise technician-side DNS-SD handling without touching the host network."""
import json
from pathlib import Path
import runpy
import subprocess
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
api = runpy.run_path(str(ROOT / "discover"))
discover = api["discover"]
SERVICE = api["SERVICE"]
NAME = "field-1234abcd." + SERVICE
HOST = "field-1234abcd.local"


def record(kind, owner, **data):
    return dict(key={"name": owner, "class": 1, "type": api["TYPES"][kind]}, **data)


class DiscoveryTest(unittest.TestCase):
    def resolve(self, replies):
        def answer(cmd, **kwargs):
            self.assertEqual(cmd[0], "resolvectl")
            self.assertIn("--protocol=mdns", cmd)
            self.assertIn("--interface=ens3", cmd)
            self.assertIn("--cache=no", cmd)
            self.assertLessEqual(kwargs["timeout"], 4)
            key = cmd[-1]
            lines = [json.dumps(r).encode() for r in replies[key]]
            return subprocess.CompletedProcess(cmd, 0, stdout=b"\n".join(lines))
        with patch("subprocess.run", side_effect=answer):
            return discover("ens3")

    def test_deduplicate_and_filter(self):
        ptr = record("PTR", SERVICE, name=NAME)
        output = self.resolve({
            SERVICE: [ptr, ptr, record("PTR", SERVICE, name="unrelated.example"),
                      record("PTR", SERVICE, name="--option." + SERVICE)],
            NAME: [record("SRV", NAME, name=HOST, port=22)],
            HOST: [record("A", HOST, address=a) for a in
                   ([192, 0, 2, 1], [192, 0, 2, 1], [127, 0, 0, 1], [1, 2, 3, 999], None)]
        })
        self.assertEqual(output, [dict(hostname=HOST, ipv4=["192.0.2.1"], port=22, verified=False)])

    def test_ignore_unrelated_targets_and_conflicting_answers(self):
        srv = record("SRV", NAME, name=HOST, port=22)
        for bad in (dict(name="elsewhere.local", port=22), dict(name=HOST, port=2222)):
            self.assertEqual(self.resolve({SERVICE: [record("PTR", SERVICE, name=NAME)],
                                           NAME: [srv, record("SRV", NAME, **bad)]}), [])

    def test_no_answer(self):
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 1)):
            with self.assertRaises(RuntimeError):
                discover()
