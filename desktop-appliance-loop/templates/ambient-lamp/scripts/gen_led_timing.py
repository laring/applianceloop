#!/usr/bin/env python3
"""由 spec 的灯珠数据表参数换算固件时序与电流预算，并校验，生成 fw/include/lamp_config.h
  1. 计时：48 MHz 定时器下，找出同时满足 T0H/T0L/T1H/T1L 范围的比较值（取可行区间中点）
  2. 复位间隔：reset_us 换算为 0 电平的槽数
  3. 电流预算：(USB 预算 - 其余电流) 换算为毫安；每通道最大电流 = 单颗最大电流 / 3
  4. 帧缓冲占用 RAM 估算
退出码: 无可行时序或资源超限时为 1"""
import math
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
spec = yaml.safe_load((ROOT / "spec/product.yaml").read_text(encoding="utf-8"))
led, el, fw = spec["electrical"]["led"], spec["electrical"], spec["firmware"]
tm = led["timing"]
SYSCLK = 48_000_000
tick_ns = 1e9 / SYSCLK
period = round(SYSCLK / tm["clock_hz"])
p_ns = period * tick_ns
lo, hi = lambda r: r[0], lambda r: r[1]


def feasible(h_rng, l_rng):
    return [h for h in range(1, period) if lo(h_rng) <= h * tick_ns <= hi(h_rng) and lo(l_rng) <= (period - h) * tick_ns <= hi(l_rng)]


c0, c1 = feasible(tm["t0h_ns"], tm["t0l_ns"]), feasible(tm["t1h_ns"], tm["t1l_ns"])
if not c0 or not c1:
    print(f"[FAIL] 在 {period} 个计数的周期（{p_ns:.0f} ns）内找不到同时满足 T0 或 T1 范围的比较值 → 回流到 spec(led.timing) 或 MCU 时钟")
    sys.exit(1)
t0, t1 = c0[len(c0) // 2], c1[len(c1) // 2]
reset_slots = math.ceil(tm["reset_us"] * 1000 / p_ns)
n = int(led["count"])
buf_bytes = 2 * (n * 24 + reset_slots)
if buf_bytes > 2048:
    print(f"[FAIL] 帧缓冲约 {buf_bytes} 字节，超过 2048 字节预算 → 回流到 spec(led.count) 或改用分段发送")
    sys.exit(1)
budget_ma = round((el["power"]["max_current_a"] - el["power"]["overhead_a"]) * 1000)
ch_ma = round(led["per_led_max_a"] * 1000 / 3)
q10 = round(led["quiescent_a"] * 10000)
lv = fw["brightness_levels_permille"]
print(f"时序: 周期 {period} 计数（{p_ns:.0f} ns）；T0H={t0}（{t0*tick_ns:.0f} ns，T0L {(period-t0)*tick_ns:.0f} ns）；"
      f"T1H={t1}（{t1*tick_ns:.0f} ns，T1L {(period-t1)*tick_ns:.0f} ns）；复位 {reset_slots} 槽（{reset_slots*p_ns/1000:.0f} µs）")
print(f"电流预算 {budget_ma} mA，每通道 {ch_ma} mA，帧缓冲 {buf_bytes} 字节")
(ROOT / "fw/include").mkdir(parents=True, exist_ok=True)
(ROOT / "fw/include/lamp_config.h").write_text(f'''/* 由 scripts/gen_led_timing.py 根据 spec 生成，请勿手改 */
#ifndef LAMP_CONFIG_H
#define LAMP_CONFIG_H
#define LAMP_LED_COUNT        {n}U
#define LAMP_PERIOD_TICKS     {period}U
#define LAMP_T0H_TICKS        {t0}U
#define LAMP_T1H_TICKS        {t1}U
#define LAMP_RESET_SLOTS      {reset_slots}U
#define LAMP_BUDGET_MA        {budget_ma}U
#define LAMP_CH_MA            {ch_ma}U
#define LAMP_QUIESCENT_X10_MA {q10}U
#define LAMP_LONG_PRESS_MS    {int(fw["long_press_ms"])}U
#define LAMP_LEVEL0_PERMILLE  {lv[0]}U
#define LAMP_LEVEL1_PERMILLE  {lv[1]}U
#define LAMP_LEVEL2_PERMILLE  {lv[2]}U
#endif
''', encoding="utf-8")
