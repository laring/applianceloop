"""Editable views of the product YAML, using the source's existing scalar fields."""
import json
import math
from collections import Counter

import yaml
from yaml.nodes import MappingNode, ScalarNode, SequenceNode


FIELDS = (
    ("mechanics", "mech.envelope_mm.l", "包络宽度", "Envelope width", "mm", "positive"),
    ("mechanics", "mech.envelope_mm.w", "包络进深", "Envelope depth", "mm", "positive"),
    ("mechanics", "mech.envelope_mm.h", "包络高度", "Envelope height", "mm", "positive"),
    ("mechanics", "mech.fan_frame.size_mm", "风扇框边长", "Fan frame size", "mm", "positive"),
    ("mechanics", "mech.stack.base_dia_mm", "底座直径", "Base diameter", "mm", "positive"),
    ("mechanics", "mech.stack.base_h_mm", "底座高度", "Base height", "mm", "positive"),
    ("mechanics", "mech.stack.neck_mm", "立柱高度", "Neck height", "mm", "nonnegative"),
    ("mechanics", "mech.stack.clearance_mm", "头部净空", "Head clearance", "mm", "nonnegative"),
    ("mechanics", "mech.wall_thickness_mm", "外壳壁厚", "Wall thickness", "mm", "positive"),
    ("mechanics", "mech.base.dia_mm", "底座直径", "Base diameter", "mm", "positive"),
    ("mechanics", "mech.base.h_mm", "底座高度", "Base height", "mm", "positive"),
    ("mechanics", "mech.diffuser.min_mix_mm", "最小混光高度", "Minimum mixing height", "mm", "nonnegative"),
    ("pcb", "electrical.pcb.size_mm.l", "板宽", "Board width", "mm", "positive"),
    ("pcb", "electrical.pcb.size_mm.w", "板深", "Board depth", "mm", "positive"),
    ("pcb", "electrical.pcb.diameter_mm", "圆板直径", "Board diameter", "mm", "positive"),
    ("pcb", "electrical.pcb.thickness_mm", "板厚", "Board thickness", "mm", "positive"),
    ("pcb", "mech.pcb_cavity_mm.h", "PCB 腔体限高", "PCB cavity height", "mm", "positive"),
    ("pcb", "mech.base_layout.button_max_height_mm", "按键限高", "Button height limit", "mm", "positive"),
    ("pcb", "mech.base_layout.pcb_gap_to_top_mm", "PCB 上方净空", "PCB top clearance", "mm", "nonnegative"),
    ("pcb", "mech.base_layout.max_port_recess_mm", "接口最大缩进", "Maximum port recess", "mm", "nonnegative"),
    ("power", "electrical.power.voltage_v", "输入电压", "Input voltage", "V", "positive"),
    ("power", "electrical.power.max_current_a", "供电电流预算", "Current budget", "A", "positive"),
    ("power", "electrical.power.overhead_a", "其余负载电流", "Other loads", "A", "nonnegative"),
    ("power", "electrical.load.fan.current_max_a", "风扇最大电流", "Maximum fan current", "A", "nonnegative"),
    ("power", "electrical.led.per_led_max_a", "单颗灯珠最大电流", "Maximum per LED", "A", "nonnegative"),
    ("power", "electrical.load_switch.continuous_max_a", "开关连续额定电流", "Switch continuous rating", "A", "positive"),
    ("firmware", "electrical.load_switch.enable", "供电使能有效电平", "Enable polarity", "", "polarity"),
    ("firmware", "electrical.load_switch.fault_flag.polarity", "故障有效电平", "Fault polarity", "", "polarity"),
    ("firmware", "firmware.startup_state", "上电默认状态", "Power-on state", "", "startup"),
    ("firmware", "firmware.pwm_freq_hz", "风扇 PWM 频率", "Fan PWM frequency", "Hz", "integer"),
)

# The hardware scripts read these mirrored fields from the same source document.
MIRRORS = {
    "mech.fan_frame.size_mm": "electrical.load.fan.size_mm",
    "firmware.pwm_freq_hz": "electrical.load.fan.pwm_freq_hz",
    "mech.base_layout.button_max_height_mm": "electrical.button.max_height_mm",
}


