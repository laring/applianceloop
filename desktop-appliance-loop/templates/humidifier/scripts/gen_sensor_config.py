#!/usr/bin/env python3
"""由 spec 换算水位传感与保护参数并校验，生成 fw/include/humi_config.h
传感电路：DRIVE_A —R— 节点A —电极(水)— 节点B —R— DRIVE_B；正向脉冲时读节点B，反向脉冲时读节点A（正负交替，净直流为零）。
  节点电压 = Vdd × R / (2R + Rw)；开路 ≈ 0；电极短路时 = Vdd / 2。
校验：交流检测；弱导电的水与开路可区分；良好导电的水与短路可区分；缺水响应时间不超过要求。
退出码: 校验失败为 1"""
import math
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
spec = yaml.safe_load((ROOT / "spec/product.yaml").read_text(encoding="utf-8"))
el = spec["electrical"]
ws, sf, dl = el["water_sense"], el["safety"], el["mist_duty_low"]
if (ws["adc_bits"] != 12 or ws["r_series_ohm"] <= 0 or ws["open_noise_counts"] <= 0
        or not 0 < ws["water_ohm"]["min"] <= ws["water_ohm"]["max"]
        or not 0 < ws["pulse_ms"] < ws["period_ms"]
        or not 1 <= ws["confirm_samples"] <= 255):
    sys.exit("[FAIL] 水位检测参数越界，请核对 ADC、阻值、脉冲与确认次数")
full = 2 ** ws["adc_bits"] - 1
R, Rmin, Rmax = ws["r_series_ohm"], ws["water_ohm"]["min"], ws["water_ohm"]["max"]
counts = lambda rw: full * R / (2 * R + rw)
w_min, w_max, short = counts(Rmax), counts(Rmin), full / 2          # 最弱水 / 最强水 / 短路
noise = ws["open_noise_counts"]
fails = []
if ws.get("bipolar") is not True:
    fails.append("水位传感必须采用正负交替的脉冲（净直流为零），否则电极会被电解腐蚀 → 回流到 spec(water_sense.bipolar) 与 pcb")
if w_min < 2.5 * noise:
    fails.append(f"最弱导电的水读数 {w_min:.0f} 不足开路噪声 {noise} 的 2.5 倍，缺水与弱导电水无法区分 → 回流到 spec(water_sense.r_series_ohm / water_ohm)")
margin = (short - w_max) / short
if margin < 0.15:
    fails.append(f"最强导电的水读数 {w_max:.0f} 与电极短路读数 {short:.0f} 只差 {margin*100:.0f}%（要求 ≥ 15%），短路与有水无法区分 → 回流到 spec(water_sense.r_series_ohm)")
resp_ms = ws["confirm_samples"] * ws["period_ms"] + ws["pulse_ms"]
if resp_ms > sf["max_dry_run_s"] * 1000:
    fails.append(f"缺水响应最长 {resp_ms} ms，超过要求 {sf['max_dry_run_s']*1000} ms（REQ-003）→ 回流到 spec(water_sense.confirm_samples / period_ms)")
if ws["sample_timeout_ms"] < 2 * ws["period_ms"] or ws["sample_timeout_ms"] > sf["max_dry_run_s"] * 1000:
    fails.append("采样超时应不小于 2 个采样周期且不超过允许的缺水运行时间 → 回流到 spec(water_sense.sample_timeout_ms)")
th_low = round(math.sqrt(noise * w_min))
th_short = round((w_max + short) / 2)
i_peak_ua = ws["vdd_v"] / (2 * R + Rmin) * 1e6
print(f"传感: 阈值 {th_low}（低于此为缺水）/ {th_short}（高于此为短路）；水的读数 {w_min:.0f}–{w_max:.0f}，短路 {short:.0f}，开路噪声 {noise}；"
      f"缺水响应最长 {resp_ms} ms（要求 ≤ {sf['max_dry_run_s']*1000} ms）；脉冲峰值电流约 {i_peak_ua:.0f} µA，占空 {ws['pulse_ms']/ws['period_ms']*100:.1f}%")
for f in fails:
    print("[FAIL]", f)
if fails:
    sys.exit(1)
(ROOT / "fw/include").mkdir(parents=True, exist_ok=True)
(ROOT / "fw/include/humi_config.h").write_text(f'''/* 由 scripts/gen_sensor_config.py 根据 spec 生成，请勿手改 */
#ifndef HUMI_CONFIG_H
#define HUMI_CONFIG_H
#define HUMI_TH_LOW            {th_low}U      /* ADC 读数低于此值判为缺水（含开路） */
#define HUMI_TH_SHORT          {th_short}U      /* ADC 读数高于此值判为电极短路（传感器故障） */
#define HUMI_CONFIRM           {ws["confirm_samples"]}U
#define HUMI_SENSE_PERIOD_MS   {ws["period_ms"]}U
#define HUMI_PULSE_MS          {ws["pulse_ms"]}U
#define HUMI_SAMPLE_TIMEOUT_MS {ws["sample_timeout_ms"]}U
#define HUMI_START_CHECK_MS    {ws["confirm_samples"] * ws["period_ms"] + 2 * ws["period_ms"]}U
#define HUMI_AUTO_OFF_MS       {int(sf["auto_off_h"] * 3600 * 1000)}UL
#define HUMI_LOW_ON_MS         {dl["on_ms"]}U
#define HUMI_LOW_OFF_MS        {dl["off_ms"]}U
#define HUMI_OC_DEBOUNCE_MS    50U
#endif
''', encoding="utf-8")
