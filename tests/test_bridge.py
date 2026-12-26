import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import bridge_mod
import orders
import steward
from live import Stream


def line(payload):
    return "[2244.3.1] Log effect, file: test line: 1. CST1 " + payload + "\n"


class Bridge(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "logs").mkdir()
        (self.root / "mod").mkdir()
        self.log = self.root / "logs/game.log"
        self.log.touch()
        self.mail = self.root / "cst_mail.txt"
        self.mail.write_text(orders.IDLE)
        self.target = "district_mining"

    def simulate(self, busy=0, change=False, pause=False):
        nonce = "f" * 16
        original = orders.write_mail

        def respond(path, text):
            original(path, text)
            if text == orders.IDLE:
                return
            if "PING" in text:
                items = ["BEGIN 1 8000", f"WORLD 1 1 {busy} 3 1 2 Test World", "END"]
                if change:
                    items.append("EVENT 1 district_unqueued")
                if pause:
                    steward.control(self.root, "pause")
                items.append("PING " + nonce)
            else:
                items = ["PING " + nonce, f"ACK {nonce} 2 {self.target}", f"ACK {nonce} 1 {self.target}"]
            with self.log.open("a") as f:
                f.writelines(map(line, items))

        with patch.object(orders, "write_mail", respond), patch.object(orders.secrets, "token_hex", return_value=nonce):
            return orders.send(self.root, 1, "Test World", self.target, timeout=.5)

    def test_ack_matches_target_and_stage(self):
        row = self.simulate()
        self.assertEqual(row["kind"], "ACK")
        self.assertEqual(row["detail"].split()[1], "1")
        self.assertEqual(self.mail.read_text(), orders.IDLE)

    def test_player_priority(self):
        for args in (dict(busy=1), dict(change=True), dict(pause=True)):
            with self.assertRaises(ValueError):
                self.simulate(**args)
            self.assertEqual(self.mail.read_text(), orders.IDLE)
            self.assertNotIn("ACK", self.log.read_text())

    def test_stop_blocks_direct_send(self):
        steward.control(self.root, "stop")
        with self.assertRaises(ValueError):
            self.simulate()
        self.assertEqual(self.log.read_bytes(), b"")

    def test_no_replay(self):
        self.log.write_text(line("BEGIN 0 8000") + line("END"))
        with self.assertRaises(TimeoutError):
            orders.send(self.root, 1, "Test World", self.target, timeout=.01)
        self.assertEqual(self.mail.read_text(), orders.IDLE)

    def test_preserve_external_edits(self):
        with self.assertRaises(ValueError):
            with orders.mailbox(self.root) as put:
                put("probe\n")
                self.mail.write_text("external")
        self.assertEqual(self.mail.read_text(), "external")

    def test_partial_frame(self):
        stream = Stream()
        stream.feed(line("BEGIN 2 9000"))
        stream.feed(line("WORLD 1 1 0 3 1 2 Test World"))
        self.assertEqual(stream.feed(line("END"))["kind"], "INVALID_FRAME")

    def test_fixed_commands(self):
        with self.assertRaises(ValueError):
            orders.request(1, "district_mining\nexit", "a"*16, 10)
        with self.assertRaises(FileExistsError):
            bridge_mod.install(self.root, "2244.01.01", 360)
        for entry in bridge_mod.schedule("2244.01.01", 360).splitlines():
            self.assertTrue(entry.endswith('"run cst_mail.txt"'))
        bridge_mod.generate(self.root)
        for file in self.root.rglob("csteward.txt"):
            body = file.read_text(encoding="utf8")
            self.assertEqual(body.count("{"), body.count("}"))
        events = (self.root / "events/csteward.txt").read_text()
        self.assertGreaterEqual(events.count("flag = cst_manual_hold days = 30"), 4)
        rules = (self.root / "common/colony_automation_exceptions/csteward.txt").read_text()
        self.assertEqual(rules.count("NOT = { has_planet_flag = cst_manual_hold }"), 4)
