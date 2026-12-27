#!/usr/bin/env python3
"""由网表（pcb/poc_power/circuit.json）与产品定义生成 spec/bom.csv。
料号来自 pcb/mpn_map.yaml 或产品定义，价格暂缓（填 0）。
用法: python scripts/sync_bom.py
"""
import csv
import json
from collections import OrderedDict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
circ = json.loads((ROOT / "pcb/poc_power/circuit.json").read_text(encoding="utf-8"))
mpn = yaml.safe_load((ROOT / "pcb/mpn_map.yaml").read_text(encoding="utf-8")) or {}
spec = yaml.safe_load((ROOT / "spec/product.yaml").read_text(encoding="utf-8"))

groups = OrderedDict()
for p in sorted(circ["parts"], key=lambda x: (x["ref"][0], int(''.join(c for c in x["ref"] if c.isdigit()) or 0))):
    key = (p["name"], p["value"], p["footprint"])
    groups.setdefault(key, []).append(p["ref"])

rows = []
for (name, value, fp), refs in groups.items():
    info = next((mpn[r] for r in refs if r in mpn), None)
    rows.append([",".join(refs), info["mpn"] if info else "TBD", f"{name} {value}".strip(),
                 fp.split(":")[-1], len(refs), 0, 0, "unknown", "",
                 info["status"] if info else "待选型（占位值，待数据表核对）"])

fan = (spec["electrical"].get("load") or {}).get("fan")
if fan:
    rows.append(["M1", "Noctua NF-A9 5V PWM（参考，仅作参数依据）",
                 f"{fan['size_mm']}mm 5V 4线风扇，满速电流 {fan['current_max_a']} A", "模组", 1, 0, 0, "unknown", "",
                 "参考型号（Q21：量产型号另行选定）"])

# 旧工作区把外购件放在 electrical 下。两个位置同时存在时按位号去重。
parts_by_ref = {}
for part in [*spec.get("external_parts", []), *spec["electrical"].get("external_parts", [])]:
    ref = part["ref"]
    if ref in parts_by_ref and parts_by_ref[ref] != part:
        raise SystemExit(f"外购件 {ref} 定义冲突，请核对 external_parts")
    parts_by_ref[ref] = part
external_parts = parts_by_ref.values()
for component in external_parts:
    rows.append([component["ref"], component.get("mpn") or "TBD", component["description"],
                 component.get("package", "整机部件"), component.get("qty", 1),
                 0, 0, "unknown", component.get("source", ""), component.get("status", "待选型")])

with open(ROOT / "spec/bom.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["ref", "mpn", "description", "package", "qty", "unit_cost_rmb", "moq", "rohs", "source_url", "status"])
    w.writerows(rows)
n_parts = sum(r[4] for r in rows)
n_tbd = sum(1 for r in rows if r[1] == "TBD")
fan_count = int(bool(fan))
print(f"BOM: {len(rows)} 行，{n_parts} 件，料号已录入 {len(rows) - n_tbd - fan_count} 行，"
      f"待选型 {n_tbd} 行，外部部件 {len(external_parts) + fan_count} 行")
