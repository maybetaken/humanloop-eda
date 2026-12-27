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
