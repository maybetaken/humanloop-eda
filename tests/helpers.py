"""测试夹具与公共工具。"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from humanloop.intent import Intent, load_intent, parse_intent
from humanloop.model import SNAPSHOT_SCHEMA, normalize_snapshot

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples" / "led_5v"


def example_intent() -> Intent:
    return load_intent(EX / "intent.json")


def broken_snapshot() -> dict:
    return normalize_snapshot(json.loads((EX / "broken_snapshot.json").read_text(encoding="utf-8")))


def clean_snapshot(intent: Intent) -> dict:
    comps = {}
    for ref, pins in intent.golden_pin_map().items():
        comps[ref] = {"value": "", "pins": {p: {"name": "", "net": n} for p, n in pins.items()}}
    snap = {
        "schema": SNAPSHOT_SCHEMA,
        "project": intent.project,
        "revision": "r1-clean",
        "components": comps,
        "pages": {"p1": {"bbox": [0, 0, 400, 300]}},
        "texts": [
            {"page": "p1", "text": "VCC_5V", "x": 100, "y": 100, "font_size": 10, "anchor": "start", "rot": 0},
            {"page": "p1", "text": "GND", "x": 200, "y": 100, "font_size": 10, "anchor": "start", "rot": 0},
        ],
        "native": {},
    }
    return normalize_snapshot(snap)


def intent_with(intent: Intent, **changes) -> Intent:
    raw = copy.deepcopy(intent.raw)
    raw.update(changes)
    return parse_intent(raw)
