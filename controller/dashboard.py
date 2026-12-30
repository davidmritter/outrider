"""Single-operator loopback UI. All authority stays at the management socket."""
import contextlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import pwd
import secrets
import tempfile
import threading
import time

if __package__:
    from . import management
    from .asset_identity import fingerprint
else:
    import management
    from asset_identity import fingerprint

FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
         "/style.css": ("style.css", "text/css")}


class Handler(BaseHTTPRequestHandler):
    timeout = 5

    def log_message(self, *args):
        pass

    def reply(self, status, data, mime="application/json"):
        if not isinstance(data, bytes):
            data = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; "
                         "object-src 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.headers.get_all("Host") != [self.server.host] or self.path not in FILES:
            return self.reply(404, {})
        name, mime = FILES[self.path]
        self.reply(200, (Path(__file__).parent / "web" / name).read_bytes(), mime)

    def do_POST(self):
        server = self.server
        if (self.path != "/api" or self.headers.get_all("Host") != [server.host]
                or self.headers.get_all("Origin") != ["http://" + server.host]
                or self.headers.get_all("Content-Type") != ["application/json"]
                or "Transfer-Encoding" in self.headers):
            return self.reply(403, {"error": "Invalid origin or request"})
        try:
            length, = self.headers.get_all("Content-Length", [])
            if not 0 < int(length) <= 8192:
                raise ValueError
            args = json.loads(self.rfile.read(int(length)))
            if not isinstance(args, dict) or not isinstance(args.get("action"), str):
                raise ValueError
        except (ValueError, RecursionError):
            return self.reply(400, {"error": "Invalid request"})
        code, data = server.perform(self.headers.get("Authorization", ""), args)
        self.reply(code, data)


class Dashboard(ThreadingHTTPServer):
    def __init__(self, path, port=0, demo=False):
        super().__init__(("127.0.0.1", port), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.path = path
        self.demo = demo
        self.lock = threading.Lock()
        self.launch = secrets.token_urlsafe(32)
        self.session = None
        self.deadline = time.monotonic() + 300

    def perform(self, auth, args):
        action = args["action"]
        with self.lock:
            token = self.launch if action == "open" else self.session
            if (not token or time.monotonic() >= self.deadline or not auth.isascii()
                    or not secrets.compare_digest(auth, "Bearer " + token)):
                return 401, {"error": "Start web again and open the new terminal link."}
            if action == "open":
                self.launch = None
                self.session = secrets.token_urlsafe(32)
                self.deadline = time.monotonic() + 8 * 3600
                return 200, {"session": self.session, "demo": self.demo}
            if action == "close":
                self.session = None
                return 200, {}
        if action not in management.KNOWN or action == "watch":
            return 400, {"error": "Unsupported action"}
        if action == "audit":
            args.setdefault("before", 2**63 - 1)
        try:
            return 200, {"result": management.request(self.path, args)}
        except ValueError as exc:
            return (403 if str(exc) == "Permission denied" else 400), {"error": str(exc)}
        except OSError:
            return 503, {"error": "Controller unavailable. Check serve and the socket path."}


@contextlib.contextmanager
def demo_fleet(factory):
    with tempfile.TemporaryDirectory(prefix="outrider-") as tmp:
        path = Path(tmp) / "control.sock"
        registry = factory(Path(tmp) / "demo.db")
        management.initialize(registry, pwd.getpwuid(os.geteuid()).pw_name)
        registry.add_asset("Lab-01", serial="LAB-001")
        registry.change_asset("asset-assign", "Lab-01", "Check storage health")
        guests = []
        for i, name in enumerate(("lab-01", "bench-02", "archive-03", "field-04"), 1):
            token = secrets.token_hex(32)
            report = dict(hostname=name, firmware="BIOS or unknown" if i == 2 else "UEFI",
                          version="0.4.5-dev", cpus=4, memory_mib=8192, ipv4=[f"192.0.2.{i}"],
                          asset={"serial": fingerprint("serial", f"LAB-00{i}")})
            registry.check_in(token, {})
            boot = next(b for b in registry.listing() if not b["paired"])
            if i != 4:
                registry.change("pair", boot["id"])
                registry.check_in(token, report)
            if i == 3:
                with registry.transaction() as db:
                    db.execute("UPDATE boots SET seen=seen-3600 WHERE id=?", (boot["id"],))
            else:
                guests.append((token, report))
        print("Sample console pairing ID:", boot["id"])
        stop = threading.Event()

        def heartbeat():
            while not stop.wait(5):
                for token, report in guests:
                    registry.check_in(token, report)

        with management.management_server(registry, path):
            thread = threading.Thread(target=heartbeat, daemon=True)
            thread.start()
            try:
                yield path
            finally:
                stop.set()
                thread.join()


def run(path, port, factory=None):
    if not 0 <= port <= 65535:
        raise ValueError("Choose a port between 0 and 65535")
    with demo_fleet(factory) if factory else contextlib.nullcontext(path) as socket:
        try:
            management.request(socket, {"action": "whoami"})
        except OSError as exc:
            raise ValueError("Start serve and check --socket, or try web --demo") from exc
        with Dashboard(socket, port, bool(factory)) as server:
            print("Private single-use link (5 minutes). Ctrl+C stops the dashboard.")
            print(f"http://{server.host}/#{server.launch}", flush=True)
            server.serve_forever()
