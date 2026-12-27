"""PCB 几何/铜统计与检查（纯函数，不连 EDA，单位换算成 mm）。

输入是 EDA `pcb_Primitive*.getAll()` 返回的原始对象列表（内部坐标单位 mil）。
输出是如实记录的测量值：线宽分布、多边形填充面积、覆铜数量。
结论性检查只做"有没有覆铜/DRC 是否为空/电源铜宽上界代理"，不假装载流签核。
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any

from .model import CheckResult

MIL_TO_MM = 0.0254
POWER_NETS_DEFAULT = (
    "VIN_SOLAR_RAW",
    "VIN_SOLAR",
    "VIN_PROT",
    "SW_BUCK",
    "VCC_BUCK",
    "5V_SYS",
    "5V_PI",
    "PI_GND",
    "3V3_LOGIC",
    "5V_LOGIC",
)


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def linear_points(vals: list) -> tuple[list[tuple[float, float]], bool]:
    """把 ['L' 直线路径] 转成 mm 点列；含 ARC 时返回 ok=False（不瞎算弧面积）。"""
    pts: list[tuple[float, float]] = []
    i = 0
    ok = True
    while i < len(vals):
        tok = vals[i]
        if _num(tok) and i + 1 < len(vals) and _num(vals[i + 1]):
            pts.append((float(tok) * MIL_TO_MM, float(vals[i + 1]) * MIL_TO_MM))
            i += 2
        elif tok == "L":
            i += 1
        else:
            ok = False
            break
    return pts, ok


def polygon_area_mm2(vals: list) -> float | None:
    pts, ok = linear_points(vals)
    if not ok or len(pts) < 3:
        return None
    area = 0.0
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        area += x1 * y2 - x2 * y1
    return abs(area) / 2.0


def polygon_bbox_mm(vals: list) -> list[float] | None:
    pts, ok = linear_points(vals)
    if not pts:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return [min(xs), min(ys), max(xs), max(ys)]


def summarize_pcb(state: dict) -> dict:
    """把 PCB 原始图元汇总成按网络/层的测量数据（mm / mm²）。"""
    lines = state.get("lines") or []
    vias = state.get("vias") or []
    fills = state.get("fills") or []
    pours = state.get("pours") or []
    poured = state.get("poured") or []

    by_net: dict[str, dict] = defaultdict(lambda: {
        "lines": {"count": 0, "length_mm": 0.0, "widths_mm": {}},
        "fills": {"count": 0, "area_mm2": 0.0, "unparsed": 0, "layers": {}},
        "vias": {"count": 0, "by_type": {}},
        "pours": [],
    })
    layer_lines: dict[str, int] = defaultdict(int)
    for ln in lines:
        net = str(ln.get("net") or "")
        w_mm = float(ln.get("lineWidth", 0)) * MIL_TO_MM
        dx = float(ln.get("endX", 0)) - float(ln.get("startX", 0))
        dy = float(ln.get("endY", 0)) - float(ln.get("startY", 0))
        length_mm = (dx * dx + dy * dy) ** 0.5 * MIL_TO_MM
        rec = by_net[net]["lines"]
        rec["count"] += 1
        rec["length_mm"] += length_mm
        key = f"{w_mm:.3f}"
        rec["widths_mm"][key] = rec["widths_mm"].get(key, 0.0) + length_mm
        layer_lines[str(ln.get("layer"))] += 1
    for v in vias:
        net = str(v.get("net") or "")
        rec = by_net[net]["vias"]
        rec["count"] += 1
        t = f"{float(v.get('diameter', 0)) * MIL_TO_MM:.2f}/{float(v.get('holeDiameter', 0)) * MIL_TO_MM:.2f}mm"
        rec["by_type"][t] = rec["by_type"].get(t, 0) + 1
    for f in fills:
        net = str(f.get("net") or "")
        poly = ((f.get("complexPolygon") or {}).get("polygon")) or []
        rec = by_net[net]["fills"]
        rec["count"] += 1
        area = polygon_area_mm2(poly)
        if area is None:
            rec["unparsed"] += 1
        else:
            rec["area_mm2"] += area
        layer = str(f.get("layer"))
        bb = polygon_bbox_mm(poly)
        if bb:
            short_side = min(bb[2] - bb[0], bb[3] - bb[1])
            cur = rec["layers"].get(layer, {"count": 0, "max_bbox_short_mm": 0.0})
            cur["count"] += 1
            cur["max_bbox_short_mm"] = max(cur["max_bbox_short_mm"], short_side)
            rec["layers"][layer] = cur
    poured_ids = {str(p.get("pourPrimitiveId")) for p in poured}
    for p in pours:
        net = str(p.get("net") or "")
        pid = str(p.get("primitiveId") or "")
        by_net[net]["pours"].append(
            {
                "primitive_id": pid,
                "pour_primitive_id": pid,
                "layer": p.get("layer"),
                "name": p.get("pourName") or p.get("name") or "",
                "fill_method": p.get("pourFillMethod") or "",
                "has_poured": pid in poured_ids,
            }
        )
    poured_info = []
    for p in poured:
        fills_list = p.get("pourFills") or []
        poured_info.append(
            {
                "pour_primitive_id": p.get("pourPrimitiveId"),
                "layer": p.get("layer"),
                "net": p.get("net"),
                "fill_islands": len(fills_list),
            }
        )
    nets_out = {}
    for net, rec in by_net.items():
        if net not in POWER_NETS_DEFAULT and rec["lines"]["count"] == 0:
            continue
        nets_out[net] = {
            "lines": {
                "count": rec["lines"]["count"],
                "length_mm": round(rec["lines"]["length_mm"], 2),
                "widths_mm": {k: round(v, 1) for k, v in sorted(rec["lines"]["widths_mm"].items(), key=lambda kv: float(kv[0]))},
            },
            "fills": {
                "count": rec["fills"]["count"],
                "area_mm2": round(rec["fills"]["area_mm2"], 1),
                "unparsed_polygons": rec["fills"]["unparsed"],
                "by_layer": {k: {"count": v["count"], "max_bbox_short_mm": round(v["max_bbox_short_mm"], 2)} for k, v in rec["fills"]["layers"].items()},
            },
            "vias": {"count": rec["vias"]["count"], "by_size_mm": rec["vias"]["by_type"]},
            "pours": rec["pours"],
        }
    return {
        "counts": {
            "lines": len(lines),
            "vias": len(vias),
            "fills": len(fills),
            "pours": len(pours),
            "poured": len(poured),
        },
        "lines_by_layer": dict(sorted(layer_lines.items())),
        "poured": poured_info,
        "nets": nets_out,
    }


def _power_specs(specs: list[dict] | None) -> list[dict]:
    out = []
    for s in specs or []:
        out.append(
            {
                "net": str(s["net"]),
                "current_a": float(s["current_a"]),
                "copper_oz": float(s.get("copper_oz", 1.0)),
                "max_temp_rise_c": float(s.get("max_temp_rise_c", 10.0)),
                "layer": str(s.get("layer", "external")),
            }
        )
    return out


def pcb_checks(state: dict, summary: dict | None = None, power_specs: list[dict] | None = None) -> list[CheckResult]:
    """对 PCB 观察结果出三项检查：原生 DRC、覆铜、电源铜宽代理。"""
    from .verifier import required_width_mm

    summary = summary or summarize_pcb(state)
    checks: list[CheckResult] = []
    drc = state.get("drc")
    if not isinstance(drc, list):
        checks.append(CheckResult("V-PCB-DRC", "BLOCKED", "没有取到原生 PCB DRC 回执", "嘉立创 EDA pcb_Drc.check", {}))
    elif len(drc) == 0:
        checks.append(
            CheckResult(
                "V-PCB-DRC",
                "PASS",
                "原生 PCB DRC 0 条违规",
                "嘉立创 EDA pcb_Drc.check(true,false,true)",
                {"violations": 0},
            )
        )
    else:
        checks.append(
            CheckResult(
                "V-PCB-DRC",
                "FAIL",
                f"原生 PCB DRC 报出 {len(drc)} 条违规",
                "嘉立创 EDA pcb_Drc.check(true,false,true)",
                {"violations": len(drc), "sample": drc[:5]},
            )
        )

    counts = summary["counts"]
    pours = state.get("pours") or []
    poured = state.get("poured") or []
    poured_by_pour = defaultdict(int)
    for p in poured:
        poured_by_pour[str(p.get("pourPrimitiveId"))] += len(p.get("pourFills") or [])
    pour_rows = []
    for p in pours:
        pid = str(p.get("primitiveId"))
        pour_rows.append(
            {
                "id": pid,
                "net": p.get("net"),
                "layer": p.get("layer"),
                "name": p.get("pourName") or "",
                "fill_islands": poured_by_pour.get(pid, 0),
            }
        )
    if not pours:
        checks.append(
            CheckResult(
                "V-POUR",
                "FAIL",
                "板上没有任何覆铜（覆铜边框 0 个）",
                "humanloop PCB 观察：pcb_PrimitivePour / pcb_PrimitivePoured",
                {"pours": 0, "poured": len(poured)},
            )
        )
    elif any(r["fill_islands"] == 0 for r in pour_rows):
        missing = [r["id"] for r in pour_rows if r["fill_islands"] == 0]
        checks.append(
            CheckResult(
                "V-POUR",
                "FAIL",
                f"{len(missing)} 个覆铜边框没有生成铜皮（需要重建）",
                "humanloop PCB 观察：pcb_PrimitivePour / pcb_PrimitivePoured",
                {"pours": len(pours), "poured": len(poured), "rows": pour_rows},
            )
        )
    else:
        checks.append(
            CheckResult(
                "V-POUR",
                "PASS",
                f"{len(pours)} 个覆铜边框已生成铜皮（共 {sum(r['fill_islands'] for r in pour_rows)} 个填充岛）",
                "humanloop PCB 观察：pcb_PrimitivePour / pcb_PrimitivePoured",
                {"pours": len(pours), "poured": len(poured), "rows": pour_rows},
            )
        )

    specs = _power_specs(power_specs)
    if specs:
        rows = []
        worst = "PASS"
        for s in specs:
            net = s["net"]
            rec = summary["nets"].get(net) or {}
            widths = [float(k) for k in (rec.get("lines", {}).get("widths_mm") or {})]
            track_max = max(widths) if widths else 0.0
            fill_short = 0.0
            for info in (rec.get("fills", {}).get("by_layer") or {}).values():
                fill_short = max(fill_short, float(info.get("max_bbox_short_mm", 0.0)))
            measured = max(track_max, fill_short)
            required = required_width_mm(s["current_a"], s["max_temp_rise_c"], s["copper_oz"], s["layer"])
            row = dict(s)
            row.update(
                {
                    "required_width_mm": round(required, 3),
                    "widest_track_mm": round(track_max, 3),
                    "widest_fill_short_side_mm": round(fill_short, 3),
                    "measured_proxy_mm": round(measured, 3),
                }
            )
            if not rec:
                row["status"] = "BLOCKED"
                row["reason"] = "板子上找不到该网络的铜"
                worst = "FAIL" if worst == "FAIL" else "BLOCKED"
            elif measured <= 0:
                row["status"] = "BLOCKED"
                row["reason"] = "该网络没有可测铜宽（无走线/无矩形填充）"
                worst = "FAIL" if worst == "FAIL" else "BLOCKED"
            elif measured < required:
                row["status"] = "FAIL"
                row["reason"] = f"铜宽上界代理 {measured:.3f}mm < 需求 {required:.3f}mm"
                worst = "FAIL"
            elif measured < required * 1.2:
                row["status"] = "WARN"
                row["reason"] = f"铜宽上界代理 {measured:.3f}mm 余量不足 20%"
                if worst == "PASS":
                    worst = "WARN"
            else:
                row["status"] = "PASS"
                row["reason"] = f"铜宽上界代理 {measured:.3f}mm >= 需求 {required:.3f}mm（含余量）"
            rows.append(row)
        checks.append(
            CheckResult(
                "V-POWER-WIDTH",
                worst,
                "; ".join(f"{r['net']}: {r['status']}（{r['measured_proxy_mm']}mm / 需 {r['required_width_mm']}mm）" for r in rows),
                "humanloop：IPC-2221 需求宽度 vs 实测铜宽上界代理（线宽 / 填充包围盒短边，非载流签核）",
                {
                    "rows": rows,
                    "method": "measured proxy = max(widest track on net, max bbox short side of polygon fills on net)",
                    "limits": "上界代理不能证明连续载流、过孔载流、铜厚公差或温升；只用于抓‘明显太细’。",
                },
            )
        )
    return checks
