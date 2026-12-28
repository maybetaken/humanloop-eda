"""真实 EDA 的 PCB 只读观察（官方 CLI，headless，打开工程副本）。

与 eda.py 的原理图观察互补：这里读取 PCB 图元（走线/过孔/填充/覆铜/板框）
与原生 PCB DRC，交给 pcb.py 做测量汇总与检查。原工程绝不被打开或修改。
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from .eda import (
    DEFAULT_TIMEOUT,
    EdaCliError,
    EdaSession,
    _open_doc_and_wait,
    _project_dir_and_index,
    _wait_project_ready,
    read_profile,
)
from .pcb import pcb_checks, summarize_pcb

_PCB_QUERIES = {
    "lines": "return await eda.pcb_PrimitiveLine.getAll();",
    "vias": "return await eda.pcb_PrimitiveVia.getAll();",
    "fills": "return await eda.pcb_PrimitiveFill.getAll();",
    "pours": "return await eda.pcb_PrimitivePour.getAll();",
    "poured": "return await eda.pcb_PrimitivePoured.getAll();",
    "polylines": "return await eda.pcb_PrimitivePolyline.getAll();",
    "pads": "return await eda.pcb_PrimitivePad.getAll();",
    "nets": "return await eda.pcb_Net.getAllNetsName();",
    "drc": "const r = await eda.pcb_Drc.check(true, false, true); return Array.isArray(r) ? r : null;",
}


def observe_pcb(project_path: str | Path, workdir: str | Path, timeout: float = DEFAULT_TIMEOUT) -> dict:
    """把工程复制到 workdir/project_copy，打开副本 PCB 文档，返回 {state, summary, checks}。"""
    src_dir, src_index = _project_dir_and_index(project_path)
    work = Path(workdir).expanduser().resolve()
    work.mkdir(parents=True, exist_ok=True)
    copy_dir = work / "project_copy"
    if copy_dir.exists():
        shutil.rmtree(copy_dir)
    shutil.copytree(src_dir, copy_dir, ignore=shutil.ignore_patterns("*_backup", ".DS_Store"))
    copy_index = copy_dir / src_index.name
    if not copy_index.exists():
        cands = sorted(copy_dir.glob("*.eprj3"))
        if not cands:
            raise EdaCliError(f"副本中找不到 .eprj3 索引：{copy_dir}")
        copy_index = cands[0]
    profile = read_profile(copy_index)
    if not profile["pcbs"]:
        raise EdaCliError("工程没有 PCB 文档")

    session = EdaSession(default_timeout=timeout)
    state: dict = {}
    try:
        session.open(copy_index)
        _wait_project_ready(session)
        if not _open_doc_and_wait(session, profile["pcbs"][0]["uuid"]):
            raise EdaCliError("无法把 PCB 文档切为活动文档")
        for key, code in _PCB_QUERIES.items():
            state[key] = session.invoke(code, timeout=timeout)
    finally:
        session.close()

    # 板框图元（layer 11）单独抽出，便于后处理；原始 polylines 保留
    state["board_outline"] = [
        p for p in (state.get("polylines") or []) if p.get("layer") == 11
    ]
    summary = summarize_pcb(state)
    out = {"schema": "humanloop.pcb_observe.v1", "project": profile["name"], "pcb_title": profile["pcbs"][0]["title"], "state": state, "summary": summary}
    return out


def write_observation(obs: dict, out_dir: str | Path, power_specs: list[dict] | None = None) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "pcb_state.json").write_text(json.dumps(obs["state"], ensure_ascii=False), encoding="utf-8")
    (out / "pcb_summary.json").write_text(json.dumps(obs["summary"], ensure_ascii=False, indent=2), encoding="utf-8")
    checks = pcb_checks(obs["state"], obs["summary"], power_specs=power_specs)
    (out / "pcb_checks.json").write_text(
        json.dumps({"checks": [c.to_dict() for c in checks]}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {"checks": checks, "summary": obs["summary"]}
