"""命令行入口：run / observe / critique / verify。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .critic import critique
from .intent import IntentError, load_intent
from .loop import run_loop
from .model import normalize_snapshot
from .verifier import gate, verify


def _load_snapshot(path: str) -> dict:
    return normalize_snapshot(json.loads(Path(path).read_text(encoding="utf-8")))


def cmd_run(args) -> int:
    intent = load_intent(args.intent)
    snap = _load_snapshot(args.snapshot)
    report = run_loop(snap, intent, out_dir=args.out, max_iters=args.max_iters)
    print(f"verdict: {report['verdict']}  iterations: {len(report['iterations'])}  final: {report['final_revision']}")
    for r in report["iterations"]:
        checks = " ".join(f"{k}={v}" for k, v in r["checks"].items())
        print(f"  [{r['iteration']}] {r['revision']} blocking={r['critique']['blocking']} {checks} -> {r['verdict']}")
    if args.out:
        print(f"evidence: {Path(args.out).resolve()}")
    return 0 if report["verdict"] == "FROZEN" else 1


def cmd_observe(args) -> int:
    from .eda import EdaCliError, observe_project

    try:
        res = observe_project(
            args.project,
            args.out,
            render=not args.no_render,
            rasterize_limit=args.rasterize_limit,
        )
    except EdaCliError as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        return 2
    snap = res["snapshot"]
    issues, stats = critique(snap)
    print(json.dumps({"project": snap.get("project"), "components": stats["components"], "pins": stats["pins"], "nets": stats["nets"], "texts": stats["texts"], "pages": len(snap.get("pages", {})), "native": snap.get("native", {}), "issues": stats["by_rule"], "artifacts": res["artifacts"], "issues_file": str(Path(args.out) / "critique.json")}, ensure_ascii=False, indent=2))
    Path(args.out).mkdir(parents=True, exist_ok=True)
    (Path(args.out) / "critique.json").write_text(json.dumps({"issues": [i.to_dict() for i in issues], "stats": stats}, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


def cmd_critique(args) -> int:
    snap = _load_snapshot(args.snapshot)
    issues, stats = critique(snap)
    print(json.dumps({"stats": stats, "issues": [i.to_dict() for i in issues]}, ensure_ascii=False, indent=2))
    return 0


def cmd_verify(args) -> int:
    intent = load_intent(args.intent)
    snap = _load_snapshot(args.snapshot)
    checks = verify(snap, intent)
    g = gate(checks, intent)
    print(json.dumps({"gate": g, "checks": [c.to_dict() for c in checks]}, ensure_ascii=False, indent=2))
    return 0 if g["freeze_ready"] else 1


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="humanloop", description="HumanLoop-EDA：看→想→画→查→磨 的 PCB 设计闭环")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("run", help="在 canonical 快照上跑完整闭环并落盘证据")
    p.add_argument("--intent", required=True)
    p.add_argument("--snapshot", required=True)
    p.add_argument("--out", default=None)
    p.add_argument("--max-iters", type=int, default=6)
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("observe", help="用嘉立创 EDA 官方 CLI 打开工程副本，只读回读网表/SVG/原生检查")
    p.add_argument("--project", required=True, help=".eprj3 索引或工程目录")
    p.add_argument("--out", required=True)
    p.add_argument("--no-render", action="store_true", help="只导出 SVG，不栅格化 PNG")
    p.add_argument("--rasterize-limit", type=int, default=None, help="最多栅格化多少页（调试用）")
    p.set_defaults(func=cmd_observe)

    p = sub.add_parser("critique", help="对快照运行确定性评审规则")
    p.add_argument("--snapshot", required=True)
    p.set_defaults(func=cmd_critique)

    p = sub.add_parser("verify", help="对快照运行验证矩阵")
    p.add_argument("--intent", required=True)
    p.add_argument("--snapshot", required=True)
    p.set_defaults(func=cmd_verify)
    return ap


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    try:
        args = build_parser().parse_args(argv)
        return int(args.func(args))
    except IntentError as exc:
        print(f"intent error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
