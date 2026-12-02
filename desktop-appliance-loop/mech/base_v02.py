#!/usr/bin/env python3
"""lit 桌面风扇 · 底座结构 v0.2（由 spec/product.yaml 驱动）
上壳(倒杯形) + 底板 + 2 个 PCB 安装柱 + PCB + USB-C/按键/LED 器件占位，
含按键孔、LED 孔、USB-C 开孔。检查：干涉、器件高度、PCB 角部间隙、USB-C 接口缩进。
坐标：原点在底座中心底面；X 左右，Y 前后（前为 -Y），Z 向上。
器件尺寸为占位假设，须以数据表为准。
用法: python mech/base_v02.py
"""
import json
import math
import sys
from pathlib import Path

import cadquery as cq
import yaml

ROOT = Path(__file__).resolve().parent.parent
spec = yaml.safe_load((ROOT / "spec/product.yaml").read_text(encoding="utf-8"))
m, pcb = spec["mech"], spec["electrical"]["pcb"]
wall = float(m["wall_thickness_mm"])
base_d, base_h = float(m["stack"]["base_dia_mm"]), float(m["stack"]["base_h_mm"])
gap = float(m["base_layout"]["pcb_gap_to_top_mm"])
ovh = float(m["base_layout"]["usb_overhang_mm"])
max_rec = float(m["base_layout"]["max_port_recess_mm"])
L, W, T = (float(pcb["size_mm"]["l"]), float(pcb["size_mm"]["w"]), float(pcb["thickness_mm"]))
holes = pcb["mount_holes"]

R, ri = base_d / 2, base_d / 2 - wall
top_in = base_h - wall                       # 上壳内顶面 z
z_top = top_in - gap                         # PCB 元件面 z
z_bot = z_top - T
corner_clr = 1.0                             # PCB 角部到内壁的目标间隙（假设）
chamfer = float(pcb.get("front_chamfer_mm", 0) or 0)
if chamfer > 0:
    y_f = -(R - max_rec) + ovh               # 令 USB-C 缩进恰为允许值
else:
    y_f = -math.sqrt((ri - corner_clr) ** 2 - (L / 2) ** 2)   # PCB 前缘 y
cy = y_f + W / 2                             # PCB 中心 y

# 器件占位尺寸（假设，待数据表）：宽 x 深 y 高 z
USB = (8.94, 7.35, 3.26)
SW = (6.0, 6.0, float(m["base_layout"].get("button_max_height_mm", 5.0)))   # 高度取自 spec
LED = (3.2, 1.6, 1.1)
_pl = pcb["placement_mm"]
BTN_X, BTN_Y = float(_pl["button"]["x"]), float(_pl["button"]["y"])      # PCB 局部坐标，取自 spec
LED_X, LED_Y = float(_pl["led"]["x"]), float(_pl["led"]["y"])

def box(w, d, h, x, y, z0):
    return cq.Workplane("XY").box(w, d, h).translate((x, y, z0 + h / 2))

def cyl(dia, h, x, y, z0):
    return cq.Workplane("XY").workplane(offset=z0).center(x, y).circle(dia / 2).extrude(h)

# --- 零件 ---
shell = cq.Workplane("XY").circle(R).extrude(base_h).cut(cq.Workplane("XY").circle(ri).extrude(top_in))
for h in holes:                                           # 安装柱：外径 6，预孔 2.2（假设）
    boss = (cq.Workplane("XY").workplane(offset=z_top).center(h["x"], cy + h["y"])
            .circle(3.0).circle(1.1).extrude(top_in - z_top))
    shell = shell.union(boss)
shell = shell.cut(cyl(8.0, wall + 0.2, BTN_X, cy + BTN_Y, top_in - 0.1))      # 按键孔
shell = shell.cut(cyl(3.0, wall + 0.2, LED_X, cy + LED_Y, top_in - 0.1))      # LED 孔
z_usb = z_top + USB[2] / 2
shell = shell.cut(box(9.8, 6.0, 3.8, 0, -(R - wall / 2), z_usb - 1.9))  # USB-C 开孔（前壁）
plate = cq.Workplane("XY").circle(ri - 0.2).extrude(2.0)

