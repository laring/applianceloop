#!/usr/bin/env python3
"""把实际控制板器件包络放入样机干腔，验证分腔、净空和排水位置。"""
import json
from pathlib import Path
import sys

import cadquery as cq
from PIL import Image, ImageDraw, ImageFont
import yaml

ROOT = Path(__file__).resolve().parents[1]
spec = yaml.safe_load((ROOT / "spec/product.yaml").read_text(encoding="utf-8"))
layout = json.loads((ROOT / "pcb/poc_power/board_layout.json").read_text(encoding="utf-8"))
chassis, reservoir = (spec["mech"][name] for name in ("enclosure", "tank"))
width, depth, height = chassis["size_mm"]
wall, barrier = chassis["wall_mm"], chassis["partition_mm"]
floor, roof, board_z = (chassis[k] for k in ("dry_floor_mm", "dry_roof_z_mm", "board_bottom_z_mm"))
board_top = board_z + spec["electrical"]["pcb"]["thickness_mm"]
board_x, board_y = width / 4 + 0.5, -5
tank_x = -width / 4
tank_w, tank_d, tank_h = reservoir["outer_mm"]
tank_wall = reservoir["wall_mm"]
dry_x0, dry_x1 = barrier / 2, width / 2
y0, y1 = -depth / 2, depth / 2


def box(x0, x1, y0, y1, z0, z1):
    if not all(a < b for a, b in ((x0, x1), (y0, y1), (z0, z1))):
        raise ValueError("尺寸必须给出正体积")
    return cq.Workplane("XY").box(x1 - x0, y1 - y0, z1 - z0).translate(
        ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))


def volume_overlap(a, b):
    return sum(s.Volume() for s in a.intersect(b).vals())


def bounds(item):
    x0, yy0, x1, yy1 = item["bbox"]
    return x0 + board_x, x1 + board_x, yy0 + board_y, yy1 + board_y


parts = {p["ref"]: p for p in layout["parts"]}
usb, button = parts["J1"], parts["SW1"]
ux0, ux1, uy0, _ = bounds(usb)
sx0, sx1, sy0, sy1 = bounds(button)
usb_center = (ux0 + ux1) / 2
usb_open = box(usb_center - 6, usb_center + 6, y0 - 1, y0 + wall + 1, board_top - 0.5, board_top + 5.5)
button_center = ((sx0 + sx1) / 2, (sy0 + sy1) / 2)
button_stem = (cq.Workplane("XY").workplane(offset=board_top + button["height_mm"])
               .center(*button_center).circle(2.2).extrude(roof + wall - board_top - button["height_mm"]))
button_open = (cq.Workplane("XY").workplane(offset=roof - 0.1)
               .center(*button_center).circle(2.6).extrude(wall + 0.2))

dry_cavity = box(dry_x0 + wall, dry_x1 - wall, y0 + wall, y1 - wall, floor, roof)
dry_case = box(dry_x0, dry_x1, y0, y1, 0, roof + wall).cut(dry_cavity).cut(usb_open).cut(button_open)
partition = box(-barrier / 2, barrier / 2, y0, y1, 0, height)

tank_outer = box(tank_x - tank_w / 2, tank_x + tank_w / 2,
                 -tank_d / 2, tank_d / 2, floor, floor + tank_h)
tank_void = box(tank_x - tank_w / 2 + tank_wall, tank_x + tank_w / 2 - tank_wall,
                -tank_d / 2 + tank_wall, tank_d / 2 - tank_wall, floor + tank_wall, floor + tank_h + 1)
tank = tank_outer.cut(tank_void)
# 排水路径模型位于湿侧底部朝外。通水能力待样机确认。
drain = box(tank_x - 7, tank_x + 7, y0 - 2, y0 + 12, 0.5, floor)
wet_tray = box(-width / 2, -barrier / 2, y0, y1, 0, floor).cut(drain)
pad_x = tank_x + tank_w / 2 + 0.2
level = box(pad_x, pad_x + 0.8, -8, 8, reservoir["minimum_level_z_mm"] - 4, reservoir["minimum_level_z_mm"] + 4)
driver = box(dry_x0 + 6, dry_x0 + 43, -16, 16, 42, 58)
# 上层雾化驱动占位在独立防触盖下，线束穿越湿干边界的实体密封另做样机验证。
driver_guard = (box(dry_x0, dry_x1, -22, 22, 38, 64)
                .cut(box(dry_x0 + wall, dry_x1 - wall, -22 + wall, 22 - wall, 38 + wall, 64 - wall)))

outline = [(x + board_x, y + board_y) for x, y in layout["outline_local"]]
board = cq.Workplane("XY").workplane(offset=board_z).polyline(outline).close().extrude(board_top - board_z)
issues = []
min_clearance = (float("inf"), "")
solid_parts = []
for part in parts.values():
    x0, x1, p_y0, p_y1 = bounds(part)
    h = part["height_mm"]
    z = board_top if part["side"] == "top" else board_z - h
    solid = box(x0, x1, p_y0, p_y1, z, z + h)
    solid_parts.append((part["ref"], solid))
    clearance = roof - z - h if part["side"] == "top" else z - floor
    min_clearance = min(min_clearance, (clearance, part["ref"]))
    if clearance < 0.5 or volume_overlap(solid, dry_case) > 0.001:
        issues.append(f"{part['ref']} 与干腔干涉或净空小于 0.5 mm")
