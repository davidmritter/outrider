import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from controller.asset_identity import collect, fingerprint
from controller.outrider_controller import Registry

UUID = "42bf889f-ab28-4235-a9f8-50eda029e805"
SERIAL = "VM-TEST-101"
CLAIMS = dict(uuid=fingerprint("uuid", UUID), serial=fingerprint("serial", SERIAL))
REPORT = dict(hostname="test", firmware="UEFI", version="dev", asset=CLAIMS)


class AssetTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.db = Registry(self.root / "test.db")
        self.db.add_asset("Field-1", UUID, SERIAL)
        self.db.change_asset("asset-assign", "field-1", "Read the ticket")

    def pair(self, token):
        result = self.db.check_in(token, REPORT)
        self.assertEqual(result, dict(paired=False, purpose=""))
        boot = hashlib.sha256(bytes.fromhex(token)).hexdigest()[:24]
        self.db.change("pair", boot)
        return boot

    def test_probe_and_placeholders(self):
        self.assertEqual(collect(self.root), {})
        for value in ("To Be Filled By O.E.M.", "None", "00000", "Default string",
                      "System Serial Number", "123456789", "invalid\nserial"):
            (self.root / "product_serial").write_text(value)
            self.assertEqual(collect(self.root), {})
        for value in ("0"*32, "F"*32, "bad"):
            with self.assertRaises(ValueError):
                fingerprint("uuid", value)
        (self.root / "product_serial").write_text(" " + SERIAL.lower() + "\n")
        (self.root / "product_uuid").write_text(UUID.upper())
        self.assertEqual(collect(self.root), CLAIMS)

    def test_persistent_assignment_and_override(self):
        token = "1"*64
        with patch("time.time", return_value=10):
            boot = self.pair(token)
            self.assertEqual(self.db.check_in(token, {})["purpose"], "")
            reply = self.db.check_in(token, REPORT)
            self.assertEqual(reply["assignment"], dict(match="matched", asset="Field-1", source="asset"))
            self.db.change("assign", boot, "Local override")
            self.assertEqual(self.db.check_in(token, REPORT)["assignment"]["source"], "boot")
            self.db.change("clear", boot)
            self.assertEqual(self.db.check_in(token, REPORT)["purpose"], "Read the ticket")
        self.db = Registry(self.db.path)
        self.assertEqual(self.db.listing(), [])
        token = "2"*64
        self.pair(token)
        self.assertEqual(self.db.check_in(token, REPORT)["purpose"], "Read the ticket")
        for secret in (SERIAL, UUID, *CLAIMS.values()):
            self.assertNotIn(secret, json.dumps([self.db.listing(), self.db.assets()]))
        self.db.change_asset("asset-clear", "Field-1")
        self.assertEqual(self.db.check_in(token, REPORT)["purpose"], "")
        self.db.change_asset("asset-remove", "Field-1")
        self.assertEqual(self.db.check_in(token, REPORT)["assignment"]["match"], "unknown")

    def test_partial_conflict_and_duplicate(self):
        token = "3"*64
        self.pair(token)
        self.db.add_asset("Field-2", serial="VM-TEST-202")
        other = fingerprint("serial", "VM-TEST-202")
        for match, claims in (("missing", {}), ("missing", dict(uuid=CLAIMS["uuid"])),
                              ("unknown", dict(serial="1"*64)),
                              ("conflict", CLAIMS | dict(serial="1"*64)),
                              ("conflict", CLAIMS | dict(serial=other))):
            result = self.db.check_in(token, REPORT | dict(asset=claims))
            self.assertEqual(result["purpose"], "")
            self.assertEqual(result["assignment"]["match"], match)
        self.db.check_in(token, REPORT)
        second = "4"*64
        other_boot = self.pair(second)
        self.assertEqual(self.db.check_in(second, REPORT)["purpose"], "")
        self.assertEqual(self.db.check_in(token, REPORT)["purpose"], "")
        self.assertTrue(all(row["assignment"]["match"] == "duplicate" for row in self.db.listing()))
        self.db.change("forget", other_boot)
        self.assertEqual(self.db.check_in(token, REPORT)["purpose"], "Read the ticket")

    def test_enrollment_and_validation(self):
        for args in (dict(name="field-1", serial="OTHER"), dict(name="other", uuid=UUID),
                     dict(name="bad name", uuid=UUID), dict(name="other"),
                     dict(name="other", serial=SERIAL.lower())):
            with self.assertRaises(ValueError):
                self.db.add_asset(**args)
        token = "5"*64
        boot = self.pair(token)
        self.db.change_asset("asset-remove", "Field-1")
        with self.assertRaises(ValueError):
            self.db.add_asset("new", boot=boot)
        for bad in (None, [], dict(uuid=UUID), dict(serial=SERIAL), dict(other="0"*64)):
            with self.assertRaises(ValueError):
                self.db.check_in(token, REPORT | dict(asset=bad))
        self.db.check_in(token, REPORT)
        self.db.add_asset("new", boot=boot)
        self.assertEqual(self.db.assets()[0]["identifiers"], ["uuid", "serial"])
        self.assertEqual(self.db.check_in(token, REPORT)["assignment"]["asset"], "new")
