"""案例 D：真实 PCB 观察的纯函数部分——铜宽统计、覆铜检查、DRC 回执语义。

运行：
    python3 -m unittest tests.test_case_d_pcb_checks -v
"""
from __future__ import annotations

import unittest

from humanloop.pcb import pcb_checks, polygon_area_mm2, summarize_pcb
from humanloop.verifier import required_width_mm


def _line(net, w_mil, x0, y0, x1, y1, layer=1):
    return {"net": net, "layer": layer, "lineWidth": w_mil, "startX": x0, "startY": y0, "endX": x1, "endY": y1}


class PcbChecks(unittest.TestCase):
    def _state(self, **over):
        base = {
            "lines": [_line("5V_PI", 10, 0, 0, 1000, 0), _line("5V_PI", 47.244, 0, 0, 100, 0)],
            "vias": [{"net": "5V_PI", "x": 0, "y": 0, "diameter": 24, "holeDiameter": 12}],
            "fills": [{"net": "5V_PI", "layer": 1, "complexPolygon": {"polygon": [0, 0, "L", 0, 300, 300, 300, 300, 0, 0, 0]}}],
            "pours": [{"primitiveId": "p1", "net": "PI_GND", "layer": 2, "pourName": "GND_BOT", "pourFillMethod": "solid"}],
            "poured": [{"pourPrimitiveId": "p1", "layer": 2, "net": "PI_GND", "pourFills": [{"path": {}}, {"path": {}}]}],
            "polylines": [],
            "nets": ["5V_PI", "PI_GND"],
            "drc": [],
        }
        base.update(over)
        return base

    def test_polygon_area_units_and_arc_refusal(self):
        # 1000 mil = 25.4mm；正方形 1000×1000 mil -> 645.16 mm²
        sq = [0, 0, "L", 1000, 0, 1000, 1000, 0, 1000, 0, 0]
        self.assertAlmostEqual(polygon_area_mm2(sq), 645.16, places=2)
        self.assertIsNone(polygon_area_mm2([0, 0, "L", 100, 0, "ARC", 50, 50, 100, 100]))  # 有弧不算，避免瞎估
        self.assertIsNone(polygon_area_mm2([0, 0, "L", 100, 0]))

    def test_summary_counts_widths_and_fill_area(self):
        s = summarize_pcb(self._state())
        self.assertEqual(s["counts"], {"lines": 2, "vias": 1, "fills": 1, "pours": 1, "poured": 1})
        rec = s["nets"]["5V_PI"]
        self.assertEqual(rec["lines"]["count"], 2)
        self.assertAlmostEqual(rec["lines"]["length_mm"], 25.4 + 2.54, places=2)
        self.assertEqual(set(rec["lines"]["widths_mm"]), {"0.254", "1.200"})
        self.assertAlmostEqual(rec["fills"]["area_mm2"], 58.06, places=1)  # 7.62mm × 7.62mm
        self.assertEqual(rec["fills"]["by_layer"]["1"]["max_bbox_short_mm"], 7.62)
        self.assertTrue(s["nets"]["PI_GND"]["pours"][0]["has_poured"])

    def test_drc_semantics(self):
        c = {x.check: x for x in pcb_checks(self._state())}
        self.assertEqual(c["V-PCB-DRC"].status, "PASS")
        c = {x.check: x for x in pcb_checks(self._state(drc=[{"type": "Clearance", "x": 1}]))}
        self.assertEqual(c["V-PCB-DRC"].status, "FAIL")
        c = {x.check: x for x in pcb_checks(self._state(drc=None))}
        self.assertEqual(c["V-PCB-DRC"].status, "BLOCKED")

    def test_pour_states(self):
        st = self._state(pours=[], poured=[])
        c = {x.check: x for x in pcb_checks(st)}
        self.assertEqual(c["V-POUR"].status, "FAIL")
        self.assertIn("0 个", c["V-POUR"].summary)
        # 有边框但没重建 → FAIL（不把空边框当铺铜）
        st = self._state(poured=[])
        c = {x.check: x for x in pcb_checks(st)}
        self.assertEqual(c["V-POUR"].status, "FAIL")
        self.assertIn("没有生成铜皮", c["V-POUR"].summary)
        # 有 poured 填充岛 → PASS
        c = {x.check: x for x in pcb_checks(self._state())}
        self.assertEqual(c["V-POUR"].status, "PASS")
        self.assertIn("2 个填充岛", c["V-POUR"].summary)

    def test_power_width_proxy(self):
        spec = [{"net": "5V_PI", "current_a": 5.0, "max_temp_rise_c": 10.0, "copper_oz": 1.0, "layer": "external"}]
        req = required_width_mm(5.0, 10.0, 1.0, "external")
        self.assertAlmostEqual(req, 2.762, places=2)
        # 有 7.62mm 宽的填充多边形 → 代理 7.62mm >= 2.762mm → PASS
        c = {x.check: x for x in pcb_checks(self._state(), power_specs=spec)}
        self.assertEqual(c["V-POWER-WIDTH"].status, "PASS")
        row = c["V-POWER-WIDTH"].evidence["rows"][0]
        self.assertEqual(row["measured_proxy_mm"], 7.62)
        self.assertIn("非载流签核", c["V-POWER-WIDTH"].authority)
        # 只有 0.254mm 细线、没有填充 → FAIL
        st = self._state(fills=[])
        c = {x.check: x for x in pcb_checks(st, power_specs=spec)}
        self.assertEqual(c["V-POWER-WIDTH"].status, "FAIL")

    def test_power_width_exact_requirement_is_warn(self):
        spec = [{"net": "5V_PI", "current_a": 1.0, "max_temp_rise_c": 10.0, "copper_oz": 1.0, "layer": "external"}]
        req = required_width_mm(1.0, 10.0, 1.0, "external")
        st = self._state(fills=[], lines=[_line("5V_PI", req * 1.05 / 0.0254, 0, 0, 100, 0)])
        c = {x.check: x for x in pcb_checks(st, power_specs=spec)}
        self.assertEqual(c["V-POWER-WIDTH"].status, "WARN")
        st = self._state(fills=[], lines=[_line("5V_PI", req * 1.3 / 0.0254, 0, 0, 100, 0)])
        c = {x.check: x for x in pcb_checks(st, power_specs=spec)}
        self.assertEqual(c["V-POWER-WIDTH"].status, "PASS")
        st = self._state(fills=[], lines=[_line("5V_PI", req * 0.5 / 0.0254, 0, 0, 100, 0)])
        c = {x.check: x for x in pcb_checks(st, power_specs=spec)}
        self.assertEqual(c["V-POWER-WIDTH"].status, "FAIL")

    def test_power_width_missing_net_blocked(self):
        spec = [{"net": "NOT_THERE", "current_a": 1.0, "max_temp_rise_c": 10.0, "copper_oz": 1.0, "layer": "external"}]
        c = {x.check: x for x in pcb_checks(self._state(), power_specs=spec)}
        self.assertEqual(c["V-POWER-WIDTH"].status, "BLOCKED")


if __name__ == "__main__":
    unittest.main()
