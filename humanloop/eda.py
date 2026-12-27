"""嘉立创 EDA 专业版官方 CLI 适配器（v0.1：只读观察 + 原生检查回执）。

为什么走官方 CLI：
  - 4.1.70+ 桌面客户端自带 headless 会话，能打开 .eprj3 文件夹工程；
  - 我们只打开工程的**副本**，避免双向同步改动用户工程；
  - 回读网表、导出 SVG、跑原生 ERC/DRC 都经编辑器真实执行，不是离线猜格式。

实测版本：macOS 嘉立创EDA(专业版) V4.1.140，headless half_offline 模式。
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import time
from collections import Counter
from pathlib import Path

from .model import SNAPSHOT_SCHEMA, normalize_snapshot
from .observer import canonicalize_eda_netlist, rasterize_svg, read_svg_export

DEFAULT_TIMEOUT = 120.0


class EdaCliError(RuntimeError):
    pass


def find_eda_cli() -> str | None:
    env = os.environ.get("LCEDA_PRO_EXE") or os.environ.get("EASYEDA_PRO_EXE")
    if env and Path(env).exists():
        return env
    for name in ("lceda-pro", "easyeda-pro"):
        p = shutil.which(name)
        if p:
            return p
    for c in (
        "/Applications/嘉立创EDA(专业版).app/Contents/MacOS/LCEDA-Pro",
        "/Applications/EasyEDA Pro.app/Contents/MacOS/easyeda-pro",
    ):
        if Path(c).exists():
            return c
    return None


def _run_json(cmd: list[str], timeout: float, input_text: str | None = None) -> dict:
    try:
        proc = subprocess.run(
            cmd,
            input=None if input_text is None else input_text.encode("utf-8"),
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise EdaCliError(f"CLI 等待超时({timeout}s)：{' '.join(cmd[:3])} …；编辑器内调用可能仍在执行，先只读对账") from exc
    out = proc.stdout.decode("utf-8", errors="replace").strip()
    try:
        data = json.loads(out)
    except ValueError as exc:
        err = proc.stderr.decode("utf-8", errors="replace").strip()[:500]
        raise EdaCliError(f"CLI 输出不是 JSON（退出码 {proc.returncode}）：{out[:300]} {err}") from exc
    if not isinstance(data, dict) or data.get("ok") is not True:
        raise EdaCliError(f"CLI 返回失败：{json.dumps(data, ensure_ascii=False)[:600]}")
    return data


class EdaSession:
    """一个只读观察会话。用完必须 close()。"""

    def __init__(self, exe: str | None = None, default_timeout: float = DEFAULT_TIMEOUT):
        self.exe = exe or find_eda_cli()
        if not self.exe:
            raise EdaCliError("没有找到嘉立创 EDA 官方 CLI；设置 LCEDA_PRO_EXE 或安装专业版 4.1.70+")
        self.default_timeout = default_timeout
        self.session_id: str | None = None
        self.version: str | None = None

    def invoke(self, code: str, timeout: float | None = None):
        if not self.session_id:
            raise EdaCliError("会话尚未打开")
        data = _run_json(
            [self.exe, "invoke", "--session", self.session_id, "--code-file", "-", "--timeout", str(int((timeout or self.default_timeout) * 1000))],
            timeout=(timeout or self.default_timeout) + 15,
            input_text=code,
        )
        return data.get("value")

    def open(self, project_path: str | Path, mode: str = "half_offline") -> str:
        path = Path(project_path)
        data = _run_json(
            [self.exe, "open", "--path", str(path), "--headless", "--mode", mode], timeout=180
        )
        value = data.get("value") or {}
        self.session_id = str(value.get("sessionId") or "")
        if not self.session_id:
            raise EdaCliError(f"open 未返回 sessionId：{value}")
        return self.session_id

    def close(self) -> None:
        if not self.session_id:
            return
        try:
            _run_json([self.exe, "session", "close", "--session", self.session_id, "--destroy"], timeout=30)
        except EdaCliError:
            pass
        finally:
            self.session_id = None

    def __enter__(self) -> "EdaSession":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def _project_dir_and_index(project_path: str | Path) -> tuple[Path, Path]:
    p = Path(project_path).expanduser().resolve()
    if p.is_file() and p.suffix == ".eprj3":
        return p.parent, p
    if p.is_dir():
        idx = sorted(p.glob("*.eprj3"))
        if not idx:
            raise EdaCliError(f"目录里没有 .eprj3 索引文件：{p}")
        return p, idx[0]
    raise EdaCliError(f"不是 .eprj3 工程：{p}")


def read_profile(project_index: Path) -> dict:
    """从 .eprj3 索引读文档 UUID 清单（只读磁盘元数据，不启动 EDA）。"""
    data = json.loads(project_index.read_text(encoding="utf-8"))
    prof = data.get("profile") or {}
    sheets = [
        {"uuid": u, "title": v.get("title", ""), "schematic_uuid": v.get("schematic_uuid", "")}
        for u, v in (prof.get("sheets") or {}).items()
    ]
    sheets.sort(key=lambda s: (prof.get("sheets") or {}).get(s["uuid"], {}).get("zIndex", 0) or 0)
    pcbs = [
        {"uuid": u, "title": v.get("title", "")} for u, v in (prof.get("pcbs") or {}).items()
    ]
    return {"name": data.get("name", project_index.stem), "sheets": sheets, "pcbs": pcbs}


def _summarize_violations(items, source: str) -> dict:
    if not isinstance(items, list):
        items = []
    errors = 0
    warnings = 0
    rules: Counter = Counter()
    for v in items:
        t = str((v or {}).get("type", "")).lower()
        rules[str((v or {}).get("rule", "?"))] += 1
        if t in ("warn", "warning", "info"):
            warnings += 1
        else:
            errors += 1
    return {"errors": errors, "warnings": warnings, "rules": dict(rules), "source": source, "raw_count": len(items)}


def _wait_until(fn, attempts: int = 20, delay: float = 0.5):
    last = None
    for _ in range(attempts):
        last = fn()
        if last:
            return last
        time.sleep(delay)
    return last


def _wait_project_ready(session: EdaSession, attempts: int = 30, delay: float = 0.5) -> None:
    """打开工程后项目树是异步加载的；没就绪时 openDocument 会静默不生效。"""
    _wait_until(
        lambda: session.invoke("const p = await eda.dmt_Project.getCurrentProjectInfo(); return p && p.friendlyName ? p.friendlyName : null;"),
        attempts=attempts,
        delay=delay,
    )
    time.sleep(1.5)


def _open_doc_and_wait(session: EdaSession, uuid: str, attempts: int = 6) -> bool:
    """打开文档并等到 getCurrentDocumentInfo 真正指向它。返回是否成功。"""
    code_open = f'const r = await eda.dmt_EditorControl.openDocument({json.dumps(uuid)}); return r || null;'
    code_cur = "const d = await eda.dmt_SelectControl.getCurrentDocumentInfo(); return d ? d.uuid : null;"
    for _ in range(attempts):
        try:
            session.invoke(code_open)
        except EdaCliError:
            pass
        if _wait_until(lambda: session.invoke(code_cur), attempts=8, delay=0.5) == uuid:
            return True
        time.sleep(1.0)
    return False


def _export_svg_zip(session: EdaSession, out_zip: Path, chunk: int = 400_000) -> bool:
    """经 CLI 把当前原理图的全部图页 SVG 取回为 zip；返回是否成功。"""
    try:
        total = session.invoke(
            """
