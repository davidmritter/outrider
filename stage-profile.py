#!/usr/bin/env python3
"""Stage the native Archiso profile with only the selected public keys and runtime."""
import argparse
import base64
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parent
MODULES = ("outrider", "outrider_decisions.py", "outrider_events.py",
           "outrider_media.py", "outrider_view.py")


def public_key(path):
    lines = path.read_text().splitlines()
    if len(lines) != 1:
        raise ValueError(f"Expected one public key in {path}")
    fields = lines[0].split()
    if len(fields) < 2 or fields[0] != "ssh-ed25519":
        raise ValueError(f"Expected an Ed25519 public key in {path}")
    raw = base64.b64decode(fields[1], validate=True)
    if len(raw) != 51 or not raw.startswith(b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20"):
        raise ValueError(f"Invalid Ed25519 public key in {path}")
    return "ssh-ed25519 " + base64.b64encode(raw).decode() + "\n"


def stage(dest, keys):
    login = public_key(keys / "usb.pub")
    approver = keys / "approver.pub"
    signer = public_key(approver) if approver.exists() else None
    if signer == login:
        raise ValueError("Use a separate decision key")
    shutil.copytree(ROOT / "archiso", dest, symlinks=True)
    fs = dest / "airootfs"
    runtime = ROOT / "runtime"
    (fs / "root/.ssh").mkdir(parents=True)
    (fs / "root/.ssh/authorized_keys").write_text(login)
    if signer:
        (fs / "etc/outrider-approvers").write_text("operator " + signer)
    shutil.copyfile(runtime / "AGENTS.md", fs / "AGENTS.md")
    (fs / "root/AGENTS.md").symlink_to("/AGENTS.md")
    for name in MODULES:
        shutil.copyfile(runtime / name, fs / "usr/local/bin" / name)
    units = fs / "etc/systemd/system"
    # A live system must boot unattended, including with no network or keyboard.
    (fs / "etc/localtime").symlink_to("/usr/share/zoneinfo/UTC")
    (units / "systemd-firstboot.service").symlink_to("/dev/null")
    dashboard = "outrider-dashboard.service"
    shutil.copyfile(runtime / dashboard, units / dashboard)
    wants = units / "multi-user.target.wants"
    wants.mkdir()
    for name in (dashboard, "outrider-display.service"):
        (wants / name).symlink_to("../" + name)
    for name in ("sshd", "systemd-networkd", "systemd-resolved"):
        (wants / f"{name}.service").symlink_to(f"/usr/lib/systemd/system/{name}.service")
    (fs / "etc/resolv.conf").symlink_to("/run/systemd/resolve/stub-resolv.conf")
    generators = fs / "etc/systemd/system-generators"
    generators.mkdir()
    (generators / "systemd-gpt-auto-generator").symlink_to("/dev/null")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="new directory outside archiso/")
    args = parser.parse_args()
    try:
        if args.destination.resolve().is_relative_to(ROOT / "archiso"):
            raise ValueError("Stage outside the source profile")
        stage(args.destination, ROOT / "run")
    except (OSError, ValueError) as error:
        parser.error(str(error))
