#!/usr/bin/env python3
"""氛围灯 spec 检查 = 共用检查（spec_common）+ 灯专属检查：电流预算与有效亮度、逻辑电平、环形几何、混光高度。
用法: python scripts/check_spec.py [--strict]"""
import math
from pathlib import Path

from spec_common import Report

r = Report(Path(__file__).resolve().parent.parent)
r.common(["meta", "requirements", "electrical", "firmware", "mech"], name_fields=("meta.product_name", "id.logo_text"))
spec = r.spec
if any(key not in spec for key in ("meta", "requirements", "electrical", "firmware", "mech")):
    r.finish()
    raise SystemExit()
if spec["meta"].get("product_name") != spec.get("id", {}).get("logo_text"):
    if not any(route == "id / pack" for _, _, route in r.issues):
        r.add("FAIL", "产品名与 Logo 文字不一致", "id")
led, mech, pcb, pw = spec["electrical"]["led"], spec["mech"], spec["electrical"]["pcb"], spec["electrical"]["power"]

# 电流预算：灯珠全白满亮往往超过 USB 预算，固件会限幅；这里要求限幅后的最大有效亮度不低于目标
n, i_led = led["count"], led["per_led_max_a"]
avail = pw["max_current_a"] - pw["overhead_a"] - n * led["quiescent_a"]
eff = min(1.0, avail / (n * i_led))
need = led["min_effective_brightness"]
print(f"电流预算：全白满亮需 {n*i_led:.2f} A，可用 {avail:.2f} A → 最大有效亮度 {eff*100:.0f}%（目标不低于 {need*100:.0f}%）")
if eff < need:
    r.add("FAIL", f"最大有效亮度 {eff*100:.0f}% 低于目标 {need*100:.0f}%：灯珠过多或预算过小", "spec(led.count / power) 或 REQ-004")
elif eff < need + 0.1:
    r.add("WARN", f"最大有效亮度 {eff*100:.0f}% 与目标 {need*100:.0f}% 余量不足", "spec(led.count)")

# 逻辑电平：灯珠输入高电平要求 = vih_ratio × VDD，须不高于 MCU 输出高电平，否则需要电平转换
vih, voh = led["vih_ratio"] * led["vdd_v"], spec["electrical"]["logic"]["mcu_voh_v"]
if vih > voh and not spec["electrical"]["logic"]["level_shifter"]:
    r.add("FAIL", f"灯珠输入高电平要求 {vih:.2f} V 高于 MCU 输出 {voh:.2f} V，需要电平转换", "pcb(加电平转换) 或 led.vdd_v")

# 环形几何
R, body = led["ring_radius_mm"], led["body_mm"]
chord = 2 * R * math.sin(math.pi / n)
if chord < body + 1.0:
    r.add("FAIL", f"相邻灯珠间距 {chord:.1f} mm，小于灯珠尺寸 {body} mm + 1 mm", "spec(led.ring_radius_mm / count)")
outer = R + body * math.sqrt(2) / 2
if outer > pcb["diameter_mm"] / 2 - 2:
    r.add("FAIL", f"灯珠环外缘 {outer:.1f} mm 超出 PCB 半径 {pcb['diameter_mm']/2} mm（含 2 mm 边距）", "pcb 或 spec(led.ring_radius_mm)")
b, d = mech["base"], mech["diffuser"]
if outer > b["aperture_dia_mm"] / 2 - 0.5:
    r.add("FAIL", f"灯珠环外缘 {outer:.1f} mm 超出底座开口半径 {b['aperture_dia_mm']/2} mm", "mech(base.aperture_dia_mm)")

# 混光高度
led_top = b["wall_mm"] + b["pcb_standoff_mm"] + pcb["thickness_mm"] + led["height_mm"]
mix = b["h_mm"] + d["h_mm"] - d["wall_mm"] - led_top
print(f"混光高度 {mix:.1f} mm（要求不少于 {d['min_mix_mm']} mm）")
if mix < d["min_mix_mm"]:
    r.add("FAIL", f"混光高度 {mix:.1f} mm 小于 {d['min_mix_mm']} mm", "mech(diffuser.h_mm)")
r.finish()
