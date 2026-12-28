"""HumanLoop-EDA: 看 → 想 → 画 → 查 → 磨 的 PCB/原理图设计闭环。

v0.3 提供：
  - intent 规格与 golden 网表（intent.py）
  - 快照/问题/检查结果模型（model.py）
  - 渲染读图、EDA 回读归一化（observer.py / eda.py）
  - 确定性评审规则（critic.py）
  - 独立验证矩阵（verifier.py）
  - 事务化局部修复（actor.py）
  - 五拍循环控制器与证据落盘（loop.py）
  - 真实 PCB 图元/铜宽/覆铜/DRC 只读观察（eda_pcb.py / pcb.py）
  - 自研单网络多层网格 A* 布线器（router.py）
"""

__version__ = "0.3.2"
