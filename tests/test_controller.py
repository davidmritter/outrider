import contextlib
import http.client
import json
from pathlib import Path
import runpy
import ssl
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

from controller.outrider_controller import Registry, Server
from runtime import outrider_link as link

ROOT = Path(__file__).resolve().parents[1]
stage = runpy.run_path(str(ROOT / "stage-profile.py"))["stage"]
SUMMARY = dict(hostname="field", firmware="UEFI", version="0.4.0-dev")


class RegistryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.db = Registry(self.folder / "test.db")
        self.token, self.identifier = link.identity(self.folder)

    def test_pair_assign_reconnect_and_forget(self):
        self.assertEqual(link.identity(self.folder), (self.token, self.identifier))
        self.assertEqual((self.folder / "identity").stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.db.check_in(self.token, SUMMARY)["paired"])
        row, = self.db.listing()
        self.assertEqual(row["summary"], {})
        self.assertNotIn(self.token, json.dumps(row))
        with self.assertRaises(ValueError):
            self.db.change("assign", self.identifier, "premature")
        self.db.change("pair", self.identifier)
        self.db.change("assign", self.identifier, "Check backups")
        reopened = Registry(self.db.path)
        reply = reopened.check_in(self.token, SUMMARY)
        self.assertEqual(reply, dict(paired=True, purpose="Check backups"))
        self.assertEqual(reopened.listing()[0]["summary"], SUMMARY)
        self.assertEqual(reopened.check_in("a"*64, {}), dict(paired=False, purpose=""))
        reopened.change("clear", self.identifier)
        self.assertEqual(reopened.check_in(self.token, {})["purpose"], "")
        reopened.change("forget", self.identifier)
        self.assertFalse(self.db.check_in(self.token, SUMMARY)["paired"])

    def test_expiry(self):
        with patch("time.time", return_value=1000):
            self.db.check_in(self.token, {})
            self.db.check_in("b"*64, {})
            self.db.change("pair", self.identifier)
        with patch("time.time", return_value=1035):
            self.assertFalse(any(row["online"] for row in self.db.listing()))
            with self.assertRaises(ValueError):
                self.db.change("pair", self.identifier)
        with patch("time.time", return_value=1121):
            self.assertEqual(len(self.db.listing()), 1)
            self.assertTrue(self.db.check_in(self.token, {})["paired"])
        with patch("time.time", return_value=90000):
            self.assertEqual(self.db.listing(), [])
            self.assertFalse(self.db.check_in(self.token, SUMMARY)["paired"])

    def test_validation(self):
        for bad in ([], {"unknown": 1}, SUMMARY | dict(memory_mib=True),
                    SUMMARY | dict(ipv4=["bad"]), SUMMARY | dict(serial="private")):
            with self.assertRaises(ValueError):
                self.db.check_in(self.token, bad)
        self.assertEqual(self.db.listing(), [])
        self.db.check_in(self.token, {})
        self.db.change("pair", self.identifier)
        for bad in ("", " ", "bad\ntext", "a"*161):
            with self.assertRaises(ValueError):
                self.db.change("assign", self.identifier, bad)

    def test_minimal_report_and_stale_display(self):
        options = dict(share_ipv4=False, share_hardware=False)
        report = link.summary(dict(hostname="kit", controller=options), "test")
        self.assertEqual(set(report), set(SUMMARY))
        with patch("time.monotonic", return_value=100):
            data = dict(state="paired", id="demo", purpose="Test", updated=10)
            (self.folder / "status.json").write_text(json.dumps(data))
            self.assertEqual(link.status(self.folder), dict(state="offline", id="demo", purpose=""))


class TransportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.folder = Path(temp.name)
        cls.key, cls.cert = cls.folder / "test.key", cls.folder / "test.crt"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                        "-keyout", cls.key, "-out", cls.cert, "-days", "1", "-subj", "/CN=test",
                        "-addext", "subjectAltName=IP:127.0.0.1",
                        "-addext", "basicConstraints=critical,CA:TRUE"],
                       check=True, stderr=subprocess.DEVNULL)

    def test_profile(self):
        profile = self.folder / "profile.json"
        options = dict(url="https://registry.example:8443", ca="test.crt")
        spec = dict(version=1, hostname="demo", modules=["controller"], controller=options)
        dest = self.folder / "staged"
        for override in (dict(url="http://local"), dict(url="https://user@host"),
                         dict(share_asset="true"), dict(ca="../test.crt"), dict(share_ipv4=1), dict(token="bad")):
            profile.write_text(json.dumps(spec | dict(controller=options | override)))
            with self.assertRaises(ValueError):
                stage(dest, self.folder, profile)
        profile.write_text(json.dumps(spec))
        stage(dest, self.folder, profile)
        etc = dest / "airootfs/etc"
        self.assertEqual((etc / "outrider-controller.crt").read_bytes(), self.cert.read_bytes())
        self.assertTrue((etc / "systemd/system/multi-user.target.wants/outrider-link.service").is_symlink())
        self.assertEqual((etc / "systemd/system/sshd.service").readlink(), Path("/dev/null"))
        public = json.loads((etc / "outrider-profile.json").read_text())
        self.assertEqual(public["controller"], dict(url=options["url"], share_ipv4=False,
                                                    share_hardware=False, share_asset=False))

        self.assertFalse((etc / "systemd/system/outrider-asset.service").exists())
        profile.write_text(json.dumps(spec | dict(controller=options | dict(share_asset=True))))
        enabled = self.folder / "asset-profile"
        stage(enabled, self.folder, profile)
        fs = enabled / "airootfs"
        self.assertTrue((fs / "usr/local/bin/asset_identity.py").is_file())
        self.assertTrue((fs / "etc/systemd/system/multi-user.target.wants/outrider-asset.service").is_symlink())

    def test_tls_check_in(self):
        registry = Registry(self.folder / "controller.db")
        with Server(("127.0.0.1", 0), registry, self.cert, self.key) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = f"https://127.0.0.1:{server.server_port}"
                token, identifier = link.identity(self.folder)
                context = ssl.create_default_context(cafile=self.cert)
                with self.assertRaises(ssl.SSLCertVerificationError):
                    link.exchange(url, ssl.create_default_context(), token, {})
                with self.assertRaises(ValueError):
                    link.exchange(url, context, "invalid", {})
                self.assertEqual(registry.listing(), [])
                self.assertFalse(link.exchange(url, context, token, {})["paired"])
                registry.change("pair", identifier)
                registry.change("assign", identifier, "Review")
                self.assertEqual(link.exchange(url, context, token, SUMMARY),
                                 dict(paired=True, purpose="Review"))
                with contextlib.closing(http.client.HTTPSConnection(
                        "127.0.0.1", server.server_port, context=context)) as conn:
                    conn.request("POST", "/v1/assign", b"{}", {"Content-Type": "application/json"})
                    self.assertEqual(conn.getresponse().status, 404)
            finally:
                server.shutdown()
                thread.join()
