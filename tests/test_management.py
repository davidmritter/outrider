"""Controller authorization, atomic audit and kernel-authenticated socket tests."""
import json
import os
from pathlib import Path
import pwd
import socket
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from controller import management
from controller.outrider_controller import Registry


class ManagementTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.registry = Registry(self.root / "registry.sqlite3")
        self.uid = os.geteuid()
        self.user = pwd.getpwuid(self.uid).pw_name
        management.initialize(self.registry, self.user)
        self.other = next(p for p in pwd.getpwall() if p.pw_uid != self.uid)
        self.registry.check_in("a"*64, {})
        self.boot = self.registry.listing()[0]["id"]

    def call(self, action, uid=None, **kw):
        return management.execute(self.registry, self.uid if uid is None else uid,
                                  dict(action=action, **kw))

    def grant(self, role):
        self.assertEqual(self.call("grant", user=self.other.pw_name, role=role), {"result": None})

    def test_role_matrix_and_revocation(self):
        uid = self.other.pw_uid
        self.assertIn("error", self.call("list", uid))
        self.grant("viewer")
        self.assertIn("result", self.call("list", uid))
        self.assertIn("error", self.call("pair", uid, id=self.boot))
        self.assertIn("error", self.call("audit", uid))
        self.grant("operator")
        self.assertIn("result", self.call("pair", uid, id=self.boot))
        self.assertIn("result", self.call("assign", uid, id=self.boot, purpose="Private task"))
        for action in ("asset-add", "asset-assign", "asset-remove", "forget", "grant", "roles"):
            self.assertIn("error", self.call(action, uid))
        self.grant("auditor")
        self.assertIn("error", self.call("list", uid))
        rows = self.call("audit", uid)["result"]
        self.assertTrue(any(r["action"] == "pair" and r["outcome"] == "denied" for r in rows))
        self.assertTrue(any(r["action"] == "assign" and r["uid"] == uid for r in rows))
        self.assertNotIn("Private task", json.dumps(rows))
        self.assertNotIn("a"*64, json.dumps(rows))
        self.assertEqual(self.call("audit", uid, after=1, limit=2)["result"], rows[1:3])
        self.assertIn("result", self.call("revoke", user=self.other.pw_name))
        self.assertIn("error", self.call("audit", uid))

    def test_last_admin_and_initialization(self):
        with self.assertRaises(ValueError):
            management.initialize(self.registry, self.user)
        self.assertIn("error", self.call("revoke", user=self.user))
        self.assertIn("error", self.call("grant", user=self.user, role="viewer"))
        self.assertEqual(self.call("whoami")["result"]["role"], "admin")
        self.grant("admin")
        self.assertIn("result", self.call("revoke", user=self.user))
        self.assertIn("error", self.call("list"))

    def test_mismatched_account_and_unknown_action(self):
        with self.registry.transaction() as db:
            db.execute("UPDATE principals SET username='old-name' WHERE uid=?", (self.uid,))
        self.assertIn("error", self.call("list"))
        self.assertIn("error", self.call("invalid-command"))
        with self.registry.transaction() as db:
            self.assertEqual(db.execute("SELECT action FROM audit ORDER BY seq DESC").fetchone()[0],
                             "invalid")

    def test_rollback_and_redaction(self):
        self.assertIn("error", self.call("assign", id=self.boot, purpose="Private message"))
        self.assertIn("result", self.call("asset-add", name="demo", serial="PRIVATE-SERIAL"))
        rows = self.call("audit")["result"]
        self.assertEqual(rows[-2]["outcome"], "failed")
        self.assertNotIn("PRIVATE-SERIAL", json.dumps(rows))
        self.assertNotIn("Private message", json.dumps(rows))
        with patch.object(management, "event", side_effect=sqlite3.OperationalError("full")):
            with self.assertRaises(sqlite3.OperationalError):
                self.call("pair", id=self.boot)
        self.assertFalse(self.registry.listing()[0]["paired"])

    def test_socket_ignores_claimed_identity(self):
        path = self.root / "control.sock"
        self.grant("admin")
        self.call("grant", user=self.user, role="viewer")
        with management.management_server(self.registry, path):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            def send(**request):
                with socket.socket(socket.AF_UNIX) as sock:
                    sock.connect(str(path))
                    sock.sendall(json.dumps(request).encode() + b"\n")
                    return json.loads(sock.recv(4096))
            reply = send(action="whoami", username=self.other.pw_name, uid=self.other.pw_uid)
            self.assertEqual(reply["result"]["username"], self.user)
            self.assertIn("error", send(action="pair", role="admin", id=self.boot))
        self.assertFalse(path.exists())

    def test_watch_rechecks_access(self):
        self.grant("viewer")
        cmd = {"action": "watch"}
        uid = self.other.pw_uid
        self.assertIn("result", management.execute(self.registry, uid, cmd))
        self.call("revoke", user=self.other.pw_name)
        self.assertIn("error", management.execute(self.registry, uid, cmd, continuing=True))
        self.assertEqual(self.call("audit")["result"][-1]["outcome"], "denied")

    def test_private_socket_requires_initialization(self):
        fresh = Registry(self.root / "fresh.db")
        with self.assertRaises(ValueError):
            with management.management_server(fresh, self.root / "fresh.sock"):
                self.fail("uninitialized service")
        with self.assertRaises(ValueError):
            with management.management_server(self.registry, self.root / "shared.sock", "field"):
                self.fail("shared socket under private state")
