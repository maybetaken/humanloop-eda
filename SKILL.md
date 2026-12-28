---
name: humanloop-eda
description: 像工程师一样做 PCB/原理图：看→想→画→查→磨。用意图 golden 网表、EDA 回读/渲染、确定性评审、独立验证矩阵与局部事务修复来设计、复核和打磨嘉立创 EDA 工程，缺证据一律 BLOCKED，不把 DRC=0 当成设计通过。
license: MIT
metadata:
  version: "0.3.3"
  status: beta
  stdlib_only: true
  live_eda: "LCEDA-Pro >= 4.1.70 official CLI (headless half_offline); 原理图/PCB 只读观察 + 副本原生覆铜已实测"
---

# HumanLoop-EDA：五拍设计闭环

当你被要求**设计、修改、评审或打磨**一块板子时，不要"想好一整版然后全量重画"。按下面的五拍工作，每一拍都要留下证据。


## 自主推进协议（v0.3.3，强制；违反=流程失败）

1. **一轮任务 = 一个 mission**：从 S0 到 S6 连续执行，阶段间自动衔接；**不得以"汇报进展/征求建议"作为结束**。
2. **允许停下的唯一条件**：① 所有必需 gate 已 PASS 并产出封存证据；② 需要用户付费/下单/删除用户工程/改线上订单等真实人工门禁；③ 同一阻塞连续 3 次自动修复尝试均失败且已写出阻断原因与复现步骤。
3. **阶段清单**（每阶段必须有证据文件，缺证据 = BLOCKED，继续修复）：
   S0 参考/选型/BOM 成本 → S1 intent → S2 原理图落图（网表逐脚=golden、ERC、引线碰撞）→ S3 PCB 导入 + 板框 + 单面布局（无人为越界/重叠）→ S4 布线 + 粗电源 + 覆铜 + 原生 DRC=0 → S5 制造文件导出与独立复核 → S6 封存。
4. **在线工程**：写完 `save()` 后必须**关闭编辑会话 → 新会话读回**（网表长度/对象数）才算持久化通过；同一在线工程同时只允许一个写入会话（否则读回是假空）。
5. **原理图引线几何**：器件水平间距必须大于两侧引线+标签长度（0603 等级 ≥140 单位，SOP-8 两侧留 ≥120 单位）；落图前先规划，不要靠网表比对来发现短路。
6. **选型先卡预算**：选主控/电源前先查实时单价并跑 BOM 成本；单价超预算的器件直接排除（本项目 ESP32-C3-MINI-1-N4 单颗≈¥22 → 排除）。
7. **保护默认齐全**：外露接口必须有 ESD/TVS；电源入口必须有保险丝/防反接/浪涌抑制（5V 板：PTC + SS34 + SMBJ5.0A；RS485：SM712 + 失效保护偏置，终端预留 DNP）。
8. **状态落盘**：每阶段把产物路径、验证数字、下一步写入项目记录；会话被截断后从记录恢复，不重头来。

## 红线（不可绕过）

1. **不猜意图**：先有 `intent.json`（需求、golden 引脚表、约束、`verification.required`）。规格缺失就标 `BLOCKED` 并列缺项，不要自己脑补电路。
2. **不打开原工程写**：连 EDA 一律先复制 `.eprj3` 目录，只对副本操作。写完必须 save、重开、回读对账。
3. **缺证据 = BLOCKED**：没有渲染图就不做"看过图"的结论；没有原生 ERC 回执就不能写 `V-ERC-NATIVE: PASS`；没有实测宽度就不能写 ampacity PASS。
4. **作者不是唯一裁判**：脚本/规则/另一模型至少有一个和动手的模型分开；封存前独立跑一遍 `verify`。
5. **局部、事务、可回滚**：一次只改一小块（≤8 器件或 ≤20 引脚）；改前快照、改后回读；失败回滚，不整板重建。
6. **不得调用下单类接口**（`placePcbOrder` / `placeSmtComponentsOrder` / `placeComponentsOrder`）；正式提交、付款由用户操作。
7. **封存语义**：`FROZEN` 只表示"声明的检查通过、无阻断问题"，不代表功能正确、SI/热/量产签核。

## 五拍

