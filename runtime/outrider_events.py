"""Boot-local agent events and a separate, advisory console mailbox."""
import fcntl
import json
import os
from pathlib import Path
import secrets
import stat
import tempfile
import time

import outrider_decisions as decisions

STATE = Path("/run/outrider")
MAILBOX = Path("/run/outrider-console")


def clean(value):
    # One printable ASCII character per terminal cell.
    return "".join(c for c in " ".join(str(value).split()).encode(
        "ascii", "replace").decode() if " " <= c <= "~")[:240]


def read_state(folder):
    try:
        state = json.loads((folder / "state.json").read_text())
        state.setdefault("operations", {})
        for item in state["operations"].values():
            decisions.refresh(item)
        return state
    except FileNotFoundError:
        return {"operation": "Waiting for instructions", "percent": None, "messages": [], "operations": {}}


def save(path, data):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as tmp:
        json.dump(data, tmp)
        os.fchmod(tmp.fileno(), 0o644)
    os.replace(tmp.name, path)


def mailbox(folder):
    return MAILBOX if folder == STATE else folder


def answer(folder, request_id, choice):
    # Only the console writes here. Never write to the privileged event log.
    request = question(folder, read_state(folder))
    if request and request["id"] == request_id and request["status"] == "pending":
        save(mailbox(folder) / "reply", [request_id, choice, time.monotonic()])


def question(folder, state):
    request = state.get("request")
    if not request or request["status"] != "pending":
        return request
    # Treat the unprivileged reply as untrusted, even when polled by root.
    try:
        fd = os.open(mailbox(folder) / "reply", os.O_NOFOLLOW | os.O_NONBLOCK | os.O_RDONLY)
        with os.fdopen(fd, "rb") as stream:
            if stat.S_ISREG(os.fstat(fd).st_mode):
                reply = json.loads(stream.read(256))
                if (isinstance(reply, list) and len(reply) == 3 and
                        reply[0] == request["id"] and reply[1] in ("yes", "no") and
                        type(reply[2]) in (float, int) and
                        request["created"] <= reply[2] < request["deadline"] and
                        reply[2] <= time.monotonic()):
                    return dict(request, status="answered", answer=reply[1])
    except (OSError, ValueError):
        pass
    if time.monotonic() >= request["deadline"]:
        return dict(request, status="expired")
    return request


def running(state, op):
    item = state["operations"].get(op)
    if not item or item["phase"] != "running":
        raise ValueError("Unknown or closed operation")
    return item


def record(folder, action, value, percent=None, warning=False, ttl=120, op=None, signature=None):
    if action == "ask" and len(value) > 160:
        raise ValueError("Question exceeds 160 characters")
    if action != "propose":
        value = clean(value)
    if not value:
        raise ValueError("Provide printable text")
    folder.mkdir(mode=0o755, exist_ok=True)
    if folder == STATE and os.geteuid() == 0:
        folder.chmod(0o755)
    with (folder / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = read_state(folder)
        event = dict(time=time.strftime("%H:%M:%S"), kind=action, text=value,
                     warning=warning or action == "fail", percent=percent)
        operations = state["operations"]
        if action == "start":
            if len(operations) >= 32:
                oldest = next((k for k, v in operations.items() if v["phase"] != "running"), None)
                if not oldest:
                    raise ValueError("32 operations already running")
                del operations[oldest]
            op = secrets.token_hex(8)
            operations[op] = dict(id=op, title=value, phase="running", percent=None, text=value)
        if op is not None:
            item = running(state, op)
            event["op"] = op
            if action == "propose":
                decisions.propose(item, value, ttl)
                event["text"] = "Decision requested: " + value
            elif action == "decide":
                decisions.verify(item, value, signature)
                event["text"] = "Signed decision: " + value
            elif action in ("progress", "finish", "fail"):
                phase = {"progress": "running", "finish": "completed", "fail": "failed"}
                item.update(text=value, percent=percent, phase=phase[action])
                decisions.refresh(item)
        elif action in ("ask", "cancel"):
            current = question(folder, state)
            pending = current and current["status"] == "pending"
            if action == "ask":
                if pending:
                    raise ValueError("A question is already pending")
                now = time.monotonic()
                current = dict(id=secrets.token_hex(8), text=value, status="pending",
                               created=now, deadline=now + ttl, advisory=True)
            else:
                if not pending or current["id"] != value:
                    raise ValueError("No matching pending question")
                current = dict(current, status="cancelled")
            state["request"] = current
            event["request_id"] = current["id"]
        elif action != "message":
            phase = {"progress": "running", "finish": "completed", "fail": "failed"}
            state.update(operation=value, percent=percent, phase=phase.get(action, "status"))
        state["messages"] = (state["messages"] + [event])[-50:]
        save(folder / "state.json", state)
        return operations[op] if op is not None else state.get("request")
