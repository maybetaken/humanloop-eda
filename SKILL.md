---
name: humanloop-eda
description: 像工程师一样做 PCB/原理图：看→想→画→查→磨。用意图 golden 网表、EDA 回读/渲染、确定性评审、独立验证矩阵与局部事务修复来设计、复核和打磨嘉立创 EDA 工程，缺证据一律 BLOCKED，不把 DRC=0 当成设计通过。
license: MIT
metadata:
  version: "0.1.0"
  status: beta
  stdlib_only: true
  live_eda: "LCEDA-Pro >= 4.1.70 official CLI (headless half_offline); v0.1 只读观察"
---

# HumanLoop-EDA：五拍设计闭环

当你被要求**设计、修改、评审或打磨**一块板子时，不要"想好一整版然后全量重画"。按下面的五拍工作，每一拍都要留下证据。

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

## 真实 EDA 写回（下一步，勿假装已支持）

v0.1 的 `eda.py` **只读**。需要真实修改时，Agent 按下列事务执行，改完重新观察：

1. 确认当前会话绑定的是 `workdir/project_copy` 的副本；
2. 记录修改前 `snapshot` 与改前哈希；
3. 用官方 Source API 做**一个**局部改动（如 `updateNetLabel` 移动重叠标签、`component.update` 移动器件、`wire.add` 补一段线）；
4. save（`sch_Document.save` / `pcb_Document.save`），等待异步刷新（约 1s 后读回）；
5. 重新 `observe`：网表变了没？原生 ERC/DRC 有没有新 error？渲染图问题解决了吗？
6. 任何回归 → 恢复副本到改前（或重开新副本重来）；成功才写进 `actions.json`。