| 拍 | 做什么 | 命令 / 入口 | 产出 |
|---|---|---|---|
| 想 Plan | 写 `intent.json`：需求带验收标准；每个器件每根脚的目标网络或 `NC`；电源线宽等约束；`verification.required` | 手写 / 用户确认 | `intent.json` |
| 看 Observe | 对副本做 EDA 回读：网表、SVG、PNG、原生 ERC/DRC | `python3 -m humanloop observe --project <副本.eprj3> --out runs/<name>` 或 `tests/live_eda_smoke.py` | `snapshot.json`、`svg/`、`png/`、`netlist.json` |
| 评审 Critique | 跑确定性规则；再看 PNG（版式、信号流、可读性），记录结论 | `python3 -m humanloop critique --snapshot runs/<name>/snapshot.json` | `issues`（带位置与证据） |
| 画 Act | 按问题清单做**本轮最小修复**；真实 EDA 用官方 CLI Source API（`sch_SourcePrimitiveComponent.update` / `sch_SourcePrimitiveAttribute.updateNetLabel` / `wire.add` 等），每批 save → 重开 → 回读；离线闭环示例用 `actor.py` | `python3 -m humanloop run ...`（离线快照）或官方 `invoke`（真实 EDA） | `actions.json` / 新快照 |
| 查 Verify | 跑完整验证矩阵；只有 `verification.required` 全部 PASS/WARN 且无阻断问题才可封存 | `python3 -m humanloop verify --intent ... --snapshot ...` 或 `run` 自动执行 | `verify.json`、`run.json`、`summary.md` |
| 磨 Polish | 正确之后单独一轮：版式/朝向/信号流/余量/丝印。每改必回归；可读性/审美由**换一个模型**看渲染图给问题清单 | 同"画 + 查" | 迭代记录 |

## 离线闭环（验证流程逻辑）

```bash
python3 -m humanloop run --intent examples/led_5v/intent.json \
  --snapshot examples/led_5v/broken_snapshot.json --out runs/led_5v
python3 -m unittest discover -s tests -t . -v
```

`examples/led_5v` 是合成快照的离线演示；它把 `V-ERC-NATIVE`/`V-DRC-NATIVE` 留在 required 之外。**任何真实项目都要把原生检查加入 `verification.required`**，否则你没资格说它通过了原生检查。

## 真实 EDA 只读观察（v0.1 已实测）

```bash
python3 -m humanloop observe --project "/path/to/Proj/Proj.eprj3" --out runs/real
# 等价手工脚本：python3 tests/live_eda_smoke.py "/path/to/Proj/Proj.eprj3" runs/real
```

实测要点（V4.1.140，macOS，headless `half_offline`）：

- 工程先复制再打开：`workdir/project_copy`；原工程不动。
- 打开后项目树异步加载：先等 `getCurrentProjectInfo()` 有名称，再调 `dmt_EditorControl.openDocument(uuid)`，轮询 `getCurrentDocumentInfo()` 确认切换成功后再取数（否则网表会返回空字符串）。
- 网表：`eda.sch_Netlist.getNetlist(ESYS_NetlistType.JLCEDA_PRO)`（注意枚举成员名是 `JLCEDA_PRO`；传字符串或 `JLCEDA` 会得到空串）。返回 JSON：`components.<id>.props.Designator`、`pinInfoMap.<idx>.{number,name,net}`；空 `net` 或 `"NC"` 都是未连接。
- 渲染：`eda.sch_ManufactureData.getSvgFile("x.svg")` 返回 File（多页 zip）；用 `FileReader` 转 base64、存到 `globalThis` 后分片 `slice` 取回。V4.1.140 实测不卡死（旧版 4.1.105 的 `getPngFile/getSvgFile` 曾记录为易卡死，需按本机版本实测）。PNG 用无头 Chrome 栅格化。
- 原生检查：`eda.sch_Drc.check(true,false,true)`、`eda.pcb_Drc.check(true,false,true)` 返回违规数组；`type` 为 `warn` 的记 warning，其余记 error。
- 用完 `session close --session <id> --destroy`。

## 验证矩阵速查

- `V-INTENT-NETLIST`：golden 逐脚比对（抓错脚/TX-RX 互换/漏连）
- `V-SINGLE-PIN-NET`：非 NC 网络至少 2 端点
- `V-TEXT-LAYOUT`：渲染文字框碰撞候选（估算，需看图）与越框
- `V-AMPACITY`：IPC-2221 走线宽度估算 vs 声明实际宽度（一阶筛查，非签核）
- `V-ERC-NATIVE` / `V-DRC-NATIVE`：嘉立创原生检查回执（缺回执 → BLOCKED；warning → WARN 并解释）

每项都写清 `authority`（谁有资格下结论）与 `scope`（声明范围）。新增检查请同时更新 `docs/verification-matrix.md`。

## 真实 PCB 观察与覆铜（v0.2）

