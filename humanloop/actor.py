"""动作层：小批量、事务化的局部编辑（不整板重画、不猜着改）。

v0.1 的离线动作作用于 canonical 快照：
  - set_pin_net(ref, pin, net)  把某个引脚改接到目标网络（net=None 表示断开）
  - move_text(index, x, y)      移动一个文字标签的锚点

真实 EDA 的写入适配器见 eda.py（v0.1 未启用写回，写入仍走官方 CLI/API 事务）。
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

from .model import Issue, pin_map
from .observer import bbox_overlap, text_bbox


class ActorError(RuntimeError):
    pass


@dataclass
class Edit:
    op: str
    args: dict
    reason: str
    issue_keys: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"op": self.op, "args": self.args, "reason": self.reason, "issue_keys": list(self.issue_keys)}


def apply_edits(snapshot: dict, edits: list[Edit]) -> dict:
    """把编辑应用到快照副本；任何目标不存在都直接抛错（事务失败）。"""
    new = copy.deepcopy(snapshot)
    for e in edits:
        if e.op == "set_pin_net":
            ref, pin = str(e.args["ref"]), str(e.args["pin"])
            comp = new.get("components", {}).get(ref)
            if comp is None or pin not in comp.get("pins", {}):
                raise ActorError(f"set_pin_net 目标不存在: {ref}.{pin}")
            comp["pins"][pin]["net"] = e.args.get("net") or None
        elif e.op == "move_text":
            idx = int(e.args["index"])
            texts = new.get("texts", [])
            if idx < 0 or idx >= len(texts):
                raise ActorError(f"move_text 索引越界: {idx}")
            texts[idx]["x"] = float(e.args["x"])
            texts[idx]["y"] = float(e.args["y"])
        else:
            raise ActorError(f"未知编辑操作: {e.op}")
    new["revision"] = f"{snapshot.get('revision', 'r')}+edit"
    return new


def plan_repairs(issues: list[Issue], checks: list[dict] | list, snapshot: dict, intent) -> tuple[list[Edit], list[dict]]:
    """根据问题与意图差异，给出本轮最小修复动作。

    - 与 golden 不一致的引脚：改回 golden 网络（意图本身对不对需要人审）
    - 文字碰撞候选：把后一个标签沿页面向下/向上挪到不碰撞且框内的位置
    - 文字越框：夹回页面内
    - 其他（缺器件、多器件、缺引脚、未知网络等）：不自动改，列为 unresolved
    """
    edits: list[Edit] = []
    unresolved: list[dict] = []
    seen_pins: set[tuple[str, str]] = set()

    expected = intent.golden_pin_map()
    actual = pin_map(snapshot)
    for r in sorted(set(expected) - set(actual)):
        unresolved.append({"kind": "missing_component", "detail": f"意图有 {r}，快照没有；需要重新放置/导入", "ref": r})
    for r in sorted(set(actual) - set(expected)):
        unresolved.append({"kind": "extra_component", "detail": f"快照有 {r}，意图未声明；需人工决定保留或删除", "ref": r})
    for r in sorted(set(expected) & set(actual)):
        ep, ap = expected[r], actual[r]
        for p in sorted(set(ep) - set(ap)):
            unresolved.append({"kind": "missing_pin", "detail": f"{r}.{p} 在快照中不存在", "ref": r, "pin": p})
        for p in sorted(set(ap) - set(ep)):
            unresolved.append({"kind": "extra_pin", "detail": f"{r}.{p} 未在意图声明", "ref": r, "pin": p})
        for p in sorted(set(ep) & set(ap)):
            if ep[p] != ap[p]:
                key = (r, p)
                if key in seen_pins:
                    continue
                seen_pins.add(key)
                edits.append(
                    Edit(
                        op="set_pin_net",
                        args={"ref": r, "pin": p, "net": ep[p]},
                        reason=f"{r}.{p} 目标 {ep[p]!r}，原为 {ap[p]!r}（与 golden 意图不一致）",
                        issue_keys=[f"V-INTENT-NETLIST|{r}.{p}"],
                    )
                )

    texts = snapshot.get("texts") or []
    pages = snapshot.get("pages") or {}
    planned: dict[int, tuple[float, float]] = {i: (float(t["x"]), float(t["y"])) for i, t in enumerate(texts)}

    def current_box(i: int):
        t = dict(texts[i])
        x, y = planned[i]
        t["x"], t["y"] = x, y
        return text_bbox(t)

    def clamp_into_page(i: int) -> None:
        page = str(texts[i].get("page", ""))
        meta = pages.get(page) or {}
        bbox = meta.get("bbox") if isinstance(meta, dict) else None
        if not bbox or len(bbox) != 4:
            return
        x0, y0, x1, y1 = (float(v) for v in bbox)
        box = current_box(i)
        dx = 0.0
        dy = 0.0
        if box[0] < x0 + 1:
            dx = (x0 + 1) - box[0]
        elif box[2] > x1 - 1:
            dx = (x1 - 1) - box[2]
        if box[1] < y0 + 1:
            dy = (y0 + 1) - box[1]
        elif box[3] > y1 - 1:
            dy = (y1 - 1) - box[3]
        if dx or dy:
            x, y = planned[i]
            planned[i] = (x + dx, y + dy)
            edits.append(
                Edit(
                    op="move_text",
                    args={"index": i, "x": planned[i][0], "y": planned[i][1]},
                    reason=f"文字「{texts[i].get('text')}」越出图框，夹回页面内",
                    issue_keys=[f"C-TEXT-OUTSIDE|{page}"],
                )
            )

    # 越框文字先夹回页面
    for issue in issues:
        if issue.rule == "C-TEXT-OUTSIDE":
            idx = issue.evidence.get("text_index")
            if isinstance(idx, int) and 0 <= idx < len(texts):
                clamp_into_page(idx)

    # 碰撞候选：移动后一个标签，寻找页内不碰撞的位置
    for issue in issues:
        if issue.rule != "C-TEXT-OVERLAP":
            continue
        ib = issue.evidence.get("text_index_b")
        ia = issue.evidence.get("text_index_a")
        if not (isinstance(ia, int) and isinstance(ib, int)) or not (0 <= ia < len(texts) and 0 <= ib < len(texts)):
            continue
        page = str(texts[ib].get("page", ""))
        meta = pages.get(page) or {}
        bbox = meta.get("bbox") if isinstance(meta, dict) else None
        box_a = current_box(ia)
        box_b = current_box(ib)
        if not bbox_overlap(box_a, box_b):
            continue  # 前面的移动已经解决了
        fs = float(texts[ib].get("font_size") or 10.0)
        x_b, y_b = planned[ib]
        placed = False
        # 优先向下让位，其次向上；每步 1.2 行高
        for direction in (1.0, -1.0):
            for step in range(1, 40):
                cand_y = y_b + direction * step * fs * 1.2
                t = dict(texts[ib])
                t["x"], t["y"] = x_b, cand_y
                cand_box = text_bbox(t)
                if bbox and len(bbox) == 4:
                    if cand_box[0] < bbox[0] + 1 or cand_box[2] > bbox[2] - 1 or cand_box[1] < bbox[1] + 1 or cand_box[3] > bbox[3] - 1:
                        break
                ok = True
                for j in range(len(texts)):
                    if j == ib:
                        continue
                    if str(texts[j].get("page", "")) != page:
                        continue
                    if bbox_overlap(cand_box, current_box(j)):
                        ok = False
                        break
                if ok:
                    planned[ib] = (x_b, cand_y)
                    edits.append(
                        Edit(
                            op="move_text",
                            args={"index": ib, "x": x_b, "y": cand_y},
                            reason=f"文字「{texts[ib].get('text')}」与「{texts[ia].get('text')}」重叠，下移/上移到空位",
                            issue_keys=[f"C-TEXT-OVERLAP|{page}"],
                        )
                    )
                    placed = True
                    break
            if placed:
                break
        if not placed:
            unresolved.append(
                {
                    "kind": "text_collision",
                    "detail": f"{page} 上「{texts[ia].get('text')}」与「{texts[ib].get('text')}」找不到自动空位，需要人工排版",
                }
            )

    return edits, unresolved
