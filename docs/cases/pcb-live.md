# 真实 PCB 只读观察 + 原生覆铜实测（2026-12-27）

**对象**：`树莓派5B房车通信载板`（4 层，85×78mm T 形板，144 器件）。
**方式**：官方 CLI headless `half_offline` 打开工程**副本**；原工程未被本流程修改。

## 改前（只读基线，直接对原工程副本观察）

```bash
python3 -m humanloop observe-pcb \
  --project "/path/to/树莓派5B房车通信载板/树莓派5B房车通信载板.eprj3" \
  --out runs/pcb-baseline
```

| 指标 | 实测值 |
|---|---:|
| 走线 lines | 2288（L1:1152 / L15:514 / L16:425 / L2:197） |
| 过孔 vias | 296 |
| 多边形填充 fills | 486 |
| 覆铜边框 pours | **0** |
| 覆铜结果 poured | **0** |
| 原生 PCB DRC | `[]`（0 条违规） |
| `V-POUR` | **FAIL**：板上没有任何覆铜 |

电源网络铜宽实测（走线宽度 / 多边形填充，mm）：

| 网络 | 走线数 | 走线线宽 | 走线总长 | 填充数 | 填充面积 | 填充最大短边 |
|---|---:|---|---:|---:|---:|---|
| VIN_SOLAR_RAW | 11 | 0.254 | 93.4mm | 21 | 487.5mm² | 7.25mm (L16) |
| VIN_SOLAR | 33 | 0.254 | 110.2mm | 49 | 204.4mm² | 2.68mm (L15) |
| VIN_PROT | 67 | 0.152 / 0.254 | 178.5mm | 80 | 542.0mm² | 8.0mm (L16) |
| SW_BUCK | 14 | 0.254 | 77.7mm | 36 | 265.8mm² | 7.5mm (L16) |
| VCC_BUCK | 7 | 0.254 | 23.1mm | **0** | 0 | — |
| 5V_SYS | 74 | 0.254 | 204.8mm | 112 | 1268.7mm² | 8.0mm (L1/L15) |
| 5V_PI | 2 | 0.254 | 1.2mm | 5 | 70.9mm² | 4.88mm (L2) |
| PI_GND | 392 | 0.254–0.35 | 567.8mm | 183 | 2979.5mm² | 12.5mm (L2/L16) |
| 3V3_LOGIC | 137 | 0.254 | 240.1mm | 0 | 0 | — |
| 5V_LOGIC | 97 | 0.254 | 210.8mm | 0 | 0 | — |

**结论（当时状态）**：粗电源铜目前靠 486 个填充多边形实现，板子里走线本身全部 ≤0.35mm；原生覆铜为 0；`VCC_BUCK` 没有填充。`V-POWER-WIDTH` 代理检查可以量化这一现状（需要声明电流/温升/铜厚才出 PASS/FAIL）。

## 改后：在副本上添加原生 PI_GND 覆铜

在一份工作副本上（`workdir/project_copy`，非原工程）：

1. 取 `layer 11` 板框外轮廓 → `pcb_MathPolygon.createComplexPolygon([outline])`；
2. `pcb_PrimitivePour.create("PI_GND", 2, poly, "solid", false, "HL_PI_GND_BOT", 5, 10, false)` 得到 pour `1a33f2910e94066a`；
3. `pcb_PrimitivePour.rebuildCopperRegion()` 经 `get(id)` 的对象调用：产出 51 个填充岛（`rebuildAllCopperRegions()` 在该 headless 会话返回空，不能替代）；
4. `pcb_Document.save()` → 关闭会话 → **新会话重开副本** 再观察：

| 指标 | 改前 | 改后（重开验证） |
|---|---:|---:|
| lines | 2288 | 2288（未变） |
| vias | 296 | 296（未变） |
| fills（多边形填充） | 486 | 486（未变） |
| pours（覆铜边框） | 0 | **1**（PI_GND / layer 2 / solid / `HL_PI_GND_BOT`） |
| poured | 0 | **1**（51 个填充岛） |
| 原生 PCB DRC | 0 违规 | **0 违规** |
| `V-PCB-DRC` | PASS | PASS |
| `V-POUR` | FAIL | **PASS**（1 个覆铜边框已生成铜皮，共 51 个填充岛） |

证据文件：

