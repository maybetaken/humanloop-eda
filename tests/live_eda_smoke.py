#!/usr/bin/env python3
"""真实 EDA 冒烟测试（手工运行，不属于自动单测；需要本机安装嘉立创EDA专业版 4.1.70+）。

用法：
    python3 tests/live_eda_smoke.py <工程.eprj3 或工程目录> <输出目录> [--no-render] [--limit N]

行为：
  - 把工程整目录复制到 <输出目录>/project_copy，用官方 CLI 以 headless half_offline 打开副本；
  - 回读网表、导出全部图页 SVG（可栅格化 PNG）、跑原生 ERC 与 PCB DRC；
  - 对快照运行评审规则并写出 observe_result.json；
  - 原工程不被打开、不被修改。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from humanloop.critic import critique  # noqa: E402
from humanloop.eda import EdaCliError, find_eda_cli, observe_project  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("out")
    ap.add_argument("--no-render", action="store_true")
    ap.add_argument("--limit", type=int, default=None)
    args = ap.parse_args()
    exe = find_eda_cli()
    if not exe:
        print("BLOCKED: 未找到嘉立创 EDA 官方 CLI", file=sys.stderr)
        return 2
    try:
        res = observe_project(args.project, args.out, render=not args.no_render, rasterize_limit=args.limit)
    except EdaCliError as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        return 2
    snap = res["snapshot"]
    issues, stats = critique(snap)
    out = Path(args.out)
    (out / "critique.json").write_text(
        json.dumps({"issues": [i.to_dict() for i in issues], "stats": stats}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    summary = {
        "cli": exe,
        "project": snap.get("project"),
        "components": stats["components"],
        "pins": stats["pins"],
        "nets": stats["nets"],
        "texts": stats["texts"],
        "pages": len(snap.get("pages", {})),
        "native": snap.get("native", {}),
        "issues": stats["by_rule"],
        "blocking": stats["blocking"],
        "artifacts": res["artifacts"],
    }
    (out / "observe_result.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
