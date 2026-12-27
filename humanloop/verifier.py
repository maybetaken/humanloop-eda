"""验证层：多维独立见证矩阵。

每个检查说明 scope、依据和 authority；缺输入就是 BLOCKED（待证据），绝不写 PASS。
本模块只做声明范围内可复算的检查；不替代嘉立创原生 ERC/DRC、仿真或实测。
"""
from __future__ import annotations

from .critic import text_layout_issues
from .intent import Intent
from .model import CheckResult, net_index, pin_map

# 已知的检查清单（新增检查时同步这里与 docs/verification-matrix.md）
KNOWN_CHECKS = (
    "V-INTENT-NETLIST",
    "V-SINGLE-PIN-NET",
    "V-TEXT-LAYOUT",
    "V-AMPACITY",
    "V-ERC-NATIVE",
    "V-DRC-NATIVE",
)


def required_width_mm(current_a: float, temp_rise_c: float, copper_oz: float, layer: str = "external") -> float:
    """IPC-2221 外部/内部层走线宽度估算（mm）。

    这是经典经验公式，不是签核：不包含阻焊、铜厚公差、温升耦合、脉冲电流、
    过孔载流和实际铺铜散热。用作早期筛查和"够不够粗"的一阶见证。
    """
    if current_a <= 0 or temp_rise_c <= 0 or copper_oz <= 0:
        raise ValueError("电流/温升/铜厚必须为正")
    k = 0.048 if layer == "external" else 0.024
    area_mil2 = (current_a / (k * (temp_rise_c ** 0.44))) ** (1.0 / 0.725)
    width_mil = area_mil2 / (copper_oz * 1.378)
    return width_mil * 0.0254


def _check_intent_netlist(snapshot: dict, intent: Intent) -> CheckResult:
    ref = "V-INTENT-NETLIST"
    auth = "humanloop 独立比对：intent golden 引脚表 vs 快照回读网表"
    comps = snapshot.get("components") or {}
    if not comps:
        return CheckResult(ref, "BLOCKED", "快照没有器件，无法比对意图", auth, {"components": 0})
    actual = pin_map(snapshot)
    expected = intent.golden_pin_map()
    mismatches: list[dict] = []
    missing_refs = sorted(set(expected) - set(actual))
    extra_refs = sorted(set(actual) - set(expected))
    for r in missing_refs:
        mismatches.append({"type": "missing_component", "ref": r})
    for r in extra_refs:
        mismatches.append({"type": "extra_component", "ref": r})
    for r in sorted(set(expected) & set(actual)):
        ep, ap = expected[r], actual[r]
        for p in sorted(set(ep) - set(ap)):
            mismatches.append({"type": "missing_pin", "ref": r, "pin": p, "expected": ep[p]})
        for p in sorted(set(ap) - set(ep)):
            mismatches.append({"type": "extra_pin", "ref": r, "pin": p, "actual": ap[p]})
        for p in sorted(set(ep) & set(ap)):
            if ep[p] != ap[p]:
                mismatches.append(
                    {"type": "net_mismatch", "ref": r, "pin": p, "expected": ep[p], "actual": ap[p]}
                )
    evidence = {
        "expected_components": len(expected),
        "actual_components": len(actual),
        "mismatch_count": len(mismatches),
        "mismatches": mismatches[:200],
    }
    if mismatches:
        return CheckResult(
            ref, "FAIL", f"{len(mismatches)} 处与 golden 意图不一致", auth, evidence
        )
    return CheckResult(ref, "PASS", f"{len(expected)} 个器件、{sum(len(v) for v in expected.values())} 个引脚逐脚一致", auth, evidence)


def _check_single_pin(snapshot: dict, intent: Intent) -> CheckResult:
    ref = "V-SINGLE-PIN-NET"
    auth = "humanloop 结构检查：非 NC 网络至少 2 个端点"
    pm = pin_map(snapshot)
    if not pm:
        return CheckResult(ref, "BLOCKED", "快照没有器件", auth, {})
    nets = net_index(pm)
    allowed = set(intent.allowed_single_pin_nets)
    singles = [
        {"net": n, "endpoints": [f"{r}.{p}" for r, p in eps]}
        for n, eps in sorted(nets.items())
        if len(eps) == 1 and n not in allowed
    ]
    evidence = {"nets": len(nets), "single_pin": singles, "allowed_single_pin_nets": sorted(allowed)}
    if singles:
        return CheckResult(ref, "FAIL", f"{len(singles)} 个网络只有 1 个引脚", auth, evidence)
    return CheckResult(ref, "PASS", f"{len(nets)} 个网络均至少 2 个引脚", auth, evidence)


def _check_text_layout(snapshot: dict) -> CheckResult:
    ref = "V-TEXT-LAYOUT"
    auth = "humanloop 版式检查：渲染 SVG 文字框估算（需看图复核）"
    texts = snapshot.get("texts") or []
    if not texts:
        return CheckResult(ref, "BLOCKED", "没有渲染文字证据，无法评审版式", auth, {"texts": 0})
    issues = text_layout_issues(snapshot)
    overlaps = [i for i in issues if i.rule == "C-TEXT-OVERLAP"]
    outside = [i for i in issues if i.rule == "C-TEXT-OUTSIDE"]
    evidence = {
        "texts": len(texts),
        "overlap_candidates": len(overlaps),
        "outside_frame": len(outside),
        "method": "estimated_text_bbox",
        "samples": [i.to_dict() for i in issues[:12]],
    }
    if issues:
        return CheckResult(
            ref, "FAIL", f"版式：{len(overlaps)} 处文字碰撞候选，{len(outside)} 处越出图框", auth, evidence
        )
    return CheckResult(ref, "PASS", f"{len(texts)} 段文字无碰撞候选且都在图框内", auth, evidence)


