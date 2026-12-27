"""五拍循环控制器：看(Observe) → 想(Plan) → 画(Act) → 查(Verify) → 磨(Repair/Polish)。

每一轮都留下：快照、评审问题、验证矩阵、动作与结果。封存(FROZEN)只表示
"声明的检查全部通过、无阻断问题"，不等于电路一定正确或可量产。
"""
from __future__ import annotations

import json
from pathlib import Path

from .actor import apply_edits, plan_repairs
from .critic import critique
from .intent import Intent
from .model import canonical_json, normalize_snapshot, sha256_json
from .verifier import gate, verify

RUN_SCHEMA = "humanloop.run.v1"


def _check_map(checks: list) -> dict:
    return {c.check: c.status for c in checks}


def run_loop(snapshot: dict, intent: Intent, out_dir: str | Path | None = None, max_iters: int = 6) -> dict:
    """跑完整闭环，返回报告 dict；若给了 out_dir 则把证据落盘。"""
    if max_iters < 1:
        raise ValueError("max_iters 必须 >= 1")
    snap = normalize_snapshot(snapshot)
    snap.setdefault("revision", "r0")
    out = Path(out_dir) if out_dir else None
    if out is not None:
        out.mkdir(parents=True, exist_ok=True)
        (out / "intent.json").write_text(canonical_json(intent.raw), encoding="utf-8")

    history: list[dict] = []
    final_verdict = "OPEN"
    unresolved: list[dict] = []
    for k in range(1, max_iters + 1):
        it_dir = out / f"iter-{k:02d}" if out else None
        if it_dir is not None:
            it_dir.mkdir(parents=True, exist_ok=True)
            (it_dir / "snapshot.json").write_text(canonical_json(snap), encoding="utf-8")

        issues, cstats = critique(snap)
        checks = verify(snap, intent)
        g = gate(checks, intent)
        blocking = [i for i in issues if i.blocking]
        frozen = bool(g["freeze_ready"] and not blocking)

        if it_dir is not None:
            (it_dir / "critique.json").write_text(
                canonical_json({"issues": [i.to_dict() for i in issues], "stats": cstats}), encoding="utf-8"
            )
            (it_dir / "verify.json").write_text(
                canonical_json({"checks": [c.to_dict() for c in checks], "gate": g}), encoding="utf-8"
            )

        record = {
            "iteration": k,
            "revision": snap.get("revision"),
            "snapshot_sha256": sha256_json(snap),
            "critique": cstats,
            "checks": _check_map(checks),
            "gate": g,
            "blocking_issue_keys": sorted(i.key for i in blocking),
        }

        if frozen:
            final_verdict = "FROZEN"
            record["verdict"] = "FROZEN"
            history.append(record)
            break
        if k == max_iters:
            final_verdict = "OPEN"
            record["verdict"] = "OPEN (达到最大轮数仍有未通过项)"
            history.append(record)
            break

        edits, unresolved = plan_repairs(issues, checks, snap, intent)
        if it_dir is not None:
            (it_dir / "actions.json").write_text(
                canonical_json({"edits": [e.to_dict() for e in edits], "unresolved": unresolved}),
                encoding="utf-8",
            )
        if not edits:
            final_verdict = "STALLED"
            record["verdict"] = "STALLED (没有可自动执行的动作，交给人)"
            record["unresolved"] = unresolved
            history.append(record)
            break

        new_snap = apply_edits(snap, edits)
        new_snap["revision"] = f"{snap.get('revision')}+e{k}"
        record["verdict"] = "REPAIRED"
        record["applied_edits"] = len(edits)
        record["unresolved"] = unresolved
        history.append(record)
        snap = normalize_snapshot(new_snap)

    report = {
        "schema": RUN_SCHEMA,
        "project": intent.project,
        "title": intent.title,
        "verdict": final_verdict,
        "final_revision": snap.get("revision"),
        "final_snapshot_sha256": sha256_json(snap),
        "iterations": history,
        "unresolved": unresolved,
        "final_snapshot": snap,
        "hashes": {
            "intent": sha256_json(intent.raw),
            "input_snapshot": sha256_json(normalize_snapshot(snapshot)),
            "final_snapshot": sha256_json(snap),
        },
        "limits": [
            "PASS 仅覆盖声明范围内的检查；不证明电路功能、SI/PI/EMC、热或量产签核。",
            "版式检查基于估算文字框，需对渲染图复核。",
            "原生 ERC/DRC 结论属于嘉立创 EDA，本流程只转录与做门禁。",
        ],
    }

    if out is not None:
        (out / "final_snapshot.json").write_text(canonical_json(snap), encoding="utf-8")
        report_for_disk = {k: v for k, v in report.items() if k != "final_snapshot"}
        (out / "run.json").write_text(canonical_json(report_for_disk), encoding="utf-8")
        (out / "summary.md").write_text(render_summary(report, intent), encoding="utf-8")
    return report


def render_summary(report: dict, intent: Intent) -> str:
    lines = [
        f"# HumanLoop 运行报告 — {intent.title}",
        "",
        f"- 工程：`{report['project']}`",
        f"- 结论：**{report['verdict']}**",
        f"- 最终版次：`{report['final_revision']}`",
        f"- 意图哈希：`{report['hashes']['intent'][:16]}…` · 最终快照哈希：`{report['hashes']['final_snapshot'][:16]}…`",
        "",
        "| 轮 | 版次 | 阻断问题 | 验证矩阵 | 动作 | 判定 |",
        "|---|---|---:|---|---:|---|",
    ]
    for r in report["iterations"]:
        checks = " ".join(f"{k.replace('V-', '')}:{v}" for k, v in r["checks"].items())
        action = f"{r.get('applied_edits', 0)} 处" if r.get("applied_edits") else "—"
        lines.append(
            f"| {r['iteration']} | `{r['revision']}` | {r['critique']['blocking']} | {checks} | {action} | {r['verdict']} |"
        )
    lines += ["", "## 边界", ""]
    lines += [f"- {x}" for x in report["limits"]]
    if report["unresolved"]:
        lines += ["", "## 未自动处理（需要人）", ""]
        for u in report["unresolved"]:
            lines.append(f"- `{u.get('kind')}` {u.get('detail')}")
    lines.append("")
    return "\n".join(lines)
