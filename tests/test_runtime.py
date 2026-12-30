import concurrent.futures
import json
import os
import pty
import select
import subprocess
import fcntl
import struct
import termios
import tempfile
import time
import unittest
from pathlib import Path

OUTRIDER = Path(__file__).resolve().parents[1] / "runtime/outrider"


class OutriderTest(unittest.TestCase):
    def setUp(self):
        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        self.cmd = [OUTRIDER, "--state-dir", state.name]

    def call(self, *args):
        return subprocess.check_output([*self.cmd, *args], text=True)

    def test_guide(self):
        self.assertIn("physical installer", self.call("help"))
        caps = json.loads(self.call("capabilities"))
        self.assertFalse(caps["physical_install"])
        self.assertEqual(caps["decisions"]["namespace"], "outrider-decision-v1")
        self.assertIn("outrider inventory", caps["usage"]["inventory"])
        self.assertIn("Outrider live environment", self.call("help"))

    def test_messages(self):
        self.call("progress", "41", "Inspecting")
        self.call("message", "--warning", "wait\n\x1b[2J")
        state = json.loads(self.call("status"))
        self.assertEqual(state["percent"], 41)
        self.assertTrue(state["messages"][-1]["warning"])
        self.assertNotIn("\x1b", state["messages"][-1]["text"])
        self.call("status", "Done")
        self.assertIsNone(json.loads(self.call("status"))["percent"])
        for n in ("-1", "101"):
            self.assertNotEqual(subprocess.run([*self.cmd, "progress", n, "invalid"],
                                               capture_output=True).returncode, 0)

    def test_parallel_writers(self):
        with concurrent.futures.ThreadPoolExecutor(6) as pool:
            list(pool.map(lambda n: self.call("message", str(n)), range(54)))
        entries = json.loads(self.call("messages"))
        self.assertEqual(len(set(e["text"] for e in entries)), 50)

    def test_terminal(self):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
        proc = subprocess.Popen([*self.cmd, "dashboard"], stdin=slave, stdout=slave,
                                stderr=slave, env=dict(os.environ, TERM="linux"))
        try:
            for phrase in (b"OUTRIDER", b"ScreenProbe", b"ReplyProbe"):
                if phrase == b"ScreenProbe":
                    self.call("message", "ScreenProbe")
                if phrase == b"ReplyProbe":
                    request = json.loads(self.call("ask", "ReplyProbe"))
                data = b""
                deadline = time.monotonic() + 10
                while phrase not in data and time.monotonic() < deadline:
                    if select.select([master], [], [], .25)[0]:
                        data += os.read(master, 8192)
                self.assertIn(phrase, data)
            os.write(master, b"n")
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                result = json.loads(self.call("response", request["id"]))
                if result["status"] == "answered":
                    break
                time.sleep(.1)
            self.assertEqual(result["answer"], "no")
            os.write(master, b"q")
            self.assertEqual(proc.wait(timeout=4), 0)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()

    def rejected(self, *args):
        result = subprocess.run([*self.cmd, *args], capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(b"Traceback", result.stderr)

    def test_requests(self):
        self.call("progress", "15", "Reading")
        self.rejected("ask", "--ttl", "0", "Wait?")
        self.rejected("ask", "a" * 161)
        request = json.loads(self.call("ask", "Ready?"))
        self.rejected("ask", "Replace?")
        self.rejected("cancel", "other")
        self.assertEqual(json.loads(self.call("response", request["id"])), request)
        self.assertEqual(json.loads(self.call("cancel", request["id"]))["status"], "cancelled")
        new = json.loads(self.call("ask", "Ready now?"))
        self.rejected("response", request["id"])
        reply = Path(self.cmd[-1]) / "reply"
        for payload in ([request["id"], "yes", time.monotonic()],
                        [new["id"], "yes", new["deadline"]], [], "garbage"):
            reply.write_text(json.dumps(payload))
            self.assertEqual(json.loads(self.call("response", new["id"])), new)
        state = json.loads(self.call("status"))
        self.assertEqual(state["percent"], 15)
        self.assertEqual(state["phase"], "running")
        state["request"]["deadline"] = 0
        del state["system"]
        (reply.parent / "state.json").write_text(json.dumps(state))
        self.assertEqual(json.loads(self.call("response", new["id"]))["status"], "expired")

    def test_lifecycle_and_discovery(self):
        caps = json.loads(self.call("capabilities"))
        self.assertEqual(set(caps["commands"]), set(caps["usage"]))
        self.assertIn("--ttl", caps["usage"]["ask"])
        self.assertTrue(caps["requests"]["advisory"])
        self.assertIn("requires", caps["modules"]["workspace"])
        self.rejected("workspace")
        for action, phase in (("finish", "completed"), ("fail", "failed")):
            self.call(action, "Result")
            state = json.loads(self.call("status"))
            self.assertEqual(state["phase"], phase)
            self.assertIsNone(state["percent"])
            self.assertEqual(state["messages"][-1]["warning"], action == "fail")

    def test_concurrent_questions(self):
        def ask(n):
            return subprocess.run([*self.cmd, "ask", f"Question {n}?"], capture_output=True)

        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            results = list(pool.map(ask, range(4)))
        successes = [json.loads(r.stdout) for r in results if r.returncode == 0]
        self.assertEqual(len(successes), 1)
        self.assertEqual(json.loads(self.call("status"))["request"], successes[0])

    def test_missing_probes(self):
        env = dict(os.environ, PATH="")
        def run(action):
            import sys
            return json.loads(subprocess.check_output([sys.executable, *self.cmd, action], env=env))
        modules = run("capabilities")["modules"]
        self.assertEqual(modules["workspace"]["missing"], ["tmux"])
        self.assertFalse(modules["storage"]["available"])
        system = run("status")["system"]
        self.assertIsNone(system["interfaces"])
        self.assertEqual(system["ipv4"], [])

    def test_independent_operations(self):
        self.call("progress", "10", "Global")
        def track(n):
            op = json.loads(self.call("start", f"Task {n}"))["id"]
            self.call("progress", "--op", op, str(n), "Reading")
            self.call("message", "--op", op, "Ready")
            return op
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            ids = list(pool.map(track, range(4)))
        state = json.loads(self.call("status"))
        self.assertEqual(state["percent"], 10)
        self.assertEqual([state["operations"][k]["percent"] for k in ids], list(range(4)))
        self.call("finish", "--op", ids[0], "Done")
        self.call("fail", "--op", ids[1], "Failed")
        self.rejected("progress", "--op", ids[0], "11", "Late")
        self.rejected("finish", "--op", "unknown", "Unknown")
        self.assertEqual(json.loads(self.call("operations", ids[1]))["phase"], "failed")
        self.assertEqual(json.loads(self.call("operations"))[ids[2]]["phase"], "running")

    def test_diagnostics(self):
        data = json.loads(self.call("diagnostics"))
        self.assertEqual(set(data["pressure_percent_10s"]), {"cpu", "memory", "io"})
        self.assertTrue(data["failed_units"] is None or isinstance(data["failed_units"], list))
