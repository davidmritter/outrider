#!/usr/bin/env python3
"""Stage the native Archiso profile with only the selected public keys and runtime."""
import argparse
import base64
import json
import re
from pathlib import Path
import shutil
import ssl
from urllib.parse import urlsplit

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


def controller_settings(options, directory):
    fields = {"url", "ca", "share_hardware", "share_ipv4", "share_asset"}
    if not isinstance(options, dict) or set(options) - fields:
        raise ValueError("Expected controller settings")
    url = options.get("url")
    if (not isinstance(url, str) or not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?", url)
            or urlsplit(url).port == 0):
        raise ValueError("Expected https://HOST with optional port")
    name = options.get("ca")
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+[.]crt", name):
        raise ValueError("Provide a .crt trust certificate beside the profile")
    path = directory / name
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected a regular CA file")
    pem = path.read_text(encoding="ascii")
    # Stage only a single canonical public certificate, never an entire bundle.
    cert = ssl.DER_cert_to_PEM_cert(ssl.PEM_cert_to_DER_cert(pem))
    if pem.strip() != cert.strip():
        raise ValueError("Expected one PEM certificate")
    ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT).load_verify_locations(cadata=cert)
    flags = {key: options.get(key, False) for key in ("share_hardware", "share_ipv4", "share_asset")}
    if any(type(value) is not bool for value in flags.values()):
        raise ValueError("Controller reporting flags must be boolean")
    return dict(url=url, **flags), cert


def wifi_settings(directory, names):
    if not isinstance(names, list) or not 1 <= len(names) <= 16:
        raise ValueError("Provide 1-16 private .wifi files")
    seen = set()
    blocks = []
    for name in names:
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+[.]wifi", name):
            raise ValueError("Use a .wifi filename beside the profile")
        path = directory / name
        if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
            raise ValueError("Expected a private regular .wifi file (chmod 600)")
        try:
            entry = json.loads(path.read_bytes(), object_pairs_hook=unique_fields)
            if not isinstance(entry, dict) or set(entry) != {"ssid", "psk"}:
                raise ValueError
            ssid = entry["ssid"]
            if (not isinstance(ssid, str) or not ssid.isprintable()
                    or not 1 <= len(ssid.encode()) <= 32 or ssid in seen
                    or not isinstance(entry["psk"], str)
                    or not re.fullmatch("[0-9a-f]{64}", entry["psk"])):
                raise ValueError
        except (ValueError, RecursionError):
            raise ValueError("Invalid or duplicate network. Recreate with ./outrider-setup wifi") from None
        seen.add(ssid)
        blocks.append("network={\n    ssid=" + ssid.encode().hex() +
                      "\n    proto=RSN\n    key_mgmt=WPA-PSK\n    pairwise=CCMP\n    psk=" +
                      entry["psk"] + "\n}\n")
    return "".join(blocks)


def stage_wifi(dest, fs, settings, mdns):
    # Create with restrictive permissions even when staging in a shared directory.
    import os
    path = fs / "etc/outrider-wifi.conf"
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as out:
        out.write(settings)
    with (dest / "profiledef.sh").open("a") as profile:
        profile.write('\nfile_permissions["/etc/outrider-wifi.conf"]="0:0:600"\n')
    rules = fs / "etc/udev/rules.d"
    rules.mkdir(parents=True, exist_ok=True)
    (rules / "90-outrider-wifi.rules").write_text(
        'ACTION=="add", SUBSYSTEM=="net", ENV{DEVTYPE}=="wlan", TAG+="systemd", '
        'ENV{SYSTEMD_WANTS}+="outrider-wifi@$name.service"\n')
    (fs / "etc/systemd/system/outrider-wifi@.service").write_text("""[Unit]
Description=Outrider wireless connection on %I
BindsTo=sys-subsystem-net-devices-%i.device
After=sys-subsystem-net-devices-%i.device

[Service]
ExecStart=/usr/bin/wpa_supplicant -q -Dnl80211 -i%I -c/etc/outrider-wifi.conf
Restart=on-failure
RestartSec=5
""")
    (fs / "etc/systemd/network/15-wifi.network").write_text(
        "[Match]\nType=wlan\n\n[Link]\nRequiredForOnline=no\n\n[Network]\nDHCP=yes\n"
        + ("MulticastDNS=yes\n" if mdns else "") + "\n[DHCPv4]\nRouteMetric=600\n")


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
    return validate_profile(keys, config)


