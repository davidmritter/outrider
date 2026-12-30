"""Optional outbound controller link. Remote data is display-only."""
import hashlib
import http.client
import json
import os
import re
from pathlib import Path
import secrets
import ssl
import subprocess
import time
from urllib.parse import urlsplit

STATE = Path("/run/outrider-link")
INTERVAL = 10


def identity(folder):
    # Retain across service restarts on this boot only. Never export to status.
    path = folder / "identity"
    if not path.exists():
        with path.open("xb") as out:
            os.fchmod(out.fileno(), 0o600)
            out.write(secrets.token_bytes(32))
    key = path.read_bytes()
    if len(key) != 32:
        raise ValueError("Invalid boot identity")
    return key.hex(), hashlib.sha256(key).hexdigest()[:24]


def summary(profile, version):
    options = profile["controller"]
    report = dict(hostname=profile["hostname"], version=version,
                  firmware="UEFI" if Path("/sys/firmware/efi").exists() else "BIOS or unknown")
    if options["share_hardware"]:
        mem = Path("/proc/meminfo").read_text().splitlines()
        report.update(cpus=os.cpu_count(), memory_mib=next(
            int(line.split()[1]) // 1024 for line in mem if line.startswith("MemTotal:")))
    if options["share_ipv4"]:
        links = subprocess.check_output(["ip", "-j", "-4", "address", "show", "scope", "global"],
                                        timeout=3, stderr=subprocess.DEVNULL)
        report["ipv4"] = [a["local"] for link in json.loads(links)
                          for a in link.get("addr_info", []) if a["scope"] == "global"][:16]
    if options.get("share_asset"):
        try:
            report["asset"] = json.loads(Path("/run/outrider-asset/claims.json").read_text())
        except (OSError, ValueError):
            report["asset"] = {}
    return report


def exchange(url, context, token, data):
    endpoint = urlsplit(url)
    if endpoint.scheme != "https":
        raise ValueError("HTTPS required")
    conn = http.client.HTTPSConnection(endpoint.hostname, endpoint.port, context=context, timeout=5)
    try:
        conn.request("POST", "/v1/check-in", json.dumps(data).encode(),
                     {"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("Check-in rejected")
        body = response.read(2049)
        if len(body) > 2048:
            raise ValueError("Oversize reply")
        reply = json.loads(body)
        if isinstance(reply, dict) and "assignment" in reply:
            details = reply["assignment"]
            if ("asset" not in data or reply.get("paired") is not True
                    or not isinstance(details, dict) or set(details) != {"match", "asset", "source"}
                    or details["match"] not in ("unknown", "missing", "conflict", "duplicate", "matched")
                    or details["source"] not in ("none", "boot", "asset")
                    or not isinstance(details["asset"], str)
                    or not re.fullmatch("[A-Za-z0-9._-]{0,48}", details["asset"])
                    or bool(details["asset"]) != (details["match"] == "matched")
                    or (details["source"] == "asset" and not details["asset"])
                    or (details["source"] == "none") != (not reply.get("purpose"))):
                raise ValueError("Invalid asset assignment")
        if not isinstance(reply, dict) or set(reply) - {"assignment"} != {"paired", "purpose"}:
            raise ValueError("Invalid response")
        purpose = reply["purpose"]
        if (type(reply["paired"]) is not bool or not isinstance(purpose, str)
                or len(purpose) > 160 or not purpose.isascii() or not purpose.isprintable()
                or (purpose and not reply["paired"])):
            raise ValueError("Invalid purpose")
        return reply
    finally:
        conn.close()


def status(folder=STATE):
    try:
        data = json.loads((folder / "status.json").read_text())
        if time.monotonic() - data.pop("updated") > 35:
            data.update(state="offline", purpose="")
            data.pop("assignment", None)
        return data
    except (OSError, ValueError, KeyError):
        return dict(state="waiting", id="", purpose="")


def main():
    profile = json.loads(Path("/etc/outrider-profile.json").read_text())
    options = profile["controller"]
    version = subprocess.check_output(["/usr/local/bin/outrider", "--version"], text=True).strip()
    context = ssl.create_default_context(cafile="/etc/outrider-controller.crt")
    token, identifier = identity(STATE)
    paired = False
    while True:
        details = {}
        try:
            data = summary(profile, version) if paired else {}
            reply = exchange(options["url"], context, token, data)
            paired = reply["paired"]
            state = "paired" if paired else "pending"
            purpose = reply["purpose"]
            if "assignment" in reply:
                details["assignment"] = reply["assignment"]
        except (OSError, ValueError, http.client.HTTPException, subprocess.SubprocessError):
            state, purpose, paired = "offline", "", False
        tmp = STATE / "status.tmp"
        tmp.write_text(json.dumps(dict(id=identifier, state=state, purpose=purpose,
                                       updated=time.monotonic(), **details)))
        tmp.chmod(0o644)
        tmp.replace(STATE / "status.json")
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
