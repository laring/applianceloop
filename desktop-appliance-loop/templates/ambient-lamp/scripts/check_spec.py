#!/usr/bin/env python3
"""氛围灯 spec 检查：结构、需求、电流预算与有效亮度、逻辑电平、环形几何、混光高度。
用法: python scripts/check_spec.py [--strict]"""
import math
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
spec = yaml.safe_load((ROOT / "spec/product.yaml").read_text(encoding="utf-8"))
issues = []
add = lambda lv, msg, route: issues.append((lv, msg, route))
tbd = lambda v: v is None or str(v).strip().upper() == "TBD"

for k in ("meta", "requirements", "electrical", "firmware", "mech"):
    if k not in spec:
        add("FAIL", f"缺少章节: {k}", "spec")
items = spec["requirements"]["items"]
ids = [i["id"] for i in items]
if len(set(ids)) != len(ids):
    add("FAIL", "需求 ID 重复", "requirements")
for i in items:
    if tbd(i.get("verify")):
        add("WARN", f"{i['id']} 缺少验证方法", "requirements")
for k, v in spec.items():
    if isinstance(v, dict) and v.get("status") == "locked" and "TBD" in yaml.safe_dump(v, allow_unicode=True):
        add("FAIL", f"{k} 已 locked 但仍含 TBD", k)
if spec["meta"]["product_name"] != spec["id"]["logo_text"]:
    add("FAIL", "产品名与 Logo 文字不一致", "id")
pw = spec["electrical"]["power"]
if pw.get("mains_in_device") and not spec.get("compliance", {}).get("safety_review_required"):
    add("FAIL", "机内含市电，必须标记安规评审", "compliance")

led, mech, pcb = spec["electrical"]["led"], spec["mech"], spec["electrical"]["pcb"]
n, i_led = led["count"], led["per_led_max_a"]
avail = pw["max_current_a"] - pw["overhead_a"] - n * led["quiescent_a"]
eff = min(1.0, avail / (n * i_led))
need = led["min_effective_brightness"]
print(f"电流预算：全白满亮需 {n*i_led:.2f} A，可用 {avail:.2f} A → 最大有效亮度 {eff*100:.0f}%（目标不低于 {need*100:.0f}%）")
if eff < need:
    add("FAIL", f"最大有效亮度 {eff*100:.0f}% 低于目标 {need*100:.0f}%：灯珠过多或预算过小", "spec(led.count / power) 或 REQ-004")
elif eff < need + 0.1:
    add("WARN", f"最大有效亮度 {eff*100:.0f}% 与目标 {need*100:.0f}% 余量不足", "spec(led.count)")
vih, voh = led["vih_ratio"] * led["vdd_v"], spec["electrical"]["logic"]["mcu_voh_v"]
if vih > voh and not spec["electrical"]["logic"]["level_shifter"]:
    add("FAIL", f"灯珠输入高电平要求 {vih:.2f} V 高于 MCU 输出 {voh:.2f} V，需要电平转换", "pcb(加电平转换) 或 led.vdd_v")
R, body = led["ring_radius_mm"], led["body_mm"]
chord = 2 * R * math.sin(math.pi / n)
if chord < body + 1.0:
    add("FAIL", f"相邻灯珠间距 {chord:.1f} mm，小于灯珠尺寸 {body} mm + 1 mm", "spec(led.ring_radius_mm / count)")
outer = R + body * math.sqrt(2) / 2
if outer > pcb["diameter_mm"] / 2 - 2:
    add("FAIL", f"灯珠环外缘 {outer:.1f} mm 超出 PCB 半径 {pcb['diameter_mm']/2} mm（含 2 mm 边距）", "pcb 或 spec(led.ring_radius_mm)")
b, d = mech["base"], mech["diffuser"]
if outer > b["aperture_dia_mm"] / 2 - 0.5:
    add("FAIL", f"灯珠环外缘 {outer:.1f} mm 超出底座开口半径 {b['aperture_dia_mm']/2} mm", "mech(base.aperture_dia_mm)")
led_top = b["wall_mm"] + b["pcb_standoff_mm"] + pcb["thickness_mm"] + led["height_mm"]
mix = b["h_mm"] + d["h_mm"] - d["wall_mm"] - led_top
print(f"混光高度 {mix:.1f} mm（要求不少于 {d['min_mix_mm']} mm）")
if mix < d["min_mix_mm"]:
    add("FAIL", f"混光高度 {mix:.1f} mm 小于 {d['min_mix_mm']} mm", "mech(diffuser.h_mm)")
oq = [q for q in spec.get("open_questions", []) if q.get("status") not in ("closed", "deferred")]
if oq:
    add("WARN", f"{len(oq)} 个待确认问题未关闭: " + ", ".join(q["id"] for q in oq), "spec")
fails = [i for i in issues if i[0] == "FAIL"]
warns = [i for i in issues if i[0] == "WARN"]
print(f"== 闭环检查: {len(fails)} FAIL, {len(warns)} WARN ==")
for lv, msg, route in issues:
    print(f"[{lv}] {msg}\n       → 回流到: {route}")
if "--strict" in sys.argv and fails:
    sys.exit(1)
