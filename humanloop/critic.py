"""评审层：确定性的评审规则（"新眼睛"里的可程序化部分）。

每条规则都从快照实测值出发，产出带位置和证据的 Issue。文字包围盒是估算，
所以版式类问题标为 warn 并写明 method="estimated_text_bbox"，需渲染图复核。
"""
from __future__ import annotations

from .model import Issue, net_index, pin_map
from .observer import bbox_overlap, overlap_ratio, text_bbox

# 两个文字框交集/小框面积 >= 该阈值时，列为"碰撞候选"
TEXT_OVERLAP_RATIO_MIN = 0.25


def text_layout_issues(snapshot: dict) -> list[Issue]:
    """检查文字碰撞候选与越出图框。返回 Issue 列表。"""
    issues: list[Issue] = []
    texts = snapshot.get("texts") or []
    pages = snapshot.get("pages") or {}
    for page, meta in pages.items():
        bbox = meta.get("bbox") if isinstance(meta, dict) else None
        if not bbox or len(bbox) != 4:
            continue
        x0, y0, x1, y1 = (float(v) for v in bbox)
        for idx, t in enumerate(texts):
            if str(t.get("page", "")) != str(page):
                continue
            tb = text_bbox(t)
            if tb[0] < x0 - 1 or tb[1] < y0 - 1 or tb[2] > x1 + 1 or tb[3] > y1 + 1:
                issues.append(
                    Issue(
                        rule="C-TEXT-OUTSIDE",
                        severity="error",
                        message=f"文字「{t.get('text')}」越出图框",
                        page=str(page),
                        evidence={
                            "text_index": idx,
                            "text": t.get("text"),
                            "bbox": [round(v, 2) for v in tb],
                            "page_bbox": [x0, y0, x1, y1],
                            "method": "estimated_text_bbox",
                        },
                    )
                )
    by_page: dict[str, list[int]] = {}
    for idx, t in enumerate(texts):
        by_page.setdefault(str(t.get("page", "")), []).append(idx)
    for page, idxs in by_page.items():
        boxes = {i: text_bbox(texts[i]) for i in idxs}
        for a_pos in range(len(idxs)):
            ia = idxs[a_pos]
            for b_pos in range(a_pos + 1, len(idxs)):
                ib = idxs[b_pos]
                if bbox_overlap(boxes[ia], boxes[ib]) <= 0:
                    continue
                ratio = overlap_ratio(boxes[ia], boxes[ib])
                if ratio < TEXT_OVERLAP_RATIO_MIN:
                    continue
                ta, tb_ = texts[ia], texts[ib]
                issues.append(
                    Issue(
                        rule="C-TEXT-OVERLAP",
                        severity="warn",
                        message=(
                            f"文字「{ta.get('text')}」与「{tb_.get('text')}」重叠"
                            f"（占较小框 {ratio:.0%}，估算）"
                        ),
                        page=str(page),
                        evidence={
                            "text_index_a": ia,
                            "text_index_b": ib,
                            "text_a": ta.get("text"),
                            "text_b": tb_.get("text"),
                            "text_a_xy": [round(float(ta.get("x", 0)), 2), round(float(ta.get("y", 0)), 2)],
                            "text_b_xy": [round(float(tb_.get("x", 0)), 2), round(float(tb_.get("y", 0)), 2)],
                            "overlap_ratio": round(ratio, 3),
                            "method": "estimated_text_bbox",
                        },
                    )
                )
    return issues


def critique(snapshot: dict) -> tuple[list[Issue], dict]:
    """对快照做一轮评审，返回 (issues, stats)。"""
    issues: list[Issue] = []

    for ref in snapshot.get("duplicates") or []:
        issues.append(
            Issue(
                rule="C-DUP-REF",
                severity="error",
                message=f"位号 {ref} 重复出现",
                ref=str(ref),
                evidence={"duplicates": list(snapshot.get("duplicates") or [])},
            )
        )

    pm = pin_map(snapshot)
    nets = net_index(pm)
    for net, endpoints in sorted(nets.items()):
        if len(endpoints) == 1:
            ref, pin = endpoints[0]
            issues.append(
                Issue(
                    rule="C-SINGLE-PIN-NET",
                    severity="error",
                    message=f"网络 {net} 只有 1 个引脚（{ref}.{pin}），悬空或漏连",
                    ref=ref,
                    pin=pin,
                    evidence={"net": net, "endpoints": [f"{r}.{p}" for r, p in endpoints]},
                )
            )

    texts = snapshot.get("texts") or []
    if texts:
        issues.extend(text_layout_issues(snapshot))
    else:
        issues.append(
            Issue(
                rule="C-NO-VISUAL-EVIDENCE",
                severity="info",
                message="没有渲染文字证据，本轮未做版式评审",
                evidence={"texts": 0},
            )
        )

    stats = {
        "issues_total": len(issues),
        "blocking": sum(1 for i in issues if i.blocking),
        "by_rule": _count_by(issues, "rule"),
        "by_severity": _count_by(issues, "severity"),
        "components": len(pm),
        "pins": sum(len(p) for p in pm.values()),
        "nets": len(nets),
        "texts": len(texts),
    }
    return issues, stats


def _count_by(issues: list[Issue], attr: str) -> dict:
    out: dict[str, int] = {}
    for i in issues:
        k = str(getattr(i, attr))
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items()))
