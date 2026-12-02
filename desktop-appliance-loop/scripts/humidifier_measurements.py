"""加湿器样机实测记录的单位、范围与产品定义字段。"""
import math


MEASUREMENTS = {
    "QH01": ("atomizer", {
        "startup_peak_a": ("雾化支路启动峰值（A）", False),
        "minimum_vbus_v": ("启动过程最低 VBUS（V）", False),
    }),
    "QH02": ("level", {
        "dry_max_delta_ff": ("干态最大电容差分（fF）", True),
        "wet_min_delta_ff": ("安全湿态最小电容差分（fF）", True),
    }),
}


def current_limit_window(switch):
    resistance = switch["current_limit_resistor_ohm"] / 1000
    tolerance = switch["tolerance"]
    if not math.isfinite(resistance) or not 33 <= resistance <= 1100 or tolerance != 0.01:
        raise ValueError("TPS25200 限流电阻须在 33–1100 kΩ 内，使用 1% 公差")
    # TI TPS25200 Rev F 等式 (1)，计入最坏电阻公差。
    return ((97399 / (resistance * (1 + tolerance)) ** 1.015 - 30) / 1000,
            (96754 / (resistance * (1 - tolerance)) ** 0.985 + 30) / 1000)


def check_measurements(electrical, qid, numbers):
    if qid == "QH01":
        peak = numbers.get("startup_peak_a")
        vbus = numbers.get("minimum_vbus_v")
        lower, _ = current_limit_window(electrical["load_switch"])
        if peak is not None and (type(peak) not in (int, float) or not 0 < peak < lower):
            raise ValueError(f"启动峰值须大于 0 A 且低于最小限流门限 {lower:.3f} A")
        if vbus is not None and (type(vbus) not in (int, float) or not 4.5 <= vbus <= 5.5):
            raise ValueError("最低 VBUS 须在 4.5–5.5 V 内。实测超范围时，保存记录并检查供电。")
        return
    dry, wet = numbers.get("dry_max_delta_ff"), numbers.get("wet_min_delta_ff")
    level = electrical["level"]
    steps = level["capdac_steps"]
    if not isinstance(steps, list) or len(steps) != 2 or any(type(step) is not int or not 0 <= step <= 31 for step in steps):
        raise ValueError("CAPDAC 须有两路 0–31 的整数档位")
    margin = level["minimum_margin_ff"]
    if type(margin) is not int or margin < 500:
        raise ValueError("标定的最小干湿分离裕量须大于等于 500 fF")
    if any(type(value) is not int or not -100000 < value < 100000
           for value in (dry, wet) if value is not None):
        raise ValueError("水位差分须为 −100000 到 100000 fF 之间的整数")
    if dry is not None and wet is not None and wet - dry < margin:
        raise ValueError(f"安全湿态最小值须比干态最大值至少高 {margin} fF")


def parse_measurements(electrical, qid, values):
    _, fields = MEASUREMENTS[qid]
    numbers = {}
    for key, (label, integer) in fields.items():
        try:
            raw = values[key]
            if not isinstance(raw, str):
                raise ValueError("签署记录应使用原始输入文本")
            numbers[key] = int(raw) if integer else float(raw)
        except (KeyError, ValueError, TypeError) as error:
            raise ValueError(f"{label}须填写{'整数' if integer else '数字'}，单位已标在字段名中") from error
    check_measurements(electrical, qid, numbers)
    return numbers


def measurements_confirmed(spec, question):
    review = question.get("confirmation")
    if question.get("status") != "closed" or not isinstance(review, dict):
        return False
    if not review.get("by") or not review.get("at") or not isinstance(review.get("values"), dict):
        return False
    qid = question.get("id")
    if qid not in MEASUREMENTS:
        return bool(review["values"])
    try:
        electrical = spec["electrical"]
        section, _ = MEASUREMENTS[qid]
        numbers = parse_measurements(electrical, qid, review["values"])
        if qid == "QH02" and review.get("capdac_steps") != electrical[section]["capdac_steps"]:
            return False
        return all(electrical[section].get(key) == value for key, value in numbers.items())
    except (KeyError, TypeError, ValueError):
        return False