def _check_ampacity(snapshot: dict, intent: Intent) -> CheckResult | None:
    if not intent.ampacity:
        return None
    ref = "V-AMPACITY"
    auth = "humanloop 计算：IPC-2221 走线宽度估算（非签核）"
    nets = net_index(pin_map(snapshot))
    rows: list[dict] = []
    status = "PASS"
    for item in intent.ampacity:
        row = dict(item)
        try:
            req = required_width_mm(item["current_a"], item["max_temp_rise_c"], item["copper_oz"], item["layer"])
        except ValueError as exc:
            row.update({"status": "BLOCKED", "reason": str(exc)})
            rows.append(row)
            status = "FAIL" if status == "FAIL" else "BLOCKED"
            continue
        row["required_width_mm"] = round(req, 4)
        row["formula"] = "IPC-2221: A[mil^2]=(I/(k*dT^0.44))^(1/0.725); W=A/(oz*1.378)"
        if item["net"] not in nets:
            row["status"] = "BLOCKED"
            row["reason"] = f"快照中不存在网络 {item['net']}"
            rows.append(row)
            status = "FAIL" if status == "FAIL" else "BLOCKED"
            continue
        actual = item.get("actual_width_mm")
        if actual is None:
            row["status"] = "BLOCKED"
            row["reason"] = "未声明实际走线宽度（actual_width_mm）"
            rows.append(row)
            status = "FAIL" if status == "FAIL" else "BLOCKED"
            continue
        row["actual_width_mm"] = actual
        if actual < req:
            row["status"] = "FAIL"
            row["reason"] = f"实际 {actual}mm < 需求 {req:.3f}mm"
            status = "FAIL"
        elif actual < req * 1.2:
            row["status"] = "WARN"
            row["reason"] = f"实际 {actual}mm 余量不足 20%（需求 {req:.3f}mm）"
            if status == "PASS":
                status = "WARN"
        else:
            row["status"] = "PASS"
            row["reason"] = f"实际 {actual}mm >= 需求 {req:.3f}mm（含余量）"
        rows.append(row)
    summary = "; ".join(f"{r['net']}: {r['status']}" for r in rows)
    return CheckResult(ref, status, summary, auth, {"rows": rows})


def _check_native(snapshot: dict, kind: str) -> CheckResult:
    ref = "V-ERC-NATIVE" if kind == "erc" else "V-DRC-NATIVE"
    label = "原生 ERC" if kind == "erc" else "原生 PCB DRC"
    auth = "嘉立创 EDA 原生检查回执（本流程只转录与门禁，不重新解释规则）"
    native = (snapshot.get("native") or {}).get(kind)
    if not isinstance(native, dict) or "errors" not in native:
        return CheckResult(ref, "BLOCKED", f"缺少{label}回执", auth, {"native": native})
    errors = int(native.get("errors", 0))
    warnings = int(native.get("warnings", 0))
    evidence = {
        "errors": errors,
        "warnings": warnings,
        "source": native.get("source", "eda"),
        "detail": native.get("detail", ""),
    }
    if errors > 0:
        return CheckResult(ref, "FAIL", f"{label}: {errors} error / {warnings} warning", auth, evidence)
    if warnings > 0:
        return CheckResult(ref, "WARN", f"{label}: 0 error / {warnings} warning（警告需解释）", auth, evidence)
    return CheckResult(ref, "PASS", f"{label}: 0 error / 0 warning", auth, evidence)


def verify(snapshot: dict, intent: Intent) -> list[CheckResult]:
    """运行全部适用检查，按固定顺序返回。"""
    results: list[CheckResult] = [
        _check_intent_netlist(snapshot, intent),
        _check_single_pin(snapshot, intent),
        _check_text_layout(snapshot),
    ]
    amp = _check_ampacity(snapshot, intent)
    if amp is not None:
        results.append(amp)
    results.append(_check_native(snapshot, "erc"))
    results.append(_check_native(snapshot, "drc"))
    produced = {r.check for r in results}
    for req in intent.required_checks:
        if req not in produced:
            results.append(
                CheckResult(req, "BLOCKED", "意图要求了未知检查项，验证器没有产出该证据", "humanloop verifier", {})
            )
    return results


def gate(checks: list[CheckResult], intent: Intent) -> dict:
    """按 intent.verification.required 判断是否可封存。"""
    by_id = {c.check: c for c in checks}
    required_rows: list[dict] = []
    for cid in intent.required_checks:
        c = by_id.get(cid)
        if c is None:
            required_rows.append({"check": cid, "status": "BLOCKED", "reason": "required check not produced"})
        else:
            required_rows.append({"check": cid, "status": c.status, "summary": c.summary})
    failed = [r for r in required_rows if r["status"] == "FAIL"]
    blocked = [r for r in required_rows if r["status"] == "BLOCKED"]
    ok = not failed and not blocked
    return {
        "freeze_ready": ok,
        "required": required_rows,
        "failed": [r["check"] for r in failed],
        "blocked": [r["check"] for r in blocked],
    }
