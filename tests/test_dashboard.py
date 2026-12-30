"""Exercise the browser boundary with real HTTP and Unix sockets."""
import contextlib
import http.client
import io
import json
import os
from pathlib import Path
import pwd
import tempfile
import threading
import unittest

from controller import dashboard, management
from controller.outrider_controller import Registry


class DashboardTest(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.registry = Registry(root / "registry.db")
        self.user = pwd.getpwuid(os.geteuid()).pw_name
        management.initialize(self.registry, self.user)
        self.path = root / "control.sock"
        stack.enter_context(management.management_server(self.registry, self.path))
        self.web = stack.enter_context(dashboard.Dashboard(self.path))
        thread = threading.Thread(target=self.web.serve_forever, args=(0.02,))
        thread.start()
        stack.callback(thread.join)
        stack.callback(self.web.shutdown)
        self.key = self.web.launch

    def post(self, action, status=200, headers=None, **args):
        auth = {"Authorization": "Bearer " + self.key, "Content-Type": "application/json",
                "Origin": "http://" + self.web.host}
        auth.update(headers or {})
        with contextlib.closing(http.client.HTTPConnection(self.web.host, timeout=3)) as client:
            client.request("POST", "/api", json.dumps(dict(action=action, **args)), auth)
            response = client.getresponse()
            data = json.loads(response.read())
            self.assertEqual(response.status, status, data.get("error"))
            return data

    def login(self):
        self.key = self.post("open")["session"]

    def test_static_routes_and_origin(self):
        self.assertEqual(self.web.server_address[0], "127.0.0.1")
        for url in ("/", "/app.js", "/style.css", "/../registry.db", "/api"):
            with contextlib.closing(http.client.HTTPConnection(self.web.host, timeout=3)) as c:
                c.request("GET", url)
                r = c.getresponse()
                self.assertEqual(r.status, 200 if url in dashboard.FILES else 404)
                self.assertEqual(r.getheader("Cache-Control"), "no-store")
                self.assertIn("frame-ancestors 'none'", r.getheader("Content-Security-Policy"))
                self.assertNotIn(self.key.encode(), r.read())
        for key in ("Origin", "Host", "Content-Type"):
            self.post("open", 403, {key: "unexpected"})

    def test_single_use_and_logout(self):
        self.post("list", 401)
        self.post("open", 401, {"Authorization": ""})
        launch = self.key
        self.login()
        self.post("open", 401, {"Authorization": "Bearer " + launch})
        self.post("watch", 400)
        self.post("serve", 400)
        self.post("close")
        self.post("list", 401)

    def test_expiry(self):
        self.web.deadline = 0
        self.post("open", 401)

    def test_role_changes_and_revocation(self):
        self.login()
        other = next(p for p in pwd.getpwall() if p.pw_uid != os.geteuid())
        self.post("grant", user=other.pw_name, role="admin")
        self.post("grant", user=self.user, role="viewer")
        self.post("list")
        self.post("roles", 403, uid=other.pw_uid, role="admin")
        management.execute(self.registry, other.pw_uid, dict(action="revoke", user=self.user))
        self.post("list", 403)
        self.post("whoami", 403)

    def test_boot_lifecycle_and_audit_pagination(self):
        self.registry.check_in("b"*64, {})
        self.login()
        boot = self.post("list")["result"][0]["id"]
        self.post("assign", 400, id=boot, purpose="Private")
        self.post("pair", id=boot)
        self.post("assign", id=boot, purpose="Private")
        self.assertEqual(self.post("list")["result"][0]["purpose"], "Private")
        recent = self.post("audit", changes=1, limit=2)["result"]
        self.assertEqual([r["action"] for r in recent], ["assign", "pair"])
        older = self.post("audit", before=recent[-1]["seq"], changes=1)["result"]
        self.assertEqual(older[0]["outcome"], "failed")
        self.assertNotIn("Private", json.dumps(recent + older))
        self.assertEqual(self.post("audit", limit=1)["result"][0]["action"], "audit")
        self.post("audit", 400, before=-1)
        self.post("clear", id=boot)
        self.post("forget", id=boot)
        self.assertEqual(self.post("list")["result"], [])

    def test_demo_is_temporary_and_separate(self):
        with contextlib.redirect_stdout(io.StringIO()), dashboard.demo_fleet(Registry) as path:
            rows = management.request(path, {"action": "list"})
            self.assertEqual(sum(not r["paired"] for r in rows), 1)
            self.assertEqual(sum(not r["online"] for r in rows), 1)
        self.assertFalse(path.parent.exists())
        self.assertEqual(self.registry.listing(), [])
