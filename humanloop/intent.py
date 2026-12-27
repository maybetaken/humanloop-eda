"""设计意图（intent）规格：需求、golden 引脚表、约束、验证计划。

意图是单一事实源。评审和修复都以它为准；intent 自己也可能错，所以它必须和
datasheet / 需求一起被人审阅，脚本不认证意图本身的电路正确性。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .model import INTENT_SCHEMA


class IntentError(ValueError):
    pass


@dataclass
class Requirement:
    id: str
    text: str
    acceptance: str = ""
    source: str = ""


@dataclass
class Intent:
    project: str
    title: str
    requirements: list[Requirement] = field(default_factory=list)
    components: dict[str, dict[str, str | None]] = field(default_factory=dict)
    ampacity: list[dict] = field(default_factory=list)
    required_checks: list[str] = field(default_factory=list)
    allowed_single_pin_nets: list[str] = field(default_factory=list)
    raw: dict = field(default_factory=dict)

    def golden_pin_map(self) -> dict[str, dict[str, str | None]]:
        return {ref: dict(pins) for ref, pins in self.components.items()}


def _normalize_net(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    if s == "" or s.upper() in ("NC", "N/C", "NO_CONNECT"):
        return None
    return s


def load_intent(path: str | Path) -> Intent:
    p = Path(path)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise IntentError(f"无法读取 intent {p}: {exc}") from exc
    return parse_intent(data)


def parse_intent(data: dict) -> Intent:
    if data.get("schema") != INTENT_SCHEMA:
        raise IntentError(f"intent.schema 必须是 {INTENT_SCHEMA}")
    project = str(data.get("project") or "").strip()
    if not project:
        raise IntentError("intent.project 不能为空")
    reqs: list[Requirement] = []
    seen_req: set[str] = set()
    for i, r in enumerate(data.get("requirements", []) or []):
        rid = str(r.get("id") or f"R{i + 1}")
        if rid in seen_req:
            raise IntentError(f"需求编号重复: {rid}")
        seen_req.add(rid)
        reqs.append(
            Requirement(
                id=rid,
                text=str(r.get("text", "")),
                acceptance=str(r.get("acceptance", "")),
                source=str(r.get("source", "")),
            )
        )
    comps: dict[str, dict[str, str | None]] = {}
    for i, c in enumerate(data.get("components", []) or []):
        ref = str(c.get("ref") or "").strip()
        if not ref:
            raise IntentError(f"第 {i} 个器件缺少 ref")
        if ref in comps:
            raise IntentError(f"器件位号重复: {ref}")
        pins = {}
        for pin, net in (c.get("pins") or {}).items():
            pins[str(pin)] = _normalize_net(net)
        if not pins:
            raise IntentError(f"{ref} 没有任何引脚")
        comps[ref] = pins
    if not comps:
        raise IntentError("intent.components 不能为空")
    constraints = data.get("constraints") or {}
    verification = data.get("verification") or {}
    amp = []
    for item in constraints.get("ampacity", []) or []:
        amp.append(
            {
                "net": str(item["net"]),
                "current_a": float(item["current_a"]),
                "copper_oz": float(item.get("copper_oz", 1.0)),
                "max_temp_rise_c": float(item.get("max_temp_rise_c", 10.0)),
                "actual_width_mm": (
                    float(item["actual_width_mm"]) if item.get("actual_width_mm") is not None else None
                ),
                "layer": str(item.get("layer", "external")),
            }
        )
    return Intent(
        project=project,
        title=str(data.get("title", project)),
        requirements=reqs,
        components=comps,
        ampacity=amp,
        required_checks=[str(x) for x in verification.get("required", []) or []],
        allowed_single_pin_nets=[str(x) for x in constraints.get("allowed_single_pin_nets", []) or []],
        raw=data,
    )
