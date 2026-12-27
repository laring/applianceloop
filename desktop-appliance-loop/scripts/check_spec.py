#!/usr/bin/env python3
"""闭环检查：读取 spec/product.yaml 与 spec/bom.csv，
输出 FAIL / WARN，并标明问题应回流到哪个阶段。
用法: python scripts/check_spec.py [--strict]
  --strict: 有 FAIL 时返回非 0（供 CI 使用）
"""
import math
from pathlib import Path

from spec_common import Report, dig, num

ROOT = Path(__file__).resolve().parent.parent
SECTIONS = ["meta", "market", "requirements", "id", "mech", "electrical",
            "firmware", "packaging", "cost", "compliance"]
report = Report(ROOT)
report.common(SECTIONS)
spec = report.spec
add = report.add
if "compliance" in report.deferred and not dig(spec, "market.target_regions"):
    add("WARN", "未填目标市场，无法确定认证清单", "market")
if any(key not in spec for key in SECTIONS):
    report.finish()
    raise SystemExit()

# 5. 机电接口：PCB 必须放得进内腔
cav = spec["mech"].get("pcb_cavity_mm", {})
pcb = spec["electrical"].get("pcb", {}).get("size_mm", {})
cl, cw, pl, pw = num(cav.get("l")), num(cav.get("w")), num(pcb.get("l")), num(pcb.get("w"))
if None not in (cl, cw, pl, pw):
    margin = 2.0  # 每边预留装配间隙，假设值
    fits = (pl + margin * 2 <= cl and pw + margin * 2 <= cw) or \
           (pl + margin * 2 <= cw and pw + margin * 2 <= cl)
    if not fits:
        add("FAIL", f"PCB {pl}x{pw} 放不进内腔 {cl}x{cw}（含每边 {margin}mm 间隙）",
            "mech(放大内腔) 或 pcb(缩板/改层数)")

# 5b. 风扇框架与整机包络
fan = spec["mech"].get("fan_frame", {})
st = spec["mech"].get("stack", {})
env = spec["mech"].get("envelope_mm", {})
fs, wall = num(fan.get("size_mm")), num(spec["mech"].get("wall_thickness_mm"))
neck, bh, bd, clr = (num(st.get(k)) for k in ("neck_mm", "base_h_mm", "base_dia_mm", "clearance_mm"))
el, ew, eh = num(env.get("l")), num(env.get("w")), num(env.get("h"))
if None not in (fs, wall, neck, bh, bd, clr, el, ew, eh):
    head_out = fs * math.sqrt(2) + 2 * clr + 2 * wall   # 方框风扇整体放入圆形头部
    total_h = bh + neck + head_out
    msg = f"头部外径≈{head_out:.0f}mm，整机高≈{total_h:.0f}mm"
    if head_out > el:
        add("FAIL", f"{msg}，超过包络宽 {el:.0f}mm", "mech(放宽包络) 或 req/Q4(改小风扇)")
    if total_h > eh:
        add("FAIL", f"{msg}，超过包络高 {eh:.0f}mm", "mech(放宽包络/缩短立柱) 或 req/Q4(改小风扇)")
    if bd > min(el, ew):
        add("FAIL", f"底座直径 {bd:.0f}mm 超过包络 {min(el, ew):.0f}mm", "mech")

# 5c. 风扇电流与限流开关、USB 预算
ls_ = spec["electrical"].get("load_switch", {})
fan_ = spec["electrical"].get("load", {}).get("fan", {})
cm = num(ls_.get("continuous_max_a"))
fi = num(fan_.get("current_max_a"))
ov = num(spec["electrical"]["power"].get("overhead_a")) or 0.0
budget = num(spec["electrical"]["power"].get("max_current_a"))
if cm is not None and fi is not None:
    est = fi + ov
    if budget is not None and est > budget:
        add("FAIL", f"估算负载 {est:.2f} A 超过 USB 电流预算 {budget} A", "fan(选低电流风扇)")
    if est > cm:
        add("FAIL", f"估算负载 {est:.2f} A 超过限流开关连续额定 {cm} A", "pcb(换更大额定的开关) / fan(选低电流风扇)")
    elif est > 0.8 * cm:
        add("WARN", f"估算负载 {est:.2f} A 与限流开关连续额定 {cm} A 余量不足", "fan(选低电流风扇) 或 pcb(换 1 A 级开关)")

# 9. 固件保护
prot = spec["firmware"].get("protections", [])
if "watchdog" not in prot:
    add("WARN", "固件未启用看门狗", "fw")

report.finish()
