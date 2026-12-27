"""观察层：把 EDA 导出的网表/SVG 变成可检查的快照，并把 SVG 栅格化成图。

设计原则：
  - 只信回读，不信"写入成功"。
  - 渲染图是证据：有 SVG/PNG 才做版式评审；没有就报缺少证据，不假装看过。
  - 文字包围盒是估算（Arial 近似字宽），用于筛出碰撞候选，不冒充实测排版结果。
"""
from __future__ import annotations

import html
import json
import math
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

from .model import SNAPSHOT_SCHEMA, normalize_snapshot

# 近似字宽：Arial 小写/数字平均约 0.58em，CJK 约 1em。
_ASCII_WIDTH = 0.58
_CJK_WIDTH = 1.0


def text_bbox(text: dict) -> tuple[float, float, float, float]:
    """估算一段文字的包围盒（x0, y0, x1, y1）。SVG y 轴向下。"""
    t = str(text.get("text", ""))
    fs = float(text.get("font_size") or 10.0)
    w = sum(fs * (_ASCII_WIDTH if ord(ch) < 128 else _CJK_WIDTH) for ch in t)
    h = fs
    anchor = str(text.get("anchor") or "start")
    x = float(text.get("x") or 0.0)
    y = float(text.get("y") or 0.0)
    rot = float(text.get("rot") or 0.0) % 180.0
    if abs(rot - 90.0) < 1e-6:
        # 竖排文字：以锚点为中心沿 y 方向展开（近似）
        if anchor == "middle":
            y0 = y - w / 2.0
        elif anchor == "end":
            y0 = y - w
        else:
            y0 = y - w
        x0 = x - h * 0.8
        return (x0, y0, x0 + h, y0 + w)
    if anchor == "middle":
        x0 = x - w / 2.0
    elif anchor == "end":
        x0 = x - w
    else:
        x0 = x
    # SVG y 是基线：上沿约 0.8em，下沿约 0.2em
    return (x0, y - fs * 0.8, x0 + w, y + fs * 0.2)