const f = await eda.sch_ManufactureData.getSvgFile("humanloop.svg");
if (!f) return 0;
const d = await new Promise((res, rej) => {
  const r = new FileReader();
  r.onload = () => res(r.result);
  r.onerror = () => rej(new Error("FileReader failed"));
  r.readAsDataURL(f);
});
globalThis.__hlB64 = String(d).slice(String(d).indexOf(",") + 1);
return globalThis.__hlB64.length;
""",
            timeout=60,
        )
        total = int(total or 0)
        if total <= 0:
            return False
        parts: list[str] = []
        for start in range(0, total, chunk):
            end = min(start + chunk, total)
            piece = session.invoke(f"return globalThis.__hlB64.slice({start},{end});", timeout=60)
            parts.append(str(piece))
        raw = base64.b64decode("".join(parts))
        session.invoke("globalThis.__hlB64 = null; return true;", timeout=15)
        out_zip.parent.mkdir(parents=True, exist_ok=True)
        out_zip.write_bytes(raw)
        return True
    except EdaCliError:
        return False


def observe_project(
    project_path: str | Path,
    workdir: str | Path,
    render: bool = True,
    rasterize_limit: int | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict:
    """打开工程副本做一次只读观察，返回快照；产物保存在 workdir。

    绝不打开原工程：先把整个 .eprj3 目录复制到 workdir/project_copy。
    """
    src_dir, src_index = _project_dir_and_index(project_path)
    work = Path(workdir).expanduser().resolve()
    work.mkdir(parents=True, exist_ok=True)
    copy_dir = work / "project_copy"
    if copy_dir.exists():
        shutil.rmtree(copy_dir)
    shutil.copytree(src_dir, copy_dir, ignore=shutil.ignore_patterns("*_backup", ".DS_Store"))
    idx_name = src_index.name
    copy_index = copy_dir / idx_name
    if not copy_index.exists():
        candidates = sorted(copy_dir.glob("*.eprj3"))
        if not candidates:
            raise EdaCliError(f"副本中找不到 .eprj3 索引：{copy_dir}")
        copy_index = candidates[0]
    profile = read_profile(copy_index)

    session = EdaSession(default_timeout=timeout)
    artifacts: dict = {"workdir": str(work), "project_copy": str(copy_dir), "svg_dir": None, "png_dir": None}
    snapshot: dict = {
        "schema": SNAPSHOT_SCHEMA,
        "project": profile["name"],
        "revision": "eda-copy-readback",
        "source": {"kind": "eda_cli", "project": profile["name"], "headless": True},
        "components": [],
        "texts": [],
        "pages": {},
        "native": {},
        "observed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    try:
        session.open(copy_index)
        if not profile["sheets"]:
            raise EdaCliError("工程没有原理图图页")
        _wait_project_ready(session)
        sheet = profile["sheets"][0]
        if not _open_doc_and_wait(session, sheet["uuid"]):
            raise EdaCliError("无法把原理图图页切为活动文档（项目可能仍在加载）")
        netlist_text = _wait_until(
            lambda: session.invoke("const n = await eda.sch_Netlist.getNetlist(ESYS_NetlistType.JLCEDA_PRO); return n && n.length ? n : null;", timeout=90),
            attempts=20,
        )
        if not netlist_text:
            raise EdaCliError("网表回读为空（活动文档可能还没就绪）")
        (work / "netlist.json").write_text(netlist_text, encoding="utf-8")
        snaps = canonicalize_eda_netlist(netlist_text)
        snapshot["components"] = snaps["components"]
        snapshot["import"] = "eda.sch_Netlist.getNetlist(ESYS_NetlistType.JLCEDA_PRO)"
        if snaps.get("duplicates"):
            snapshot["duplicates"] = snaps["duplicates"]

        erc = session.invoke("const r = await eda.sch_Drc.check(true, false, true); return Array.isArray(r) ? r : [];", timeout=120)
        snapshot["native"]["erc"] = _summarize_violations(erc, "eda.sch_Drc.check")
        artifacts["erc"] = snapshot["native"]["erc"]

        svg_zip = work / "svg_export.zip"
        if _export_svg_zip(session, svg_zip):
            artifacts["svg_zip"] = str(svg_zip)
            svg_dir = work / "svg"
            parsed = read_svg_export(svg_zip, extract_dir=svg_dir)
            snapshot["texts"] = parsed["texts"]
            snapshot["pages"] = parsed["pages"]
            artifacts["svg_dir"] = str(svg_dir)
            png_dir = work / "png"
            rendered = 0
            for title, meta in sorted(parsed["pages"].items()):
                if rasterize_limit is not None and rendered >= rasterize_limit:
                    break
                svg_files = [p for p in svg_dir.glob("*.svg") if p.name == meta["svg"]]
                if not svg_files:
                    continue
                png = png_dir / f"{title}.png"
                if render and rasterize_svg(svg_files[0], png):
                    meta["png"] = str(png)
                    rendered += 1
            artifacts["png_dir"] = str(png_dir) if rendered else None
        else:
            artifacts["svg_zip"] = None

        if profile["pcbs"]:
            pcb = profile["pcbs"][0]
            if not _open_doc_and_wait(session, pcb["uuid"]):
                raise EdaCliError("无法把 PCB 文档切为活动文档")
            drc = _wait_until(
                lambda: session.invoke("const r = await eda.pcb_Drc.check(true, false, true); return Array.isArray(r) ? r : null;", timeout=180),
                attempts=10,
            )
            if isinstance(drc, list):
                snapshot["native"]["drc"] = _summarize_violations(drc, "eda.pcb_Drc.check")
                artifacts["drc"] = snapshot["native"]["drc"]
    finally:
        session.close()
    snapshot = normalize_snapshot(snapshot)
    (work / "snapshot.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    (work / "artifacts.json").write_text(json.dumps(artifacts, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"snapshot": snapshot, "artifacts": artifacts, "profile": profile}