if chamfer > 0:
    pcb_pts = [(-L / 2, cy + W / 2), (L / 2, cy + W / 2), (L / 2, y_f + chamfer),
               (L / 2 - chamfer, y_f), (-L / 2 + chamfer, y_f), (-L / 2, y_f + chamfer)]
else:
    pcb_pts = [(-L / 2, y_f), (L / 2, y_f), (L / 2, y_f + W), (-L / 2, y_f + W)]
board = cq.Workplane("XY").workplane(offset=z_bot).polyline(pcb_pts).close().extrude(T)
for h in holes:
    board = board.cut(cyl(float(h["dia_mm"]), T + 0.2, h["x"], cy + h["y"], z_bot - 0.1))
y_tip = y_f - ovh
usb = box(USB[0], USB[1], USB[2], 0, y_tip + USB[1] / 2, z_top)
sw = box(SW[0], SW[1], SW[2], BTN_X, cy + BTN_Y, z_top)
led = box(LED[0], LED[1], LED[2], LED_X, cy + LED_Y, z_top)

# --- 检查 ---
def overlap(a, b):
    try:
        return a.intersect(b).val().Volume()
    except Exception:
        return 0.0

fails, notes = [], []
for name, part in [("PCB", board), ("USB-C", usb), ("按键", sw), ("LED", led)]:
    v = overlap(shell, part)
    if v > 1e-3:
        fails.append(f"{name} 与上壳干涉 {v:.1f} mm³")
# ---- 用真实布板结果（pcb/build_board.py 输出）替换占位体块 ----
LAYOUT = None
lp = ROOT / "pcb/poc_power/board_layout.json"
if lp.exists():
    LAYOUT = json.loads(lp.read_text(encoding="utf-8"))
    min_top = min_bot = 1e9
    worst_top = worst_bot = ""
    for part in LAYOUT["parts"]:
        x0, y0, x1, y1 = part["bbox"]
        h = part["height_mm"]
        z0 = z_top if part["side"] == "top" else z_bot - h
        solid = box(x1 - x0, y1 - y0, h, (x0 + x1) / 2, cy + (y0 + y1) / 2, z0)
        v = overlap(shell, solid)
        if v > 1e-3:
            fails.append(f"{part['ref']} 与上壳干涉 {v:.1f} mm³")
        if part["side"] == "top":
            margin = top_in - (z_top + h)
            need = 0.5 if part["ref"] == "SW1" else 0.3
            if margin < need:
                fails.append(f"{part['ref']} 高 {h:.2f} mm，距内顶面仅 {margin:.2f} mm")
            if margin < min_top:
                min_top, worst_top = margin, part["ref"]
        else:
            margin = z_bot - h - 2.0
            if margin < 0.5:
                fails.append(f"{part['ref']}（底面）伸出 {h:.1f} mm，距底板仅 {margin:.2f} mm")
            if margin < min_bot:
                min_bot, worst_bot = margin, part["ref"]
    notes.append(f"真实布板：{len(LAYOUT['parts'])} 个器件已逐个检查干涉；顶面最紧 {worst_top} 余 {min_top:.2f} mm，底面最紧 {worst_bot} 余 {min_bot:.1f} mm")
    sw_part = next(q for q in LAYOUT["parts"] if q["ref"] == "SW1")
    if abs(sw_part["x"] - BTN_X) > 0.05 or abs(sw_part["y"] - BTN_Y) > 0.05:
        fails.append("布板中的按键位置与 spec 不一致")
notes.append(f"PCB 悬挂：元件面 z={z_top:.1f}，上壳内顶面 z={top_in:.1f}，净空 {gap:.1f} mm")
notes.append(f"按键占位高 {SW[2]:.1f} mm，距内顶面余 {gap - SW[2]:.1f} mm（须与按键帽行程核对）")
if gap - SW[2] < 0.5:
    fails.append(f"按键高度 {SW[2]:.1f} mm 与净空 {gap:.1f} mm 余量不足")
clr_actual = ri - max(math.hypot(x, y) for x, y in pcb_pts)
notes.append(f"PCB 角部到内壁最小间隙 {clr_actual:.2f} mm，PCB 前缘 y={y_f:.1f}，前角倒角 {chamfer:.0f} mm")
if clr_actual < 0.5:
    fails.append(f"PCB 角部与内壁间隙仅 {clr_actual:.2f} mm")
