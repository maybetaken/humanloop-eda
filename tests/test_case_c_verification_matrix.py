"""案例 C：独立验证矩阵——不靠嘉立创原生检查也能证明什么、不能证明什么。

运行：
    python3 -m unittest tests.test_case_c_verification_matrix -v
"""
from __future__ import annotations

import copy
import json
import unittest

from humanloop.critic import critique
from humanloop.intent import parse_intent
from humanloop.model import normalize_snapshot
from humanloop.observer import canonicalize_eda_netlist, parse_svg
from humanloop.verifier import gate, required_width_mm, verify

from tests.helpers import clean_snapshot, example_intent


class VerificationMatrix(unittest.TestCase):
    def setUp(self):
        self.intent = example_intent()
        self.clean = clean_snapshot(self.intent)

    def _with_raw(self, mutate) -> object:
        raw = copy.deepcopy(self.intent.raw)
        mutate(raw)
        return parse_intent(raw)

    def test_ipc2221_width_reference_values(self):
        self.assertAlmostEqual(required_width_mm(1.0, 10, 1.0, "external"), 0.3004, places=3)
        self.assertAlmostEqual(required_width_mm(3.0, 10, 1.0, "external"), 1.3670, places=3)
        self.assertAlmostEqual(required_width_mm(3.0, 10, 1.0, "internal"), 3.5561, places=3)
        self.assertAlmostEqual(required_width_mm(0.5, 10, 1.0, "external"), 0.1155, places=3)
        self.assertAlmostEqual(required_width_mm(2.0, 20, 2.0, "external"), 0.2565, places=3)
        # 内层散热差 → 同电流需要更宽
        self.assertGreater(required_width_mm(1.0, 10, 1, "internal"), required_width_mm(1.0, 10, 1, "external"))

    def _amp_intent(self, actual):
        def mut(raw):
            raw["constraints"]["ampacity"] = [{
                "net": "VCC_5V", "current_a": 3.0, "copper_oz": 1.0,
                "max_temp_rise_c": 10.0, "actual_width_mm": actual, "layer": "external",
            }]
        return self._with_raw(mut)

    def test_ampacity_fail_pass_warn_blocked(self):
        # 3A / 1oz / ΔT10°C 外部层需 ≈1.367mm
        intent_fail = self._amp_intent(0.2)
        c = {x.check: x for x in verify(self.clean, intent_fail)}
        self.assertEqual(c["V-AMPACITY"].status, "FAIL")
        self.assertEqual(c["V-AMPACITY"].evidence["rows"][0]["required_width_mm"], 1.367)

        intent_pass = self._amp_intent(2.0)
        c = {x.check: x for x in verify(self.clean, intent_pass)}
        self.assertEqual(c["V-AMPACITY"].status, "PASS")

        intent_warn = self._amp_intent(1.5)  # >1.367 但余量 <20%
        c = {x.check: x for x in verify(self.clean, intent_warn)}
        self.assertEqual(c["V-AMPACITY"].status, "WARN")

        intent_blocked = self._amp_intent(None)
        c = {x.check: x for x in verify(self.clean, intent_blocked)}
        self.assertEqual(c["V-AMPACITY"].status, "BLOCKED")

    def test_ampacity_unknown_net_is_blocked(self):
        def mut(raw):
            raw["constraints"]["ampacity"] = [{
                "net": "VCC_12V", "current_a": 1.0, "copper_oz": 1.0,
                "max_temp_rise_c": 10.0, "actual_width_mm": 1.0,
            }]
        c = {x.check: x for x in verify(self.clean, self._with_raw(mut))}
        self.assertEqual(c["V-AMPACITY"].status, "BLOCKED")
        self.assertIn("VCC_12V", c["V-AMPACITY"].evidence["rows"][0]["reason"])

    def test_missing_evidence_is_blocked_never_pass(self):
        snap = copy.deepcopy(self.clean)
        snap["native"] = {}
        snap["texts"] = []
        snap["pages"] = {}
        # 这里把 required 缩到两项，单独验证"未要求但 BLOCKED 的检查不阻断封存"
        intent = self._with_raw(lambda raw: raw["verification"].update({"required": ["V-INTENT-NETLIST", "V-SINGLE-PIN-NET"]}))
        checks = {x.check: x for x in verify(normalize_snapshot(snap), intent)}
        self.assertEqual(checks["V-ERC-NATIVE"].status, "BLOCKED")
        self.assertEqual(checks["V-DRC-NATIVE"].status, "BLOCKED")
        self.assertEqual(checks["V-TEXT-LAYOUT"].status, "BLOCKED")
        g = gate(list(checks.values()), intent)
        self.assertTrue(g["freeze_ready"])
        self.assertEqual(sorted(g["blocked"]), [])
        # 而默认 intent 要求了 V-TEXT-LAYOUT：缺渲染证据就必须阻断
        g_default = gate(list(checks.values()), self.intent)
        self.assertFalse(g_default["freeze_ready"])
        self.assertIn("V-TEXT-LAYOUT", g_default["blocked"])

    def test_required_check_missing_blocks_gate(self):
        intent = self._with_raw(lambda raw: raw["verification"]["required"].append("V-THERMAL"))
        checks = verify(self.clean, intent)
        by = {c.check: c for c in checks}
        self.assertEqual(by["V-THERMAL"].status, "BLOCKED")
        g = gate(checks, intent)
        self.assertFalse(g["freeze_ready"])
        self.assertIn("V-THERMAL", g["blocked"])

    def test_native_erc_warning_is_warn_not_pass(self):
        snap = copy.deepcopy(self.clean)
        snap["native"]["erc"] = {"errors": 0, "warnings": 2, "source": "eda.sch_Drc.check", "rules": {"ATTRMATCHCODE": 2}}
        snap["native"]["drc"] = {"errors": 0, "warnings": 0, "source": "eda.pcb_Drc.check"}
        c = {x.check: x for x in verify(snap, self.intent)}
        self.assertEqual(c["V-ERC-NATIVE"].status, "WARN")
        self.assertEqual(c["V-DRC-NATIVE"].status, "PASS")
        snap["native"]["erc"]["errors"] = 1
        c = {x.check: x for x in verify(snap, self.intent)}
        self.assertEqual(c["V-ERC-NATIVE"].status, "FAIL")

    def test_swapped_uart_tx_rx_detected_by_intent_compare(self):
        """不只比"连没连"：TX/RX 互换必须被 golden 比对抓住。"""
        intent = parse_intent({
            "schema": "humanloop.intent.v1", "project": "uart-demo",
            "components": [
                {"ref": "U1", "pins": {"1": "VCC", "2": "GND", "3": "TXD", "4": "RXD"}},
                {"ref": "J1", "pins": {"1": "VCC", "2": "GND", "3": "TXD", "4": "RXD"}},
            ],
            "verification": {"required": ["V-INTENT-NETLIST"]},
        })
        good = normalize_snapshot({"components": {
            "U1": {"pins": {"1": "VCC", "2": "GND", "3": "TXD", "4": "RXD"}},
            "J1": {"pins": {"1": "VCC", "2": "GND", "3": "TXD", "4": "RXD"}},
        }, "texts": []})
        self.assertEqual({c.check: c.status for c in verify(good, intent)}["V-INTENT-NETLIST"], "PASS")
        bad = normalize_snapshot({"components": {
            "U1": {"pins": {"1": "VCC", "2": "GND", "3": "TXD", "4": "RXD"}},
            "J1": {"pins": {"1": "VCC", "2": "GND", "3": "RXD", "4": "TXD"}},
        }, "texts": []})
        checks = {c.check: c for c in verify(bad, intent)}
        self.assertEqual(checks["V-INTENT-NETLIST"].status, "FAIL")
        mism = checks["V-INTENT-NETLIST"].evidence["mismatches"]
        self.assertEqual({(m["ref"], m["pin"]) for m in mism}, {("J1", "3"), ("J1", "4")})

    def test_eda_netlist_canonicalization(self):
        raw = json.dumps({"version": "2.0.0", "projectId": "p", "components": {
            "gge1": {"props": {"Designator": "J1", "Name": "HDR"}, "pinInfoMap": {
                "0": {"name": "1", "number": "1", "net": "VCC_5V"},
                "1": {"name": "2", "number": "2", "net": ""},
            }},
            "gge2": {"props": {"Designator": "R1", "Name": "1k"}, "pinInfoMap": {
                "0": {"name": "1", "number": "1", "net": "VCC_5V"},
                "1": {"name": "2", "number": "2", "net": "NC"},
            }},
        }})
        snap = canonicalize_eda_netlist(raw)
        self.assertEqual(snap["components"]["J1"]["pins"]["1"]["net"], "VCC_5V")
        self.assertIsNone(snap["components"]["J1"]["pins"]["2"]["net"])  # 空网络 = NC
        self.assertIsNone(snap["components"]["R1"]["pins"]["2"]["net"])  # 明确 NC 也归一为未连接
        self.assertEqual(snap["source"]["kind"], "eda_netlist")

    def test_svg_text_parsing_and_layout_critique(self):
        svg = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">
<text x="20" y="40" style="font-size:10px" text-anchor="start"><tspan>VCC_5V</tspan></text>
<text x="22" y="41" style="font-size:10px" text-anchor="start"><tspan>VCC_5V</tspan></text>
<text x="-30" y="40" style="font-size:10px" text-anchor="start">OUTSIDE</text>
</svg>'''
        texts, bbox = parse_svg(svg, "p1")
        self.assertEqual(len(texts), 3)
        self.assertEqual(bbox, [0.0, 0.0, 200.0, 100.0])
        snap = normalize_snapshot({"components": {}, "texts": texts, "pages": {"p1": {"bbox": bbox}}})
        issues, _ = critique(snap)
        rules = {i.rule for i in issues}
        self.assertIn("C-TEXT-OVERLAP", rules)
        self.assertIn("C-TEXT-OUTSIDE", rules)


if __name__ == "__main__":
    unittest.main()
