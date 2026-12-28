"""案例 E：自研多层网格 A* 布线器（纯标准库）。

运行：
    python3 -m unittest tests.test_case_e_router -v
"""
from __future__ import annotations

import unittest

from humanloop.router import GridRouter, state_to_obstacles


class RouterTests(unittest.TestCase):
    def test_straight_route(self):
        r = GridRouter((0, 0, 10, 10), layers=(15, 16), step=0.5)
        res = r.astar((1, 2), (9, 2), 15, 15)
        self.assertTrue(res.ok, res.reason)
        self.assertEqual(res.vias, [])
        self.assertEqual(len(res.segments), 1)
        self.assertEqual(res.segments[0]["layer"], 15)
        pts = res.segments[0]["pts"]
        self.assertAlmostEqual(pts[0][0], 1.0, places=6)
        self.assertAlmostEqual(pts[0][1], 2.0, places=6)
        self.assertAlmostEqual(pts[-1][0], 9.0, places=6)
        self.assertAlmostEqual(res.length_mm, 8.0, places=6)

    def test_wall_forces_layer_change_and_vias(self):
        r = GridRouter((0, 0, 10, 10), layers=(15, 16), step=0.5)
        # 顶/底层之间：15 层上一堵贯穿全高的墙；16 层空 → 必须换层绕过
        r.add_segment_obstacle(15, 5, -1, 5, 11, 0.1, 0.1)
        res = r.astar((1, 5), (9, 5), 15, 15)
        self.assertTrue(res.ok, res.reason)
        layers_used = {s["layer"] for s in res.segments}
        self.assertEqual(layers_used, {15, 16})
        self.assertGreaterEqual(len(res.vias), 2)
        # 路径不能碰到墙：15 层上不能有 x 跨过 5 的段
        for s in res.segments:
            if s["layer"] == 15:
                for (x1, _), (x2, _) in zip(s["pts"], s["pts"][1:]):
                    self.assertFalse(min(x1, x2) < 5.0 < max(x1, x2), f"15 层跨墙: {x1}->{x2}")

    def test_narrow_channel_width_limit(self):
        # 两条平行墙 y=4.5 / y=5.5，中间净空 0.8mm（墙半宽 0.1 已扣）
        # 细线（半宽 0.1）能过
        r = GridRouter((0, 0, 10, 10), layers=(15,), step=0.25, clearance=0.18)
        for y in (4.5, 5.5):
            r.add_segment_obstacle(15, 0, y, 10, y, 0.1, 0.1)
        res = r.astar((1, 5), (9, 5), 15, 15)
        self.assertTrue(res.ok, res.reason)

        # 粗线（半宽 0.4）过不去
        r2 = GridRouter((0, 0, 10, 10), layers=(15,), step=0.25, clearance=0.18)
        for y in (4.5, 5.5):
            r2.add_segment_obstacle(15, 0, y, 10, y, 0.1, 0.4)
        res2 = r2.astar((1, 5), (9, 5), 15, 15)
        self.assertFalse(res2.ok)

    def test_outline_boundary_blocks_outside(self):
        # 板框只覆盖 x∈[0,6]，走不到 x=9
        r = GridRouter((0, 0, 10, 10), layers=(15,), step=0.5)
        r.add_outline_boundary([(0, 0), (6, 0), (6, 10), (0, 10)])
        res = r.astar((1, 5), (9, 5), 15, 15)
        self.assertFalse(res.ok)

    def test_goal_blocked_reports_reason(self):
        r = GridRouter((0, 0, 10, 10), layers=(15, 16), step=0.5)
        # 用一堵 5×5 的墙把终点封死
        r.add_through_obstacle(9, 5, 3.0, 0.1)
        res = r.astar((1, 5), (9, 5), 15, 15)
        self.assertFalse(res.ok)
        self.assertTrue("堵" in res.reason or "挡" in res.reason or "没有找到" in res.reason)

    def test_state_to_obstacles_respects_target_net(self):
        st = {
            "lines": [
                {"net": "OTHER", "layer": 15, "startX": 5 / 0.0254, "startY": 0, "endX": 5 / 0.0254, "endY": 2 / 0.0254, "lineWidth": 0.254 / 0.0254},
                {"net": "5V_SYS", "layer": 15, "startX": 5 / 0.0254, "startY": 0, "endX": 5 / 0.0254, "endY": 10 / 0.0254, "lineWidth": 0.254 / 0.0254},
            ],
            "vias": [], "fills": [], "pads": [],
        }
        r_same = GridRouter((0, 0, 10, 10), layers=(15,), step=0.5)
        s1 = state_to_obstacles(st, "5V_SYS", r_same, 0.2)
        self.assertEqual(s1["lines"], 1)  # 目标网络自己的线不算障碍，只剩 OTHER 一条
        res_same = r_same.astar((1, 1), (9, 1), 15, 15)
        self.assertTrue(res_same.ok, res_same.reason)
        self.assertGreater(res_same.length_mm, 8.0)  # 必须绕开 OTHER

        r_other = GridRouter((0, 0, 10, 10), layers=(15,), step=0.5)
        s2 = state_to_obstacles(st, "3V3_LOGIC", r_other, 0.2)
        self.assertEqual(s2["lines"], 2)  # 另两个网络的线都是障碍，其中 5V_SYS 贯穿全高
        self.assertFalse(r_other.astar((1, 5), (9, 5), 15, 15).ok)