def validate_profile(keys, config):
    allowed = {"version", "hostname", "label", "modules", "login_keys", "decision_key", "controller", "wifi"}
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
            any(m not in ("ssh", "workspace", "decisions", "diagnostics", "controller", "mdns", "wifi") for m in modules)
            or len(set(modules)) != len(modules)):
        raise ValueError("Expected a unique list of supported modules")
    if "mdns" in modules and len(host) > 54:
        raise ValueError("Use at most 54 hostname characters to leave room for the mDNS suffix")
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
    if ("controller" in config) != ("controller" in modules):
        raise ValueError("Provide controller settings exactly when its module is enabled")
    certificate = None
    if "controller" in modules:
        public["controller"], certificate = controller_settings(config["controller"], keys)
    if ("wifi" in config) != ("wifi" in modules):
        raise ValueError("Provide wifi files exactly when the wifi module is enabled")
    wifi = wifi_settings(keys, config["wifi"]) if "wifi" in modules else None
    return public, "".join(sorted(logins)), signer, certificate, wifi


def stage_discovery(fs, config):
    modules = config["modules"]
    enabled = "mdns" in modules
    # A shared image needs distinct host labels. systemd expands the wildcard
    # at boot, so staging never depends on the builder's own identity.
    suffix = "-????????" if enabled else ""
    (fs / "etc/hostname").write_text(config["hostname"] + suffix + "\n")
    systemd = fs / "etc/systemd"
    resolved = systemd / "resolved.conf.d"
    resolved.mkdir(exist_ok=True)
    mode = "yes" if enabled else "no"
    (resolved / "90-outrider.conf").write_text(f"[Resolve]\nMulticastDNS={mode}\n")
    if not enabled:
        return
    network = systemd / "network/20-ethernet.network.d"
    network.mkdir(exist_ok=True)
    (network / "90-outrider.conf").write_text("[Network]\nMulticastDNS=yes\n")
    if "ssh" in modules:
        services = systemd / "dnssd"
        services.mkdir(exist_ok=True)
        (services / "outrider.dnssd").write_text(
            "[Service]\nName=%H\nType=_outrider._tcp\nPort=22\nTxtText=transport=ssh\n")


def stage(dest, keys, profile=None):
    config, login, signer, certificate, wifi = selection(keys, profile)
    enabled = config["modules"]
    shutil.copytree(ROOT / "archiso", dest, symlinks=True)
    fs = dest / "airootfs"
    stage_discovery(fs, config)
    if wifi:
        print("Warning: this image contains reusable Wi-Fi credentials. Keep it private.")
        stage_wifi(dest, fs, wifi, "mdns" in enabled)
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
    if certificate:
        # A dynamic user with a preserved RuntimeDirectory would put its
        # status under /run/private, inaccessible to the tty1 dashboard.
        users = fs / "etc/sysusers.d"
        users.mkdir(exist_ok=True)
        (users / "outrider-link.conf").write_text('u outrider-link - "Outrider check-in"\n')
        (fs / "etc/outrider-controller.crt").write_text(certificate)
        shutil.copyfile(runtime / "outrider_link.py", fs / "usr/local/bin/outrider_link.py")
        unit = "outrider-link.service"
        shutil.copyfile(runtime / unit, units / unit)
        (wants / unit).symlink_to("../" + unit)
        if config["controller"]["share_asset"]:
            shutil.copyfile(ROOT / "controller/asset_identity.py", fs / "usr/local/bin/asset_identity.py")
            asset = "outrider-asset.service"
            shutil.copyfile(runtime / asset, units / asset)
            (wants / asset).symlink_to("../" + asset)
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
