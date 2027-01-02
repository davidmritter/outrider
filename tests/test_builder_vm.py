"""Pinned VM builder checks without network access, privileges or a hypervisor."""
import argparse
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
vm = runpy.run_path(str(ROOT / "build-vm"))


class BuilderTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.profile = ROOT / "examples/local.json"

    def test_environment_is_pinned(self):
        text = (ROOT / "builder/environment.lock").read_text()
        version, digest, extras = vm["environment"](text)
        self.assertEqual(len(digest), 64)
        _, tools, _ = vm["lock"]["parse"](vm["lock"]["LOCK"].read_text())
        self.assertIn("archiso=" + extras["archiso"][0], tools)
        for bad in (text.replace(version, "latest"), text.replace(digest, "?"),
                    text + text.splitlines()[-1] + "\n", text.replace("archiso-", "../archiso-")):
            with self.assertRaises(ValueError):
                vm["environment"](bad)

    def test_bad_iso_never_extracted(self):
        iso = self.root / "wrong.iso"
        iso.write_bytes(b"incorrect")
        with patch.dict(vm["lock"], obtain=lambda *a: iso), patch.object(subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                vm["prepare"](self.root, self.profile, True)
            run.assert_not_called()

    def test_explicit_profile_only(self):
        key = self.root / "operator"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-f", key, "-N", ""], check=True)
        profile = self.root / "profile.json"
        profile.write_text(json.dumps(dict(version=1, hostname="test", modules=["ssh"],
                                           login_keys=["operator.pub"])))
        inputs = self.root / "inputs"
        inputs.mkdir()
        vm["bundle"](inputs, profile)
        with tarfile.open(inputs / "source.tar") as archive:
            selected = {n for n in archive.getnames() if n.startswith("run/")}
            self.assertEqual(selected, {"run/profile.json", "run/operator.pub"})
            self.assertNotIn("cache", archive.getnames())
            self.assertIn("runtime/outrider", archive.getnames())

    def test_isolated_guest(self):
        cmd = vm["command"]("ARCH_TEST", "first")
        self.assertEqual(cmd[cmd.index("-nic")+1], "none")
        self.assertNotIn("-drive", cmd)
        self.assertEqual(cmd.count("-virtfs"), 2)
        self.assertIn("readonly=on", cmd[cmd.index("-virtfs")+1])
        self.assertIn("archisolabel=ARCH_TEST", cmd[cmd.index("-append")+1])

    def test_repeat_checks_each_file(self):
        paths = [self.root / name for name in ("first", "second")]
        for path in paths:
            path.mkdir()
            for filename in vm["OUTPUTS"]:
                (path / filename).write_bytes(b"one")
        for filename in vm["OUTPUTS"]:
            (paths[1] / filename).write_bytes(b"two")
            with self.assertRaisesRegex(ValueError, "differ"):
                vm["compare"](*paths)
            (paths[1] / filename).write_bytes(b"one")

    def test_existing_output_prevents_build(self):
        run = vm["run"]
        with patch.dict(run.__globals__, CACHE=self.root), patch.object(shutil, "which", return_value=True), \
                patch("platform.machine", return_value="x86_64"), patch("os.access", return_value=True):
            (self.root / vm["IMAGE"]).symlink_to("absent")
            with self.assertRaisesRegex(ValueError, "Move the existing"):
                run(argparse.Namespace(offline=True))

    def test_offline_miss_does_not_download(self):
        obtain = vm["lock"]["obtain"]
        with patch.dict(obtain.__globals__, CACHE=self.root), patch.object(subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "Missing offline input"):
                obtain("absent-builder-test.iso", ["https://example.org/"], True)
            run.assert_not_called()

    def test_failed_guest_never_publishes_outputs(self):
        run = vm["run"]
        args = argparse.Namespace(offline=True, profile=self.profile, repeat=True)
        with patch.dict(run.__globals__, CACHE=self.root, prepare=lambda *a: ("TEST", {})), \
                patch.object(shutil, "which", return_value=True), patch("platform.machine", return_value="x86_64"), \
                patch("os.access", return_value=True), patch.object(subprocess, "Popen") as process:
            guest = process.return_value.__enter__.return_value
            guest.poll.return_value = 0
            guest.returncode = 0
            with self.assertRaisesRegex(ValueError, "VM failed"):
                run(args)
            self.assertFalse(any((self.root / name).exists() for name in vm["OUTPUTS"]))
