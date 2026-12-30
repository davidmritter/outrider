#!/usr/bin/env python3
"""Self-hosted Outrider check-in server and local operator CLI."""
import argparse
from collections import Counter
import contextlib
import copy
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import ssl
import threading
import time

if __package__:
    from . import management
    from .asset_identity import fingerprint
else:
    import management
    from asset_identity import fingerprint

ONLINE = 35
PENDING = 120
RETENTION = 86400


def validate(report):
    required = {"hostname", "firmware", "version"}
    if not isinstance(report, dict):
        raise ValueError("Expected object")
    if not report:
        return
    if (not required <= report.keys() <= required | {"cpus", "memory_mib", "ipv4", "asset"}
            or report["firmware"] not in ("UEFI", "BIOS or unknown")
            or not isinstance(report["hostname"], str)
            or not re.fullmatch("[a-z0-9-]{1,63}", report["hostname"])
            or not isinstance(report["version"], str)
            or not re.fullmatch("[A-Za-z0-9.+-]{1,40}", report["version"])):
        raise ValueError("Invalid summary")
    for name in ("cpus", "memory_mib"):
        if name in report and (type(report[name]) is not int or not 0 < report[name] < 2**48):
            raise ValueError("Invalid hardware count")
    claims = report.get("asset", {})
    if (not isinstance(claims, dict) or claims.keys() - {"uuid", "serial"}
            or any(not isinstance(v, str) or not re.fullmatch("[a-f0-9]{64}", v)
                   for v in claims.values())):
        raise ValueError("Invalid asset fingerprints")
    ips = report.get("ipv4", [])
    if not isinstance(ips, list) or len(ips) > 16:
        raise ValueError("Invalid addresses")
    for addr in ips:
        if not isinstance(addr, str) or str(ipaddress.IPv4Address(addr)) != addr:
            raise ValueError("Invalid address")


def check_purpose(purpose):
    if not (isinstance(purpose, str) and 1 <= len(purpose) <= 160 and purpose.strip()
            and purpose.isascii() and purpose.isprintable()):
        raise ValueError("Use 1-160 printable ASCII characters")


class AssetIndex:
    """Resolve registered evidence against one transaction's live boot reports."""
    def __init__(self, db, now):
        self.registered = {}
        self.assets = {}
        self.live = Counter()
        for row in db.execute("SELECT * FROM assets"):
            self.assets[row["name"]] = row
            for kind in ("uuid", "serial"):
                if row[kind]:
                    self.registered[kind, row[kind]] = row["name"]
        for row in db.execute("SELECT summary FROM boots WHERE paired AND seen>? AND seen<=?",
                              (now - ONLINE, now)):
            self.live.update(json.loads(row["summary"]).get("asset", {}).items())

    def resolve(self, claims, override):
        hits = {self.registered[item] for item in claims.items() if item in self.registered}
        name = ""
        purpose = override
        if not hits:
            match = "unknown" if claims else "missing"
        elif len(hits) > 1:
            match = "conflict"
        else:
            asset = self.assets[hits.pop()]
            required = {k: asset[k] for k in ("uuid", "serial") if asset[k]}
            if any(claims[k] != required[k] for k in required.keys() & claims.keys()):
                match = "conflict"
            elif required.keys() - claims.keys():
                match = "missing"
            elif any(self.live[item] > 1 for item in required.items()):
                match = "duplicate"
            else:
                match = "matched"
                name = asset["name"]
                purpose = override or asset["purpose"]
        source = "boot" if override else "asset" if purpose else "none"
        return dict(purpose=purpose, assignment=dict(match=match, asset=name, source=source))


