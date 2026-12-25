from copy import deepcopy
from pathlib import Path
import subprocess
import sys
import unittest

from colonies import snapshot
from planner import plan, read_json, template

ROOT = Path(__file__).resolve().parents[1]
SAVE = ROOT / "tests/fixtures/colony-2255-05-30.sav"


class PlannerTests(unittest.TestCase):
    def setUp(self):
        self.state, self.policy, self.offers = [
            read_json(ROOT / (name + ".demo.json")) for name in ("snapshot", "policy", "offers")]
        self.world = self.state["colonies"][0]
        self.offer = self.offers[0]

    def preview(self):
        return plan(self.state, self.policy, self.offers)

    def test_demo_is_repeatable_and_read_only(self):
        inputs = deepcopy((self.state, self.policy, self.offers))
        result = self.preview()
        self.assertEqual([p["planet_id"] for p in result["proposals"]], ["1"])
        self.assertEqual(result["remaining"]["minerals"], "5200")
        self.assertEqual([p["reason"] for p in result["skipped"]],
                         ["已有订单", "未确认玩家控制", "低于矿物储备线"])
        self.assertEqual(self.preview(), result)
        self.assertEqual(inputs, (self.state, self.policy, self.offers))

    def test_real_queues_beat_valid_offers(self):
        state = snapshot(SAVE)
        policy = read_json(ROOT / "policy.fixture.demo.json")
        policy["planet_goals"] = {pid: "minerals" for pid in policy["managed_planet_ids"]}
        offers = [dict(self.offer, planet_id=pid, save_sha256=state["save_sha256"])
                  for pid in policy["managed_planet_ids"]]
        result = plan(state, policy, offers)
        self.assertEqual(result["proposals"], [])
        self.assertEqual([x["reason"] for x in result["skipped"]], ["已有订单"] * 6)
        self.assertEqual(result["remaining"], state["stockpile"])

    def test_exact_boundary(self):
        self.state["stockpile"]["minerals"] = "5700.125"
        self.offers[-1]["cost"]["minerals"] = "200.125"
        self.assertEqual(self.preview()["remaining"]["minerals"], "5000.000")
        self.offers[-1]["cost"]["minerals"] = "200.125000000001"
        self.assertEqual(len(self.preview()["proposals"]), 1)

    def test_multi_resource_failure_is_atomic(self):
        self.offer["cost"]["energy"] = 8001
        result = self.preview()
        self.assertEqual(result["proposals"][0]["planet_id"], "4")
        self.assertEqual(result["remaining"]["minerals"], "5200")
        self.assertEqual(result["remaining"]["energy"], "8000")

    def test_numeric_priority(self):
        self.world["planet_id"] = self.policy["managed_planet_ids"][0] = self.offer["planet_id"] = "10"
        self.assertEqual(self.preview()["proposals"][0]["planet_id"], "4")

    def test_no_guessing(self):
        self.offers = [self.offer]
        for cost in (None, {}, {"minerals": -1}, {"minerals": True}, {"gas": 5},
                     {"minerals": "NaN"}, {"minerals": "1e-100"}, {"minerals": "Infinity"}):
            with self.subTest(cost=cost):
                self.offer["cost"] = cost
                self.assertFalse(self.preview()["proposals"])

    def test_no_authorization_by_default(self):
        self.policy = template(self.state)
        self.assertEqual({p["reason"] for p in self.preview()["skipped"]}, {"未授权"})

    def test_unknown_queue_or_automation(self):
        self.offers = [self.offer]
        for key, value in [("automation", "yes"), ("automation", None), ("queue", None),
                           ("queue", ""), ("controlled", 1)]:
            with self.subTest(key=key):
                before = self.world[key]
                self.world[key] = value
                self.assertFalse(self.preview()["proposals"])
                self.world[key] = before

    def test_duplicate(self):
        self.offers = [self.offer, deepcopy(self.offer)]
        self.assertFalse(self.preview()["proposals"])

    def test_override_and_action_limits(self):
        self.policy["planet_goals"] = {"1": "food"}
        self.offers = [self.offer]
        self.assertFalse(self.preview()["proposals"])
        self.offer["target"] = "district_farming"
        self.assertEqual(len(self.preview()["proposals"]), 1)
        for change in (dict(action="demolish"), dict(legal="yes"), dict(legal=False)):
            self.offers = [dict(self.offer, **change)]
            self.assertFalse(self.preview()["proposals"])

    def test_reused_planet_id_or_old_offer(self):
        for obj in (self.state, self.policy, self.offer):
            old = obj["save_sha256"]
            obj["save_sha256"] = "b" * 64
            with self.assertRaises(ValueError):
                self.preview()
            obj["save_sha256"] = old

    def test_policy_errors(self):
        saved = self.policy
        for change in (dict(mode="execute"), dict(allow_demolition=True), dict(max_per_planet=True),
                       dict(reserve_minerals=-1), dict(reserve_minreals=500), dict(managed_planet_ids=[1]),
                       dict(managed_planet_ids=["1", "1"]), dict(planet_goals={"999": "food"})):
            self.policy = dict(saved, **change)
            with self.assertRaises(ValueError):
                self.preview()

    def test_cli_mismatched_save(self):
        proc = subprocess.run([sys.executable, "planner.py", str(SAVE), "policy.demo.json"],
                              cwd=ROOT, capture_output=True)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, b"")
        self.assertNotIn(b"Traceback", proc.stderr)