def bbox_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    """返回交集面积（>0 即碰撞）。"""
    x0 = max(a[0], b[0])
    y0 = max(a[1], b[1])
    x1 = min(a[2], b[2])
    y1 = min(a[3], b[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    return (x1 - x0) * (y1 - y0)


def bbox_area(b: tuple[float, float, float, float]) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def overlap_ratio(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    """交集 / 较小框面积。用于判断"挤到一起"的严重程度。"""
    inter = bbox_overlap(a, b)
    if inter <= 0:
        return 0.0
    smaller = min(bbox_area(a), bbox_area(b))
    if smaller <= 0:
        return 0.0
    return inter / smaller


_TEXT_RE = re.compile(r"<text\b([^>]*)>(.*?)</text>", re.S)
_ATTR_RE = re.compile(r'([\w:-]+)\s*=\s*"([^"]*)"')


def _parse_text_element(attrs: str, body: str, page: str) -> dict | None:
    amap = dict(_ATTR_RE.findall(attrs))
    try:
        x = float(amap.get("x", "nan"))
        y = float(amap.get("y", "nan"))
    except ValueError:
        return None
    if math.isnan(x) or math.isnan(y):
        return None
    style = amap.get("style", "")
    m = re.search(r"font-size:\s*([0-9.]+)px", style)
    fs = float(m.group(1)) if m else 10.0
    anchor = amap.get("text-anchor", "start")
    rot = 0.0
    tm = re.search(r"rotate\(([-0-9.]+)", amap.get("transform", ""))
    if tm:
        rot = float(tm.group(1))
    text = html.unescape(re.sub(r"<[^>]+>", "", body)).strip()
    if not text:
        return None
    return {
        "page": page,
        "text": text,
        "x": x,
        "y": y,
        "font_size": fs,
        "anchor": anchor,
        "rot": rot,
    }


def parse_svg(svg_text: str, page: str) -> tuple[list[dict], list[float] | None]:
    """解析 SVG 中的 <text> 与页面 viewBox。返回 (texts, [x0, y0, x1, y1])。"""
    bbox = None
    vm = re.search(r'viewBox="([^"]+)"', svg_text)
    if vm:
        try:
            parts = [float(v) for v in vm.group(1).replace(",", " ").split()]
            if len(parts) == 4:
                bbox = [parts[0], parts[1], parts[0] + parts[2], parts[1] + parts[3]]
        except ValueError:
            bbox = None
    texts = []
    for m in _TEXT_RE.finditer(svg_text):
        item = _parse_text_element(m.group(1), m.group(2), page)
        if item:
            texts.append(item)
    return texts, bbox


def page_title_from_svg_name(name: str) -> str:
    """SCH_Schematic1_6-06_RS485_1_2026-12-27.svg -> 06_RS485_1"""
    stem = Path(name).stem
    m = re.search(r"_\d+-(\d{2}_[^_]+(?:_[^_]+)*)_\d{4}-\d{2}-\d{2}$", stem)
    if m:
        return m.group(1)
    return stem


def read_svg_export(zip_path: str | Path, extract_dir: str | Path | None = None) -> dict:
    """读取 EDA 导出的 SVG/zip。返回 {'pages': {title: {...}}, 'texts': [...]}。"""
    zp = Path(zip_path)
    out: dict = {"pages": {}, "texts": []}
    if not zp.exists():
        return out
    if zipfile.is_zipfile(zp):
        with zipfile.ZipFile(zp) as z:
            for info in z.infolist():
                if not info.filename.lower().endswith(".svg"):
                    continue
                name = info.filename
                svg_text = z.read(info).decode("utf-8", errors="replace")
                title = page_title_from_svg_name(name)
                texts, bbox = parse_svg(svg_text, title)
                out["pages"][title] = {"svg": name, "bbox": bbox, "text_count": len(texts)}
                out["texts"].extend(texts)
                if extract_dir is not None:
                    dest = Path(extract_dir) / name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_text(svg_text, encoding="utf-8")
    else:
        svg_text = zp.read_text(encoding="utf-8", errors="replace")
        title = page_title_from_svg_name(zp.name)
        texts, bbox = parse_svg(svg_text, title)
        out["pages"][title] = {"svg": zp.name, "bbox": bbox, "text_count": len(texts)}
        out["texts"].extend(texts)
    return out


def find_chrome() -> str | None:
    candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
    ]
    for c in candidates:
        if Path(c).exists():
            return c
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome"):
        p = shutil.which(name)
        if p:
            return p
    return None


def rasterize_svg(svg_path: str | Path, png_path: str | Path, timeout: float = 30.0) -> bool:
    """用无头浏览器把 SVG 栅格化成 PNG。找不到浏览器时返回 False（缺证据，不报错）。"""
    chrome = find_chrome()
    if not chrome:
        return False
    svg = Path(svg_path).resolve()
    png = Path(png_path).resolve()
    png.parent.mkdir(parents=True, exist_ok=True)
    text = svg.read_text(encoding="utf-8", errors="replace")
    m = re.search(r'width="([0-9.]+)"\s+height="([0-9.]+)"', text)
    w, h = (int(float(m.group(1))), int(float(m.group(2)))) if m else (1280, 900)
    cmd = [
        chrome,
        "--headless=new",
        "--disable-gpu",
        "--hide-scrollbars",
        "--no-first-run",
        f"--screenshot={png}",
        f"--window-size={w},{h}",
        svg.as_uri(),
    ]
    try:
        subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)
    except Exception:  # noqa: BLE001
        return False
    return png.exists() and png.stat().st_size > 0


def canonicalize_eda_netlist(netlist_text: str) -> dict:
    """把嘉立创 EDA 的 JLCEDA_PRO 网表文本归一化为快照（只含器件/引脚/网络）。

    实测结构（V4.1.140）：
      {"components": {"gge158": {"props": {"Designator": "J1", "Name": "..."},
                                  "pinInfoMap": {"0": {"number": "0", "net": "PI_GND"}}}}}
    NC 引脚 net 为空字符串。
    """
    data = json.loads(netlist_text)
    comps: list[dict] = []
    for key, c in (data.get("components") or {}).items():
        props = c.get("props") or {}
        ref = str(props.get("Designator") or key)
        value = str(props.get("Value") or props.get("Name") or "")
        pins = {}
        for idx, p in (c.get("pinInfoMap") or {}).items():
            num = str(p.get("number") if p.get("number") is not None else idx)
            net = p.get("net") or None
            if net == "NC":
                net = None
            pins[num] = {"name": str(p.get("name", "")), "net": net}
        comps.append({"ref": ref, "value": value, "pins": pins})
    snap = {
        "schema": SNAPSHOT_SCHEMA,
        "source": {"kind": "eda_netlist", "format": "JLCEDA_PRO", "version": data.get("version")},
        "components": comps,
    }
    return normalize_snapshot(snap)
