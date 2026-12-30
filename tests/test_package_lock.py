"""Offline lock tests, independent of host packages and the root keyring."""
import datetime
from pathlib import Path
import os
import runpy
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

lock = runpy.run_path(str(Path(__file__).resolve().parents[1] / "package-lock.py"))
TEXT = lock["LOCK"].read_text()


class LockTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.epoch, self.tools, self.packages = lock["parse"](TEXT)

    def test_manifest_is_exact_and_order_independent(self):
        manifest = self.tmp / "packages"
        rows = [f"{name} {v[0]}" for name, v in self.packages.items()]
        manifest.write_text("\n".join(reversed(rows)))
        lock["verify"](manifest, self.packages)
        for changed in [rows[1:], rows + rows[:1], rows + ["other 1"], rows[:-1] + [rows[-1] + "0"]]:
            manifest.write_text("\n".join(changed))
            with self.assertRaises(ValueError):
                lock["verify"](manifest, self.packages)

    def test_invalid_locks(self):
        row = TEXT.splitlines()[-1]
        _, _, _, filename, digest = row.split()
        for text in (TEXT + row + "\n", TEXT.replace("roots ", "roots other "),
                     TEXT.replace(filename, "../" + filename), TEXT.replace(digest, "bad"),
                     TEXT.replace("epoch ", "date "), TEXT.replace("tools ", "tools extra=0 ")):
            with self.assertRaises(ValueError):
                lock["parse"](text)

    def test_tool_versions(self):
        match = "\n".join(t.replace("=", " ") for t in reversed(self.tools))
        lock["check_tools"](self.tools, match)
        with self.assertRaises(ValueError):
            lock["check_tools"](self.tools, match + "1")

    def test_no_network_on_miss_or_hash_mismatch(self):
        profile = self.tmp / "profile"
        profile.mkdir()
        with patch.object(subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "Missing offline"):
                lock["obtain"]("absent-test-archive.zst", ["https://example.org/"], True)
            wrong = self.tmp / "wrong"
            wrong.write_bytes(b"mismatch")
            with patch.dict(lock["prepare"].__globals__, obtain=lambda *a: wrong):
                with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                    lock["prepare"](profile, self.packages, True)
            run.assert_not_called()

    def test_update_uses_empty_database_and_never_truncates_on_failure(self):
        db = self.tmp / "sync"
        db.mkdir()
        for repo in ("core.db", "extra.db"):
            (db / repo).touch()
        target = self.tmp / "lock"
        target.write_text("previous")
        def resolve(cmd, **kwargs):
            if cmd[0] == "pacman-conf":
                return str(self.tmp)
            shadow = Path(cmd[cmd.index("--dbpath") + 1])
            self.assertFalse(list((shadow / "local").iterdir()))
            self.assertTrue((shadow / "sync/core.db").exists())
            if "-dd" in cmd:
                return "\n".join(self.tools)
            return "\n".join(reversed(TEXT.splitlines()[3:]))
        date = datetime.datetime.fromtimestamp(self.epoch, datetime.timezone.utc).date()
        with patch.dict(lock["update"].__globals__, LOCK=target):
            with patch.object(subprocess, "check_output", side_effect=resolve):
                lock["update"](date)
            self.assertEqual(target.read_text(), TEXT)
            with patch.object(subprocess, "check_output", side_effect=OSError):
                with self.assertRaises(OSError):
                    lock["update"](date)
            self.assertEqual(target.read_text(), TEXT)

    @unittest.skipUnless(shutil.which("xorriso"), "xorriso required for ISO date comparison")
    def test_iso_dates_and_build_path_exclusion(self):
        # Exercise the actual archiso 92 argument order with two tiny input trees.
        images = []
        for i, name in enumerate(("a", "longer-build-directory")):
            tree = self.tmp / name
            hdt = tree / "boot/syslinux/hdt"
            hdt.mkdir(parents=True)
            (hdt / "modalias.gz").write_text(str(tree))
            (tree / "version").write_text("Outrider")
            os.utime(tree / "version", (self.epoch + i * 60,) * 2)
            image = self.tmp / (name + ".iso")
            subprocess.run(["bash", "-ec", """
                declare -A file_permissions
                source "$1"
                xorriso -no_rc -as mkisofs -rational-rock -output "$2" "$3"
            """, "test", lock["PROFILE"] / "profiledef.sh", image, tree],
                           env=dict(os.environ, SOURCE_DATE_EPOCH=str(self.epoch), TZ="UTC"),
                           capture_output=True, check=True)
            images.append(lock["checksum"](image))
        self.assertEqual(images[0], images[1])
