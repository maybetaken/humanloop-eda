"""案例 B：缺陷注入——每一类注入缺陷都必须被评审/验证抓住（缺陷逃逸率 0）。

运行：
    python3 -m unittest tests.test_case_b_fault_injection -v
"""
from __future__ import annotations

import copy
import unittest

from humanloop.critic import critique
from humanloop.model import normalize_snapshot
from humanloop.verifier import gate, verify

from tests.helpers import clean_snapshot, example_intent


class FaultInjection(unittest.TestCase):
    def setUp(self):
        self.intent = example_intent()
        self.clean = clean_snapshot(self.intent)

    def _checks(self, snap):
        return {c.check: c for c in verify(snap, self.intent)}

    def _rules(self, snap):
        issues, _stats = critique(snap)
        return {i.rule for i in issues if i.blocking}, issues

    def test_swapped_net_is_caught_by_critic_and_verifier(self):
        snap = copy.deepcopy(self.clean)
        snap["components"]["R1"]["pins"]["2"]["net"] = "LED_K"
        snap = normalize_snapshot(snap)
        rules, issues = self._rules(snap)
        self.assertIn("C-SINGLE-PIN-NET", rules)
        self.assertEqual(sum(1 for i in issues if i.rule == "C-SINGLE-PIN-NET"), 2)  # LED_A 与 LED_K
        checks = self._checks(snap)
        self.assertEqual(checks["V-INTENT-NETLIST"].status, "FAIL")
        self.assertEqual(checks["V-SINGLE-PIN-NET"].status, "FAIL")
        found = [(m["ref"], m["pin"], m["expected"], m["actual"]) for m in checks["V-INTENT-NETLIST"].evidence["mismatches"]]
        self.assertIn(("R1", "2", "LED_A", "LED_K"), found)
        self.assertFalse(gate(list(checks.values()), self.intent)["freeze_ready"])

    def test_unconnected_pin_that_intent_requires_is_caught(self):
        snap = copy.deepcopy(self.clean)
        snap["components"]["C1"]["pins"]["2"]["net"] = None
        snap = normalize_snapshot(snap)
        _rules, _issues = self._rules(snap)
        checks = self._checks(snap)
        self.assertEqual(checks["V-INTENT-NETLIST"].status, "FAIL")
        mismatch = checks["V-INTENT-NETLIST"].evidence["mismatches"]
        self.assertIn({"type": "net_mismatch", "ref": "C1", "pin": "2", "expected": "GND", "actual": None}, mismatch)
        self.assertEqual(checks["V-SINGLE-PIN-NET"].status, "PASS")  # 不是悬空网络，而是漏连
        self.assertFalse(gate(list(checks.values()), self.intent)["freeze_ready"])

    def test_reversed_polarity_pins_are_caught(self):
        snap = copy.deepcopy(self.clean)
        a = snap["components"]["D1"]["pins"]["1"]["net"]
        k = snap["components"]["D1"]["pins"]["2"]["net"]
        snap["components"]["D1"]["pins"]["1"]["net"], snap["components"]["D1"]["pins"]["2"]["net"] = k, a
        snap = normalize_snapshot(snap)
        checks = self._checks(snap)
        self.assertEqual(checks["V-INTENT-NETLIST"].status, "FAIL")
        mism = {(m["ref"], m["pin"]): (m["expected"], m["actual"]) for m in checks["V-INTENT-NETLIST"].evidence["mismatches"]}
        self.assertEqual(mism[("D1", "1")], ("LED_A", "GND"))
        self.assertEqual(mism[("D1", "2")], ("GND", "LED_A"))
        # 只交换 LED 两脚不会制造悬空网络（LED_A 变成 R1.2+D1.2，GND 仍有 3 脚），
        # 所以这类缺陷只有 golden 意图比对能抓住——评审规则不是万能。
        rules, _issues = self._rules(snap)
        self.assertNotIn("C-SINGLE-PIN-NET", rules)

    def test_floating_extra_net_is_caught_by_critic(self):
        snap = copy.deepcopy(self.clean)
        snap["components"]["R1"]["pins"]["2"]["net"] = "FLOATING"
        snap = normalize_snapshot(snap)
        rules, issues = self._rules(snap)
        self.assertIn("C-SINGLE-PIN-NET", rules)
        self.assertTrue(any(i.evidence.get("net") == "FLOATING" for i in issues if i.rule == "C-SINGLE-PIN-NET"))
        checks = self._checks(snap)
        self.assertEqual(checks["V-INTENT-NETLIST"].status, "FAIL")

    def test_text_overlap_is_caught(self):
        snap = copy.deepcopy(self.clean)
        snap["texts"][1]["x"] = snap["texts"][0]["x"] + 2
        snap["texts"][1]["y"] = snap["texts"][0]["y"] + 1
        snap = normalize_snapshot(snap)
        rules, _issues = self._rules(snap)
        self.assertIn("C-TEXT-OVERLAP", rules)
        checks = self._checks(snap)
        self.assertEqual(checks["V-TEXT-LAYOUT"].status, "FAIL")
        self.assertEqual(checks["V-TEXT-LAYOUT"].evidence["overlap_candidates"], 1)

    def test_text_outside_frame_is_caught(self):
        snap = copy.deepcopy(self.clean)
        snap["texts"][0]["x"] = -50
        snap = normalize_snapshot(snap)
        rules, _issues = self._rules(snap)
        self.assertIn("C-TEXT-OUTSIDE", rules)
        checks = self._checks(snap)
        self.assertEqual(checks["V-TEXT-LAYOUT"].status, "FAIL")
        self.assertEqual(checks["V-TEXT-LAYOUT"].evidence["outside_frame"], 1)

    def test_duplicate_designator_is_caught(self):
        comps = [
            {"ref": "R1", "value": "1k", "pins": {"1": "VCC_5V", "2": "LED_A"}},
            {"ref": "R1", "value": "2k", "pins": {"1": "VCC_5V", "2": "LED_A"}},
        ]
        snap = normalize_snapshot({"components": comps, "texts": []})
        self.assertEqual(snap["duplicates"], ["R1"])
        rules, _issues = self._rules(snap)
        self.assertIn("C-DUP-REF", rules)

    def test_defect_escape_rate_is_zero(self):
        """七类注入缺陷逐一过矩阵：每个都必须被至少一项抓住。"""
        cases = []

        def mut_pin(s):
            s["components"]["C1"]["pins"]["2"]["net"] = None

        def mut_rev(s):
            s["components"]["D1"]["pins"]["1"]["net"], s["components"]["D1"]["pins"]["2"]["net"] = "GND", "LED_A"

        def mut_float(s):
            s["components"]["R1"]["pins"]["2"]["net"] = "FLOATING"

        def mut_overlap(s):
            s["texts"][1]["x"], s["texts"][1]["y"] = s["texts"][0]["x"] + 2, s["texts"][0]["y"] + 1

        def mut_outside(s):
            s["texts"][0]["x"] = -50

        def mut_dup(s):
            s["components"] = [
                {"ref": "R1", "pins": {"1": "VCC_5V", "2": "LED_A"}},
                {"ref": "R1", "pins": {"1": "VCC_5V", "2": "LED_A"}},
            ]

        def mut_swapped(s):
            s["components"]["R1"]["pins"]["2"]["net"] = "LED_K"

        for name, mut in [("nc_pin", mut_pin), ("reversed_pins", mut_rev), ("floating_net", mut_float),
                          ("text_overlap", mut_overlap), ("text_outside", mut_outside),
                          ("duplicate_ref", mut_dup), ("swapped_net", mut_swapped)]:
            snap = copy.deepcopy(self.clean)
            mut(snap)
            snap = normalize_snapshot(snap)
            issues, _ = critique(snap)
            checks = verify(snap, self.intent)
            caught = any(i.blocking for i in issues) or any(c.status in ("FAIL", "BLOCKED") for c in checks)
            self.assertTrue(caught, f"缺陷逃逸: {name}")
            cases.append(name)
        self.assertEqual(len(cases), 7)


if __name__ == "__main__":
    unittest.main()
