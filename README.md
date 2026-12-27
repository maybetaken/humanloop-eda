# HumanLoop-EDA

**让 AI 像工程师一样做板：看 → 想 → 画 → 查 → 磨。**

不是"生成一段 API 调用然后祈祷 DRC 通过"，而是一个带眼睛、有意图、会局部返工、用多种独立见证互相验证的 PCB 设计闭环。
`#嘉立创EDA AI生态热身赛`

> 状态：v0.1（2026-12-27 立项）。离线五拍闭环、确定性评审、验证矩阵、真实 EDA 只读回读已跑通；真实 EDA **写回修复**、多模型评审与更多验证见证见[路线](#路线与未完成项)。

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
| `V-SPICE` / `V-THERMAL` / `V-MECH` / `V-VISUAL-REVIEW` | ngspice、热计算/实测、STEP 装配、渲染图人工/VLM 复核 | 各自工具 | — | — | ⬜ 计划中 |

完整定义、字段与边界见 [`docs/verification-matrix.md`](docs/verification-matrix.md)。

## 快速开始

仅需 Python 3.9+ 标准库；实时 EDA 功能另需本机安装嘉立创 EDA 专业版 ≥ 4.1.70。

```bash
git clone https://github.com/maybetaken/humanloop-eda.git
cd humanloop-eda

# 1) 跑通离线五拍闭环示例（带缺陷快照 → 2 轮收敛 FROZEN）
python3 -m humanloop run \
  --intent examples/led_5v/intent.json \
  --snapshot examples/led_5v/broken_snapshot.json \
  --out runs/led_5v
cat runs/led_5v/summary.md

# 2) 运行全部自动化测试（3 个案例文件，21 项测试）
python3 -m unittest discover -s tests -t . -v

# 3) 真实 EDA 只读观察（会复制工程再打开副本，不碰原工程）
python3 tests/live_eda_smoke.py \
  "/path/to/YourProject/YourProject.eprj3" runs/live
```

实时观察需要能启动嘉立创 EDA 桌面端；可用环境变量 `LCEDA_PRO_EXE` 指定 CLI 可执行文件路径。

## 三个可运行测试案例

| 案例 | 文件 | 运行命令 | 预期结果 |
|---|---|---|---|
| **A 自修复闭环** | `tests/test_case_a_self_repair_loop.py` | `python3 -m unittest tests.test_case_a_self_repair_loop -v` | 4 项通过：带 4 个阻断问题的快照经 6 处局部编辑、2 轮收敛为 `FROZEN`；要求原生 ERC 但缺证据时 `STALLED` 不封存；原生 ERC 有 error 时阻断；对已修好的快照幂等、一轮封存 |
| **B 缺陷注入** | `tests/test_case_b_fault_injection.py` | `python3 -m unittest tests.test_case_b_fault_injection -v` | 8 项通过：错网络、漏连 NC、LED 反接、悬空网络、文字重叠、文字出框、位号重复等 7 类注入缺陷全部被抓住，缺陷逃逸率 0 |
| **C 验证矩阵** | `tests/test_case_c_verification_matrix.py` | `python3 -m unittest tests.test_case_c_verification_matrix -v` | 9 项通过：IPC-2221 线宽参考值（1A/10°C/1oz/外层 ≈ 0.300mm、3A ≈ 1.367mm）；ampacity FAIL/PASS/WARN/BLOCKED 四态；缺证据永远 BLOCKED；未声明的未知 required 检查阻断；原生 warning 不等于 PASS；UART TX/RX 互换被 golden 比对抓住；EDA 网表归一化（空网络/NC → 未连接）；SVG 文字解析与版式规则 |

注：Case A 的 `examples/led_5v` 是**离线逻辑演示**（合成快照，不含真实 EDA 检查回执），所以其 intent 没把原生 ERC/DRC 列为 required；真实流程必须把它们列入 `verification.required`，见 [`SKILL.md`](SKILL.md)。

## 真实 EDA 实测（只读）

2026-12-27 在本机 macOS + 嘉立创 EDA 专业版 **V4.1.140** 上，对一个真实 4 层载板工程副本运行 `tests/live_eda_smoke.py`：

- 官方 CLI headless `half_offline` 打开副本 → 回读网表 **144 器件 / 464 引脚 / 82 网络**；
- 元数据 + 真实回读显示 **9 页原理图、1626 个 SVG 文字对象**，9 页全部栅格化为 PNG；
- 原生检查回执：`sch_Drc.check` **0 error / 1 warning**（`ATTRMATCHCODE` ×1），`pcb_Drc.check` **0 error / 0 warning**；
- 版式评审：**105 个文字碰撞候选**（全部为 `warn`，估算文字框，需看图复核）。

证据与截图：[`docs/cases/real-rpi5.md`](docs/cases/real-rpi5.md)。这一步证明了"眼睛"是真实的：数据来自 EDA 回读，不是离线猜格式。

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
  __main__.py   run / observe / critique / verify
examples/led_5v/          离线闭环示例：意图 + 带缺陷快照
tests/                    3 个案例 + 实时 EDA 冒烟脚本
docs/                     验证矩阵、真实 EDA 实测记录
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
| **真实 EDA 写回修复闭环**（编辑→保存→重开→回读→重渲染→复验） | ⬜ 下一步 | 复用官方 CLI Source API（`updateNetLabel` / `component.update` 等），写后必须等待异步刷新并回读 |
| 更大的真实意图 golden 表 | ⬜ 下一步 | 目前真实案例只跑了观察/评审，未做 `V-INTENT-NETLIST` 全板比对 |
| ngspice 子电路仿真、热/机械/3D 见证 | ⬜ 计划 | 见验证矩阵 |
| 另一双眼睛：跨模型评审器 + 多模型兼容性记录 | ⬜ 计划 | 同一版本、同一测试集，实测通过才计数 |
| 测量/绘制动作的更多原语（布线、铺铜、封装替换） | ⬜ 计划 | 当前离线动作仅 `set_pin_net` / `move_text` |

## 许可

MIT，见 [LICENSE](LICENSE)。

## 参赛说明

- 参赛话题：`#嘉立创EDA AI生态热身赛`
- 赛道：AI Agent 赛道（Workflow / Skill）
- 本项目为赛事期间（2026-12-27）新立项的独立仓库；开发过程与后续迭代保留在本仓库的提交记录中。
