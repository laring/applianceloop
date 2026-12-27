#!/usr/bin/env python3
"""加湿器 · 结构装配检查（CadQuery）：底座（含水隔板）、PCB 与真实布板器件、雾化模块、水箱。
器件位置、占位与高度取自 pcb/poc_power/board_layout.json（由 pcb/build_board.py 生成）。
检查：逐器件与底座干涉；底面器件到底板、顶面器件与模块到水隔板的净空（水电分隔）；模块与器件的叠放间隙；
      按键与状态灯的孔是否避开水箱座；PCB 与内壁间隙；USB-C 缩进。
输出: mech/humidifier_assembly.step；退出码: 有 FAIL 时为 1"""
import json
import math
import sys
from pathlib import Path

import cadquery as cq
import yaml

ROOT = Path(__file__).resolve().parent.parent
spec = yaml.safe_load((ROOT / "spec/product.yaml").read_text(encoding="utf-8"))
b, mod, tank, ph = spec["mech"]["base"], spec["mech"]["module"], spec["mech"]["tank"], spec["mech"]["plate_holes"]
pcb_ = spec["electrical"]["pcb"]
lay = json.loads((ROOT / "pcb/poc_power/board_layout.json").read_text(encoding="utf-8"))
R_out, wall, H = b["dia_mm"] / 2, b["wall_mm"], b["h_mm"]
R_in, floor, plate = R_out - wall, b["floor_mm"], b["plate_mm"]
z_under = H - plate                                           # 水隔板下表面
z_pcb_bot = floor + b["pcb_standoff_mm"]
z_pcb_top = z_pcb_bot + pcb_["thickness_mm"]
R_pcb, R_tank = pcb_["diameter_mm"] / 2, tank["outer_dia_mm"] / 2
max_rec = spec["mech"]["base_layout"]["max_port_recess_mm"]
PLATE_MIN_GAP, STACK_MIN_GAP = 3.0, 1.0                       # 水隔板下的最小净空、模块与器件的最小叠放间隙（假设）


def cyl(r, h, z0=0.0):
    return cq.Workplane("XY").workplane(offset=z0).circle(r).extrude(h)


def box(x0, y0, x1, y1, z0, h):
    return cq.Workplane("XY").box(x1 - x0, y1 - y0, h).translate(((x0 + x1) / 2, (y0 + y1) / 2, z0 + h / 2))


def overlap(a, c):
    try:
        return a.intersect(c).val().Volume()
    except Exception:
        return 0.0


by_ref = {p["ref"]: p for p in lay["parts"]}
usb = by_ref["J1"]
z_usb = z_pcb_top + 1.63
uo = b["usb_opening_mm"]
shell = cyl(R_out, H).cut(cyl(R_in, z_under - floor, floor))                       # 实心圆柱，挖出电子舱，顶部留水隔板
shell = shell.cut(box(-uo["w"] / 2, -R_out - 1, uo["w"] / 2, -R_in + 1, z_usb - uo["h"] / 2, uo["h"]))
for ref, d in (("SW1", ph["button_dia_mm"]), ("D2", ph["led_dia_mm"]), ("D3", ph["led_dia_mm"])):   # 按键与状态灯的孔
    p = by_ref[ref]
    shell = shell.cut(cq.Workplane("XY").workplane(offset=z_under - 0.1).center(p["x"], p["y"]).circle(d / 2).extrude(plate + 0.2))
pcb = cyl(R_pcb, pcb_["thickness_mm"], z_pcb_bot)
tank_s = cyl(R_tank, tank["usable_h_mm"] + 10, H).cut(cyl(R_tank - tank["wall_mm"], tank["usable_h_mm"] + 10 - 1.5, H + 1.5))

fails, notes, solids = [], [], []
top_min, bot_min = (1e9, ""), (1e9, "")
for p in lay["parts"]:
    x0, y0, x1, y1 = p["bbox"]
    h = p["height_mm"]
    s = box(x0, y0, x1, y1, z_pcb_top if p["side"] == "top" else z_pcb_bot - h, h)
    solids.append((p["ref"], s))
    v = overlap(shell, s)
    if v > 1e-3:
        fails.append(f"{p['ref']} 与底座干涉 {v:.1f} mm³")
    if p["side"] == "top":
        m = z_under - (z_pcb_top + h)
        if m < PLATE_MIN_GAP:
            fails.append(f"{p['ref']}（顶面）高 {h:.1f} mm，距水隔板仅 {m:.2f} mm（要求不少于 {PLATE_MIN_GAP} mm）")
        top_min = min(top_min, (m, p["ref"]))
    else:
        m = z_pcb_bot - h - floor
        if m < 0.5:
            fails.append(f"{p['ref']}（底面）高 {h:.1f} mm，距底板仅 {m:.2f} mm")
        bot_min = min(bot_min, (m, p["ref"]))
