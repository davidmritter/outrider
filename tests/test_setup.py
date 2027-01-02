"""Offline first-run, optional wireless profile and diskless preview checks."""
import argparse
import contextlib
import io
import json
from pathlib import Path
import runpy
import secrets
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


class SetupTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.profile = self.root / "profile.json"
        self.dest = self.root / "staged"
        self.fs = self.dest / "airootfs"
        self.setup = runpy.run_path(str(ROOT / "outrider-setup"))
        self.stage = self.setup["stage"]["stage"]
        self.network = self.root / "private.wifi"
        self.config = dict(version=1, hostname="lab", modules=["wifi"], wifi=["private.wifi"])

    def save(self, data):
        self.network.write_text(json.dumps(data))
        self.network.chmod(0o600)

    def stage_config(self, **kwargs):
        self.profile.write_text(json.dumps(self.config | kwargs))
        self.stage(self.dest, self.root, self.profile)

    def test_default_and_overwrite_guard(self):
        init = self.setup["init"]
        args = argparse.Namespace(hostname="example", ssh=None, wifi=False)
        with patch.dict(init.__globals__, PROFILE=self.profile):
            init(args)
            with self.assertRaises(ValueError):
                init(args)
        self.stage(self.dest, self.root, self.profile)
        self.assertFalse(list(self.fs.rglob("*wifi*")))
        self.assertEqual((self.fs / "etc/systemd/system/sshd.service").readlink(), Path("/dev/null"))

    def test_prompt_secrecy_and_staging(self):
        # A random test passphrase avoids keeping any credentials in fixtures.
        phrase = secrets.token_hex(12)
        ssid = 'Café "Guest" #1'
        output = io.StringIO()
        with patch.object(sys.stdin, "isatty", return_value=True), patch("builtins.input", return_value=ssid), \
                patch("getpass.getpass", return_value=phrase), contextlib.redirect_stdout(output):
            self.setup["wifi"](self.network)
            self.stage_config(modules=["mdns", "wifi"])
        data = json.loads(self.network.read_text())
        conf = self.fs / "etc/outrider-wifi.conf"
        public = (self.fs / "etc/outrider-profile.json").read_text()
        for value in (phrase, data["psk"], ssid, self.network.name):
            self.assertNotIn(value, output.getvalue() + public)
        self.assertNotIn(phrase, self.network.read_text() + conf.read_text())
        self.assertIn("ssid=" + ssid.encode().hex(), conf.read_text())
        self.assertIn("psk=" + data["psk"], conf.read_text())
        for path in (conf, self.network):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertIn("MulticastDNS=yes", (self.fs / "etc/systemd/network/15-wifi.network").read_text())

    def test_wifi_rejects_malformed_duplicate_and_public_inputs(self):
        key = secrets.token_hex(32)
        self.save(dict(ssid="lab", psk=key))
        for change in [dict(modules=[]), dict(wifi=[]), dict(wifi=["../private.wifi"]),
                       dict(wifi=["private.wifi"] * 2)]:
            with self.assertRaises(ValueError):
                self.stage_config(**change)
        self.network.chmod(0o644)
        with self.assertRaises(ValueError):
            self.stage_config()
        (self.root / "link.wifi").symlink_to(self.network)
        for name, value in [("lab", key + "\n"), ("lab\n}", key), ("é"*17, key), ("", key)]:
            self.save(dict(ssid=name, psk=value))
            with self.assertRaises(ValueError):
                self.stage_config()
        self.save(dict(ssid="lab", psk=key))
        with self.assertRaises(ValueError):
            self.stage_config(wifi=["link.wifi"])
        self.assertFalse(self.dest.exists())

    def test_prompt_mismatch_writes_nothing(self):
        with patch.object(sys.stdin, "isatty", return_value=True), patch("builtins.input", return_value="lab"), \
                patch("getpass.getpass", side_effect=[secrets.token_hex(10), secrets.token_hex(10)]):
            with self.assertRaises(ValueError):
                self.setup["wifi"](self.network)
        self.assertFalse(self.network.exists())

    def test_preflight_reports_multiple_failures_without_building(self):
        check = self.setup["check"]
        output = io.StringIO()
        with patch.object(shutil, "which", return_value=None), patch.object(subprocess, "run") as run, \
                contextlib.redirect_stdout(output), self.assertRaises(SystemExit):
            check(argparse.Namespace(profile=self.profile, offline=False))
        run.assert_not_called()
        self.assertIn("mkarchiso", output.getvalue())
        self.assertIn("outrider-setup init", output.getvalue())

    def test_vm_checks_hash_and_uses_disposable_firmware(self):
        vm = self.setup["vm"]
        iso = self.root / "preview.iso"
        iso.write_bytes(b"example")
        checksum = self.root / "preview.iso.sha256"
        checksum.write_text("incorrect")
        for part in ("CODE", "VARS"):
            (self.root / f"OVMF_{part}.4m.fd").touch()
        with patch.dict(vm.__globals__, ISO=iso, FIRMWARE=self.root), \
                patch.object(shutil, "which", return_value="qemu"), patch.object(subprocess, "run") as run:
            with self.assertRaises(ValueError):
                vm(argparse.Namespace(uefi=False))
            run.assert_not_called()
            checksum.write_text(self.setup["lock"]["checksum"](iso) + "  " + iso.name)
            for uefi in (False, True):
                vm(argparse.Namespace(uefi=uefi))
                cmd = run.call_args.args[0]
                self.assertEqual(cmd[cmd.index("-nic")+1], "none")
                self.assertEqual(cmd[cmd.index("-cdrom")+1], iso)
                self.assertEqual(cmd.count("-drive"), 2 if uefi else 0)
                self.assertNotIn("OVMF_VARS", str(cmd))


if __name__ == "__main__":
    unittest.main()
