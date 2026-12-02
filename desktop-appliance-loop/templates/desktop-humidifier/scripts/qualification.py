#!/usr/bin/env python3
"""归档当前样机验证状态。真实测量及签名由项目审阅人填写。"""
from pathlib import Path

import yaml

from humidifier_measurements import measurements_confirmed

root = Path(__file__).resolve().parents[1]
spec = yaml.safe_load((root / "spec/product.yaml").read_text(encoding="utf-8"))
entries = {row["id"]: row for row in spec["open_questions"]}
checks = {
    "QH01": "两种 USB-C 方向与默认、1.5 A、3 A 声明。记录满档电流、启动峰值和最低 VBUS。确认运行中降档和故障断电。",
    "QH02": "以计划用水分别测干箱、挂水、最低液位、拆箱、手靠近和开雾干扰。记录干湿极值。拔掉电容探头或浮子模拟断线，检查失电与不自动重启。另测棉芯失水。",
    "QH03": "实物检查加水、溢出、冷凝、倾倒、拆装及清洁。确认积水离开主板与 USB，干腔无进液，雾化驱动端及穿线孔不可触及。",
    "QH04": "核对接插件线序、雾量、连续温升、噪声与供货品号。安全评审覆盖 IEC 60335-2-98 和目标市场的适用要求。",
}
lines = ["# 桌面加湿器样机验证", "", "工作台的电子、结构和固件自动检查记录可随任务查看。以下项目依赖实物与签名。"]
pending = []
for qid, method in checks.items():
    row = entries.get(qid, {})
    review = row.get("confirmation") or {}
    if measurements_confirmed(spec, row):
        status = f"已签署记录（{review['by']}，{review['at']}）"
    else:
        status = "待补实测数据" if row.get("status") == "closed" else "待实物验证"
        pending.append(qid)
    lines.extend(["", f"## {qid} {status}", "", method])
    if qid in pending:
        lines.extend(["", "在工作台的「待确认」填写实测结果与证据，由负责人确认。"])
    else:
        lines.extend(["", "详见工作台保存的原始签署记录。"])
(root / "reports/humidifier_qualification.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
if pending:
    print("[WARN] 样机验证待确认: " + "、".join(pending))
else:
    print("已有样机签署记录。最终放行需工程和合规评审。")