if __name__ == "__main__":
    unittest.main()


class RouterRegressionTests(unittest.TestCase):
    def test_wide_trace_near_long_wall_is_blocked(self):
        """回归：旧 bug 里扩 bbox 只用了过孔余量，粗线时漏掉更远的阻挡格点，
        结果 1.2mm 粗线贴着 0.254mm 走线穿过（实测 DRC minDistance 0.023mm）。"""
        r = GridRouter((0, 0, 12, 10), layers=(15,), step=0.15, clearance=0.30)
        # 竖直长墙 x=5，贯穿窗口全高；线宽 0.254mm(半宽 0.127)，本线 1.2mm(半宽 0.6)
        r.add_segment_obstacle(15, 5, -1, 5, 11, 0.127, 0.6)
        res = r.astar((1, 5), (9, 5), 15, 15)
        self.assertFalse(res.ok)  # 单层、贯穿墙：没有合法路径
        # 对照：细线（半宽 0.1）离墙 0.775mm 也应当被挡（0.775 < 0.127+0.30+0.1）
        r2 = GridRouter((0, 0, 12, 10), layers=(15,), step=0.15, clearance=0.30)
        r2.add_segment_obstacle(15, 5, -1, 5, 11, 0.127, 0.1)
        self.assertFalse(r2.astar((1, 5), (9, 5), 15, 15).ok)

    def test_wide_trace_routes_around_wall_through_via(self):
        r = GridRouter((0, 0, 12, 10), layers=(15, 16), step=0.25, clearance=0.30)
        r.add_segment_obstacle(15, 5, -1, 5, 11, 0.127, 0.6)
        res = r.astar((1, 5), (9, 5), 15, 15)
        self.assertTrue(res.ok, res.reason)
        self.assertGreaterEqual(len(res.vias), 2)
        self.assertAlmostEqual(res.segments[0]["pts"][0][0], 1.0, places=6)
        self.assertAlmostEqual(res.segments[-1]["pts"][-1][0], 9.0, places=6)
        for s in res.segments:
            if s["layer"] == 15:
                for (x1, _), (x2, _) in zip(s["pts"], s["pts"][1:]):
                    # 在 15 层不能进入墙两侧 0.6+0.127+0.30=1.027mm 禁区
                    for x in (x1, x2):
                        self.assertGreater(abs(x - 5.0), 1.0)


class RouterViaLayerTests(unittest.TestCase):
    def test_top_layer_copper_blocks_vias_even_when_routing_inner(self):
        r = GridRouter((0, 0, 10, 10), layers=(15, 16), step=0.25, clearance=0.25)
        # 顶层一条线：不挡 15/16 层走线，但必须挡过孔（过孔贯穿顶层）
        r.add_segment_obstacle(1, 0, 5, 10, 5, 0.127, 0.6)
        li = r.lidx[15]
        idx = int(round(5 / 0.25)) * r.nx + int(round(5 / 0.25))
        self.assertEqual(r.blocked[li][idx], 0)   # 内层走线可经过
        self.assertEqual(r.viablock[li][idx], 1)  # 但不能在这里换层打孔
        # 同一位置的顶层填充也必须挡过孔
        r2 = GridRouter((0, 0, 10, 10), layers=(15, 16), step=0.25, clearance=0.25)
        r2.add_polygon_obstacle(1, [(4, 4), (6, 4), (6, 6), (4, 6)], 0.6)
        self.assertEqual(r2.blocked[li][idx], 0)
        self.assertEqual(r2.viablock[li][idx], 1)