notes.append(f"板下净空到底板 {z_bot - 2.0:.1f} mm")

if LAYOUT:
    j1 = next(q for q in LAYOUT["parts"] if q["ref"] == "J1")
    y_tip = cy + j1["bbox"][1]                  # 真实布板中 USB-C 的前端
recess = R - abs(y_tip)                       # USB-C 前端到外表面的距离
if recess > max_rec:
    fails.append(f"USB-C 缩进 {recess:.1f} mm，超过允许 {max_rec:.1f} mm")
    # 备选 1：PCB 前角倒角
    y_new = -(R - max_rec) + ovh
    need = (ri - corner_clr) ** 2 - y_new ** 2
    c = L / 2 - math.sqrt(need) if need > 0 else float("nan")
    # 备选 2：保持 PCB 外形，加大底座
    r_need = math.hypot(L / 2, abs(y_new)) + corner_clr + wall
    notes.append(f"备选A 前角倒角约 {c:.1f} mm（前缘宽剩约 {L - 2 * c:.0f} mm，USB-C 宽 {USB[0]:.1f} mm）→ 回流 pcb")
    notes.append(f"备选B 底座直径加大到约 {2 * r_need:.0f} mm（当前包络宽 {spec['mech']['envelope_mm']['w']} mm）→ 回流 mech/Q11")
    notes.append("备选C 底座前侧做局部平台/凸台，使接口靠近外表面 → 回流 mech/id")

print("== 底座 v0.2 检查 ==")
for n in notes:
    print("  ·", n)
print("干涉检查:", "通过" if not any("干涉" in f for f in fails) else "不通过")
for f in fails:
    print("[FAIL]", f)

# --- 导出 ---
asm = cq.Assembly()
for nm, obj, col in [("shell", shell, (0.92, 0.92, 0.92)), ("plate", plate, (0.75, 0.75, 0.75)),
                     ("pcb", board, (0.1, 0.5, 0.2)), ("usb_c", usb, (0.6, 0.6, 0.7)),
                     ("button", sw, (0.9, 0.5, 0.1)), ("led", led, (0.9, 0.2, 0.2))]:
    asm.add(obj, name=nm, color=cq.Color(*col))
out = ROOT / "mech/lit_base_v02.step"
asm.save(str(out))
print("已导出:", out.relative_to(ROOT))

# --- 俯视示意图（英文标注，避免字体缺失）---
try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle, Polygon, Rectangle
    fig, ax = plt.subplots(figsize=(6, 6), dpi=150)
    ax.add_patch(Circle((0, 0), R, fill=False, lw=2))
    ax.add_patch(Circle((0, 0), ri, fill=False, lw=1, ls="--"))
    ax.add_patch(Polygon(pcb_pts, closed=True, fc="#cfe8d5", ec="g"))
    ax.add_patch(Rectangle((-USB[0] / 2, y_tip), USB[0], USB[1], fc="#9aa", ec="k"))
    ax.add_patch(Circle((BTN_X, cy + BTN_Y), 4, fc="#f5a742", ec="k"))
    ax.add_patch(Circle((LED_X, cy + LED_Y), 1.5, fc="#e33", ec="k"))
    for h in holes:
        ax.add_patch(Circle((h["x"], cy + h["y"]), 1.35, fc="w", ec="k"))
    ax.annotate("", xy=(0, -R), xytext=(0, y_tip), arrowprops=dict(arrowstyle="<->", color="r"))
    ax.text(3, (-R + y_tip) / 2, f"recess {recess:.1f} mm", color="r", fontsize=8, va="center")
    ax.text(0, cy + 8, f"PCB {L:.0f}x{W:.0f}, chamfer {chamfer:.0f}", ha="center", fontsize=8)
    ax.text(0, -R - 6, "FRONT (USB-C side)", ha="center", fontsize=8)
    ax.set_xlim(-R - 8, R + 8); ax.set_ylim(-R - 12, R + 8); ax.set_aspect("equal")
    ax.set_title("lit base v0.2 - top view (shell removed)", fontsize=10)
    fig.savefig(ROOT / "mech/base_layout_top.png"); plt.close(fig)
    print("已导出: mech/base_layout_top.png")
except Exception as e:
    print("示意图未生成:", e)

sys.exit(1 if fails else 0)
