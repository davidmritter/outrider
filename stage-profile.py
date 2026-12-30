#!/usr/bin/env python3
"""Stage the native Archiso profile with only the selected public keys and runtime."""
import argparse
import base64
import json
import re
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


def unique_fields(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate profile field")
    return dict(pairs)


def selection(keys, profile):
    if profile is None:
        # Keep implicit keys confined to the original no-profile workflow.
        config = dict(version=1, hostname="outrider", modules=["ssh", "workspace"],
                      login_keys=["usb.pub"])
        if (keys / "approver.pub").exists():
            config["modules"].append("decisions")
            config["decision_key"] = "approver.pub"
    else:
        keys = profile.parent
        config = json.loads(profile.read_text(encoding="utf-8"), object_pairs_hook=unique_fields)
    allowed = {"version", "hostname", "label", "modules", "login_keys", "decision_key"}
    if not isinstance(config, dict) or set(config) - allowed:
        raise ValueError("Expected a profile object with only supported fields")
    if type(config.get("version")) is not int or config["version"] != 1:
        raise ValueError("Expected profile version 1")
    host = config.get("hostname")
    if not isinstance(host, str) or not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", host):
        raise ValueError("Expected a lowercase hostname, 1-63 characters")
    label = config.get("label", "OUTRIDER")
    if not isinstance(label, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,31}", label):
        raise ValueError("Invalid dashboard label")
    modules = config.get("modules")
    if (not isinstance(modules, list) or
            any(m not in ("ssh", "workspace", "decisions", "diagnostics") for m in modules)
            or len(set(modules)) != len(modules)):
        raise ValueError("Expected a unique list of supported modules")
    paths = config.get("login_keys", [])
    if not isinstance(paths, list) or bool(paths) != ("ssh" in modules):
        raise ValueError("Provide a nonempty login_keys list exactly when ssh is enabled")
    if "ssh" not in modules and ("workspace" in modules or "decisions" in modules):
        raise ValueError("workspace and decisions require ssh")
    if ("decision_key" in config) != ("decisions" in modules):
        raise ValueError("Provide decision_key exactly when decisions is enabled")

    def read_key(name):
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+[.]pub", name):
            raise ValueError("Use a .pub filename beside the profile")
        path = keys / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Expected a regular public key file at {path}")
        return public_key(path)

    logins = [read_key(name) for name in paths]
    if len(set(logins)) != len(logins):
        raise ValueError("Duplicate login key")
    signer = read_key(config["decision_key"]) if "decisions" in modules else None
    if signer and signer in logins:
        raise ValueError("Use a separate decision key")
    public = dict(version=1, hostname=host, label=label, modules=sorted(modules))
    return public, "".join(sorted(logins)), signer


def stage(dest, keys, profile=None):
    config, login, signer = selection(keys, profile)
    enabled = config["modules"]
    shutil.copytree(ROOT / "archiso", dest, symlinks=True)
    fs = dest / "airootfs"
    (fs / "etc/hostname").write_text(config["hostname"] + "\n")
    (fs / "etc/outrider-profile.json").write_text(json.dumps(config, sort_keys=True) + "\n")
    runtime = ROOT / "runtime"
    (fs / "root/.ssh").mkdir(parents=True)
    (fs / "root/.ssh/authorized_keys").write_text(login)
    if signer:
        (fs / "etc/outrider-approvers").write_text("operator " + signer)
    shutil.copyfile(runtime / "AGENTS.md", fs / "AGENTS.md")
    (fs / "root/AGENTS.md").symlink_to("/AGENTS.md")
    if "diagnostics" in enabled:
        shutil.copyfile(runtime / "outrider_diagnostics.py", fs / "usr/local/bin/outrider_diagnostics.py")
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
    (wants / dashboard).symlink_to("../" + dashboard)
    services = ["systemd-networkd", "systemd-resolved"]
    if "ssh" in enabled:
        (wants / "outrider-display.service").symlink_to("../outrider-display.service")
        services.append("sshd")
    else:
        # The dashboard normally pulls in the fingerprint unit, which wants sshd.
        (units / "outrider-display.service").unlink()
        for unit in ("outrider-display.service", "sshd.service", "sshd.socket", "sshd@.service"):
            (units / unit).symlink_to("/dev/null")
        (fs / "etc/issue").write_text("Outrider | Local dashboard only\n")
    for name in services:
        (wants / f"{name}.service").symlink_to(f"/usr/lib/systemd/system/{name}.service")
    (fs / "etc/resolv.conf").symlink_to("/run/systemd/resolve/stub-resolv.conf")
    generators = fs / "etc/systemd/system-generators"
    generators.mkdir()
    (generators / "systemd-gpt-auto-generator").symlink_to("/dev/null")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="new directory outside archiso/")
    parser.add_argument("--profile", type=Path, help="administrator JSON profile")
    args = parser.parse_args()
    try:
        if args.destination.resolve().is_relative_to(ROOT / "archiso"):
            raise ValueError("Stage outside the source profile")
        stage(args.destination, ROOT / "run", args.profile)
    except (OSError, ValueError) as error:
        parser.error(str(error))