- `baseline_summary.json` / `baseline_checks.json`（改前，来自原工程副本）
- `after_pour_summary.json` / `after_pour_checks.json`（改后，来自带覆铜副本的新会话重开观察）

## 边界与未完成

- 这次覆铜只在**我的副本**上做了，没有写回用户原工程（原工程同时被另一会话打开/处理）。
- 该覆铜是底层（layer 2）PI_GND 实心覆铜，尚未做热焊盘/过孔缝合评估、未导出 Gerber、未做载流/热签核；`V-POUR PASS` 只表示"覆铜边框已生成了铜皮且原生 DRC 为 0"。
- 没有验证开窗（MIPI 槽）在覆铜里是否被排除；`complexPolygon` 只带回外轮廓一个 polygon，需要看图/导出确认。
- 走线加粗与"自己布线"：见 README 路线；本文件不含布线改动。

## 扩展：四层 PI_GND 覆铜（2026-12-28）

从最新原工程副本出发（此时板上为 **2288 走线 / 296 过孔 / 581 填充 / 0 覆铜**，原生 DRC 0；`VCC_BUCK`/`3V3_LOGIC`/`5V_LOGIC` 仍无填充），在另一份工作副本上把 PI_GND 覆铜扩到全部 4 个铜层：

1. 对 L1（顶层）、L15（INNER_1）、L16（INNER_2）各建一个同外轮廓的 PI_GND 实心覆铜边框（`pcb_PrimitivePour.create`，命名 `HL_PI_GND_L1/L15/L16`），逐个 `get(id).rebuildCopperRegion()` 重建 → 填充岛 240 / 55 / 54；
2. 再为 L2（底层）建 `HL_PI_GND_L2` → 51 个填充岛；
3. `pcb_Document.save()` → 关闭会话 → **全新会话重开副本** 用 `observe-pcb` 验证：

| 指标 | 原工程副本 | 四层覆铜后（重开验证） |
|---|---:|---:|
| lines / vias | 2288 / 296 | 2288 / 296（未变） |
| fills（多边形填充） | 581 | 581（未变；覆铜填充岛不计入 fills） |
| pours / poured | 0 / 0 | **4 / 4** |
| 填充岛（L1 / L15 / L16 / L2） | — | 240 / 55 / 54 / 51（共 400） |
| 原生 PCB DRC | 0 违规 | **0 违规** |
| `V-PCB-DRC` / `V-POUR` | PASS / FAIL | PASS / **PASS** |

证据：`after_4layer_pour_summary.json`、`after_4layer_pour_checks.json`（来自重开会话后的 `observe-pcb`）。

边界：只在工作副本上；未写回原工程、未导出 Gerber、未做载流/热签核；四层覆铜里的填充岛很多（顶层 240 个碎岛）是绕开已有焊盘/走线/过孔后的正常碎片，其中不少是孤岛——是否需要删孤岛、加缝合地孔、热焊盘连接方式，仍要看图与实测；开窗（MIPI 槽）是否被覆铜排除未做图形确认。

## 自研网格 A* 布线实测（2026-12-28）

**新模块** `humanloop/router.py`（纯标准库，单网络多层网格 A*：8 邻域+对角防穿墙、换层过孔代价、45° 避让；障碍来自真实 PCB 回读的走线/过孔/多边形填充/通孔焊盘；可布线宽度即线宽；路径做 RDP 拉直且必须仍然不碰障碍）。

**输入**：从最新原工程复制的新副本（2288 线 / 296 孔 / 581 填充 / 0 覆铜、DRC 0）→ 先铺四层 PI_GND 覆铜（240/55/54/51 岛，DRC 0）→ 在 1.2/1.0/0.8/0.6mm 宽度、内层 L15/L16、0.25mm 净空下，对 9 对同网络电源过孔试布（只读试布线，不改板）。结果 5 对可布，测试记录见 `router_routes.json`；剔除穿越 MIPI 开窗的候选后，落板 3 条：

| 路线 | 网络 | 线宽 | 长度 | 过孔 | 路径要点 |
|---|---|---:|---:|---:|---|
| A | VIN_PROT | 0.8mm | 8.71mm | 1 | via(60.173,60.477) → L16 → via(59.62,60.83) → L15 → via(60.678,68.026) |
| B | 5V_SYS | 1.2mm | 8.89mm | 1 | via(29.408,32.291) → L16 斜线 → via(24.26,38.04) → L15 → via(23.764,38.664) |
| C | 5V_SYS | 1.0mm | 9.84mm | 0 | via(28.047,70.338) → L16 → via(18.6,70.523) |

