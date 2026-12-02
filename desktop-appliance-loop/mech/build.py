#!/usr/bin/env python3
"""lit 桌面风扇 · 参数化整机骨架（v0.1，仅体块，非真实造型）
读取 spec/product.yaml，生成底座、立柱、头部外壳、风扇框架、PCB 内腔体块，
导出 STEP，并对照包络检查。
用法:
  python mech/build.py                 # 按 spec 生成
  python mech/build.py --fan 92        # 预览换用 92 mm 风扇（不改 spec）
输出: mech/lit_skeleton_<fan>mm.step
坐标: X=左右(l), Y=前后(w), Z=高(h)；头部轴线沿 Y。
"""
import argparse
import math
import sys
from pathlib import Path

import cadquery as cq
import yaml

ROOT = Path(__file__).resolve().parent.parent
ap = argparse.ArgumentParser()
ap.add_argument("--fan", type=float, help="覆盖风扇框架尺寸(mm)，仅用于预览")
args = ap.parse_args()

spec = yaml.safe_load((ROOT / "spec/product.yaml").read_text(encoding="utf-8"))
m = spec["mech"]
fan_size = args.fan or float(m["fan_frame"]["size_mm"])
fan_th = float(m["fan_frame"]["thickness_mm"])
wall = float(m["wall_thickness_mm"])
neck = float(m["stack"]["neck_mm"])
base_h = float(m["stack"]["base_h_mm"])
base_d = float(m["stack"]["base_dia_mm"])
clr = float(m["stack"]["clearance_mm"])
cav = m["pcb_cavity_mm"]
env = m["envelope_mm"]
guard_gap = 10.0                      # 假设：风扇前后各留 10 mm 给网罩与气流

head_out = fan_size * math.sqrt(2) + 2 * clr + 2 * wall
head_in = head_out - 2 * wall
head_depth = fan_th + 2 * guard_gap
head_cz = base_h + neck + head_out / 2

base = cq.Workplane("XY").circle(base_d / 2).extrude(base_h)
column = cq.Workplane("XY").workplane(offset=base_h).circle(14).extrude(neck + head_out / 2)

# 头部：环形外壳，轴线沿 Y
head = (cq.Workplane("XZ").center(0, head_cz).circle(head_out / 2).circle(head_in / 2)
        .extrude(head_depth / 2, both=True))
frame = (cq.Workplane("XY").box(fan_size, fan_th, fan_size)
         .translate((0, 0, head_cz)))
pcb_cavity = (cq.Workplane("XY").box(float(cav["l"]), float(cav["w"]), float(cav["h"]))
              .translate((0, 0, wall + float(cav["h"]) / 2)))

asm = cq.Assembly()
for name, obj, color in [("base", base, (0.9, 0.9, 0.9)), ("column", column, (0.85, 0.85, 0.85)),
                         ("head", head, (0.95, 0.95, 0.95)), ("fan_frame", frame, (0.3, 0.5, 0.9)),
                         ("pcb_cavity", pcb_cavity, (0.2, 0.8, 0.4))]:
    asm.add(obj, name=name, color=cq.Color(*color))

out = ROOT / f"mech/lit_skeleton_{int(fan_size)}mm.step"
asm.save(str(out))

# 包络检查（用体块范围；头部宽度=head_out，进深=max(头部深度, 底座直径)）
size_x = max(head_out, base_d)
size_y = max(head_depth, base_d)
size_z = base_h + neck + head_out
print(f"风扇框架 {fan_size:.0f} mm | 头部外径 {head_out:.1f} | 整机 X×Y×Z = "
      f"{size_x:.0f} × {size_y:.0f} × {size_z:.0f} mm")
print(f"包络(spec)  l×w×h = {env['l']} × {env['w']} × {env['h']} mm")
bad = []
if size_x > env["l"]: bad.append(f"宽 {size_x:.0f} > {env['l']}")
if size_y > env["w"]: bad.append(f"进深 {size_y:.0f} > {env['w']}")
if size_z > env["h"]: bad.append(f"高 {size_z:.0f} > {env['h']}")
cav_ok = math.hypot(cav["l"], cav["w"]) <= base_d - 2 * wall and cav["h"] <= base_h - 2 * wall
print("PCB 内腔放入底座:", "通过" if cav_ok else "不通过")
print("包络检查:", "通过" if not bad else "不通过 → " + "; ".join(bad))
print("已导出:", out.relative_to(ROOT))
sys.exit(1 if (bad or not cav_ok) else 0)
