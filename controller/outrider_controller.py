#!/usr/bin/env python3
"""Self-hosted Outrider check-in server and local operator CLI."""
import argparse
import contextlib
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import os
from pathlib import Path
import re
import sqlite3
import ssl
import threading
import time

ONLINE = 35
PENDING = 120
RETENTION = 86400


def validate(report):
    required = {"hostname", "firmware", "version"}
    if not isinstance(report, dict):
        raise ValueError("Expected object")
    if not report:
        return
    if (not required <= report.keys() <= required | {"cpus", "memory_mib", "ipv4"}
            or report["firmware"] not in ("UEFI", "BIOS or unknown")
            or not isinstance(report["hostname"], str)
            or not re.fullmatch("[a-z0-9-]{1,63}", report["hostname"])
            or not isinstance(report["version"], str)
            or not re.fullmatch("[A-Za-z0-9.+-]{1,40}", report["version"])):
        raise ValueError("Invalid summary")
    for name in ("cpus", "memory_mib"):
        if name in report and (type(report[name]) is not int or not 0 < report[name] < 2**48):
            raise ValueError("Invalid hardware count")
    ips = report.get("ipv4", [])
    if not isinstance(ips, list) or len(ips) > 16:
        raise ValueError("Invalid addresses")
    for addr in ips:
        if not isinstance(addr, str) or str(ipaddress.IPv4Address(addr)) != addr:
            raise ValueError("Invalid address")


class Registry:
    def __init__(self, path):
        self.path = path
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS boots (
                digest TEXT PRIMARY KEY, id TEXT UNIQUE, seen INTEGER NOT NULL,
                paired INTEGER DEFAULT 0, purpose TEXT DEFAULT '', summary TEXT DEFAULT '{}')""")

    @contextlib.contextmanager
    def transaction(self):
        with contextlib.closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            yield db

    def check_in(self, token, report):
        if not isinstance(token, str) or not re.fullmatch("[a-f0-9]{64}", token):
            raise ValueError("Invalid identity")
        validate(report)
        digest = hashlib.sha256(bytes.fromhex(token)).hexdigest()
        now = int(time.time())
        with self.transaction() as db:
            db.execute("DELETE FROM boots WHERE seen <= ? OR (paired=0 AND seen <= ?)",
                       (now - RETENTION, now - PENDING))
            row = db.execute("SELECT * FROM boots WHERE digest=?", (digest,)).fetchone()
            if row is None:
                if db.execute("SELECT count(*) FROM boots WHERE paired=0").fetchone()[0] >= 256:
                    raise OverflowError
                db.execute("INSERT INTO boots (digest,id,seen) VALUES (?,?,?)",
                           (digest, digest[:24], now))
                return dict(paired=False, purpose="")
            db.execute("UPDATE boots SET seen=? WHERE digest=?", (now, digest))
            if row["paired"] and report:
                db.execute("UPDATE boots SET summary=? WHERE digest=?", (json.dumps(report), digest))
            return dict(paired=bool(row["paired"]), purpose=row["purpose"])

    def listing(self):
        now = int(time.time())
        with self.transaction() as db:
            rows = db.execute("SELECT * FROM boots ORDER BY id").fetchall()
        return [dict(id=r["id"], paired=bool(r["paired"]), last_seen=r["seen"],
                     online=0 <= now - r["seen"] < ONLINE, purpose=r["purpose"],
                     summary=json.loads(r["summary"])) for r in rows
                if now - r["seen"] < (RETENTION if r["paired"] else PENDING)]

    def change(self, action, identifier, purpose=""):
        now = int(time.time())
        with self.transaction() as db:
            row = db.execute("SELECT * FROM boots WHERE id=?", (identifier,)).fetchone()
            if row is None:
                raise ValueError("Unknown boot ID")
            if action == "forget":
                db.execute("DELETE FROM boots WHERE id=?", (identifier,))
                return
            if action == "pair":
                if not 0 <= now - row["seen"] < ONLINE:
                    raise ValueError("Pair only a recently seen boot")
                db.execute("UPDATE boots SET paired=1 WHERE id=?", (identifier,))
                return
            if not row["paired"] or now - row["seen"] >= RETENTION:
                raise ValueError("Pair this boot first")
            if action == "assign":
                if not (purpose.strip() and purpose.isascii() and purpose.isprintable()
                        and len(purpose) <= 160):
                    raise ValueError("Use 1-160 printable ASCII characters")
            elif action == "clear":
                purpose = ""
            else:
                raise ValueError("Unknown action")
            db.execute("UPDATE boots SET purpose=? WHERE id=?", (purpose, identifier))


class CheckIn(BaseHTTPRequestHandler):
    def log_message(self, *args):
        # Never log credentials, remote metadata or request strings.
        pass

    def do_POST(self):
        try:
            lengths = self.headers.get_all("Content-Length", [])
            if (len(lengths) != 1 or not re.fullmatch("[0-9]{1,4}", lengths[0])
                    or int(lengths[0]) > 2048 or "Transfer-Encoding" in self.headers
                    or self.headers.get_content_type() != "application/json"):
                raise ValueError
            body = self.rfile.read(int(lengths[0]))
            if len(body) != int(lengths[0]):
                raise ValueError
        except ValueError:
            return self.send_error(400)
        if self.path != "/v1/check-in":
            return self.send_error(404)
        auth = self.headers.get_all("Authorization", [])
        if len(auth) != 1 or not re.fullmatch("Bearer [a-f0-9]{64}", auth[0]):
            return self.send_error(401)
        try:
            result = self.server.registry.check_in(auth[0][7:], json.loads(body))
        except (ValueError, RecursionError):
            return self.send_error(400)
        except (sqlite3.Error, OverflowError):
            return self.send_error(503)
        data = json.dumps(result).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class Server(ThreadingHTTPServer):
    def __init__(self, address, registry, cert, key):
        self.registry = registry
        self.slots = threading.BoundedSemaphore(32)
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls.load_cert_chain(cert, key)
        super().__init__(address, CheckIn)

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        super().process_request(request, address)

    def finish_request(self, request, address):
        try:
            request.settimeout(5)
            with self.tls.wrap_socket(request, server_side=True) as channel:
                super().finish_request(channel, address)
        except OSError:
            pass
        finally:
            self.slots.release()


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=Path("run/controller"))
    commands = parser.add_subparsers(dest="action", required=True)
    serve = commands.add_parser("serve", help="serve HTTPS check-ins only")
    serve.add_argument("--bind", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8443)
    serve.add_argument("--cert", required=True)
    serve.add_argument("--key", required=True)
    commands.add_parser("list", help="show registrations as JSON")
    commands.add_parser("watch", help="emit a JSON snapshot on changes")
    for action in ("pair", "assign", "clear", "forget"):
        cmd = commands.add_parser(action)
        cmd.add_argument("id")
        if action == "assign":
            cmd.add_argument("purpose")
    args = parser.parse_args()
    try:
        registry = Registry(args.state / "registry.sqlite3")
        if args.action == "serve":
            with Server((args.bind, args.port), registry, args.cert, args.key) as server:
                server.serve_forever()
        elif args.action == "list":
            print(json.dumps(registry.listing(), indent=2))
        elif args.action == "watch":
            previous = None
            while True:
                rows = registry.listing()
                snapshot = [dict(r, last_seen=None) for r in rows]
                if previous != snapshot:
                    print(json.dumps(rows), flush=True)
                    previous = snapshot
                time.sleep(2)
        else:
            registry.change(args.action, args.id, getattr(args, "purpose", ""))
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