def at(data, path):
    for key in path.split("."):
        if isinstance(data, dict):
            data = data.get(key)
        elif isinstance(data, list) and key.isdigit() and int(key) < len(data):
            data = data[int(key)]
        else:
            return None
    return data


def schema(spec):
    definitions = list(FIELDS)
    holes = at(spec, "electrical.pcb.mount_holes")
    for index in range(len(holes) if isinstance(holes, list) else 0):
        for key, zh, en, kind in (("x", "X", "X", "signed"), ("y", "Y", "Y", "signed"), ("dia_mm", "孔径", "Diameter", "positive")):
            definitions.append(("pcb", f"electrical.pcb.mount_holes.{index}.{key}",
                                f"安装孔 {index+1} · {zh}", f"Mounting hole {index+1} · {en}", "mm", kind))
    anchors = at(spec, "electrical.pcb.layout.anchors")
    for ref, placement in (anchors.items() if isinstance(anchors, dict) else ()):
        if isinstance(ref, str) and ref.isalnum() and isinstance(placement, dict):
            for axis in ("x", "y"):
                definitions.append(("pcb", f"electrical.pcb.layout.anchors.{ref}.{axis}",
                                    f"器件位置 {ref} · {axis.upper()}", f"Placement {ref} · {axis.upper()}", "mm", "signed"))
    pins = at(spec, "electrical.pins")
    for index in range(len(pins) if isinstance(pins, list) else 0):
        for key, zh, en, kind in (("pin", "引脚", "Pin", "text"), ("function", "功能", "Function", "text"),
            ("net", "网络名", "Net", "text"), ("direction", "方向", "Direction", "direction"),
            ("periph", "复用功能", "Alternate function", "text")):
            definitions.append(("firmware", f"electrical.pins.{index}.{key}", f"接口 {index+1} · {zh}",
                                f"Interface {index+1} · {en}", "", kind))
    fields = []
    for group, key, zh, en, unit, kind in definitions:
        value = at(spec, key)
        if kind == "startup" and isinstance(value, bool):
            value = "on" if value else "off"
        if isinstance(value, str) or finite(value):
            fields.append({"group": group, "key": key, "label": zh, "label_en": en, "unit": unit,
                           "kind": kind, "value": value})
    return fields


def finite(value):
    return type(value) in (int, float) and abs(value) <= 1_000_000_000 and math.isfinite(value)


MARKET_REVIEW_IDS = {"Q6", "Q7", "Q21"}


def confirm_market_question(text, question_id, answer):
    if (question_id not in MARKET_REVIEW_IDS or not isinstance(answer, str)
            or not 0 < len(answer.strip()) <= 1000):
        raise ValueError("确认项或结论无效")
    root = yaml.compose(text, Loader=yaml.SafeLoader)
    items = next(value for key, value in root.value if key.value == "open_questions")
    questions = yaml.safe_load(text)["open_questions"]
    matches = [(node, question) for node, question in zip(items.value, questions)
               if isinstance(question, dict) and question.get("id") == question_id]
    if len(matches) != 1 or matches[0][1].get("status") not in ("open", "deferred"):
        raise ValueError("确认项不可编辑")
    node, question = matches[0]
    question.update(status="closed", answer=answer.strip())
    start, end = node.start_mark.index, node.end_mark.index
    suffix = text[start:end]
    end = start + len(suffix.rstrip())
    replacement = yaml.safe_dump(question, allow_unicode=True, default_flow_style=True,
                                 sort_keys=False, width=100000).strip()
    updated = text[:start] + replacement + text[end:]
    if yaml.safe_load(updated)["open_questions"] != questions:
        raise ValueError("无法安全更新确认项")
    return updated


