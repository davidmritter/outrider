"""Offline, signed operator decisions. This module never runs proposed actions."""
import json
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
import time

NAMESPACE = "outrider-decision-v1"
SIGNERS = Path("/etc/outrider-approvers")


def available():
    return SIGNERS.is_file() and bool(shutil.which("ssh-keygen"))


def boot_id():
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def refresh(item):
    proposal = item.get("decision")
    if proposal and proposal["status"] == "pending":
        if item["phase"] != "running":
            proposal["status"] = "cancelled"
        elif proposal["boot"] != boot_id() or time.monotonic() >= proposal["deadline"]:
            proposal["status"] = "expired"


def propose(item, text, ttl):
    if not available():
        raise ValueError("Decision verification is not configured")
    if not 1 <= len(text) <= 240 or not text.isascii() or not text.isprintable() or not text.strip():
        raise ValueError("Provide 1-240 printable ASCII characters")
    refresh(item)
    if item.get("decision", {}).get("status") not in (None, "expired"):
        raise ValueError("Operation already has a decision or pending proposal")
    item["decision"] = dict(status="pending", boot=boot_id(), operation=item["id"],
                            title=item["title"], proposal=text, nonce=secrets.token_hex(16),
                            deadline=time.monotonic() + ttl)


def payload(item, choice):
    refresh(item)
    proposal = item.get("decision", {})
    if proposal.get("status") != "pending" or choice not in ("approve", "deny"):
        raise ValueError("No matching pending proposal or invalid choice")
    content = dict(proposal, choice=choice, namespace=NAMESPACE)
    del content["status"]
    return (json.dumps(content, sort_keys=True, separators=(",", ":")) + "\n").encode()


def verify(item, choice, signature):
    message = payload(item, choice)
    if not available() or not 0 < len(signature) <= 4096:
        raise ValueError("Verifier unavailable or invalid signature size")
    with tempfile.NamedTemporaryFile() as proof:
        proof.write(signature)
        proof.flush()
        try:
            subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(SIGNERS),
                            "-I", "operator", "-n", NAMESPACE, "-s", proof.name],
                           input=message, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           check=True, timeout=5)
        except subprocess.SubprocessError as exc:
            raise ValueError("Decision signature rejected") from exc
    # Verification can take time. Check expiry again before committing the result.
    payload(item, choice)
    item["decision"].update(status="approved" if choice == "approve" else "denied",
                            choice=choice, signature=signature.decode("ascii"))