```bash
python3 -m humanloop observe-pcb --project "/path/to/Proj/Proj.eprj3" --out runs/pcb \
  --power-spec "5V_SYS:4:10:1"    # 可选：NET:CURRENT:TEMP[:OZ[:LAYER]]
```

产出 `pcb_summary.json`（走线线宽分布、填充面积、覆铜）、`pcb_checks.json`（`V-PCB-DRC`、`V-POUR`、可选 `V-POWER-WIDTH`）。实测要点：

- 图元坐标/线宽单位是 mil（×0.0254 得 mm）；层号 `1=TOP, 2=BOTTOM, 15=INNER_1, 16=INNER_2, 11=BOARD_OUTLINE`。
- **Fill（多边形填充）≠ Pour（覆铜）**。粗电源铜可能只是填充；`V-POUR` 只看原生覆铜边框与覆铜结果。
- 电源加粗优先级：关键电源/net tie 走线宽度按 IPC-2221 算需求（如 5A/10°C/1oz/外层 ≈ 2.76mm），用粗走线/填充/覆铜实现；不拿 0.254mm 细线冒充粗电源。`V-POWER-WIDTH` 只是"铜宽上界代理"，不是载流签核。
- 覆铜配方与坑（实测）：`pcb_MathPolygon.createComplexPolygon([板框外轮廓])` → `pcb_PrimitivePour.create(net, layer, poly, "solid", false, 名称, 优先级, 10, false)` → **`rebuildAllCopperRegions()` 在 headless 返回 `[]` 不生效**；要 `const p = await eda.pcb_PrimitivePour.get(pourId); await p.rebuildCopperRegion();` → `pcb_Document.save()` → 关会话 → 新会话重开 `observe-pcb` 验证 `pours/poured/DRC`。详见 [`docs/eda-recipes.md`](docs/eda-recipes.md)。
- 只对副本做修改；是否写回原工程由用户决定。

## 自研布线（v0.3，`humanloop/router.py`）

- 纯标准库单网络多层网格 A*：8 邻域 + 对角防穿墙、换层过孔代价、按线宽给障碍余量、RDP 拉直且拉直后仍要无阻挡。
- 输入真实回读：`state_to_obstacles(state, net, router, trace_width_mm)` 用走线/过孔/多边形填充/通孔焊盘（仅 layer 12，保守圆）作障碍；目标网络自己的铜不算障碍，但同网络已有过孔只对"新过孔"设孔到孔禁区。
- 关键规则：**过孔贯穿所有铜层**——顶/底层（L1/L2）的其它网络铜也要挡过孔，只是不挡内层走线；漏了就会在 DRC 上看到 Track to Via / Fill Region to Via。
- 写回：`pcb_PrimitiveLine.create(net, layer, x1*MM, y1*MM, x2*MM, y2*MM, w*MM, false)`（`MM=39.37007874015748`）、`pcb_PrimitiveVia.create(net, x*MM, y*MM, hole*MM, dia*MM)`；EDA 会在与已有铜相交处自动分段，不能拿请求段数当实际段数。
- 写完必须重建覆铜（`get(id).rebuildCopperRegion()` 每个 pour 一次），再 `save()`、关会话、新会话 `observe-pcb`，确认 `V-PCB-DRC` PASS 且计数合理。
- 能力边界：支持同网络过孔与同网络通孔焊盘（layer 12）端点（SMD 焊盘不行）；只在指定铜层（实测内层 L15/L16）；开窗/挖槽靠候选坐标剔除；非本网络的通孔焊盘按保守圆避让；不是整板自动布线。实测落板：VIN_PROT 0.8mm、5V_SYS 1.2mm/1.0mm、5V_PI pad2→pad4 1.2mm，重开 DRC 0（见 `docs/cases/pcb-live.md`）。

## 真实 EDA 写回事务（v0.2 仅覆铜实测；其余按此执行）

1. 确认当前会话绑定的是 `workdir/project_copy` 的副本；
2. 记录修改前 `pcb_summary` / `snapshot` 与哈希；
3. 用官方 API 做**一个**局部改动（如 `pcb_PrimitiveLine.create` 加一段粗线、`pcb_PrimitiveVia.create`、`pcb_PrimitivePour` 覆铜；原理图用 `updateNetLabel` / `component.update`）；
4. `save()`，等待异步刷新（约 1s 后读回），然后**关会话、新会话重开副本**；
5. 重新 `observe`：走线/过孔/填充/覆铜计数、原生 ERC/DRC、电源铜宽、渲染图（是否解决、有无新碰撞）；
6. 任何回归 → 丢弃副本、从原工程重新复制；成功才写进 `actions.json` 与案例记录。