def projection(text):
    spec = yaml.safe_load(text)
    fields = schema(spec)
    fan = at(spec, "electrical.load.fan.current_max_a")
    overhead = at(spec, "electrical.power.overhead_a")
    budget = at(spec, "electrical.power.max_current_a")
    metrics = None
    if all(finite(value) for value in (fan, overhead, budget)):
        metrics = {"load_a": round(fan + overhead, 4), "budget_a": budget,
                   "margin_a": round(budget - fan - overhead, 4)}
    items = spec.get("open_questions") if isinstance(spec, dict) else None
    questions = [{key: str(item.get(key, ""))[:1000] for key in ("id", "status", "text", "recommend")}
                 for item in (items if isinstance(items, list) else []) if isinstance(item, dict) and item.get("status") != "closed"]
    market_questions = [{key: str(item.get(key, ""))[:1000]
                         for key in ("id", "status", "text", "recommend", "answer")}
                        for item in (items if isinstance(items, list) else [])
                        if isinstance(item, dict) and item.get("id") in MARKET_REVIEW_IDS]
    return {"fields": fields, "metrics": metrics,
            "questions": [item for item in questions if item["id"] not in MARKET_REVIEW_IDS],
            "market_questions": market_questions}


def scalar_paths(node, path="", ancestors=()):
    if id(node) in ancestors or len(ancestors) > 50:
        raise ValueError("规格包含循环或过深的 YAML 引用")
    ancestors = (*ancestors, id(node))
    if isinstance(node, MappingNode):
        for key, child in node.value:
            if isinstance(key, ScalarNode) and "." not in key.value:
                yield from scalar_paths(child, f"{path}.{key.value}" if path else key.value, ancestors)
    elif isinstance(node, SequenceNode):
        for index, child in enumerate(node.value):
            yield from scalar_paths(child, f"{path}.{index}", ancestors)
    elif isinstance(node, ScalarNode):
        yield path, node


def checked_value(field, value):
    kind = field["kind"]
    if kind in ("text", "direction", "polarity", "startup"):
        choices = {"direction": ("in", "out", "inout"), "polarity": ("active_high", "active_low"), "startup": ("on", "off")}
        if not isinstance(value, str) or not value.strip() or len(value) > 100 or any(ord(c) < 32 for c in value):
            raise ValueError(field["label"])
        value = value.strip()
        if kind in choices and value not in choices[kind]:
            raise ValueError(field["label"])
        return value
    if not finite(value) or (kind == "positive" and value <= 0) or \
       (kind == "nonnegative" and value < 0) or (kind == "integer" and (value <= 0 or int(value) != value)):
        raise ValueError(field["label"])
    return int(value) if kind == "integer" else value


def apply_changes(text, changes):
    if len(changes) == 1:
        key, value = next(iter(changes.items()))
        if key.startswith("market_question."):
            try:
                return confirm_market_question(text, key.removeprefix("market_question."), value)
            except (AttributeError, KeyError, StopIteration, TypeError) as error:
                raise ValueError("规格确认项格式无效") from error
    fields = {item["key"]: item for item in projection(text)["fields"]}
    paths = []
    for entry in scalar_paths(yaml.compose(text, Loader=yaml.SafeLoader)):
        if len(paths) >= 10000:
            raise ValueError("规格展开后的字段过多")
        paths.append(entry)
    nodes = dict(paths)
    counts = Counter(id(node) for _, node in paths)
    patches = []
    for key, value in changes.items():
        if key not in fields:
            raise ValueError("未知约束字段")
        if key not in nodes:
            raise ValueError("不能编辑继承的约束字段")
        field = fields[key]
        value = checked_value(field, value)
        for target in (key, MIRRORS.get(key)):
            if target not in nodes:
                continue
            node = nodes[target]
            if counts[id(node)] > 1 or node.start_mark.line != node.end_mark.line:
                raise ValueError(field["label"] + "使用了 YAML 引用或多行值")
            replacement = value if field["kind"] == "startup" and node.tag.endswith(":bool") else json.dumps(value, ensure_ascii=False)
            patches.append((node.start_mark.index, node.end_mark.index, replacement))
    for start, end, replacement in sorted(patches, reverse=True):
        text = text[:start] + replacement + text[end:]
    return text
