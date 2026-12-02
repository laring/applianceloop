#!/usr/bin/env python3
"""氛围灯 · 结构装配检查（CadQuery）：底座（含顶板开口与 USB-C 开孔）、PCB、真实布板器件、灯罩。
器件位置、占位与高度取自 pcb/poc_power/board_layout.json（由 pcb/build_board.py 生成）。
检查：逐器件与外壳干涉；顶面器件到顶板、底面器件到底板的净空；灯珠环是否落在底座开口内；
      PCB 与内壁间隙；混光高度；USB-C 接口缩进。
输出: mech/lamp_assembly.step；退出码: 有 FAIL 时为 1"""
import json
import math
import sys
from pathlib import Path

import cadquery as cq
import yaml

ROOT = Path(__file__).resolve().parent.parent
spec = yaml.safe_load((ROOT / "spec/product.yaml").read_text(encoding="utf-8"))
b, d, pcb_ = spec["mech"]["base"], spec["mech"]["diffuser"], spec["electrical"]["pcb"]
lay = json.loads((ROOT / "pcb/poc_power/board_layout.json").read_text(encoding="utf-8"))
led = spec["electrical"]["led"]
R_out, wall, H = b["dia_mm"] / 2, b["wall_mm"], b["h_mm"]
R_in, R_ap, plate = R_out - wall, b["aperture_dia_mm"] / 2, b["top_plate_mm"]
floor_top, z_under = wall, H - plate                      # 底板上表面、顶板下表面
z_pcb_bot = floor_top + b["pcb_standoff_mm"]
z_pcb_top = z_pcb_bot + pcb_["thickness_mm"]
R_pcb = pcb_["diameter_mm"] / 2
max_rec = spec["mech"]["base_layout"]["max_port_recess_mm"]


def cyl(r, h, z0=0.0):
    return cq.Workplane("XY").workplane(offset=z0).circle(r).extrude(h)


def box(x0, y0, x1, y1, z0, h):
    return cq.Workplane("XY").box(x1 - x0, y1 - y0, h).translate(((x0 + x1) / 2, (y0 + y1) / 2, z0 + h / 2))


def overlap(a, c):
    try:
        return a.intersect(c).val().Volume()
    except Exception:
        return 0.0


# 底座：实心圆柱 → 挖内腔 → 顶板开口 → USB-C 开孔 → 按键孔
shell = cyl(R_out, H).cut(cyl(R_in, z_under - floor_top, floor_top)).cut(cyl(R_ap, plate + 0.2, z_under - 0.1))
usb = next(p for p in lay["parts"] if p["ref"] == "J1")
z_usb = z_pcb_top + 1.63
uo = b.get("usb_opening_mm", {"w": 9.8, "h": 3.8})                      # 开孔须容纳封装占位与线缆插头外模（假设）
shell = shell.cut(box(-uo["w"] / 2, -R_out - 1, uo["w"] / 2, -R_in + 1, z_usb - uo["h"] / 2, uo["h"]))
sw = next(p for p in lay["parts"] if p["ref"] == "SW1")
shell = shell.cut(cq.Workplane("XY").workplane(offset=z_under - 0.1).center(sw["x"], sw["y"]).circle(2.2).extrude(plate + 0.2))
pcb = cyl(R_pcb, pcb_["thickness_mm"], z_pcb_bot)
diff = cyl(d["dia_mm"] / 2, d["h_mm"], H).cut(cyl(d["dia_mm"] / 2 - d["wall_mm"], d["h_mm"] - d["wall_mm"], H - 0.001))

fails, notes = [], []
solids, top_min, bot_min = [], (1e9, ""), (1e9, "")
for p in lay["parts"]:
    x0, y0, x1, y1 = p["bbox"]
    h = p["height_mm"]
    z0 = z_pcb_top if p["side"] == "top" else z_pcb_bot - h
    s = box(x0, y0, x1, y1, z0, h)
    solids.append((p["ref"], s))
    v = overlap(shell, s)
    if v > 1e-3:
        fails.append(f"{p['ref']} 与底座干涉 {v:.1f} mm³")
    rmax = max(math.hypot(x, y) for x in (x0, x1) for y in (y0, y1))
    if p["side"] == "top":
        if rmax > R_ap:                                                  # 落在顶板下方的环形区
            m = z_under - (z_pcb_top + h)
            if m < 0.5:
                fails.append(f"{p['ref']}（顶面）高 {h:.1f} mm，距顶板仅 {m:.2f} mm")
            top_min = min(top_min, (m, p["ref"]))
    else:
        m = z_pcb_bot - h - floor_top
        if m < 0.5:
            fails.append(f"{p['ref']}（底面）高 {h:.1f} mm，距底板仅 {m:.2f} mm")
        bot_min = min(bot_min, (m, p["ref"]))
    if p["ref"].startswith("LED") and rmax > R_ap - 0.5:
        fails.append(f"{p['ref']} 超出底座开口（最远 {rmax:.1f} mm，开口半径 {R_ap} mm）")
notes.append(f"真实布板：{len(lay['parts'])} 个器件已逐个检查干涉；顶板下最紧 {top_min[1]} 余 {top_min[0]:.2f} mm，底面最紧 {bot_min[1]} 余 {bot_min[0]:.1f} mm")
clr = R_in - R_pcb
notes.append(f"PCB 与内壁间隙 {clr:.1f} mm")
if clr < 0.5:
    fails.append(f"PCB 与内壁间隙仅 {clr:.2f} mm")
led_top = z_pcb_top + led["height_mm"]
mix = H + d["h_mm"] - d["wall_mm"] - led_top
notes.append(f"混光高度 {mix:.1f} mm（要求不少于 {d['min_mix_mm']} mm）")
if mix < d["min_mix_mm"]:
    fails.append(f"混光高度 {mix:.1f} mm 小于 {d['min_mix_mm']} mm")
tip = -usb["bbox"][1] if usb["bbox"][1] < 0 else usb["bbox"][1]
recess = R_out - abs(usb["bbox"][1])
notes.append(f"USB-C 缩进 {recess:.1f} mm（允许 {max_rec} mm）")
if recess > max_rec:
    fails.append(f"USB-C 缩进 {recess:.1f} mm，超过允许 {max_rec} mm")

print("== 氛围灯装配检查 ==")
for n in notes:
    print("  ·", n)
print("干涉检查:", "通过" if not any("干涉" in f for f in fails) else "不通过")
for f in fails:
    print("[FAIL]", f)
asm = cq.Assembly()
for nm, obj, col in [("base", shell, (0.92, 0.92, 0.92)), ("pcb", pcb, (0.1, 0.5, 0.2)), ("diffuser", diff, (0.95, 0.95, 1.0))]:
    asm.add(obj, name=nm, color=cq.Color(*col))
for ref, s in solids:
    asm.add(s, name=ref, color=cq.Color(0.9, 0.6, 0.2) if ref.startswith("LED") else cq.Color(0.5, 0.5, 0.6))
asm.save(str(ROOT / "mech/lamp_assembly.step"))
print("已导出: mech/lamp_assembly.step")
sys.exit(1 if fails else 0)
