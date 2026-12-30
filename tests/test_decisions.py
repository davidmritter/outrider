import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))
import outrider_decisions as decisions
from outrider_events import answer, read_state, record


class DecisionsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.key = self.root / "signer"
        self.other = self.root / "other"
        for path in (self.key, self.other):
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", path], check=True)
        signers = self.root / "allowed"
        signers.write_text("operator " + self.key.with_suffix(".pub").read_text())
        override = patch.object(decisions, "SIGNERS", signers)
        override.start()
        self.addCleanup(override.stop)
        self.op = record(self.root, "start", "Review")["id"]

    def sign(self, data, key=None):
        return subprocess.check_output(["ssh-keygen", "-Y", "sign", "-f", key or self.key,
                                        "-n", decisions.NAMESPACE], input=data, stderr=subprocess.DEVNULL)

    def test_bound_choice_and_one_use(self):
        item = record(self.root, "propose", "Inspect only", op=self.op)
        payload = decisions.payload(item, "approve")
        proof = self.sign(payload)
        for choice, signature in [("deny", proof), ("approve", self.sign(payload, self.other)),
                                  ("approve", self.sign(payload.replace(b"only", b"all"))),
                                  ("approve", b"yes")]:
            with self.assertRaises(ValueError):
                record(self.root, "decide", choice, op=self.op, signature=signature)
        question = record(self.root, "ask", "Agree?")
        answer(self.root, question["id"], "yes")
        self.assertEqual(read_state(self.root)["operations"][self.op]["decision"]["status"], "pending")
        result = record(self.root, "decide", "approve", op=self.op, signature=proof)
        self.assertEqual(result["decision"]["status"], "approved")
        with self.assertRaises(ValueError):
            record(self.root, "decide", "approve", op=self.op, signature=proof)

    def test_expiry_boot_and_scope(self):
        item = record(self.root, "propose", "Inspect only", op=self.op)
        proof = self.sign(decisions.payload(item, "deny"))
        with patch.object(decisions, "boot_id", return_value="different"):
            with self.assertRaises(ValueError):
                record(self.root, "decide", "deny", op=self.op, signature=proof)
        with patch.object(decisions.time, "monotonic", return_value=item["decision"]["deadline"]):
            with self.assertRaises(ValueError):
                record(self.root, "decide", "deny", op=self.op, signature=proof)
        other = record(self.root, "start", "Review")["id"]
        record(self.root, "propose", "Inspect only", op=other)
        with self.assertRaises(ValueError):
            record(self.root, "decide", "deny", op=other, signature=proof)
        result = record(self.root, "finish", "Done", op=other)
        self.assertEqual(result["decision"]["status"], "cancelled")
        result = record(self.root, "decide", "deny", op=self.op, signature=proof)
        self.assertEqual(result["decision"]["status"], "denied")

    def test_fail_closed(self):
        for text in [" ", "a"*241, "target\nname", "é"]:
            with self.assertRaises(ValueError):
                record(self.root, "propose", text, op=self.op)
        decisions.SIGNERS.unlink()
        with self.assertRaises(ValueError):
            record(self.root, "propose", "Inspect", op=self.op)

    def test_capacity_keeps_live_jobs(self):
        for n in range(31):
            record(self.root, "start", str(n))
        with self.assertRaises(ValueError):
            record(self.root, "start", "Overflow")
        record(self.root, "finish", "Done", op=self.op)
        record(self.root, "start", "Replacement")
        operations = read_state(self.root)["operations"]
        self.assertEqual(len(operations), 32)
        self.assertNotIn(self.op, operations)

    def test_replaced_proposal_rejects_old_signature(self):
        first = record(self.root, "propose", "Review", op=self.op)
        proof = self.sign(decisions.payload(first, "approve"))
        with self.assertRaises(ValueError):
            record(self.root, "propose", "Replace", op=self.op)
        with patch.object(decisions.time, "monotonic", return_value=first["decision"]["deadline"]):
            second = record(self.root, "propose", "Review", op=self.op)
            self.assertNotEqual(first["decision"]["nonce"], second["decision"]["nonce"])
            with self.assertRaises(ValueError):
                record(self.root, "decide", "approve", op=self.op, signature=proof)
