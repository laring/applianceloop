#!/usr/bin/env python3
"""各品类共用的 spec 检查：结构、锁定章节、需求、命名一致、引脚冲突、BOM 成本、市电标记、待确认问题。
品类专属的检查（几何、电流预算、电平、混光等）写在各自的 scripts/check_spec.py 里，用同一个 Report 汇总输出。"""
import csv
import sys
from collections import Counter
from pathlib import Path

import yaml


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


def dig(d, path, default=None):
    for k in path.split("."):
        d = d.get(k) if isinstance(d, dict) else None
        if d is None:
            return default
    return d


class Report:
    def __init__(self, root):
        self.root = Path(root)
        self.spec = yaml.safe_load((self.root / "spec/product.yaml").read_text(encoding="utf-8"))
        self.deferred = set(dig(self.spec, "project.deferred", []) or [])
        self.issues = []
        self.bom_total = None

    def add(self, level, msg, route):
        self.issues.append((level, msg, route))

    # ---- 共用检查 ----
    def sections(self, required):
        for s in required:
            if s not in self.spec:
                self.add("FAIL", f"缺少章节: {s}", "spec")
        for s, sec in self.spec.items():
            if isinstance(sec, dict) and sec.get("status") == "locked" and has_tbd(sec):
                self.add("FAIL", f"{s} 已 locked 但仍含 TBD", s)

    def requirements(self):
        items = dig(self.spec, "requirements.items", []) or []
        ids = [i.get("id") for i in items]
        for k, c in Counter(ids).items():
            if c > 1:
                self.add("FAIL", f"需求 ID 重复: {k}", "requirements")
        for i in items:
            if is_tbd(i.get("verify")):
                self.add("WARN", f"{i.get('id')} 缺少验证方法", "requirements")

    def names(self, fields=("meta.product_name", "id.logo_text", "packaging.product_name_on_box")):
        known = {f: dig(self.spec, f) for f in fields if not is_tbd(dig(self.spec, f))}
        if len(set(known.values())) > 1:
            self.add("FAIL", f"产品名不一致: {known}", "id / pack")

    def pins(self):
        pins = dig(self.spec, "electrical.pins", []) or []
        for p, c in Counter(x.get("pin") for x in pins if not is_tbd(x.get("pin"))).items():
            if c > 1:
                self.add("FAIL", f"MCU 引脚 {p} 被重复分配", "pcb / fw")

    def bom_cost(self):
        path = self.root / "spec/bom.csv"
        total, unknown_rohs = 0.0, 0
        if path.exists():
            with path.open(encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    total += float(r["qty"] or 0) * float(r["unit_cost_rmb"] or 0)
                    if r["rohs"].strip().lower() in ("", "unknown", "tbd"):
                        unknown_rohs += 1
        self.bom_total = total if path.exists() else None
        target = num(dig(self.spec, "cost.target_bom_rmb"))
        if target is not None and total > target and "cost" not in self.deferred:
            self.add("FAIL", f"BOM {total:.2f} 元 超过目标 {target:.2f} 元", "pcb(换器件) / req(砍功能)")
        if unknown_rohs and "compliance" not in self.deferred:
            self.add("WARN", f"{unknown_rohs} 个物料 RoHS 状态未知", "compliance / pcb")

    def safety(self):
        mains = bool(dig(self.spec, "electrical.power.mains_in_device"))
        review = dig(self.spec, "compliance.safety_review_required") is True
        if mains and not review:
            self.add("FAIL", "机内含市电，必须设 safety_review_required: true 并由安规人员评审", "compliance")
        if mains:
            self.add("WARN", "含市电设计：需符合适用安规标准，AI 输出仅作参考", "compliance")
        strong = [h for h in (dig(self.spec, "meta.hazards", []) or []) if h in ("water", "heat", "battery", "mains")]
        if strong and not review:
            self.add("FAIL", f"含高风险特性 {strong}，必须设 compliance.safety_review_required: true 并由专业人员评审", "compliance")
        if "compliance" not in self.deferred:
            if not dig(self.spec, "market.target_regions"):
                self.add("WARN", "未填目标市场，无法确定认证清单", "market")
            elif not dig(self.spec, "compliance.required_certs"):
                self.add("WARN", "已有目标市场但认证清单为空", "compliance")

    def questions(self):
        oq = [q for q in (self.spec.get("open_questions") or []) if isinstance(q, dict) and q.get("status") not in ("closed", "deferred")]
        if oq:
            self.add("WARN", f"{len(oq)} 个待确认问题未关闭: " + ", ".join(str(q.get("id")) for q in oq), "spec(由负责人确认)")

    def common(self, required, name_fields=None):
        self.sections(required)
        self.requirements()
        self.names(*([name_fields] if name_fields else []))
        self.pins()
        self.bom_cost()
        self.safety()
        self.questions()

    # ---- 输出 ----
    def finish(self):
        fails = [i for i in self.issues if i[0] == "FAIL"]
        warns = [i for i in self.issues if i[0] == "WARN"]
        proj = self.spec.get("project") or {}
        if proj:
            print(f"重点: {proj.get('focus')}  暂缓: {sorted(self.deferred)}")
        print(f"== 闭环检查: {len(fails)} FAIL, {len(warns)} WARN ==")
        for lvl, msg, route in self.issues:
            print(f"[{lvl}] {msg}\n       → 回流到: {route}")
        if self.bom_total is not None:
            print(f"BOM 合计: {self.bom_total:.2f} 元")
        if "--strict" in sys.argv and fails:
            sys.exit(1)
