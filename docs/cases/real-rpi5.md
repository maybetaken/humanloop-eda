# 真实 EDA 只读观察案例（2026-12-27）

**对象**：一块真实 4 层载板工程的**副本**（`树莓派5B房车通信载板.eprj3`，9 页原理图 + PCB）。
**目的**：证明 `observer` 的"眼睛"接的是真实嘉立创 EDA，而不是离线猜文件格式。

## 环境

| 项 | 值 |
|---|---|
| 系统 | macOS |
| EDA | 嘉立创EDA(专业版) V4.1.140，官方 CLI：`/Applications/嘉立创EDA(专业版).app/Contents/MacOS/LCEDA-Pro` |
| 会话模式 | `open --headless --mode half_offline` |
| 打开对象 | `workdir/project_copy`（整目录复制的副本；原工程未被打开或修改） |
| 渲染 | SVG zip → 9 张 PNG（无头 Chrome，`--window-size` 取自 SVG 声明宽高） |

## 复现

```bash
python3 tests/live_eda_smoke.py \
  "/path/to/树莓派5B房车通信载板/树莓派5B房车通信载板.eprj3" \
  runs/live-rpi5
```

约 50 秒完成（打开副本、回读、导出 9 页、渲染 9 页、原生 ERC + PCB DRC、关闭会话）。

## 实测结果

| 指标 | 数值 | 来源 |
|---|---:|---|
| 器件 | 144 | `eda.sch_Netlist.getNetlist(ESYS_NetlistType.JLCEDA_PRO)` |
| 引脚 | 464 | 同上（23 个未连接） |
| 网络 | 82 | 同上 |
| 图页 | 9 | 工程 `.eprj3` profile |
| SVG 文字对象 | 1626 | 9 页 SVG 解析 |
| 渲染 PNG | 9/9 页 | 无头 Chrome |
| 原生原理图 ERC | 0 error / 1 warning（`ATTRMATCHCODE` ×1） | `eda.sch_Drc.check(true,false,true)` |
| 原生 PCB DRC | 0 error / 0 warning | `eda.pcb_Drc.check(true,false,true)` |
| 评审问题 | 105 个 `C-TEXT-OVERLAP`（全部 `warn`） | `critic.py` 估算文字框 |

产物见本目录：

- `observe_result.json`：一次观察的机器可读摘要
- `critique_excerpt.json`：评审统计、按页分布、前 15 条问题
- `06_RS485_1.png`：第 6 页真实渲染图（RS485 通道）

## 这说明了什么

1. **眼睛是真实的**：数据来自 EDA 编辑器回读；SVG 是 EDA 导出的，PNG 是它的栅格化结果。
2. **原生 DRC 干净 ≠ 图好读**：原生 ERC/DRC 只有 0 error（1 个库属性 warning），但版式评审给出 105 个文字碰撞候选——它们在渲染图上对应该页大量"引脚名/引脚号/网络标签"挤在一起的位置（例如 U20 左侧 `RO`/`RE#`/`DE`/`DI` 与标签叠印，见 `06_RS485_1.png` 左下区域）。这是"DRC 通过但人读起来费劲"的直接样本。
3. **估算就是估算**：这 105 条全部是 `warn`，基于 Arial 近似字宽（ASCII 0.58em / CJK 1em）与基线偏移（上 0.8em / 下 0.2em）。它用于筛候选，最终需看图复核；工具不把候选说成精确排版结论。

## 没做什么（边界）

- 只读：没有修改副本，没有写回原工程，没有重新导出制造文件。
- 没有为该板建立完整 `intent.json`，因此本案例**没有**运行 `V-INTENT-NETLIST` 全板逐脚比对（`V-AMPACITY` 也因缺声明宽度未运行）。
- 105 条文字碰撞候选尚未逐条在图上确认，也没有自动修复。
- v0.1 的 `eda.py` 没有写回动作；"看→改→重渲染→复验"的真实 EDA 修复闭环见 README 路线图下一步。
