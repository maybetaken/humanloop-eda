# EDA 实测配方（macOS / 嘉立创 EDA 专业版 V4.1.140 / 官方 CLI）

版本：2026-12-27。以下每条都在本机对**工程副本**实测过，不打开、不修改原工程。

## 启动与安全边界

- CLI 可执行文件：`/Applications/嘉立创EDA(专业版).app/Contents/MacOS/LCEDA-Pro`（可用 `LCEDA_PRO_EXE` 覆盖）。
- 打开副本：`LCEDA-Pro open --path <副本.eprj3> --headless --mode half_offline`，返回 `sessionId`。
- 用完关闭：`LCEDA-Pro session close --session <id> --destroy`。
- 打开后**项目树异步加载**：先轮询 `getCurrentProjectInfo()` 拿到 `friendlyName`，等 ~1.5s 再 `dmt_EditorControl.openDocument(uuid)`，轮询 `getCurrentDocumentInfo().uuid` 确认切换成功。否则网表/PCB 查询会得到空结果。
- 文档 UUID 从 `.eprj3` 索引文件的 `profile.sheets` / `profile.pcbs` 读。
- 单位：PCB 图元坐标/线宽是 **mil**（10 mil = 0.254mm），换算 mm 乘 `0.0254`。层号：`1=TOP, 2=BOTTOM, 15=INNER_1, 16=INNER_2, 11=BOARD_OUTLINE`。

## 原理图回读（eda.py）

```
const n = await eda.sch_Netlist.getNetlist(ESYS_NetlistType.JLCEDA_PRO); // 必须传枚举成员
```
- 传字符串或 `JLCEDA` 会得到空字符串。
- 返回 JSON：`components.<id>.props.Designator`、`pinInfoMap.<idx>.{number,name,net}`；空 `net` 或 `"NC"` 都是未连接。
- SVG：`eda.sch_ManufactureData.getSvgFile("x.svg")` → `File`（多页 zip）；`FileReader.readAsDataURL` 后把 base64 存 `globalThis`，分片 `slice(0, 400000)` 取回。V4.1.140 实测不卡死。PNG 用无头 Chrome 对 SVG 截图。
- 原生检查：`eda.sch_Drc.check(true,false,true)` → 违规数组；`type` 为 `warn/warning/info` 记 warning，其余记 error。

## PCB 只读观察（eda_pcb.py / `humanloop observe-pcb`）

```js
await eda.pcb_PrimitiveLine.getAll();        // 走线：net, layer, startX/Y, endX/Y, lineWidth(mil)
await eda.pcb_PrimitiveVia.getAll();         // 过孔：net, x, y, diameter, holeDiameter(mil)
await eda.pcb_PrimitiveFill.getAll();        // 多边形填充：net, layer, complexPolygon.polygon
await eda.pcb_PrimitivePour.getAll();        // 覆铜边框：net, layer, pourName, pourFillMethod
await eda.pcb_PrimitivePoured.getAll();      // 覆铜结果：pourPrimitiveId, pourFills[]
await eda.pcb_PrimitivePolyline.getAll();    // layer 11 = 板框外轮廓 + 开窗（如 MIPI 槽）
await eda.pcb_Net.getAllNetsName();          // 网络名
await eda.pcb_Drc.check(true,false,true);    // 原生 PCB DRC；[] 表示 0 条违规
```

注意：**填充（Fill）不是覆铜（Pour）**。一块板可以有很多 `Fill` 多边形却 `Pour = 0`——`V-POUR` 检查就是抓这个。

## 原生覆铜（实测生效的步骤）

在副本上（headless）实测，流程：

```js
// 1) 取板框外轮廓（layer 11；带开窗的板型请再取开窗多边形）
const pls = await eda.pcb_PrimitivePolyline.getAll();
const outline = pls.find(p => p.layer === 11 && p.polygon.polygon.length > 15).polygon.polygon;
// 2) 构造多边形并创建覆铜边框：net, layer, polygon, fillMethod, preserveSilos, name, priority, lineWidth, lock
const poly = eda.pcb_MathPolygon.createComplexPolygon([outline]);
const pour = await eda.pcb_PrimitivePour.create("PI_GND", 2, poly, "solid", false, "HL_PI_GND_BOT", 5, 10, false);
const pourId = pour.getState_PrimitiveId();
```

**坑（实测）**：

- `eda.pcb_PrimitivePour.rebuildAllCopperRegions()` 在 headless 会话里返回 `[]`，而且之后 `pcb_PrimitivePoured.getAll()` 仍是 0 —— 不能只靠它。
- `pcb_PrimitivePour.getAll()` 返回的是纯数据对象，没有 `rebuildCopperRegion()` 方法。
- 有效做法：`const p = await eda.pcb_PrimitivePour.get(pourId); const poured = await p.rebuildCopperRegion();`
  实测返回 `IPCB_PrimitivePoured`，`pourFills` 51 个填充岛。
- 之后 `await eda.pcb_Document.save()` → 关闭会话 → 新会话重开副本验证：
  `pcb_PrimitivePour.getAll().length == 1`、`pcb_PrimitivePoured.getAll().length == 1`、`pcb_Drc.check(true,false,true)` 仍为 `[]`（0 违规）；走线/过孔/填充数量未变。
- 覆铜边框的 `pourPriority` 由画布按同层顺序重排（请求 5 返回 1），以 `getState_PourPriority()`/`getAll()` 读回为准。
- `complexPolygon` 传入带开窗的多个多边形时，实测 `getAll()` 读回的 `complexPolygon` 只显示外轮廓一个 polygon；开窗/禁布请用保存后的原生 DRC 与渲染确认。

## 写回事务（所有真实修改都按此执行）

1. 只在 `workdir/project_copy` 副本上操作；记录改前计数/摘要（lines / vias / fills / pours / poured / drc）。
2. 小批量写入（一个网络或一个区域）；写后 `save()`，等 1–2s 让 Source/网表异步刷新。
3. 关闭会话 → 新会话重开副本 → 重新跑只读观察（`humanloop observe-pcb`）与原生 DRC；对比改前计数与 DRC。
4. 任何回归（DRC 非 0、走线/网络计数异常、连接消失）→ 丢弃该副本，从原工程重新复制，不覆盖原工程。


## 写线、过孔与覆铜重建（自研布线落板用，实测）

```js
const MM = 39.37007874015748; // mm -> 内部 mil
await eda.pcb_PrimitiveLine.create(net, layer, x1*MM, y1*MM, x2*MM, y2*MM, widthMM*MM, false);
await eda.pcb_PrimitiveVia.create(net, x*MM, y*MM, holeMM*MM, diaMM*MM);
```

- 实测：请求 21 段线在写入后 `getAll()` 常变成更多段（EDA 在与已有同网铜相交处自动分割），不要拿段数核对。
- 加完线/孔后，板上已有覆铜不会自动避让；必须对每个 pour 调 `get(id).rebuildCopperRegion()`，再 `save()`，关会话重开跑 `pcb_Drc.check(true,false,true)`。
- 自研布线器踩过的三个 DRC 坑（都已写回归测试）：粗线障碍框要按走线余量扩（不是过孔余量）；过孔要查顶/底层铜；同网已有过孔仍要满足孔到孔 0.3mm。
