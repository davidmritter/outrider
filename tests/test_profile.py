"""Exercise staging without root, network, a package manager or attached media."""
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
stage = runpy.run_path(str(ROOT / "stage-profile.py"))["stage"]


class ProfileTest(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.keys = Path(workspace.name)
        self.profile = self.keys / "profile"
        self.fs = self.profile / "airootfs"
        self.generate("usb")

    def generate(self, name):
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C",
                        "private comment", "-f", self.keys / name], check=True)

    def test_stages_only_public_key_material(self):
        self.generate("approver")
        stage(self.profile, self.keys)
        login = (self.fs / "root/.ssh/authorized_keys").read_text()
        self.assertEqual(login.split(), (self.keys / "usb.pub").read_text().split()[:2])
        signer = (self.fs / "etc/outrider-approvers").read_text()
        self.assertEqual(signer.split(), ["operator"] + (self.keys / "approver.pub").read_text().split()[:2])
        for path in self.profile.rglob("*"):
            if not path.is_symlink() and path.is_file():
                self.assertNotIn(b"BEGIN OPENSSH PRIVATE KEY", path.read_bytes())
        with self.assertRaises(FileExistsError):
            stage(self.profile, self.keys)

    def test_live_defaults(self):
        stage(self.profile, self.keys)
        self.assertFalse((self.fs / "etc/outrider-approvers").exists())
        self.assertTrue((self.fs / "etc/shadow").read_text().startswith("root:!:"))
        self.assertEqual((self.fs / "etc/localtime").readlink(), Path("/usr/share/zoneinfo/UTC"))
        self.assertEqual((self.fs / "etc/systemd/system/systemd-firstboot.service").readlink(),
                         Path("/dev/null"))
        self.assertEqual((self.fs / "etc/systemd/system-generators/systemd-gpt-auto-generator").readlink(),
                         Path("/dev/null"))
        self.assertFalse(list(self.fs.rglob("autologin.conf")))
        for name in ("sshd", "systemd-networkd", "outrider-dashboard", "outrider-display"):
            self.assertTrue((self.fs / "etc/systemd/system/multi-user.target.wants" /
                             f"{name}.service").is_symlink())
        for config in ("syslinux/syslinux.cfg", "efiboot/loader/entries/outrider.conf"):
            menu = (self.profile / config).read_text()
            self.assertIn("archisosearchuuid=%ARCHISO_UUID%", menu)
            self.assertIn("copytoram=y", menu)

    def test_rejects_invalid_or_shared_keys_before_copying(self):
        path = self.keys / "usb.pub"
        valid = path.read_text()
        for key in ["", "ssh-ed25519 AA==", valid + valid, "command=x " + valid]:
            path.write_text(key)
            with self.assertRaises(ValueError):
                stage(self.profile, self.keys)
            self.assertFalse(self.profile.exists())
        path.write_text(valid)
        (self.keys / "approver.pub").write_text(valid.replace("private comment", "other"))
        with self.assertRaises(ValueError):
            stage(self.profile, self.keys)
