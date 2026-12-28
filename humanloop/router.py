"""自研单网络多层网格 A* 布线器（python 标准库，不依赖 EDA 自动布线）。

用途：给一条网络在指定铜层上找一条满足线宽/间距/过孔约束的路径，
输出线段（按层）与换层过孔；不替代人工评审，也不保证一定能布通。

几何约定：输入坐标 mm；障碍物为已存在的铜（走线/过孔/多边形填充/通孔焊盘），
目标网络自己的铜不算障碍；换层只在"过孔可放"的格点发生。
"""
from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field
from typing import Iterable

# 方向：(dx, dy, 步长倍率)
_DIRS = [(-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
         (-1, -1, 1.41421356), (-1, 1, 1.41421356), (1, -1, 1.41421356), (1, 1, 1.41421356)]

LAYER_TOP, LAYER_BOTTOM, LAYER_INNER_1, LAYER_INNER_2 = 1, 2, 15, 16


@dataclass
class RouteResult:
    ok: bool
    reason: str = ""
    segments: list[dict] = field(default_factory=list)  # [{"layer": int, "pts": [(x,y)...]}]
    vias: list[dict] = field(default_factory=list)      # [{"x": float, "y": float}]
    length_mm: float = 0.0
    expansions: int = 0


def _pt_seg_dist(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    L2 = dx * dx + dy * dy
    if L2 <= 1e-18:
        return math.hypot(px - x1, py - y1)
    t = ((px - x1) * dx + (py - y1) * dy) / L2
    t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _pt_in_poly(px: float, py: float, pts: list[tuple[float, float]]) -> bool:
    inside = False
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        if (y1 > py) != (y2 > py):
            xin = x1 + (py - y1) * (x2 - x1) / (y2 - y1)
            if px < xin:
                inside = not inside
    return inside


def _pt_poly_dist(px: float, py: float, pts: list[tuple[float, float]]) -> float:
    if _pt_in_poly(px, py, pts):
        return 0.0
    best = float("inf")
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        d = _pt_seg_dist(px, py, x1, y1, x2, y2)
        if d < best:
            best = d
    return best


class GridRouter:
    """在局部窗口 window=(x0,y0,x1,y1) 的格点上跑 A*。"""

    def __init__(
        self,
        window: tuple[float, float, float, float],
        layers: Iterable[int] = (LAYER_INNER_1, LAYER_INNER_2),
        step: float = 0.15,
        clearance: float = 0.18,
        via_dia: float = 0.6,
        via_hole: float = 0.3,
        via_cost_mm: float = 2.0,
    ):
        x0, y0, x1, y1 = window
        self.x0, self.y0 = float(x0), float(y0)
        self.step = float(step)
        self.nx = max(1, int(math.floor((x1 - x0) / self.step + 1e-9)) + 1)
        self.ny = max(1, int(math.floor((y1 - y0) / self.step + 1e-9)) + 1)
        self.layers = list(layers)
        self.lidx = {L: i for i, L in enumerate(self.layers)}
        self.clearance = float(clearance)
        self.via_dia = float(via_dia)
        self.via_hole = float(via_hole)
        self.via_cost = float(via_cost_mm)
        n = self.nx * self.ny
        # blocked[li] 是 bytearray（1=不可走线），viablock[li]（1=不可打孔换层）
        self.blocked = [bytearray(n) for _ in self.layers]
        self.viablock = [bytearray(n) for _ in self.layers]

    # ---- 栅格化 ----
    def _iter_box(self, bx0: float, by0: float, bx1: float, by1: float):
        ix0 = max(0, int(math.floor((bx0 - self.x0) / self.step)))
        ix1 = min(self.nx - 1, int(math.ceil((bx1 - self.x0) / self.step)))
        iy0 = max(0, int(math.floor((by0 - self.y0) / self.step)))
        iy1 = min(self.ny - 1, int(math.ceil((by1 - self.y0) / self.step)))
        for iy in range(iy0, iy1 + 1):
            y = self.y0 + iy * self.step
            base = iy * self.nx
            for ix in range(ix0, ix1 + 1):
                yield ix, iy, base + ix, self.x0 + ix * self.step, y

    def _mark(self, layers, distance_fn, bbox, route_margin: float, via_margin: float, block_route=True, block_via=True):
        for ix, iy, idx, x, y in self._iter_box(*bbox):
            d = distance_fn(x, y)
            for L in layers:
                li = self.lidx.get(L)
                if li is None:
                    continue
                if block_route and d < route_margin:
                    self.blocked[li][idx] = 1
                if block_via and d < via_margin:
                    self.viablock[li][idx] = 1

    def add_segment_obstacle(self, layer: int, x1: float, y1: float, x2: float, y2: float, obstacle_half: float, trace_half: float):
        """某层上一条已有走线：本层按 (障碍半宽+净空+本线半宽) 阻挡走线、按 (障碍半宽+净空+过孔半径) 阻挡过孔；
        过孔贯穿所有层，所以其他层也按过孔余量阻挡换层。"""
        m = obstacle_half + self.clearance + trace_half
        vm = obstacle_half + self.clearance + self.via_dia / 2.0
        pad = max(m, vm) + 0.05  # 必须按两者较大值扩 bbox：粗线时 m 远大于 via 余量
        bx0, by0, bx1, by1 = min(x1, x2) - pad, min(y1, y2) - pad, max(x1, x2) + pad, max(y1, y2) + pad
        li = self.lidx.get(layer)
        if li is None:
            # 障碍在别的铜层（如顶层/底层）：不挡内层走线，但过孔贯穿，必须挡过孔
            for ix, iy, idx, x, y in self._iter_box(bx0, by0, bx1, by1):
                if _pt_seg_dist(x, y, x1, y1, x2, y2) < vm:
                    for lj in range(len(self.layers)):
                        self.viablock[lj][idx] = 1
            return
        for ix, iy, idx, x, y in self._iter_box(bx0, by0, bx1, by1):
            d = _pt_seg_dist(x, y, x1, y1, x2, y2)
            if d < m:
                self.blocked[li][idx] = 1
            if d < vm:
                for lj in range(len(self.layers)):
                    self.viablock[lj][idx] = 1

    def add_through_obstacle(self, x: float, y: float, obstacle_radius: float, trace_half: float):
        """通孔（过孔/通孔焊盘/钻孔）：所有层都挡走线与换层。"""
        m = obstacle_radius + self.clearance + trace_half
        vm = obstacle_radius + self.clearance + self.via_dia / 2.0
        pad = max(m, vm) + 0.05
        fn = lambda px, py: math.hypot(px - x, py - y)
        for ix, iy, idx, gx, gy in self._iter_box(x - pad, y - pad, x + pad, y + pad):
            d = fn(gx, gy)
            for li in range(len(self.layers)):
                if d < m:
                    self.blocked[li][idx] = 1
                if d < vm:
                    self.viablock[li][idx] = 1

    def add_via_keepout(self, x: float, y: float, radius: float):
        """只禁止打孔/换层的圆形禁区（用于同网络已有过孔的孔到孔间距等）。"""
        pad = radius + 0.05
        for ix, iy, idx, gx, gy in self._iter_box(x - pad, y - pad, x + pad, y + pad):
            if math.hypot(gx - x, gy - y) < radius:
                for li in range(len(self.layers)):
                    self.viablock[li][idx] = 1

    def add_polygon_obstacle(self, layer: int, pts: list[tuple[float, float]], trace_half: float):
        """某层上的多边形铜（填充/焊盘等）：内部或距边 < 净空+本线半宽 的格点阻挡走线；过孔按过孔半径。"""
        li = self.lidx.get(layer)
        if len(pts) < 3:
            return
        m = self.clearance + trace_half
        vm = self.clearance + self.via_dia / 2.0
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        pad = max(m, vm) + 0.05
        fn = lambda px, py: _pt_poly_dist(px, py, pts)
        for ix, iy, idx, x, y in self._iter_box(min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad):
            d = fn(x, y)
            if li is not None and (d <= 1e-12 or d < m):
                self.blocked[li][idx] = 1
            if d <= 1e-12 or d < vm:
                if li is not None:
                    self.viablock[li][idx] = 1
                else:
                    for lj in range(len(self.layers)):
                        self.viablock[lj][idx] = 1

    def add_outline_boundary(self, outline_pts: list[tuple[float, float]], margin: float = 0.0):
        """板框外的格点全部禁用（含打孔）。"""
        for ix in range(self.nx):
            x = self.x0 + ix * self.step
            for iy in range(self.ny):
                y = self.y0 + iy * self.step
                if not _pt_in_poly(x, y, outline_pts):
                    idx = iy * self.nx + ix
                    for li in range(len(self.layers)):
                        self.blocked[li][idx] = 1
                        self.viablock[li][idx] = 1

    # ---- 搜索 ----
    def _cell(self, x: float, y: float) -> tuple[int, int]:
        ix = int(round((x - self.x0) / self.step))
        iy = int(round((y - self.y0) / self.step))
        return max(0, min(self.nx - 1, ix)), max(0, min(self.ny - 1, iy))

    def _snap_free(self, ix: int, iy: int, li: int, radius: int = 1) -> tuple[int, int] | None:
        if not self.blocked[li][iy * self.nx + ix]:
            return ix, iy
        best = None
        for r in range(1, radius + 1):
            for dy in range(-r, r + 1):
                for dx in range(-r, r + 1):
                    if max(abs(dx), abs(dy)) != r:
                        continue
                    jx, jy = ix + dx, iy + dy
                    if 0 <= jx < self.nx and 0 <= jy < self.ny and not self.blocked[li][jy * self.nx + jx]:
                        d = dx * dx + dy * dy
                        if best is None or d < best[0]:
                            best = (d, jx, jy)
            if best is not None:
                return best[1], best[2]
        return None

    def astar(
        self,
        start: tuple[float, float],
        goal: tuple[float, float],
        start_layer: int,
        goal_layer: int,
        max_expansions: int = 600000,
    ) -> RouteResult:
        if start_layer not in self.lidx or goal_layer not in self.lidx:
            return RouteResult(False, "start/goal layer 不在允许层里")
        nx, ny, step = self.nx, self.ny, self.step
        sli, gli = self.lidx[start_layer], self.lidx[goal_layer]
        six, siy = self._cell(*start)
        gix, giy = self._cell(*goal)
        s = self._snap_free(six, siy, sli)
        g = self._snap_free(gix, giy, gli)
        if s is None:
            return RouteResult(False, "起点被障碍完全挡住（附近无空闲格点）")
        if g is None:
            return RouteResult(False, "终点被障碍完全挡住（附近无空闲格点）")
        # 精确落在终点格点；只有终点格点本身不可走（被吸附到相邻格）时才接受 0.35mm 内任一可用格点
        if not self.blocked[gli][g[1] * nx + g[0]]:
            goal_cells = {(g[0], g[1], gli)}
        else:
            goal_rad = max(1, int(round(0.35 / step)))
            goal_cells = set()
            for dy in range(-goal_rad, goal_rad + 1):
                for dx in range(-goal_rad, goal_rad + 1):
                    if dx * dx + dy * dy > goal_rad * goal_rad:
                        continue
                    jx, jy = g[0] + dx, g[1] + dy
                    if 0 <= jx < nx and 0 <= jy < ny and not self.blocked[gli][jy * nx + jx]:
                        goal_cells.add((jx, jy, gli))
        if not goal_cells:
            return RouteResult(False, "终点附近没有可用格点")

        gx, gy = self.x0 + g[0] * step, self.y0 + g[1] * step
        n_layers = len(self.layers)
        n = nx * ny * n_layers
        gscore = [float("inf")] * n
        came: list[int | None] = [None] * n
        closed = bytearray(n)

        def nid(ix: int, iy: int, li: int) -> int:
            return (li * ny + iy) * nx + ix

        def heur(ix: int, iy: int) -> float:
            return math.hypot(self.x0 + ix * step - gx, self.y0 + iy * step - gy)

        sid = nid(s[0], s[1], sli)
        gscore[sid] = 0.0
        open_heap = [(heur(s[0], s[1]), 0.0, sid)]
        best_goal = None
        best_goal_cost = float("inf")
        expansions = 0
        while open_heap and expansions < max_expansions:
            f, gcur, cur = heapq.heappop(open_heap)
            if closed[cur]:
                continue
            closed[cur] = 1
            expansions += 1
            li = cur // (ny * nx)
            rem = cur % (ny * nx)
            iy = rem // nx
            ix = rem % nx
            if (ix, iy, li) in goal_cells:
                best_goal = cur
                best_goal_cost = gcur
                break
            if f - heur(ix, iy) > best_goal_cost:
                continue
            blk = self.blocked[li]
            # 同层 8 邻域
            for dx, dy, mult in _DIRS:
                jx, jy = ix + dx, iy + dy
                if jx < 0 or jy < 0 or jx >= nx or jy >= ny:
                    continue
                j = jy * nx + jx
                if blk[j]:
                    continue
                if dx and dy:
                    # 不允许对角穿墙
                    if blk[iy * nx + jx] or blk[jy * nx + ix]:
                        continue
                nid2 = (li * ny + jy) * nx + jx
                if closed[nid2]:
                    continue
                ng = gcur + mult * step
                if ng < gscore[nid2]:
                    gscore[nid2] = ng
                    came[nid2] = cur
                    heapq.heappush(open_heap, (ng + heur(jx, jy), ng, nid2))
            # 换层（过孔）
            if not self.viablock[li][iy * nx + ix]:
                for lj in range(n_layers):
                    if lj == li:
                        continue
                    if self.viablock[lj][iy * nx + ix] or self.blocked[lj][iy * nx + ix]:
                        continue
                    nid2 = (lj * ny + iy) * nx + ix
                    if closed[nid2]:
                        continue
                    ng = gcur + self.via_cost
                    if ng < gscore[nid2]:
                        gscore[nid2] = ng
                        came[nid2] = cur
                        heapq.heappush(open_heap, (ng + heur(ix, iy), ng, nid2))

        if best_goal is None:
            return RouteResult(False, "没有找到可行路径（或达到扩展上限）", expansions=expansions)
        # 回溯
        cells: list[tuple[int, int, int]] = []
        cur = best_goal
        while cur is not None:
            li = cur // (ny * nx)
            rem = cur % (ny * nx)
            cells.append((rem % nx, rem // nx, li))
            cur = came[cur]
        cells.reverse()
        # 按层切成 runs，换层处记一个过孔
        runs: list[dict] = []
        vias: list[dict] = []
        prev_layer = None
        for cx, cy, cli in cells:
            L = self.layers[cli]
            px = round(self.x0 + cx * step, 5)
            py = round(self.y0 + cy * step, 5)
            if L != prev_layer:
                if prev_layer is not None:
                    vias.append({"x": px, "y": py})
                runs.append({"layer": L, "pts": [(px, py)]})
                prev_layer = L
            else:
                pts = runs[-1]["pts"]
                if pts[-1] != (px, py):
                    pts.append((px, py))
        segments: list[dict] = []
        for ri, run in enumerate(runs):
            pts = run["pts"]
            li = self.lidx[run["layer"]]
            # 把首尾精确接回 start/goal 原坐标（只在直线段全程无阻挡时）
            if ri == 0 and len(pts) >= 1 and self._segment_clear(start[0], start[1], pts[0][0], pts[0][1], li):
                pts = [start] + pts
            if ri == len(runs) - 1 and len(pts) >= 1 and self._segment_clear(pts[-1][0], pts[-1][1], goal[0], goal[1], li):
                pts = pts + [goal]
            if len(pts) < 2:
                continue
            segments.append({"layer": run["layer"], "pts": self._simplify(pts, li)})
        length = 0.0
        for s in segments:
            for (ax, ay), (bx, by) in zip(s["pts"], s["pts"][1:]):
                length += math.hypot(bx - ax, by - ay)
        return RouteResult(True, segments=segments, vias=vias, length_mm=length, expansions=expansions)

    def _segment_clear(self, ax: float, ay: float, bx: float, by: float, li: int) -> bool:
        blk = self.blocked[li]
        L = math.hypot(bx - ax, by - ay)
        n = max(1, int(math.ceil(L / (self.step / 3.0))))
        for k in range(n + 1):
            t = k / n
            x = ax + (bx - ax) * t
            y = ay + (by - ay) * t
            ix = int(round((x - self.x0) / self.step))
            iy = int(round((y - self.y0) / self.step))
            if ix < 0 or iy < 0 or ix >= self.nx or iy >= self.ny:
                return False
            if blk[iy * self.nx + ix]:
                return False
        return True

    # ---- 路径简化（把网格阶梯线拉直，但必须仍然不碰障碍）----
    def _simplify(self, pts: list[tuple[float, float]], li: int) -> list[tuple[float, float]]:
        def rdp(points, eps):
            if len(points) < 3:
                return points
            (x1, y1), (x2, y2) = points[0], points[-1]
            dmax, idx = 0.0, 0
            for i in range(1, len(points) - 1):
                d = _pt_seg_dist(points[i][0], points[i][1], x1, y1, x2, y2)
                if d > dmax:
                    dmax, idx = d, i
            if dmax > eps:
                left = rdp(points[: idx + 1], eps)
                right = rdp(points[idx:], eps)
                return left[:-1] + right
            return [points[0], points[-1]]

        def clear(cand: list[tuple[float, float]]) -> bool:
            return all(self._segment_clear(a[0], a[1], b[0], b[1], li) for a, b in zip(cand, cand[1:]))

        for eps in (0.30, 0.20, 0.12, 0.06):
            cand = rdp(pts, eps)
            if len(cand) >= 2 and clear(cand):
                return cand
        return pts


def state_to_obstacles(
    state: dict,
    net: str,
    router: GridRouter,
    trace_width_mm: float,
    include_layers: Iterable[int] | None = None,
    pad_radius: float = 1.1,
) -> dict:
    """把 PCB 观察 state（mil 原始对象）转成 router 障碍。返回统计。"""
    mil = 0.0254
    half = trace_width_mm / 2.0
    layers = set(router.layers if include_layers is None else include_layers)
    # 过孔贯穿所有铜层：顶层/底层的其它网络铜和多边形填充也要挡过孔（layer 传原值即可，
    # add_segment_obstacle / add_polygon_obstacle 对不在走线层的障碍只标 viablock）
    all_copper = {1, 2, 15, 16}
    stats = {"lines": 0, "vias": 0, "fills": 0, "pads": 0, "unparsed_fills": 0}
    for ln in state.get("lines") or []:
        if (ln.get("net") or "") == net or ln.get("layer") not in all_copper:
            continue
        hw = float(ln.get("lineWidth", 0)) * mil / 2.0
        router.add_segment_obstacle(
            int(ln["layer"]), float(ln["startX"]) * mil, float(ln["startY"]) * mil,
            float(ln["endX"]) * mil, float(ln["endY"]) * mil, hw, half,
        )
        stats["lines"] += 1
    for v in state.get("vias") or []:
        vx, vy = float(v["x"]) * mil, float(v["y"]) * mil
        r = float(v.get("diameter", 0)) * mil / 2.0
        hr = float(v.get("holeDiameter", 0)) * mil / 2.0
        if (v.get("net") or "") == net:
            # 同网络过孔对走线不算障碍，但新过孔必须满足孔到孔 0.3mm
            router.add_via_keepout(vx, vy, hr + router.via_hole / 2.0 + 0.30)
            continue
        router.add_through_obstacle(vx, vy, r, half)
        stats["vias"] += 1
    for f in state.get("fills") or []:
        if (f.get("net") or "") == net or f.get("layer") not in all_copper:
            continue
        vals = ((f.get("complexPolygon") or {}).get("polygon")) or []
        pts = []
        ok = True
        i = 0
        while i < len(vals):
            tok = vals[i]
            if isinstance(tok, (int, float)) and i + 1 < len(vals) and isinstance(vals[i + 1], (int, float)):
                pts.append((float(tok) * mil, float(vals[i + 1]) * mil))
                i += 2
            elif tok == "L":
                i += 1
            else:
                ok = False
                break
        if not ok or len(pts) < 3:
            stats["unparsed_fills"] += 1
            continue
        router.add_polygon_obstacle(int(f["layer"]), pts, half)
        stats["fills"] += 1
    for p in state.get("pads") or []:
        if p.get("layer") != 12:  # 只考虑通孔焊盘（内层也贯穿；SMD 焊盘在内层不挡）
            continue
        if (p.get("net") or "") == net:
            continue
        # 通孔焊盘盘形未逐一解析：保守按半径 pad_radius 的圆挡住；最终以 EDA 原生 DRC 为准
        router.add_through_obstacle(float(p["x"]) * mil, float(p["y"]) * mil, pad_radius, half)
        stats["pads"] += 1
    return stats