class Registry:
    def __init__(self, path):
        self.path = path
        self._connection = None
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.transaction() as db:
            management.schema(db)
            db.execute("""CREATE TABLE IF NOT EXISTS boots (
                digest TEXT PRIMARY KEY, id TEXT UNIQUE, seen INTEGER NOT NULL,
                paired INTEGER DEFAULT 0, purpose TEXT DEFAULT '', summary TEXT DEFAULT '{}')""")

            db.execute("""CREATE TABLE IF NOT EXISTS assets (
                name TEXT PRIMARY KEY COLLATE NOCASE, uuid TEXT UNIQUE, serial TEXT UNIQUE,
                purpose TEXT NOT NULL DEFAULT '', CHECK(uuid IS NOT NULL OR serial IS NOT NULL))""")

    def add_asset(self, name, uuid=None, serial=None, boot=None):
        if not re.fullmatch("[A-Za-z0-9][A-Za-z0-9._-]{0,47}", name):
            raise ValueError("Use a 1-48 character asset name starting with a letter or digit")
        claims = {k: fingerprint(k, v) for k, v in (("uuid", uuid), ("serial", serial))
                  if v is not None}
        with self.transaction() as db:
            if boot is not None:
                if claims:
                    raise ValueError("Choose a boot or explicit identifiers")
                row = db.execute("SELECT * FROM boots WHERE id=?", (boot,)).fetchone()
                if not row or not row["paired"] or not 0 <= time.time() - row["seen"] < ONLINE:
                    raise ValueError("Choose a currently online, paired boot")
                claims = json.loads(row["summary"]).get("asset", {})
                index = AssetIndex(db, int(time.time()))
                if any(index.live[item] != 1 for item in claims.items()):
                    raise ValueError("Duplicate online identifiers")
            if not claims:
                raise ValueError("Provide valid system identifiers or a boot reporting them")
            try:
                db.execute("INSERT INTO assets(name,uuid,serial) VALUES (?,?,?)",
                           (name, claims.get("uuid"), claims.get("serial")))
            except sqlite3.IntegrityError as exc:
                raise ValueError("Asset name or identifier already registered") from exc

    def assets(self):
        with self.transaction() as db:
            return [dict(name=r["name"], purpose=r["purpose"],
                         identifiers=[k for k in ("uuid", "serial") if r[k]])
                    for r in db.execute("SELECT * FROM assets ORDER BY name")]

    def change_asset(self, action, name, purpose=""):
        with self.transaction() as db:
            if action == "asset-remove":
                cursor = db.execute("DELETE FROM assets WHERE name=?", (name,))
            else:
                if action == "asset-assign":
                    check_purpose(purpose)
                elif action == "asset-clear":
                    purpose = ""
                else:
                    raise ValueError("Unknown asset action")
                cursor = db.execute("UPDATE assets SET purpose=? WHERE name=?", (purpose, name))
            if not cursor.rowcount:
                raise ValueError("Unknown asset name")

    def bound(self, db):
        """Reuse the authorized transaction in one request without sharing it across threads."""
        scoped = copy.copy(self)
        scoped._connection = db
        return scoped

    @contextlib.contextmanager
    def transaction(self):
        if self._connection is not None:
            yield self._connection
            return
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
                management.event(db, "register", digest[:24])
                return dict(paired=False, purpose="")
            if now - row["seen"] >= ONLINE:
                management.event(db, "reconnect", row["id"])
            db.execute("UPDATE boots SET seen=? WHERE digest=?", (now, digest))
            if row["paired"] and report:
                db.execute("UPDATE boots SET summary=? WHERE digest=?", (json.dumps(report), digest))
                if "asset" in report:
                    result = AssetIndex(db, now).resolve(report["asset"], row["purpose"])
                    return dict(paired=True, **result)
            return dict(paired=bool(row["paired"]), purpose=row["purpose"])

    def listing(self):
        now = int(time.time())
        with self.transaction() as db:
            index = AssetIndex(db, now)
            records = []
            for row in db.execute("SELECT * FROM boots ORDER BY id"):
                age = now - row["seen"]
                if age >= (RETENTION if row["paired"] else PENDING):
                    continue
                summary = json.loads(row["summary"])
                claims = summary.pop("asset", None)
                record = dict(id=row["id"], paired=bool(row["paired"]), last_seen=row["seen"],
                              online=0 <= age < ONLINE, purpose=row["purpose"], summary=summary)
                if claims is not None and record["online"]:
                    record.update(index.resolve(claims, row["purpose"]))
                records.append(record)
            return records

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
                check_purpose(purpose)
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
            with self.server.registry.transaction() as db:
                management.event(db, "check-in", outcome="denied")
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


