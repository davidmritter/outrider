"""Local controller management. Only the server account needs registry access."""
import contextlib
import grp
import json
import os
import pwd
import re
import socket
import socketserver
import sqlite3
import struct
import sys
import threading
import time


READ = {"list", "watch", "asset-list", "whoami"}
OPERATE = {"pair", "assign", "clear"}
ADMIN = {"forget", "asset-add", "asset-remove", "asset-assign", "asset-clear",
         "grant", "revoke", "roles"}
PERMISSIONS = {
    "viewer": READ,
    "operator": READ | OPERATE,
    "auditor": {"whoami", "audit"},
    "admin": READ | OPERATE | ADMIN | {"audit"},
}
KNOWN = PERMISSIONS["admin"]


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS principals (
        uid INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, role TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS audit (
        seq INTEGER PRIMARY KEY AUTOINCREMENT, timestamp INTEGER NOT NULL,
        uid INTEGER, actor TEXT NOT NULL, role TEXT, action TEXT NOT NULL,
        target TEXT, outcome TEXT NOT NULL)""")


def event(db, action, target=None, *, uid=None, actor="guest", role=None, outcome="ok"):
    db.execute("""INSERT INTO audit(timestamp,uid,actor,role,action,target,outcome)
                  VALUES (?,?,?,?,?,?,?)""",
               (int(time.time()), uid, actor, role, action, target, outcome))


def account(name):
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}", name):
        raise ValueError("Expected a local account name")
    try:
        user = pwd.getpwnam(name)
    except KeyError:
        raise ValueError("Unknown local account") from None
    if user.pw_name != name:
        raise ValueError("Use the canonical account name")
    return user.pw_uid


def initialize(registry, username):
    with registry.transaction() as db:
        if db.execute("SELECT 1 FROM principals").fetchone():
            raise ValueError("Already initialized")
        uid = account(username)
        db.execute("INSERT INTO principals VALUES (?,?,?)", (uid, username, "admin"))
        event(db, "init", username, uid=os.geteuid(), actor=pwd.getpwuid(os.geteuid()).pw_name)


def change_role(db, name, role):
    if role is None:
        if not db.execute("DELETE FROM principals WHERE username=?", (name,)).rowcount:
            raise ValueError("No grant for this account")
    else:
        if role not in PERMISSIONS:
            raise ValueError("Unknown role")
        uid = account(name)
        db.execute("""INSERT INTO principals VALUES (?,?,?)
                      ON CONFLICT(username) DO UPDATE SET uid=excluded.uid,role=excluded.role""",
                   (uid, name, role))
    if not db.execute("SELECT 1 FROM principals WHERE role='admin'").fetchone():
        raise ValueError("Cannot remove the last administrator")


def dispatch(registry, db, action, args, actor, role):
    if action == "whoami":
        return dict(username=actor, role=role, permissions=sorted(PERMISSIONS[role]))
    if action == "roles":
        return [dict(r) for r in db.execute("SELECT * FROM principals ORDER BY username")]
    if action == "audit":
        after, limit = args.get("after", 0), args.get("limit", 100)
        if (type(after) is not int or not 0 <= after < 2**63
                or type(limit) is not int or not 1 <= limit <= 1000):
            raise ValueError("Use a nonnegative cursor and a limit of 1-1000")
        if "before" in args:
            before = args["before"]
            if type(before) is not int or not 0 < before < 2**63 or after:
                raise ValueError("Invalid reverse audit cursor")
            query = "SELECT * FROM audit WHERE seq<?"
            if args.get("changes"):
                query += (" AND (outcome != 'ok' OR action NOT IN "
                          "('list','whoami','watch','roles','asset-list','audit'))")
            return [dict(r) for r in db.execute(query + " ORDER BY seq DESC LIMIT ?",
                                               (before, limit))]
        return [dict(r) for r in db.execute("SELECT * FROM audit WHERE seq>? ORDER BY seq LIMIT ?",
                                            (after, limit))]
    if action in ("grant", "revoke"):
        if action == "grant" and args["role"] not in PERMISSIONS:
            raise ValueError("Unknown role")
        return change_role(db, args["user"], args["role"] if action == "grant" else None)
    if action in ("list", "watch"):
        return registry.listing()
    if action == "asset-list":
        return registry.assets()
    if action == "asset-add":
        return registry.add_asset(args["name"], args.get("uuid"), args.get("serial"), args.get("boot"))
    if action in ("asset-remove", "asset-assign", "asset-clear"):
        return registry.change_asset(action, args["name"], args.get("purpose", ""))
    if action in OPERATE | {"forget"}:
        return registry.change(action, args["id"], args.get("purpose", ""))
    raise ValueError("Unknown action")


def target_for(action, args):
    # Never record the request body, purpose, serial, UUID or boot credential.
    if action in OPERATE | {"forget"}:
        value = args.get("id")
        pattern = "[a-f0-9]{24}"
    elif action in ("grant", "revoke"):
        value = args.get("user")
        pattern = "[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}"
    elif action.startswith("asset-") and action != "asset-list":
        value = args.get("name")
        pattern = "[A-Za-z0-9][A-Za-z0-9._-]{0,47}"
    else:
        return None
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        return None
    if action == "grant" and args.get("role") in PERMISSIONS:
        return value + "/" + args["role"]
    return value


def execute(registry, uid, args, *, continuing=False):
    """Authorize, perform the operation and append its audit row atomically."""
    try:
        actor = pwd.getpwuid(uid).pw_name
    except KeyError:
        actor = ""
    if not isinstance(args, dict) or any(
            value is not None and type(value) not in (str, int) for value in args.values()):
        args = {}
    action = args.get("action")
    if action not in KNOWN:
        action = "invalid"
    target = target_for(action, args)
    with registry.transaction() as db:
        row = db.execute("SELECT role FROM principals WHERE uid=? AND username=?", (uid, actor)).fetchone()
        role = row["role"] if row else None
        details = dict(uid=uid, actor=actor, role=role)
        if action not in PERMISSIONS.get(role, ()):
            event(db, action, target, **details, outcome="denied")
            return {"error": "Permission denied"}
        db.execute("SAVEPOINT operation")
        try:
            result = dispatch(registry.bound(db), db, action, args, actor, role)
        except (KeyError, TypeError, ValueError, sqlite3.IntegrityError, OverflowError) as exc:
            db.execute("ROLLBACK TO operation")
            event(db, action, target, **details, outcome="failed")
            return {"error": str(exc) if type(exc) is ValueError else "Invalid request"}
        if not (continuing and action == "watch"):
            event(db, action, target, **details)
        return {"result": result}


class Handler(socketserver.StreamRequestHandler):
    timeout = 5

    def handle(self):
        peer = struct.Struct("iII")
        credentials = self.request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, peer.size)
        _, uid, _ = peer.unpack(credentials)
        try:
            line = self.rfile.readline(8193)
            args = json.loads(line) if len(line) <= 8192 and line.endswith(b"\n") else {}
        except (ValueError, RecursionError):
            args = {}
        continuing = False
        while True:
            try:
                reply = execute(self.server.registry, uid, args, continuing=continuing)
            except sqlite3.Error:
                reply = {"error": "Controller database unavailable"}
            self.wfile.write(json.dumps(reply).encode() + b"\n")
            if "error" in reply or args.get("action") != "watch":
                break
            continuing = True
            time.sleep(2)


class LocalServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def __init__(self, path, handler):
        self.slots = threading.BoundedSemaphore(32)
        super().__init__(path, handler)

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        super().process_request(request, address)

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()

    def handle_error(self, request, address):
        if not isinstance(sys.exc_info()[1], OSError):
            super().handle_error(request, address)


@contextlib.contextmanager
def management_server(registry, path, group=None):
    with registry.transaction() as db:
        if not db.execute("SELECT 1 FROM principals WHERE role='admin'").fetchone():
            raise ValueError("Run init USER before starting the controller")
    if group and path.parent.resolve() == registry.path.parent.resolve():
        raise ValueError("Use a separate socket directory for delegated operators")
    parent = path.parent.stat()
    if parent.st_uid != os.geteuid() or parent.st_mode & 0o022:
        raise ValueError("Socket directory must be owned by the server and writable only by it")
    with LocalServer(str(path), Handler) as local:
        try:
            local.registry = registry
            if group is not None:
                os.chown(path, -1, grp.getgrnam(group).gr_gid)
            path.chmod(0o660 if group else 0o600)
            thread = threading.Thread(target=local.serve_forever, daemon=True)
            thread.start()
            try:
                yield
            finally:
                local.shutdown()
                thread.join()
        finally:
            path.unlink(missing_ok=True)


def responses(path, args):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(10)
        sock.connect(str(path))
        sock.sendall(json.dumps(args).encode() + b"\n")
        with sock.makefile("rb") as stream:
            while True:
                line = stream.readline()
                if not line:
                    raise ValueError("Controller closed the connection")
                reply = json.loads(line)
                if "error" in reply:
                    raise ValueError(reply["error"])
                yield reply["result"]
                if args["action"] != "watch":
                    return


def request(path, args):
    with contextlib.closing(responses(path, args)) as replies:
        return next(replies)


def client(path, args):
    previous = None
    for result in responses(path, args):
        if args["action"] != "watch":
            if result is not None:
                print(json.dumps(result, indent=2))
            return
        snapshot = [dict(r, last_seen=None) for r in result]
        if previous != snapshot:
            print(json.dumps(result), flush=True)
            previous = snapshot
