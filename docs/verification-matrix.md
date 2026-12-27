# 验证矩阵（v0.1）

每个检查都必须回答四个问题：**用什么证据、谁有资格下结论、证明了什么、没证明什么**。
缺输入一律 `BLOCKED`；`PASS` 只在声明范围内有效。

| 检查 | 输入 | 判定 | authority | 证明 | 不证明 | 状态 |
|---|---|---|---|---|---|---|
| `V-INTENT-NETLIST` | intent golden 引脚表、快照回读网表 | 器件集合/引脚集合/每脚网络逐项比对，任一不同 → `FAIL` | 本仓库确定性比对 | 落图与意图一致；发现错脚、漏连、多出网络、TX/RX 互换 | 意图本身是否符合 datasheet/需求（需人审 intent） | ✅ |
| `V-SINGLE-PIN-NET` | 快照网表 | 任意非 NC 网络端点数为 1 → `FAIL`（`allowed_single_pin_nets` 可显式豁免） | 本仓库结构检查 | 悬空/半截网络 | 网络是否有电气意义 | ✅ |
| `V-TEXT-LAYOUT` | 渲染 SVG 的 `<text>` 与 viewBox | 文字估算框交集/小框 ≥ 25% → 碰撞候选；框越出页面 → `FAIL`；无渲染文字 → `BLOCKED` | 本仓库版式检查（估算，需看图复核） | 明显的文字碰撞与越界 | 精确排版质量；估算字宽（ASCII 0.58em / CJK 1em）会漏报或误报 | ✅ |
| `V-AMPACITY` | intent `constraints.ampacity[]`：net、电流、允许温升、铜厚、层、实际线宽 | 用 IPC-2221 算所需线宽：实际 < 需求 → `FAIL`；余量 < 20% → `WARN`；缺实际宽度/网络不存在 → `BLOCKED` | 本仓库计算（一阶筛查，非签核） | 电源线宽是否"大概够粗" | 铺铜散热、过孔载流、脉冲、铜厚公差、实测温升 | ✅ |
| `V-ERC-NATIVE` | 快照 `native.erc`（来自 `eda.sch_Drc.check`） | errors>0 → `FAIL`；warnings>0 → `WARN`；缺回执 → `BLOCKED` | 嘉立创 EDA（本仓库只转录与门禁） | 原生规则范围内无 error；warning 必须解释 | 原生规则之外的问题 | ✅（真实 EDA 经官方 CLI） |
| `V-DRC-NATIVE` | 快照 `native.drc`（来自 `eda.pcb_Drc.check`） | 同上 | 嘉立创 EDA | 原生 PCB DRC 结果 | 载流、热、EMC、装配 | ✅（同上） |
| `V-PCB-DRC` | 实际 PCB 原生 DRC 回执（`pcb_Drc.check(true,false,true)`） | `[]` → PASS；非空 → FAIL（附前 5 条）；未取到 → BLOCKED | 嘉立创 EDA | 原生规则下 PCB 无违规（含连通/间距/孔/板边） | 载流、热、EMC、装配；以及"用了多少粗铜" | ✅（经官方 CLI 只读回读） |
| `V-POUR` | `pcb_PrimitivePour.getAll()` 边框数与 `pcb_PrimitivePoured.getAll()` 填充岛数 | 0 边框 → FAIL；有边框但 0 铜皮（没有重建）→ FAIL；每个边框都有 ≥1 填充岛 → PASS | humanloop PCB 观察 | 板上真的有覆铜，且覆铜已生成铜皮 | 覆铜连通性/热焊盘/载流/压降；开窗是否被排除需看图 | ✅（真实 EDA 副本实测） |
| `V-POWER-WIDTH` | 各电源网络走线线宽分布 + 填充多边形短边；对比 IPC-2221 需求宽度 | 上界代理 < 需求 → FAIL；余量 <20% → WARN；≥1.2×需求 → PASS；网络无铜 → BLOCKED | humanloop 计算（代理，非载流签核） | 抓"明显太细"的电源网络：没有任何一段走线或填充达到需求宽度 | 连续载流、过孔载流、铜厚公差、温升；多边形短边是上界 | ✅（纯函数 + 真实 PCB 数据可算） |
| `V-SPICE` | 子电路模型/网表 | 计划：ngspice 仿真电源/滤波/时序子电路，与指标对比 | ngspice + 项目声明的模型 | 线性/开关电路的数值行为 | 模型未覆盖的寄生效用、布局寄生 | ⬜ 计划 |
| `V-THERMAL` | 功耗、θJA、环境温度 | 计划：按器件手册算结温/温升并对照降额 | 计算 + 项目声明 | 热的一阶可行性 | 实测温升、风道/装配 | ⬜ 计划 |
| `V-MECH` | 板框/限高/接插件/STEP | 计划：3D 装配与插合方向检查 | CAD/人工评审 | 机械干涉 | 公差与实物装配 | ⬜ 计划 |
| `V-VISUAL-REVIEW` | 渲染 PNG + 局部裁剪 | 计划：换一个模型按评分表（可读性/信号流/可制造性）给问题清单 | 另一模型/人 | 可读性与审美 | 电气正确性 | ⬜ 计划 |
| `V-REGRESSION` | 改动前/后快照与全部检查结果 | 计划：每次改动必须全矩阵重跑，任一退化 → 回滚 | 本仓库 | 修 A 不坏 B | — | ⬜ 计划 |

## 封存门禁

`gate(checks, intent)`：

- 只对 `intent.verification.required` 列出的检查做封存门禁；
- required 中任一 `FAIL` 或 `BLOCKED` → 不可封存；
- required 里出现未实现的检查名 → 该检查记 `BLOCKED` 并阻断；
- 未列入 required 的检查仍会运行并展示（例如离线演示里的 `V-ERC-NATIVE: BLOCKED`），但不阻断；真实项目**必须**把原生检查列入 required；
- 评审问题里 `error`/`warn` 均视为阻断（`info` 不阻断）。

## 权威边界

- `V-ERC-NATIVE` / `V-DRC-NATIVE` 的结论属于嘉立创 EDA，本流程只负责把它取回来、算清 error/warning 数、写进门禁。
- `V-TEXT-LAYOUT` 是估算筛候选，不是精确排版判定；PNG 复核是最终依据。
- `V-AMPACITY` 是经验公式估算，不是载流/热签核。
- 本仓库不声称覆盖功能正确性、SI/PI/EMC、安规、量产良率。
