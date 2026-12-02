#!/usr/bin/env python3
"""校核加湿器供电、水位标定、关键互锁和产品定义，生成固件配置。"""
from pathlib import Path
import sys

import yaml

from humidifier_measurements import MEASUREMENTS, check_measurements, current_limit_window, measurements_confirmed

ROOT = Path(__file__).resolve().parents[1]


def evaluate(spec):
    errors, warnings = [], []
    electrical = spec["electrical"]
    power, atom, switch, level = (electrical[k] for k in ("power", "atomizer", "load_switch", "level"))
    items = spec["requirements"]["items"]
    ids = {i["id"] for i in items}
    if len(ids) != len(items) or not {f"HUM-{n:02}" for n in range(1, 7)} <= ids:
        errors.append("需求编号缺失或重复")
    if (power["input"] != "USB-C" or power["mains_in_device"] is not False
            or power["voltage_v"] != 5 or power["requires_cc_advertisement"] is not True
            or power["cc_controller"] != "TUSB320LAIRWBR" or power["max_current_a"] != 1.5):
        errors.append("本控制板要求 5 V USB-C、TUSB320LAI 和 1.5 A 电流声明联锁")
    if spec["compliance"]["safety_review_required"] is not True:
        errors.append("有水路的整机须保留安全评审")
    if (atom["part"] != "BM52D5021-1" or atom["driver_hz"] != 108000 or atom["uart_baud"] != 9600
            or atom["voltage_range_v"] != [4.5, 5.5]):
        errors.append("驱动模块、供电范围、雾化频率或 UART 与当前实现不兼容")
    if (level["part"] != "FDC1004DGSR" or level["technique"] != "external_capacitive"
            or level["independent_float_interlock"] is not True):
        errors.append("缺水保护要求外贴电容检测与独立浮子联锁")
    if switch["part"] != "TPS25200DRVR":
        errors.append("当前 PCB 使用 TPS25200 DRV 引脚与封装")
    lower, upper = current_limit_window(switch)
    steady = atom["steady_max_a_5v5"]
    overhead = power["overhead_a"]
    if not (0.42 <= steady <= 1 and 0 < overhead < 0.5):
        raise ValueError("模块上限须按 5.5 V 数据表至少 0.47 A 审查，控制板预算必须为正")
    if steady < 0.47:
        errors.append("满档电流上限低于厂家 5.5 V 测试上限 470 mA")
    if lower <= steady or upper + overhead > power["max_current_a"]:
        errors.append("最坏限流下限须高于满档电流，上限加主板余量须低于可用电源电流")
    reviews = {row["id"]: row for row in spec["open_questions"]}
    for qid, (section, fields) in MEASUREMENTS.items():
        try:
            check_measurements(electrical, qid, {key: electrical[section].get(key) for key in fields})
        except ValueError as error:
            errors.append(f"{qid} {error}")
    if not measurements_confirmed(spec, reviews.get("QH01", {})):
        warnings.append("QH01 待填写并确认雾化支路启动峰值和最低 VBUS")
    threshold = None
    if not measurements_confirmed(spec, reviews.get("QH02", {})):
        warnings.append("QH02 待填写并确认干态与安全湿态标定值，固件保持雾化关闭")
    else:
        threshold = (level["dry_max_delta_ff"] + level["wet_min_delta_ff"]) // 2
    max_run = spec["firmware"]["max_run_ms"]
    if type(max_run) is not int or not 1000 <= max_run <= 600000:
        raise ValueError("样机连续运行上限须在 1–600 秒内")
    pending = [qid for qid, row in reviews.items() if qid not in MEASUREMENTS and row.get("status") != "closed"]
    if pending:
        warnings.append("待确认实物项目: " + "、".join(pending))
    return errors, warnings, lower, upper, threshold


def main():
    header = ROOT / "fw/include/humidifier_config.h"
    # 任何失败都清除上一版配置，后面的固件阶段只能用本次通过的定义。
    header.unlink(missing_ok=True)
    try:
        spec = yaml.safe_load((ROOT / "spec/product.yaml").read_text(encoding="utf-8"))
        errors, warnings, lower, upper, threshold = evaluate(spec)
    except (KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
        print("== 闭环检查: 1 FAIL, 0 WARN ==")
        print(f"[FAIL] 产品定义无效: {exc}")
        return 1
    print(f"5 V 满档预算: 雾化 {spec['electrical']['atomizer']['steady_max_a_5v5']:.3f} A"
          f" + 控制板 {spec['electrical']['power']['overhead_a']:.3f} A")
    print(f"TPS25200 门限公差计算: {lower:.3f}–{upper:.3f} A")
    print(f"== 闭环检查: {len(errors)} FAIL, {len(warnings)} WARN ==")
    for level, messages in (("WARN", warnings), ("FAIL", errors)):
        for message in messages:
            print(f"[{level}] {message}")
    if errors:
        return 1
    cap1, cap2 = spec["electrical"]["level"]["capdac_steps"]
    header.write_text(
        "/* 由 scripts/check_spec.py 从产品定义生成 */\n"
        "#ifndef HUMIDIFIER_CONFIG_H\n#define HUMIDIFIER_CONFIG_H\n"
        f"#define HUM_LEVEL_CALIBRATED {int(threshold is not None)}\n"
        f"#define HUM_WET_THRESHOLD_FF ({threshold or 0})\n"
        f"#define HUM_CAPDAC_LEVEL {cap1}U\n"
        f"#define HUM_CAPDAC_REF {cap2}U\n"
        f"#define HUM_MAX_RUN_MS {spec['firmware']['max_run_ms']}U\n"
        "#endif\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
