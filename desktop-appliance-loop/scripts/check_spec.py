#!/usr/bin/env python3
"""闭环检查：读取 spec/product.yaml 与 spec/bom.csv，
输出 FAIL / WARN，并标明问题应回流到哪个阶段。
用法: python scripts/check_spec.py [--strict]
  --strict: 有 FAIL 时返回非 0（供 CI 使用）
"""
import csv
import math
import sys
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SECTIONS = ["meta", "market", "requirements", "id", "mech", "electrical",
            "firmware", "packaging", "cost", "compliance"]
issues = []  # (level, message, route_back_to)


deferred = set()


def add(level, msg, route):
    issues.append((level, msg, route))


def is_tbd(v):
    return v is None or (isinstance(v, str) and v.strip().upper() == "TBD")


def has_tbd(node):
    if isinstance(node, dict):
        return any(has_tbd(v) for v in node.values())
    if isinstance(node, list):
        return any(has_tbd(v) for v in node)
    return is_tbd(node)


def num(v):
    return None if is_tbd(v) else float(v)


spec = yaml.safe_load((ROOT / "spec/product.yaml").read_text(encoding="utf-8"))
deferred = set(spec.get("project", {}).get("deferred", []))

# 1. 结构完整性
for s in SECTIONS:
    if s not in spec:
        add("FAIL", f"缺少章节: {s}", "spec")

# 2. 锁定章节不得含 TBD
for s in SECTIONS:
    sec = spec.get(s, {})
    if isinstance(sec, dict) and sec.get("status") == "locked" and has_tbd(sec):
        add("FAIL", f"{s} 已 locked 但仍含 TBD", s)

# 3. 需求 ID 唯一、有验证方法
items = spec.get("requirements", {}).get("items", [])
ids = [i.get("id") for i in items]
for k, c in Counter(ids).items():
    if c > 1:
        add("FAIL", f"需求 ID 重复: {k}", "requirements")
for i in items:
    if is_tbd(i.get("verify")):
        add("WARN", f"{i.get('id')} 缺少验证方法", "requirements")

# 4. 名称一致性：产品名 / Logo / 包装
names = {
    "meta.product_name": spec["meta"].get("product_name"),
    "id.logo_text": spec["id"].get("logo_text"),
    "packaging.product_name_on_box": spec["packaging"].get("product_name_on_box"),
}
known = {k: v for k, v in names.items() if not is_tbd(v)}
if len(set(known.values())) > 1:
    add("FAIL", f"产品名不一致: {known}", "id / pack")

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

# 6. 引脚冲突
pins = spec["electrical"].get("pins", []) or []
for p, c in Counter(x.get("pin") for x in pins if not is_tbd(x.get("pin"))).items():
    if c > 1:
        add("FAIL", f"MCU 引脚 {p} 被重复分配", "pcb / fw")

# 7. BOM 成本 vs 目标
bom_path = ROOT / "spec/bom.csv"
total = 0.0
unknown_rohs = 0
if bom_path.exists():
    with bom_path.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            total += float(r["qty"] or 0) * float(r["unit_cost_rmb"] or 0)
            if r["rohs"].strip().lower() in ("", "unknown", "tbd"):
                unknown_rohs += 1
target = num(spec["cost"].get("target_bom_rmb"))
if target is not None and total > target and "cost" not in deferred:
    add("FAIL", f"BOM {total:.2f} 元 超过目标 {target:.2f} 元", "pcb(换器件) / req(砍功能)")
if unknown_rohs and "compliance" not in deferred:
    add("WARN", f"{unknown_rohs} 个物料 RoHS 状态未知", "compliance / pcb")

# 8. 安全与合规
if spec["electrical"].get("power", {}).get("mains_in_device"):
    if not spec["compliance"].get("safety_review_required"):
        add("FAIL", "机内含市电，必须设 safety_review_required: true 并由安规人员评审",
            "compliance")
    add("WARN", "含市电设计：需符合适用安规标准，AI 输出仅作参考", "compliance")
if not spec["market"].get("target_regions"):
    add("WARN", "未填目标市场，无法确定认证清单", "market")
elif not spec["compliance"].get("required_certs") and "compliance" not in deferred:
    add("WARN", "已有目标市场但认证清单为空", "compliance")

# 9. 固件保护
prot = spec["firmware"].get("protections", [])
if "watchdog" not in prot:
    add("WARN", "固件未启用看门狗", "fw")

# 10. 待确认问题（假设未被确认前，不得 lock）
oq = [q for q in spec.get("open_questions", []) if q.get("status") not in ("closed", "deferred")]
if oq:
    add("WARN", f"{len(oq)} 个待确认问题未关闭: " + ", ".join(q["id"] for q in oq), "spec(由负责人确认)")

# 输出
fails = [i for i in issues if i[0] == "FAIL"]
warns = [i for i in issues if i[0] == "WARN"]
print(f"重点: {spec.get('project', {}).get('focus')}  暂缓: {sorted(deferred)}")
print(f"== 闭环检查: {len(fails)} FAIL, {len(warns)} WARN ==")
for lvl, msg, route in issues:
    print(f"[{lvl}] {msg}\n       → 回流到: {route}")
print(f"BOM 合计: {total:.2f} 元")
if "--strict" in sys.argv and fails:
    sys.exit(1)