def stop_server(signum, frame):
    # Leave both server contexts so a normal service restart removes the socket.
    raise KeyboardInterrupt


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=Path("run/controller"))
    parser.add_argument("--socket", type=Path, help="management socket (default STATE/control.sock)")
    commands = parser.add_subparsers(dest="action", required=True)
    init = commands.add_parser("init", help="bootstrap the first administrator once")
    init.add_argument("user")
    web = commands.add_parser("web", help="open a private dashboard on 127.0.0.1")
    web.add_argument("--port", type=int, default=0, help="local port (default automatic)")
    web.add_argument("--demo", action="store_true", help="try a temporary sample fleet")
    serve = commands.add_parser("serve", help="serve HTTPS check-ins and local management")
    serve.add_argument("--group", help="group allowed to connect to the management socket")
    commands.add_parser("whoami", help="show authenticated local identity and permissions")
    commands.add_parser("roles", help="show controller role grants")
    grant = commands.add_parser("grant", help="set a local account's role")
    grant.add_argument("user")
    grant.add_argument("role", choices=sorted(management.PERMISSIONS))
    commands.add_parser("revoke", help="remove a local account's grant").add_argument("user")
    audit = commands.add_parser("audit", help="read audit events in sequence order")
    audit.add_argument("--after", type=int, default=0)
    audit.add_argument("--limit", type=int, default=100)
    serve.add_argument("--bind", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8443)
    serve.add_argument("--cert", required=True)
    serve.add_argument("--key", required=True)
    commands.add_parser("list", help="show registrations as JSON")
    commands.add_parser("watch", help="emit a JSON snapshot on changes")
    commands.add_parser("asset-list", help="list persistent assets and purposes as JSON")
    add = commands.add_parser("asset-add", help="register system UUID, serial, or a verified boot")
    add.add_argument("name")
    add.add_argument("--uuid")
    add.add_argument("--serial")
    add.add_argument("--boot", help="enroll all identifiers reported by a paired online boot")
    for action in ("asset-assign", "asset-clear", "asset-remove"):
        cmd = commands.add_parser(action)
        cmd.add_argument("name")
        if action == "asset-assign":
            cmd.add_argument("purpose")
    for action in ("pair", "assign", "clear", "forget"):
        cmd = commands.add_parser(action)
        cmd.add_argument("id")
        if action == "assign":
            cmd.add_argument("purpose")
    args = parser.parse_args()
    path = args.socket or args.state / "control.sock"
    try:
        if args.action == "web":
            if __package__:
                from . import dashboard
            else:
                import dashboard
            dashboard.run(path, args.port, Registry if args.demo else None)
            return
        if args.action not in ("init", "serve"):
            request = {k: v for k, v in vars(args).items() if k not in ("state", "socket")}
            management.client(path, request)
            return
        args.state.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = args.state.lstat()
        if args.state.is_symlink() or info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise ValueError("Controller state must be a private directory owned by the service account")
        registry = Registry(args.state / "registry.sqlite3")
        if args.action == "init":
            management.initialize(registry, args.user)
            return
        signal.signal(signal.SIGTERM, stop_server)
        with Server((args.bind, args.port), registry, args.cert, args.key) as server:
            with management.management_server(registry, path, args.group):
                server.serve_forever()
    except KeyboardInterrupt:
        pass
    except (OSError, KeyError, ValueError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