notes.append(f"真实布板：{len(lay['parts'])} 个器件已逐个检查干涉；顶面最紧 {top_min[1]} 距水隔板余 {top_min[0]:.1f} mm，底面最紧 {bot_min[1]} 余 {bot_min[0]:.1f} mm")

# 雾化模块叠放在 PCB 上方：与下方器件的间隙、与水隔板的净空、与内壁的关系
mx0, mx1 = mod["x_mm"] - mod["l_mm"] / 2, mod["x_mm"] + mod["l_mm"] / 2
my0, my1 = mod["y_mm"] - mod["w_mm"] / 2, mod["y_mm"] + mod["w_mm"] / 2
m_bot = z_pcb_top + mod["gap_above_pcb_mm"]
module = box(mx0, my0, mx1, my1, m_bot, mod["h_mm"])
under = [p for p in lay["parts"] if p["side"] == "top" and not (p["bbox"][2] < mx0 or p["bbox"][0] > mx1 or p["bbox"][3] < my0 or p["bbox"][1] > my1)]
tallest = max(under, key=lambda p: p["height_mm"]) if under else None
stack = m_bot - (z_pcb_top + (tallest["height_mm"] if tallest else 0))
notes.append(f"雾化模块（假设外形 {mod['l_mm']}×{mod['w_mm']}×{mod['h_mm']} mm）距下方最高器件 {tallest['ref'] if tallest else '无'} {stack:.1f} mm，距水隔板 {z_under - (m_bot + mod['h_mm']):.1f} mm")
if stack < STACK_MIN_GAP:
    fails.append(f"雾化模块与其下方器件 {tallest['ref']} 的间隙仅 {stack:.1f} mm")
if z_under - (m_bot + mod["h_mm"]) < PLATE_MIN_GAP:
    fails.append(f"雾化模块顶面距水隔板仅 {z_under - (m_bot + mod['h_mm']):.1f} mm（要求不少于 {PLATE_MIN_GAP} mm）")
if overlap(shell, module) > 1e-3:
    fails.append("雾化模块与底座干涉")
if max(math.hypot(x, y) for x in (mx0, mx1) for y in (my0, my1)) > R_in - 0.5:
    fails.append("雾化模块超出电子舱内壁")

# 按键与状态灯的孔避开水箱座，且不超出底座外缘
for ref, d in (("SW1", ph["button_dia_mm"]), ("D2", ph["led_dia_mm"]), ("D3", ph["led_dia_mm"])):
    p = by_ref[ref]
    rr = math.hypot(p["x"], p["y"])
    if rr - d / 2 < R_tank + ph["edge_mm"] or rr + d / 2 > R_out - ph["edge_mm"]:
        fails.append(f"{ref} 的孔（半径位置 {rr:.1f} mm）落在水箱座 {R_tank} mm 或底座外缘之外的禁区")
notes.append(f"孔位半径 {min(math.hypot(by_ref[r]['x'], by_ref[r]['y']) for r in ('SW1','D2','D3')):.1f}–{max(math.hypot(by_ref[r]['x'], by_ref[r]['y']) for r in ('SW1','D2','D3')):.1f} mm（水箱座 {R_tank} mm，底座外缘 {R_out} mm）")
clr = R_in - R_pcb
notes.append(f"PCB 与内壁间隙 {clr:.1f} mm")
if clr < 0.5:
    fails.append(f"PCB 与内壁间隙仅 {clr:.2f} mm")
recess = R_out - abs(usb["bbox"][1])
notes.append(f"USB-C 缩进 {recess:.1f} mm（允许 {max_rec} mm）")
if recess > max_rec + 1e-6:
    fails.append(f"USB-C 缩进 {recess:.1f} mm，超过允许 {max_rec} mm")

print("== 加湿器装配检查 ==")
for n in notes:
    print("  ·", n)
print("干涉检查:", "通过" if not any("干涉" in f for f in fails) else "不通过")
for f in fails:
    print("[FAIL]", f)
asm = cq.Assembly()
for nm, obj, col in [("base", shell, (0.92, 0.92, 0.92)), ("pcb", pcb, (0.1, 0.5, 0.2)), ("module", module, (0.4, 0.6, 0.9)), ("tank", tank_s, (0.8, 0.9, 1.0))]:
    asm.add(obj, name=nm, color=cq.Color(*col))
for ref, s in solids:
    asm.add(s, name=ref, color=cq.Color(0.5, 0.5, 0.6))
asm.save(str(ROOT / "mech/humidifier_assembly.step"))
print("已导出: mech/humidifier_assembly.step")
sys.exit(1 if fails else 0)
