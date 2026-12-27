#!/usr/bin/env python3
"""由 spec/product.yaml 的引脚表生成 fw/include/board_pins.h，并做校验：
  1. 引脚必须存在于 TSSOP20 封装（fw/data/stm32c011f6_tssop20.yaml）
  2. 不得占用保留脚（SWDIO / SWCLK / NRST）
  3. 引脚不得重复；网络名与功能名不得重复
  4. 若填了 periph，则该引脚必须有对应复用功能，并取出 AF 编号
  5. 打印 引脚-封装脚号 对照表，供 PCB/原理图核对
用法: python scripts/gen_pins.py [--check]   （--check 只校验，不写文件）
退出码: 有错误时为 1
"""
import math
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
spec = yaml.safe_load((ROOT / "spec/product.yaml").read_text(encoding="utf-8"))
mcu = yaml.safe_load((ROOT / "fw/data/stm32c011f6_tssop20.yaml").read_text(encoding="utf-8"))

errors, rows, adc_ch = [], [], {}
seen_pin, seen_net = {}, {}
for p in spec["electrical"]["pins"]:
    pin, net, func = p["pin"], p["net"], p["function"]
    if pin == "TBD":
        errors.append(f"{func}: 引脚未分配")
        continue
    if pin not in mcu["pins"]:
        errors.append(f"{func}: {pin} 不在 {mcu['package']} 封装的可用引脚中")
        continue
    if pin in mcu["reserved"]:
        errors.append(f"{func}: {pin} 是保留脚（{mcu['reserved'][pin]}）")
    if pin in seen_pin:
        errors.append(f"{func}: {pin} 与 {seen_pin[pin]} 重复")
    if net in seen_net:
        errors.append(f"{func}: 网络 {net} 重复")
    seen_pin[pin], seen_net[net] = func, func
    af = None
    periph = p.get("periph")
    if periph and periph.startswith("ADC_IN"):                 # 模拟输入：校验 ADC 通道号
        ch = mcu.get("adc_channels", {}).get(pin)
        if ch is None or periph != f"ADC_IN{ch}":
            errors.append(f"{func}: {pin} 不是 {periph}（该脚的 ADC 通道为 {ch}）")
        else:
            adc_ch[net] = ch
    elif periph:
        hits = [n for n, f in mcu["pins"][pin]["af"].items() if f == periph]
        if not hits:
            errors.append(f"{func}: {pin} 没有复用功能 {periph}")
        else:
            af = hits[0]
    rows.append((func, net, pin, mcu["pins"][pin]["tssop"], p["direction"], periph, af))

print(f"== 引脚校验（{mcu['package']}）==")
for func, net, pin, num, d, periph, af in rows:
    extra = f"  {periph}=AF{af}" if af is not None else (f"  {periph}" if periph else "")
    print(f"  {func:<11} {net:<9} {pin:<5} 封装脚 {num:<3} {d}{extra}")
print(f"  保留: " + ", ".join(f"{k}={v}" for k, v in mcu["reserved"].items()))
for e in errors:
    print("[FAIL]", e)
if errors:
    sys.exit(1)
print("引脚校验通过")

# ---- PWM 与测速参数换算（仅当 spec 中有 firmware.pwm_freq_hz 与风扇参数时）----
SYSCLK = 48_000_000
f_pwm = (spec.get("firmware") or {}).get("pwm_freq_hz")
fan_ = (spec["electrical"].get("load") or {}).get("fan")
psc = ticks = ppr = None
if f_pwm and fan_:
    f_pwm = float(f_pwm)
    psc = max(0, math.ceil(SYSCLK / (f_pwm * 65536)) - 1)
    ticks = round(SYSCLK / (psc + 1) / f_pwm)
    f_real = SYSCLK / (psc + 1) / ticks
    print(f"PWM {f_pwm:.0f} Hz → 分频 {psc}，周期 {ticks} 个计数，实际 {f_real:.1f} Hz，分辨率 {ticks} 级")
    if ticks < 100:
        print("[FAIL] PWM 频率过高，占空比分辨率不足 100 级")
        sys.exit(1)
    if abs(f_real - f_pwm) / f_pwm > 0.01:
        print("[FAIL] 实际 PWM 频率与目标偏差超过 1%")
        sys.exit(1)
    ppr = int(fan_["tach_ppr"])

if "--check" in sys.argv:
    sys.exit(0)

lines = ["/* 由 scripts/gen_pins.py 根据 spec/product.yaml 生成，请勿手改 */",
         "#ifndef BOARD_PINS_H", "#define BOARD_PINS_H", "",
         '#include "stm32c0xx_hal.h"', ""]
for func, net, pin, num, d, periph, af in rows:
    port, n = "GPIO" + pin[1], int(pin[2:])
    lines.append(f"/* {func} / {net}: {pin}, TSSOP20 脚 {num}, {d}" + (f", {periph}" if periph else "") + " */")
    lines.append(f"#define PIN_{net}_PORT {port}")
    lines.append(f"#define PIN_{net}_PIN  GPIO_PIN_{n}")
    if af is not None:
        lines.append(f"#define PIN_{net}_AF   {af}U")
    if net in adc_ch:
        lines.append(f"#define PIN_{net}_ADC_CH {adc_ch[net]}U")
    lines.append("")
if psc is not None:
    lines += ["/* 风扇 PWM 与测速参数：由 spec 的 firmware.pwm_freq_hz 与风扇 tach_ppr 换算 */",
              f"#define LIT_PWM_FREQ_HZ       {int(f_pwm)}U",
              f"#define LIT_PWM_PSC           {psc}U",
              f"#define LIT_PWM_PERIOD_TICKS  {ticks}U",
              f"#define LIT_TACH_PPR          {ppr}U", ""]
lines.append("#endif /* BOARD_PINS_H */")
(ROOT / "fw/include/board_pins.h").write_text("\n".join(lines) + "\n", encoding="utf-8")
print("已生成 fw/include/board_pins.h")
