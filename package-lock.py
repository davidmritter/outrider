#!/usr/bin/env python3
"""Resolve deliberate updates, prepare a locked local repository and verify manifests."""
import argparse
import datetime
import difflib
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent
PROFILE = ROOT / "archiso"
LOCK = PROFILE / "packages.lock"
CACHE = ROOT / "cache/packages"
TOOLS = ("arch-install-scripts", "archiso", "dosfstools", "libisoburn", "mtools",
         "pacman", "squashfs-tools")


def roots():
    return sorted((PROFILE / "packages.x86_64").read_text().split())


def parse(text):
    header, requested, builder, *rows = text.splitlines()
    if not re.fullmatch(r"epoch [0-9]{10}", header):
        raise ValueError("Invalid lock epoch")
    if requested != "roots " + " ".join(roots()):
        raise ValueError("Package selection changed. Run the explicit lock update.")
    tag, *tools = builder.split()
    if tag != "tools" or [t.partition("=")[0] for t in tools] != list(TOOLS):
        raise ValueError("Invalid builder tool list")
    packages = parse_packages(rows)
    if not set(roots()).issubset(packages):
        raise ValueError("Missing required packages in lock")
    return int(header.split()[1]), tools, packages


def parse_packages(rows):
    packages = {}
    for row in rows:
        name, version, repo, filename, digest = row.split()
        if (name in packages or not re.fullmatch(r"[a-z0-9][a-z0-9+_.-]*", name)
                or not re.fullmatch(r"[A-Za-z0-9+_.:~-]+", version)
                or repo not in ("core", "extra")
                or filename not in (f"{name}-{version}-{a}.pkg.tar.zst" for a in ("any", "x86_64"))
                or not re.fullmatch("[a-f0-9]{64}", digest)):
            raise ValueError(f"Invalid or duplicate lock entry for {name}")
        packages[name] = version, repo, filename, digest
    return packages


def update(date):
    # An empty local database prevents packages installed on the builder from
    # satisfying dependencies. Never refresh or modify the host pacman database.
    epoch = int(datetime.datetime.combine(date, datetime.time(), datetime.timezone.utc).timestamp())
    db = Path(subprocess.check_output(["pacman-conf", "DBPath"], text=True).strip())
    with tempfile.TemporaryDirectory() as temp:
        sync = Path(temp) / "sync"
        sync.mkdir()
        (Path(temp) / "local").mkdir()
        for repo in ("core.db", "extra.db"):
            shutil.copyfile(db / "sync" / repo, sync / repo)
        cmd = ["pacman", "-Sp", "--config", PROFILE / "update.conf", "--noconfirm",
               "--dbpath", temp, "--print-format"]
        rows = subprocess.check_output(cmd + ["%n %v %r %f %h", "--", *roots()],
                                       text=True).splitlines()
        tools = subprocess.check_output(cmd + ["%n=%v", "-dd", "--", *TOOLS],
                                        text=True).splitlines()
    text = (f"epoch {epoch}\nroots {' '.join(roots())}\ntools {' '.join(sorted(tools))}\n"
            + "".join(row + "\n" for row in sorted(rows)))
    _, _, packages = parse(text)
    with tempfile.NamedTemporaryFile("w", dir=LOCK.parent, delete=False) as out:
        out.write(text)
    os.chmod(out.name, 0o644)
    os.replace(out.name, LOCK)
    print(f"Resolved {len(packages)} packages. Review git diff -- archiso/packages.lock")


def checksum(path):
    h = hashlib.sha256()
    with path.open("rb") as src:
        for block in iter(lambda: src.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def obtain(filename, urls, offline):
    for directory in (CACHE, Path("/var/cache/pacman/pkg")):
        path = directory / filename
        if path.is_file() and os.access(path, os.R_OK):
            return path
    if offline:
        raise ValueError(f"Missing offline input: {filename}")
    CACHE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=CACHE) as temp:
        for url in urls:
            result = subprocess.run(["curl", "--proto", "=https", "-fsSL", "--retry", "2",
                                     "-o", Path(temp) / filename, url + filename])
            if result.returncode == 0:
                os.replace(Path(temp) / filename, CACHE / filename)
                return CACHE / filename
    raise ValueError(f"Cannot fetch locked input {filename}")


def copy_inputs(repo, packages, offline):
    repo.mkdir()
    archives = []
    for name, (_, source, filename, digest) in packages.items():
        urls = [f"https://geo.mirror.pkgbuild.com/{source}/os/x86_64/",
                f"https://archive.archlinux.org/packages/{name[0]}/{name}/"]
        for suffix in ("", ".sig"):
            path = obtain(filename + suffix, urls, offline)
            shutil.copyfile(path, repo / (filename + suffix))
        if checksum(repo / filename) != digest:
            raise ValueError(f"SHA-256 mismatch: {filename}")
        archives.append(filename)
    return archives


def prepare(profile, packages, offline):
    repo = profile.parent / "repo"
    archives = copy_inputs(repo, packages, offline)
    subprocess.run(["repo-add", "-q", "--include-sigs", "outrider.db.tar.gz", *archives],
                   cwd=repo, check=True, stdout=subprocess.DEVNULL)
    # Only this repository is visible to the installer. Pacman still checks
    # every package signature against the builder's trusted Arch keyring.
    (profile / "pacman.conf").write_text(
        "[options]\nArchitecture = x86_64\nSigLevel = Required DatabaseOptional\n"
        f"CacheDir = {repo}\n[outrider]\nServer = {repo.as_uri()}\n")


def check_tools(tools, installed):
    versions = {line.replace(" ", "=", 1) for line in installed.splitlines()}
    missing = sorted(set(tools) - versions)
    if missing:
        raise ValueError("Builder requires " + ", ".join(missing) +
                         ". Use a matching builder or deliberately refresh the lock.")


def verify(manifest, packages):
    expected = sorted(f"{name} {entry[0]}" for name, entry in packages.items())
    actual = sorted(manifest.read_text().splitlines())
    if actual != expected:
        raise ValueError("\n".join(difflib.unified_diff(expected, actual, "lock", "ISO", lineterm="")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("update").add_argument("date", type=datetime.date.fromisoformat,
                                               help="new release epoch date (YYYY-MM-DD UTC)")
    commands.add_parser("verify").add_argument("manifest", type=Path)
    stage = commands.add_parser("prepare")
    stage.add_argument("profile", type=Path)
    stage.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    if args.action == "update":
        update(args.date)
        return
    epoch, tools, packages = parse(LOCK.read_text())
    if args.action == "verify":
        verify(args.manifest, packages)
    else:
        installed = subprocess.check_output(["pacman", "-Q", "--", *TOOLS], text=True)
        check_tools(tools, installed)
        prepare(args.profile.resolve(), packages, args.offline)
        # A checkout can predate the lock. Normalize all staged input mtimes.
        for path in args.profile.rglob("*"):
            os.utime(path, (epoch, epoch), follow_symlinks=False)
        print(epoch)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"package-lock: {error}")