for name, a, b in (
    ("PCB 与干腔外壳", board, dry_case), ("水箱与隔板", tank_outer, partition),
    ("外贴电极与隔板", level, partition), ("排水路径与干腔", drain, dry_case),
    ("雾化驱动与防触盖", driver, driver_guard),
):
    if volume_overlap(a, b) > 0.001:
        issues.append(f"{name}干涉")
if not 0 <= uy0 - y0 <= 3.0:
    issues.append(f"USB-C 接口缩进 {uy0 - y0:.2f} mm 超出 0–3 mm")
if not floor + tank_wall < reservoir["minimum_level_z_mm"] < reservoir["max_fill_z_mm"] < floor + tank_h:
    issues.append("最高或最低水位超出水箱内腔")
for ref in ("J3", "J4", "J5"):
    if roof - board_top - parts[ref]["height_mm"] < 5.0:
        issues.append(f"{ref} 线束上方净空不足 5 mm")

assembly = cq.Assembly()
for name, solid, color in (
    ("tank", tank, (0.66, 0.84, 0.96)), ("wet_tray", wet_tray, (0.45, 0.69, 0.83)),
    ("barrier", partition, (0.73, 0.73, 0.75)), ("dry_case", dry_case, (0.93, 0.91, 0.88)),
    ("board", board, (0.13, 0.48, 0.32)), ("dry_driver", driver, (0.28, 0.50, 0.43)),
    ("driver_guard", driver_guard, (0.92, 0.88, 0.80)), ("sensor", level, (0.89, 0.57, 0.22)),
    ("button_stem", button_stem, (0.68, 0.61, 0.48)),
):
    assembly.add(solid, name=name, color=cq.Color(*color))
for ref, solid in solid_parts:
    assembly.add(solid, name=ref, color=cq.Color(0.25, 0.29, 0.32))
assembly.export(str(ROOT / "mech/humidifier_assembly.step"))

# 简化的 X-Z 剖面与 STEP 共用尺寸，便于工作台查看水箱、隔板和干腔。
image = Image.new("RGB", (1050, 730), "#f2f7f7")
draw = ImageDraw.Draw(image)
try:
    font = ImageFont.truetype("msyh.ttc", 21)
    title_font = ImageFont.truetype("msyh.ttc", 32)
    labels = ("桌面加湿器 · 水电分腔", "湿区", "干区", "雾化驱动", "控制板", "最低液位", "外贴电极", "排水槽", "概念剖面 · 密封、排液与触及性待实物验证")
except OSError:
    # Matplotlib ships this font even on hosts without system fonts.
    from matplotlib import get_data_path

    fallback = Path(get_data_path()) / "fonts/ttf/DejaVuSans.ttf"
    font = ImageFont.truetype(str(fallback), 21)
    title_font = ImageFont.truetype(str(fallback), 32)
    labels = ("Desktop humidifier", "Wet chamber", "Dry chamber", "Atomizer driver", "Control PCB", "Minimum level", "External electrode", "Drain", "Concept section - verify seal, drainage and access on hardware")
scale = min(5.5, 790 / width, 510 / height)


def xy(x, z):
    return 520 + x * scale, 655 - z * scale


def region(x0, x1, z0, z1, fill, outline="#527480"):
    draw.rectangle([xy(x0, z1), xy(x1, z0)], fill=fill, outline=outline, width=2)


draw.text((55, 37), labels[0], fill="#172d38", font=title_font)
region(tank_x - tank_w / 2, tank_x + tank_w / 2, floor, floor + tank_h, "#d2e7f0")
region(tank_x - tank_w / 2 + tank_wall, tank_x + tank_w / 2 - tank_wall,
       floor + tank_wall, reservoir["max_fill_z_mm"], "#9ed4ea")
region(-barrier / 2, barrier / 2, 0, height, "#c0cbd0")
region(dry_x0, dry_x1, 0, roof + wall, "#e6dfd0")
region(dry_x0 + wall, dry_x1 - wall, floor, roof, "#f8f4ec")
region(board_x + min(x for x, _ in layout["outline_local"]),
       board_x + max(x for x, _ in layout["outline_local"]), board_z, board_top, "#2b7853")
region(dry_x0, dry_x1, 38, 64, "#eee5d4")
region(dry_x0 + 6, dry_x0 + 43, 42, 58, "#5c8c78")
region(pad_x, pad_x + 0.8, reservoir["minimum_level_z_mm"] - 4, reservoir["minimum_level_z_mm"] + 4, "#d59139")
region(tank_x - 7, tank_x + 7, 0.5, floor, "#438cb6")
line = reservoir["minimum_level_z_mm"]
draw.line([xy(tank_x - tank_w / 2, line), xy(tank_x + tank_w / 2, line)], fill="#24516f", width=2)
for label, x, z in zip(labels[1:8], (-48, 28, 11, 25, -59, -26, -55), (88, 80, 53, 18, 23, 10.5, 9)):
    draw.text(xy(x, z), label, fill="#172d38", font=font)
draw.text((55, 687), labels[-1], fill="#425662", font=font)
image.save(ROOT / "mech/humidifier_section.png")

print(f"真实布板：{len(parts)} 个器件，最小垂直净空 {min_clearance[0]:.2f} mm（{min_clearance[1]}）")
print(f"分腔隔板 {barrier:g} mm，USB-C 缩进 {uy0 - y0:.2f} mm")
print("干涉检查:", "有干涉或净空不足" if issues else "通过")
for issue in issues:
    print("[FAIL]", issue)
sys.exit(bool(issues))
