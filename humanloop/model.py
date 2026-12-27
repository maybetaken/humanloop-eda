"""核心数据模型：问题、检查结果、快照归一化、哈希。仅标准库。"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

SEVERITIES = ("error", "warn", "info")
STATUSES = ("PASS", "WARN", "FAIL", "BLOCKED")

SNAPSHOT_SCHEMA = "humanloop.snapshot.v1"
INTENT_SCHEMA = "humanloop.intent.v1"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_json(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=False) + "\n"


@dataclass
class Issue:
    """一个可定位、可复查的问题。评审者必须给出证据，而不只是"看起来不好"。"""

    rule: str
    severity: str
    message: str
    ref: str = ""
    pin: str = ""
    page: str = ""
    evidence: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.severity not in SEVERITIES:
            raise ValueError(f"非法 severity: {self.severity}")

    @property
    def key(self) -> str:
        return "|".join((self.rule, self.ref, str(self.pin), self.page))

    @property
    def blocking(self) -> bool:
        return self.severity in ("error", "warn")

    def to_dict(self) -> dict:
        d = {
            "rule": self.rule,
            "severity": self.severity,
            "message": self.message,
        }
        if self.ref:
            d["ref"] = self.ref
        if self.pin:
            d["pin"] = str(self.pin)
        if self.page:
            d["page"] = self.page
        if self.evidence:
            d["evidence"] = self.evidence
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Issue":
        return cls(
            rule=d["rule"],
            severity=d["severity"],
            message=d.get("message", ""),
            ref=d.get("ref", ""),
            pin=str(d.get("pin", "")),
            page=d.get("page", ""),
            evidence=d.get("evidence", {}) or {},
        )


@dataclass
class CheckResult:
    """验证矩阵中的一项。authority 写清楚谁有资格下这个结论。"""

    check: str
    status: str
    summary: str
    authority: str
    evidence: dict = field(default_factory=dict)
    scope: str = "declared"

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise ValueError(f"非法 status: {self.status}")

    def to_dict(self) -> dict:
        return {
            "check": self.check,
            "status": self.status,
            "summary": self.summary,
            "authority": self.authority,
            "scope": self.scope,
            "evidence": self.evidence,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "CheckResult":
        return cls(
            check=d["check"],
            status=d["status"],
            summary=d.get("summary", ""),
            authority=d.get("authority", ""),
            evidence=d.get("evidence", {}) or {},
            scope=d.get("scope", "declared"),
        )


def _normalize_pin(value: Any) -> dict:
    """允许 {'1': 'NET'} 或 {'1': {'name': 'VCC', 'net': 'NET'}} 两种简写。"""
    if isinstance(value, dict):
        net = value.get("net")
        return {"name": str(value.get("name", "")), "net": net or None}
    return {"name": "", "net": value or None}


def normalize_snapshot(data: dict) -> dict:
    """把设计快照归一化成 canonical 结构（不修改入参）。"""
    snap = json.loads(json.dumps(data, ensure_ascii=False))  # deep copy
    snap.setdefault("schema", SNAPSHOT_SCHEMA)
    comps: dict[str, dict] = {}
    raw_comps = snap.get("components", {})
    duplicates: list[str] = list(snap.get("duplicates", []))
    if isinstance(raw_comps, dict):
        for ref, comp in raw_comps.items():
            pins = {str(p): _normalize_pin(v) for p, v in (comp.get("pins") or {}).items()}
            comps[str(ref)] = {
                "value": comp.get("value", ""),
                "pins": pins,
            }
    elif isinstance(raw_comps, list):  # 允许 EDA 式列表并保留重号信息
        for comp in raw_comps:
            ref = str(comp.get("ref"))
            if ref in comps:
                duplicates.append(ref)
                continue
            pins = {str(p): _normalize_pin(v) for p, v in (comp.get("pins") or {}).items()}
            comps[ref] = {"value": comp.get("value", ""), "pins": pins}
    else:
        raise ValueError("snapshot.components 必须是对象或数组")
    snap["components"] = comps
    if duplicates:
        snap["duplicates"] = sorted(set(duplicates))
    texts = []
    for i, t in enumerate(snap.get("texts", []) or []):
        item = {
            "page": str(t.get("page", "")),
            "text": str(t.get("text", "")),
            "x": float(t.get("x", 0.0)),
            "y": float(t.get("y", 0.0)),
            "font_size": float(t.get("font_size", 10.0)),
            "anchor": str(t.get("anchor", "start")),
            "rot": float(t.get("rot", 0.0)),
        }
        if "index" not in item:
            item["index"] = i
        texts.append(item)
    snap["texts"] = texts
    snap.setdefault("pages", {})
    snap.setdefault("native", {})
    return snap


def pin_map(snapshot: dict) -> dict[str, dict[str, str | None]]:
    """{ref: {pin: net}}，未连接统一为 None。"""
    return {
        ref: {str(p): (v or {}).get("net") or None for p, v in comp["pins"].items()}
        for ref, comp in snapshot["components"].items()
    }


def net_index(pinmap: dict[str, dict[str, str | None]]) -> dict[str, list[tuple[str, str]]]:
    nets: dict[str, list[tuple[str, str]]] = {}
    for ref, pins in pinmap.items():
        for pin, net in pins.items():
            if net:
                nets.setdefault(net, []).append((ref, pin))
    return nets


def snapshot_revision(snapshot: dict) -> str:
    return str(snapshot.get("revision", "unversioned"))
