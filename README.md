# HumanLoop-EDA

**让 AI 像工程师一样做板：看 → 想 → 画 → 查 → 磨。**

不是"生成一段 API 调用然后祈祷 DRC 通过"，而是一个带眼睛、有意图、会局部返工、用多种独立见证互相验证的 PCB 设计闭环。
`#嘉立创EDA AI生态热身赛`

> 状态：v0.3（2026-12-28）。离线五拍闭环、确定性评审、验证矩阵、真实 EDA 只读回读（原理图 + PCB 图元/铜宽/覆铜/DRC）已跑通；真实副本上已完成**四层 PI_GND 原生覆铜**与**自研网格 A* 电源干线布线**（累计 9 条 / 4 个网络：VIN_SOLAR、VIN_PROT、5V_SYS、5V_PI，0.6–1.2mm），保存重开会话后 `V-PCB-DRC`/`V-POUR` PASS、原生 DRC 0 违规。未写回原工程、未做多模型评审，见[路线](#路线与未完成项)。

---

## 这个项目解决什么

现有 AI 做板流程大多是开环的：**按计划写 API → 跑一次 DRC → 交给人**。它缺少人类工程师真正在做的事：

| 人会做 | HumanLoop 对应环节 |
|---|---|
| 画完先**看一眼**整页和局部图 | `observer`：EDA 回读网表 + 导出 SVG + 栅格化 PNG |
| 先明确**要做什么电路**再动手 | `intent`：需求 + golden 引脚表 + 约束 + 验证计划 |
| 一次只改**一小块**，改坏能回退 | `actor`：事务化局部编辑（`set_pin_net` / `move_text`），失败即报错 |
| 查的不只是 DRC：手册/网表/仿真/载流/3D/可读性 | `verifier`：多维见证矩阵，缺证据 = `BLOCKED` |
| 正确之后还要**打磨**版式与余量，每改必回归 | `loop`：评审 → 修复 → 复验 → 封存，全程落盘证据 |

核心原则只有三条：

1. **作者不能是唯一裁判**：确定性规则 + 独立比对 + 另一双"新眼睛"。
2. **缺证据就是 BLOCKED**，不写 PASS，不假装看过图。
3. **封存只代表声明范围内通过**，不冒充功能、SI、热或量产签核。

## 五拍循环

```
        ┌────────────────────────────────────────────────────────┐
        ▼                                                        │
 看 Observe ──► 想 Plan ──► 画 Act ──► 查 Verify ──► 磨 Polish ──┤
 网表/几何/   从问题与     小批量     独立见证矩阵   版式/余量     │
 SVG/PNG      intent 选   局部编辑    （见下表）     逐项回归      │
        ▲     本轮动作     快照+回读                                │
        └─────────────────── 否：回到"看"，看新回读 ───────────────┘
                              是：全部门禁满足 → 封存 FROZEN + 证据包
```

实现上 `loop.py` 每轮固定产出：`snapshot.json` → `critique.json` → `verify.json` → `actions.json`；最终产出 `final_snapshot.json`、`run.json`（含哈希）、`summary.md`。判定只有四种：`FROZEN` / `OPEN`（到轮数上限仍有未通过项）/ `STALLED`（没有可自动执行的动作，交给人）。

## 验证矩阵（不局限于嘉立创自身检查）

| 检查 ID | 见证方式 | 谁有资格下结论 | 证明什么 | 不证明什么 | 状态 |
|---|---|---|---|---|---|
| `V-INTENT-NETLIST` | 意图 golden 引脚表 vs 回读网表**逐脚**比对 | 本仓库独立比对 | 落图与意图一致；抓错脚、TX/RX 互换、漏连、多出网络 | 意图本身是否符合手册 | ✅ |
| `V-SINGLE-PIN-NET` | 网表结构：非 NC 网络端点 ≥2 | 本仓库独立检查 | 悬空/半截网络 | 网络名语义 | ✅ |
| `V-TEXT-LAYOUT` | 渲染 SVG 文字框估算：碰撞候选、越出图框 | 本仓库（需看图复核） | 明显的版式碰撞/越界 | 精确排版质量；文字框是估算 | ✅ |
| `V-AMPACITY` | IPC-2221 公式估算所需线宽 vs 声明实际线宽 | 本仓库计算 | 电源线宽的一阶筛查；含 20% 余量告警 | 载流/温升签核（无铺铜、过孔、脉冲、实测） | ✅ |
| `V-ERC-NATIVE` | 嘉立创 EDA 原生 `sch_Drc.check` 回执 | 嘉立创 EDA | 原生规则下无 error；warning 单独记录 | 超出原生规则的问题 | ✅（经官方 CLI 只读回读） |
| `V-DRC-NATIVE` | 嘉立创 EDA 原生 `pcb_Drc.check` 回执 | 嘉立创 EDA | 原生 PCB DRC 结果 | 载流、热、EMC、装配 | ✅（经官方 CLI 只读回读） |
| `V-PCB-DRC` | PCB 图元观察时的原生 `pcb_Drc.check(true,false,true)` | `[]` → PASS；非空 → FAIL；没取到 → BLOCKED | 嘉立创 EDA | 原生规则下 PCB 无违规 | 载流、热、EMC、装配 | ✅（真实 PCB 副本实测） |
| `V-POUR` | 覆铜边框数（`pcb_PrimitivePour`）与覆铜结果填充岛数（`pcb_PrimitivePoured`） | 0 边框 → FAIL；有边框无铜皮 → FAIL；每个边框都有填充岛 → PASS | humanloop PCB 观察 | 板上真的有覆铜且已生成铜皮 | 连通性/热焊盘/载流；开窗是否被排除需看图 | ✅（真实 PCB 副本实测） |
| `V-POWER-WIDTH` | 电源网络实际走线线宽 + 多边形填充短边，对比 IPC-2221 需求宽度 | 上界代理 < 需求 → FAIL；余量 <20% → WARN；否则 PASS；无铜 → BLOCKED | humanloop 计算（代理，非载流签核） | 抓"明显太细"的电源网络 | 连续载流、过孔载流、铜厚/温升 | ✅（纯函数 + 真实数据可算） |
| `V-SPICE` / `V-THERMAL` / `V-MECH` / `V-VISUAL-REVIEW` | ngspice、热计算/实测、STEP 装配、渲染图人工/VLM 复核 | 各自工具 | — | — | ⬜ 计划中 |

完整定义、字段与边界见 [`docs/verification-matrix.md`](docs/verification-matrix.md)。

## 快速开始

仅需 Python 3.9+ 标准库；实时 EDA 功能另需本机安装嘉立创 EDA 专业版 ≥ 4.1.70。

```bash
cd humanloop-eda   # 进入本仓库目录

# 1) 跑通离线五拍闭环示例（带缺陷快照 → 2 轮收敛 FROZEN）
python3 -m humanloop run \
  --intent examples/led_5v/intent.json \
  --snapshot examples/led_5v/broken_snapshot.json \
  --out runs/led_5v
cat runs/led_5v/summary.md

# 2) 运行全部自动化测试（5 个案例文件，37 项测试）
python3 -m unittest discover -s tests -t . -v

# 3) 真实 EDA 只读观察·原理图（会复制工程再打开副本，不碰原工程）
python3 tests/live_eda_smoke.py \
  "/path/to/YourProject/YourProject.eprj3" runs/live

# 4) 真实 EDA 只读观察·PCB：走线/过孔/填充/覆铜/电源铜宽/原生 DRC
python3 -m humanloop observe-pcb \
  --project "/path/to/YourProject/YourProject.eprj3" --out runs/pcb
```

实时观察需要能启动嘉立创 EDA 桌面端；可用环境变量 `LCEDA_PRO_EXE` 指定 CLI 可执行文件路径。官方 CLI 的实测坑与"原生覆铜配方"见 [`docs/eda-recipes.md`](docs/eda-recipes.md)。

## 五个可运行测试案例

| 案例 | 文件 | 运行命令 | 预期结果 |
|---|---|---|---|
| **A 自修复闭环** | `tests/test_case_a_self_repair_loop.py` | `python3 -m unittest tests.test_case_a_self_repair_loop -v` | 4 项通过：带 4 个阻断问题的快照经 6 处局部编辑、2 轮收敛为 `FROZEN`；要求原生 ERC 但缺证据时 `STALLED` 不封存；原生 ERC 有 error 时阻断；对已修好的快照幂等、一轮封存 |
| **B 缺陷注入** | `tests/test_case_b_fault_injection.py` | `python3 -m unittest tests.test_case_b_fault_injection -v` | 8 项通过：错网络、漏连 NC、LED 反接、悬空网络、文字重叠、文字出框、位号重复等 7 类注入缺陷全部被抓住，缺陷逃逸率 0 |
| **C 验证矩阵** | `tests/test_case_c_verification_matrix.py` | `python3 -m unittest tests.test_case_c_verification_matrix -v` | 9 项通过：IPC-2221 线宽参考值（1A/10°C/1oz/外层 ≈ 0.300mm、3A ≈ 1.367mm）；ampacity FAIL/PASS/WARN/BLOCKED 四态；缺证据永远 BLOCKED；未声明的未知 required 检查阻断；原生 warning 不等于 PASS；UART TX/RX 互换被 golden 比对抓住；EDA 网表归一化（空网络/NC → 未连接）；SVG 文字解析与版式规则 |
| **D PCB 观察与覆铜检查** | `tests/test_case_d_pcb_checks.py` | `python3 -m unittest tests.test_case_d_pcb_checks -v` | 7 项通过：mil→mm 与多边形面积（含 ARC 时拒绝瞎算）；线宽分布/填充面积汇总；DRC 回执 PASS/FAIL/BLOCKED；覆铜 0 边框 / 有边框无铜皮 / 有填充岛三态；电源铜宽代理 5A→需 2.76mm，7.62mm 填充 PASS、0.254mm 细线 FAIL、余量<20% WARN、无铜 BLOCKED |
| **E 自研布线器** | `tests/test_case_e_router.py` | `python3 -m unittest tests.test_case_e_router -v` | 11 项通过：直线布线端点精确；墙迫使换层并打过孔；窄通道宽度上限（细线过/粗线不过）；板框边界；终点被堵给出原因；目标网络自己的铜不算障碍；回归——粗线贴长墙必须被挡、顶层铜挡过孔但不挡内层走线等 |

注：Case A 的 `examples/led_5v` 是**离线逻辑演示**（合成快照，不含真实 EDA 检查回执），所以其 intent 没把原生 ERC/DRC 列为 required；真实流程必须把它们列入 `verification.required`，见 [`SKILL.md`](SKILL.md)。

## 真实 EDA 实测（只读）

2026-12-27 在本机 macOS + 嘉立创 EDA 专业版 **V4.1.140** 上，对一个真实 4 层载板工程副本运行 `tests/live_eda_smoke.py`：

- 官方 CLI headless `half_offline` 打开副本 → 回读网表 **144 器件 / 464 引脚 / 82 网络**；
- 元数据 + 真实回读显示 **9 页原理图、1626 个 SVG 文字对象**，9 页全部栅格化为 PNG；
- 原生检查回执：`sch_Drc.check` **0 error / 1 warning**（`ATTRMATCHCODE` ×1），`pcb_Drc.check` **0 error / 0 warning**；
- 版式评审：**105 个文字碰撞候选**（全部为 `warn`，估算文字框，需看图复核）。

证据与截图：[`docs/cases/real-rpi5.md`](docs/cases/real-rpi5.md)。这一步证明了"眼睛"是真实的：数据来自 EDA 回读，不是离线猜格式。

### 真实 PCB：铜宽实测 + 原生覆铜（副本，重开验证）

同一块真实 4 层板（85×78mm T 形，144 器件），`observe-pcb` 对原工程副本的只读基线：

- **2288 走线 / 296 过孔 / 486 多边形填充 / 0 覆铜边框 / 0 覆铜结果**；原生 PCB DRC **0 违规**；`V-POUR` **FAIL**。
- 电源网络走线全部 ≤0.35mm（绝大多数 0.254mm），粗电源铜实际靠 486 个填充多边形（合计 5818.8mm²）；`VCC_BUCK`/`3V3_LOGIC`/`5V_LOGIC` 无填充。（数据表见案例文档）
- 在一份**工作副本**上新建底层 PI_GND 实心覆铜 → `rebuildCopperRegion()` 生成 **51 个填充岛** → 保存 → **新会话重开**验证：
  `POUR 0→1`、`POURED 0→1`、lines/vias/fills 计数未变、原生 DRC **仍 0 违规**、`V-POUR` **FAIL→PASS**。
- 实测坑：`rebuildAllCopperRegions()` 在 headless 返回 `[]` 且不生成铜皮；必须对单个 pour 调 `rebuildCopperRegion()`。
- 把 PI_GND 覆铜扩到 **L1/L15/L16/L2 四层**（填充岛 240/55/54/51，共 400）后，重开会话验证：`pours/poured 4/4`、原生 DRC **0 违规**、`V-POUR` PASS。

### 真实 PCB：自研布线器落板并 DRC 回归

`humanloop/router.py`（纯标准库单网络多层网格 A*，带线宽/净空/过孔代价/同网孔距）在副本上对同网络电源过孔试布，剔除穿越 MIPI 开窗的候选后落板 3 条：

| 路线 | 网络 | 线宽 | 长度 | 新过孔 |
|---|---|---:|---:|---:|
| A | VIN_PROT | 0.8mm | 8.71mm | 1 |
| B | 5V_SYS | 1.2mm | 8.89mm | 1 |
| C | 5V_SYS | 1.0mm | 9.84mm | 0 |
| D | 5V_PI（J2 pad2→pad4 通孔焊盘端点） | 1.2mm | 2.54mm | 0 |
| E | VIN_SOLAR | 0.8mm | 17.10mm | 0 |
| F | 5V_SYS（与 B 并联第二条） | 1.2mm | 8.13mm | 0 |
| G | 5V_SYS | 0.6mm | 15.35mm | 1 |
| H | 5V_SYS（长干线） | 1.0mm | 29.41mm | 0 |
| I | VIN_PROT（与 A 并联） | 0.8mm | 8.77mm | 1 |

写线 + 过孔（首轮 22 段线 + 2 孔；第二轮 37 段线 + 2 孔）→ 每次重建全部 4 个覆铜 → 保存 → **全新会话重开**：最终 `lines 2288→2391`（EDA 在相交处自动分段）、`vias 296→300`、`fills 581` 不变、`pours/poured 4/4`（400 个填充岛）、**原生 DRC 0 违规**、`V-PCB-DRC`/`V-POUR` PASS。调试期间 DRC 抓到并修掉 3 个真实 bug：粗线障碍框扩错、过孔漏查顶层/底层铜、同网过孔孔距，均已写成回归测试。

证据：[`docs/cases/pcb-live.md`](docs/cases/pcb-live.md)（含真实数据与改前/改后检查 JSON、`router_routes.json`）、配方：[`docs/eda-recipes.md`](docs/eda-recipes.md)。原工程未被本流程修改；覆铜与布线只落在工作副本。

## 仓库结构

```
humanloop/
  model.py      Issue / CheckResult / 快照归一化 / 哈希
  intent.py     意图规格 + golden 引脚表
  observer.py   SVG 文字解析、EDA 网表归一化、Chrome 无头栅格化
  critic.py     确定性评审规则（single-pin、文字碰撞、越框、重号）
  verifier.py   6 项验证检查 + 封存门禁 gate
  actor.py      事务化局部编辑 + 按意图/问题生成最小修复
  loop.py       五拍控制器、证据落盘、中文报告
  eda.py        LCEDA-Pro 官方 CLI 适配（只读观察：网表/SVG/PNG/ERC/DRC）
  eda_pcb.py    官方 CLI 的 PCB 只读观察（走线/过孔/填充/覆铜/板框/焊盘/DRC）
  pcb.py        PCB 铜宽统计 + V-PCB-DRC / V-POUR / V-POWER-WIDTH 检查
  router.py     自研单网络多层网格 A* 布线器（纯标准库；障碍来自真实 PCB 回读）
  __main__.py   run / observe / observe-pcb / critique / verify
examples/led_5v/          离线闭环示例：意图 + 带缺陷快照
tests/                    5 个案例 + 实时 EDA 冒烟脚本
docs/                     验证矩阵、EDA 实测配方、真实 EDA 实测记录（原理图 + PCB）
SKILL.md                  给 AI Agent 的执行手册（Skill）
```

## 路线与未完成项

按诚实申报口径列出当前边界：

| 项 | 状态 | 说明 |
|---|---|---|
| 离线五拍闭环 + 证据落盘 | ✅ v0.1 | Case A 覆盖 |
| 确定性评审规则 + 缺陷注入 | ✅ v0.1 | Case B 覆盖 7 类缺陷 |
| 独立验证矩阵（意图/结构/版式/载流估算/原生 ERC/DRC 回执） | ✅ v0.1 | Case C 覆盖 |
| 真实 EDA 只读观察（副本、网表、SVG、PNG、原生检查） | ✅ 已实测 | `docs/cases/real-rpi5.md` |
| 真实 PCB 只读观察（走线/过孔/填充/覆铜/板框/铜宽/原生 DRC） | ✅ v0.2 已实测 | `docs/cases/pcb-live.md`、Case D |
| 原生覆铜（副本） | ✅ 已实测 | 底层 PI_GND 实心覆铜 51 个填充岛；重开会话后 `V-POUR` PASS、DRC 0 |
| **真实 EDA 写回修复闭环**（编辑→保存→重开→回读→重渲染→复验） | 🟡 部分 | 覆铜创建 + 重开复验已实测；修改走线/标签/器件并经循环封存未做 |
| **自研布线器**（单网络多层 A*、电源线粗、避让已有铜、结果经 EDA DRC 回归） | ✅ v0.3.2（副本） | 副本上累计布了 9 条 / 4 个网络（VIN_SOLAR 0.8、VIN_PROT 0.8×2、5V_SYS 1.2×2+1.0×2+0.6、5V_PI 1.2 焊盘对焊盘），重开 DRC 0；支持同网过孔与同网通孔焊盘端点；仅内层 L15/L16、MIPI 开窗靠候选剔除、不是整板自动布线 |
| 整板自研布线 / 顶层底层走线 / 精确盘形避让 / 开窗几何内核 | ⬜ 下一步 | 见 Case E 与 `docs/cases/pcb-live.md` 边界 |
| 更大的真实意图 golden 表 | ⬜ 下一步 | 目前真实案例只跑了观察/评审，未做 `V-INTENT-NETLIST` 全板比对 |
| ngspice 子电路仿真、热/机械/3D 见证 | ⬜ 计划 | 见验证矩阵 |
| 另一双眼睛：跨模型评审器 + 多模型兼容性记录 | ⬜ 计划 | 同一版本、同一测试集，实测通过才计数 |
| 测量/绘制动作的更多原语（布线、铺铜、封装替换） | ⬜ 计划 | 当前离线动作仅 `set_pin_net` / `move_text` |

## 许可

MIT，见 [LICENSE](LICENSE)。
