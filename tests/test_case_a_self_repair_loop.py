"""案例 A：从带缺陷设计出发，看→评审→修复→验证→封存（离线闭环）。

运行：
    python3 -m unittest tests.test_case_a_self_repair_loop -v
预期：全部通过；报告 verdict=FROZEN，2 轮收敛。
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from humanloop.loop import run_loop
from humanloop.verifier import verify

from tests.helpers import broken_snapshot, clean_snapshot, example_intent, intent_with


class CaseASelfRepairLoop(unittest.TestCase):
    def test_loop_repairs_injected_defects_and_freezes(self):
        intent = example_intent()
        snap = broken_snapshot()
        with tempfile.TemporaryDirectory() as td:
            report = run_loop(snap, intent, out_dir=td, max_iters=5)
            out = Path(td)
            self.assertEqual(report["verdict"], "FROZEN")
            self.assertEqual(len(report["iterations"]), 2)

            first, second = report["iterations"]
            self.assertEqual(first["critique"]["blocking"], 4)
            self.assertEqual(first["critique"]["by_severity"].get("error"), 3)
            self.assertEqual(first["critique"]["by_severity"].get("warn"), 1)
            self.assertEqual(first["checks"]["V-INTENT-NETLIST"], "FAIL")
            self.assertEqual(first["checks"]["V-SINGLE-PIN-NET"], "FAIL")
            self.assertEqual(first["checks"]["V-TEXT-LAYOUT"], "FAIL")
            self.assertEqual(first["verdict"], "REPAIRED")
            self.assertEqual(first["applied_edits"], 6)

            self.assertEqual(second["critique"]["blocking"], 0)
            for cid in intent.required_checks:
                self.assertEqual(second["checks"][cid], "PASS", cid)
            self.assertEqual(second["verdict"], "FROZEN")

            final = json.loads((out / "final_snapshot.json").read_text(encoding="utf-8"))
            for ref, pins in intent.golden_pin_map().items():
                for pin, net in pins.items():
                    self.assertEqual(final["components"][ref]["pins"][pin]["net"], net, f"{ref}.{pin}")

            # 证据链完整落盘
            for rel in ("intent.json", "run.json", "summary.md", "iter-01/actions.json",
                        "iter-01/critique.json", "iter-01/verify.json", "iter-02/verify.json"):
                self.assertTrue((out / rel).exists(), rel)
            disk = json.loads((out / "run.json").read_text(encoding="utf-8"))
            self.assertEqual(disk["verdict"], "FROZEN")
            self.assertEqual(disk["final_snapshot_sha256"], report["final_snapshot_sha256"])
            text = (out / "summary.md").read_text(encoding="utf-8")
            self.assertIn("FROZEN", text)

    def test_required_native_erc_missing_blocks_instead_of_freezing(self):
        intent = example_intent()
        raw = json.loads(json.dumps(intent.raw))
        raw["verification"]["required"] = list(intent.required_checks) + ["V-ERC-NATIVE"]
        from humanloop.intent import parse_intent

        strict = parse_intent(raw)
        snap = clean_snapshot(intent)  # 结构与版式都干净，但没有原生 ERC 回执
        with tempfile.TemporaryDirectory() as td:
            report = run_loop(snap, strict, out_dir=td, max_iters=3)
        self.assertNotEqual(report["verdict"], "FROZEN")
        self.assertEqual(report["verdict"], "STALLED")  # 没有可自动补的证据 → 停手交给人
        last = report["iterations"][-1]
        self.assertEqual(last["checks"]["V-ERC-NATIVE"], "BLOCKED")
        self.assertIn("V-ERC-NATIVE", last["gate"]["blocked"])

    def test_native_erc_error_prevents_freeze(self):
        intent = example_intent()
        raw = json.loads(json.dumps(intent.raw))
        raw["verification"]["required"] = list(intent.required_checks) + ["V-ERC-NATIVE"]
        from humanloop.intent import parse_intent

        strict = parse_intent(raw)
        snap = clean_snapshot(intent)
        snap["native"]["erc"] = {"errors": 2, "warnings": 0, "source": "eda.sch_Drc.check"}
        checks = {c.check: c for c in verify(snap, strict)}
        self.assertEqual(checks["V-ERC-NATIVE"].status, "FAIL")
        report = run_loop(snap, strict, max_iters=2)
        self.assertNotEqual(report["verdict"], "FROZEN")
        self.assertEqual(report["iterations"][-1]["checks"]["V-ERC-NATIVE"], "FAIL")

    def test_resume_from_repaired_snapshot_is_idempotent(self):
        intent = example_intent()
        _report = run_loop(broken_snapshot(), intent, max_iters=3)
        fixed = _report["final_snapshot"]
        again = run_loop(fixed, intent, max_iters=3)
        self.assertEqual(again["verdict"], "FROZEN")
        self.assertEqual(len(again["iterations"]), 1)  # 已干净：一轮直接封存
        self.assertEqual(again["iterations"][0]["applied_edits"] if "applied_edits" in again["iterations"][0] else 0, 0)


if __name__ == "__main__":
    unittest.main()
