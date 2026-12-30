"""Exercise staging without root, network, a package manager or attached media."""
import json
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

    def config(self, data):
        path = self.keys / "profile.json"
        path.write_text(json.dumps(data))
        return path

    def test_assisted_example(self):
        self.generate("admin")
        self.generate("backup")
        self.generate("operator")
        spec = json.loads((ROOT / "examples/assisted.json").read_text())
        stage(self.profile, self.keys, self.config(spec))
        lines = (self.fs / "root/.ssh/authorized_keys").read_text().splitlines()
        self.assertEqual(lines, sorted(" ".join((self.keys / f"{name}.pub").read_text().split()[:2])
                                       for name in ("admin", "backup")))
        self.assertIn((self.keys / "operator.pub").read_text().split()[1],
                      (self.fs / "etc/outrider-approvers").read_text())
        self.assertEqual((self.fs / "etc/hostname").read_text(), "field-kit\n")
        self.assertTrue((self.fs / "usr/local/bin/outrider_diagnostics.py").is_file())
        public = json.loads((self.fs / "etc/outrider-profile.json").read_text())
        self.assertEqual(public, dict(version=1, label="Field Support", hostname="field-kit",
                                      modules=sorted(spec["modules"])))

    def test_local_example_ignores_ambient_keys(self):
        self.generate("approver")
        stage(self.profile, self.keys, ROOT / "examples/local.json")
        self.assertEqual((self.fs / "root/.ssh/authorized_keys").read_bytes(), b"")
        self.assertFalse((self.fs / "etc/outrider-approvers").exists())
        self.assertFalse((self.fs / "usr/local/bin/outrider_diagnostics.py").exists())
        for name in ("sshd.service", "sshd.socket", "sshd@.service", "outrider-display.service"):
            unit = self.fs / "etc/systemd/system" / name
            self.assertEqual(unit.readlink(), Path("/dev/null"))
            self.assertFalse((unit.parent / "multi-user.target.wants" / name).is_symlink())

    def test_reject_ambiguous_profiles(self):
        valid = dict(version=1, hostname="test", modules=["ssh"], login_keys=["usb.pub"])
        (self.keys / "link.pub").symlink_to("usb.pub")
        (self.keys / "copy.pub").write_bytes((self.keys / "usb.pub").read_bytes())
        for change in (dict(version=True), dict(version=2), dict(hostname="-test"),
                       dict(label="x\nspoof"), dict(extra=True), dict(modules=None),
                       dict(modules=["ssh", "ssh"]), dict(modules=["other"]),
                       dict(modules=["workspace"], login_keys=[]), dict(modules=[]),
                       dict(login_keys=[]), dict(login_keys="usb.pub"),
                       dict(login_keys=["link.pub"]), dict(login_keys=["../usb.pub"]),
                       dict(login_keys=["usb.pub", "copy.pub"]), dict(login_keys=["usb"]),
                       dict(decision_key="usb.pub"), dict(modules=["ssh", "decisions"]),
                       dict(modules=["ssh", "decisions"], decision_key="copy.pub")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                stage(self.profile, self.keys, self.config(valid | change))
            self.assertFalse(self.profile.exists())
        path = self.config(valid)
        path.write_text('{"version":1,' + path.read_text()[1:])
        with self.assertRaises(ValueError):
            stage(self.profile, self.keys, path)

    def test_ssh_only_disables_optional_commands(self):
        import contextlib
        import io
        import sys
        from unittest.mock import patch

        spec = dict(version=1, hostname="field", modules=["ssh"], login_keys=["usb.pub"])
        stage(self.profile, self.keys, self.config(spec))
        binary = self.fs / "usr/local/bin/outrider"
        with patch.object(sys, "path", [str(binary.parent), *sys.path]):
            main = runpy.run_path(str(binary))["main"]
        config = json.loads((self.fs / "etc/outrider-profile.json").read_text())
        with patch.dict(main.__globals__, current_profile=lambda: config):
            output = io.StringIO()
            with patch.object(sys, "argv", ["outrider", "capabilities"]), contextlib.redirect_stdout(output):
                main()
            caps = json.loads(output.getvalue())
            self.assertFalse(caps["modules"]["workspace"]["available"])
            self.assertFalse(caps["decisions"]["available"])
            for name in ("workspace", "propose", "challenge", "decide", "diagnostics", "mdns"):
                self.assertNotIn(name, caps["commands"])
                self.assertNotIn(name, caps["descriptions"])

    def test_mdns_is_opt_in(self):
        stage(self.profile, self.keys)
        systemd = self.fs / "etc/systemd"
        self.assertIn("MulticastDNS=no", (systemd / "resolved.conf.d/90-outrider.conf").read_text())
        self.assertFalse(list(systemd.rglob("*.dnssd")))
        self.assertFalse((systemd / "network/20-ethernet.network.d").exists())
        self.assertEqual((self.fs / "etc/hostname").read_text(), "outrider\n")

    def test_mdns_without_ssh(self):
        spec = dict(version=1, hostname="desk", modules=["mdns"])
        stage(self.profile, self.keys, self.config(spec))
        systemd = self.fs / "etc/systemd"
        self.assertIn("MulticastDNS=yes", (systemd / "resolved.conf.d/90-outrider.conf").read_text())
        self.assertIn("MulticastDNS=yes",
                      (systemd / "network/20-ethernet.network.d/90-outrider.conf").read_text())
        self.assertFalse(list(systemd.rglob("*.dnssd")))
        self.assertEqual((systemd / "system/sshd.service").readlink(), Path("/dev/null"))

    def test_mdns_example(self):
        spec = json.loads((ROOT / "examples/mdns.json").read_text())
        stage(self.profile, self.keys, self.config(spec))
        self.assertEqual((self.fs / "etc/hostname").read_text(), "field-kit-????????\n")
        service = self.fs / "etc/systemd/dnssd/outrider.dnssd"
        self.assertEqual(service.read_text().splitlines(), [
            "[Service]", "Name=%H", "Type=_outrider._tcp", "Port=22", "TxtText=transport=ssh"])
        self.assertFalse((self.fs / "etc/outrider-controller.crt").exists())

    def test_mdns_label_boundary(self):
        spec = dict(version=1, hostname="x"*55, modules=["mdns"])
        with self.assertRaises(ValueError):
            stage(self.profile, self.keys, self.config(spec))
        stage(self.profile, self.keys, self.config(spec | dict(hostname="x"*54)))
        self.assertEqual(len((self.fs / "etc/hostname").read_text().strip()), 63)