写入：`pcb_PrimitiveLine.create` 21 段线 + `pcb_PrimitiveVia.create` 2 个过孔 → **全部 4 个覆铜重建**（新线周围被自动挖空）→ `save()` → 关会话 → **全新会话重开** `observe-pcb` 验证：

| 指标 | 布线前（带四层覆铜） | 布线后（重开验证） |
|---|---:|---:|
| lines / vias | 2288 / 296 | 2317 / 298（EDA 在相交处自动分段：请求 21 段 → 29 段） |
| fills / pours / poured | 581 / 4 / 4 | 581 / 4 / 4（未变） |
| 原生 PCB DRC | 0 违规 | **0 违规** |
| `V-PCB-DRC` / `V-POUR` | PASS / PASS | PASS / PASS |

**调试中抓到并修掉的 3 个真实 bug（都在 DRC 上暴露，不是猜的）**：

1. 粗线障碍栅格化 bbox 只按过孔余量扩，没按走线余量扩 → 1.2mm 线贴着 0.254mm 异网线穿过（DRC: Track to Track minDistance 0.023mm）。修复 + 回归测试 `test_wide_trace_near_long_wall_is_blocked`。
2. 换层过孔只检查了内层障碍，漏了顶层/底层铜 → 新过孔撞 Top/Bottom 走线（DRC: Track to Via / Fill Region to Via）。修复：顶/底层铜只挡过孔不挡内层走线；回归测试 `test_top_layer_copper_blocks_vias_even_when_routing_inner`。
3. 同网络已有过孔被当成"非障碍"（不走线阻挡），但孔到孔仍需 0.3mm → 新过孔贴着同网旧过孔（DRC: Hole to Hole 0mm/0.077mm）。修复：`add_via_keepout` 仅禁打孔。

**边界（诚实申报）**：

- 只在工作副本上做，未写回原工程；原工程的粗铜/宽线/地平面仍由并行工作继续。
- 这是**单网络**布线器，不是整板自动布线；只在内层 L15/L16 上试布（顶层/底层没有走）；通孔焊盘按半径 1.1mm 的保守圆处理，盘形未精确解析；MIPI 开窗靠候选剔除（坐标窗）而不是几何内核；未做载流/热签核。
- 仅证明：自研布线 → 真实 EDA 写入 → 重建覆铜 → 重开回读 → 原生 DRC 0 这条闭环可跑通，并能留下可复现证据。

## 自研布线扩展：通孔焊盘端点 + 5V_PI（2026-12-28）

在最新原工程的新副本上重跑「四层 PI_GND 覆铜 → 自研布线 → 重建覆铜 → 保存 → 新会话重开」，端点集合扩展为 **同网络过孔 + 同网络通孔焊盘（layer 12）**：

| 路线 | 网络 | 端点 | 线宽 | 长度 | 新过孔 |
|---|---|---|---:|---:|---:|
| 0 | 5V_PI | J2 pad2 (8.369,75.809) → pad4 (10.909,75.809) | 1.2mm | 2.54mm | 0 |
| 1 | 5V_SYS | via(29.408,32.291) → via(23.764,38.664) | 1.2mm | 8.89mm | 1 |
| 2 | 5V_SYS | via(28.047,70.338) → via(18.6,70.523) | 1.0mm | 9.84mm | 0 |
| 3 | VIN_PROT | via(60.173,60.477) → via(60.678,68.026) | 0.8mm | 8.71mm | 1 |

- 写入 22 段线（EDA 自动分成 30 段）+ 2 个过孔 → 重建 4 个覆铜 → `save()` → **新会话重开**观察：
  - lines **2288 → 2318**、vias **296 → 298**、fills **581**（未变）、pours/poured **4/4**（240/55/54/51 = 400 岛）
  - 原生 PCB DRC **0 违规**；`V-PCB-DRC` PASS、`V-POUR` PASS
- 证据：`router_routes6.json`、`router_apply_result6.json`、`after_router6_summary.json`、`after_router6_checks.json`
- 边界不变：副本、仅内层 L15/L16、仅单网络点对点；通孔焊盘端点按中心接入内层盘（DRC 0 说明连接与净空成立）；开窗靠候选剔除；非载流/热签核。
