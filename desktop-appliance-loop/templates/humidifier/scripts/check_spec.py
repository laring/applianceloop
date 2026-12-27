#!/usr/bin/env python3
"""加湿器 spec 检查 = 共用检查（含高风险特性须评审）+ 专属检查：电流余量、水箱运行时长、电极与雾化片相对高度、缺水到雾化片露出的时间。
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
if spec.get("compliance", {}).get("safety_review_required") is not True:
    r.add("FAIL", "交流电极加湿器必须标记专业评审", "compliance")
el, mech = spec["electrical"], spec["mech"]
pw, mm_, ls = el["power"], el["mist_module"], el["load_switch"]

# 电流：雾化模块 + 其余 ≤ USB 预算，且对限流开关连续额定留余量
est = mm_["current_max_a"] + pw["overhead_a"]
print(f"电流：估算 {est:.2f} A（预算 {pw['max_current_a']} A，限流开关连续额定 {ls['continuous_max_a']} A）")
if est > pw["max_current_a"]:
    r.add("FAIL", f"估算负载 {est:.2f} A 超过 USB 电流预算 {pw['max_current_a']} A", "spec(mist_module) 或提高供电预算")
if est > ls["continuous_max_a"]:
    r.add("FAIL", f"估算负载 {est:.2f} A 超过限流开关连续额定 {ls['continuous_max_a']} A", "pcb(换更大额定的开关)")
elif est > 0.8 * ls["continuous_max_a"]:
    r.add("WARN", f"估算负载 {est:.2f} A 与限流开关连续额定 {ls['continuous_max_a']} A 余量不足", "pcb(换 1 A 以上的开关)")

# 水箱容量与连续运行时长
t, rate = mech["tank"], el["mist_rate_ml_h"]["high"]
inner_r = t["outer_dia_mm"] / 2 - t["wall_mm"]
vol_ml = math.pi * inner_r ** 2 * t["usable_h_mm"] / 1000
hours = vol_ml / rate
print(f"水箱：可用 {vol_ml:.0f} mL，高档（{rate} mL/h）可连续运行 {hours:.1f} h（要求不少于 8 h）")
if hours < 8:
    r.add("FAIL", f"高档连续运行仅 {hours:.1f} h，不足 8 h（REQ-008）", "mech(tank) 或 spec(mist_rate_ml_h)")

# 电极与雾化片：报警须早于雾化片露出
at, el_ = mech["atomizer"], mech["electrode"]
gap = el_["tip_above_plate_mm"] - at["top_above_plate_mm"]
print(f"电极上沿高于雾化片顶面 {gap:.1f} mm（要求不少于 {at['min_water_over_mm']} mm）")
if gap < at["min_water_over_mm"]:
    r.add("FAIL", f"电极上沿只高于雾化片 {gap:.1f} mm，小于 {at['min_water_over_mm']} mm（REQ-010）", "mech(electrode.tip_above_plate_mm)")
ws = el["water_sense"]
resp_s = (ws["confirm_samples"] * ws["period_ms"] + ws["pulse_ms"]) / 1000
vol_gap_ml = math.pi * inner_r ** 2 * max(gap, 0) / 1000
expose_s = vol_gap_ml / el["mist_rate_ml_h"]["high"] * 3600
print(f"水位从电极降到雾化片需约 {expose_s/60:.0f} min，缺水响应 {resp_s:.1f} s")
if resp_s >= expose_s:
    r.add("FAIL", f"缺水响应 {resp_s:.1f} s 不早于雾化片露出（约 {expose_s:.1f} s）", "spec(water_sense) 或 mech(electrode)")
r.finish()
