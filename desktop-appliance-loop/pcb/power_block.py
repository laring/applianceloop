#!/usr/bin/env python3
"""lit 桌面风扇 · 主板网表 v0.2（SKiDL）：电源 + MCU + 外围
USB-C(仅受电) → TVS → 限流开关 → V5_FAN(风扇)；VBUS → LDO → V3V3 → STM32C011F6；
MCU 接线由 spec/product.yaml 的引脚表驱动（引脚号取自 fw/data 的数据表整理）。

所有符号、引脚、封装均取自 KiCad 官方库并由本脚本核对；
阻容数值、TVS/限流/LDO/按键/LED 型号均为【占位，待数据表核对】。
输出: pcb/poc_power/power_block.net, power_block_bom.csv, report.txt
用法: python pcb/power_block.py
环境变量(可选): KICAD_SYMBOL_DIR, KICAD_FOOTPRINT_DIR
退出码: 有 ERC 错误或警告、封装焊盘不匹配或 MCU 接线与 spec 不一致时为 1
"""
import csv
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "pcb/poc_power"
OUT.mkdir(parents=True, exist_ok=True)


def find_dir(env, candidates):
    if os.environ.get(env):
        return Path(os.environ[env])
    for c in candidates:
        if Path(c).exists():
            return Path(c)
    sys.exit(f"找不到 KiCad 库目录，请设置环境变量 {env}")


SYM_DIR = find_dir("KICAD_SYMBOL_DIR", ["/usr/share/kicad/symbols",
                   "/Applications/KiCad/KiCad.app/Contents/SharedSupport/symbols",
                   "C:/Program Files/KiCad/9.0/share/kicad/symbols",
                   "C:/Program Files/KiCad/8.0/share/kicad/symbols"])
FP_DIR = find_dir("KICAD_FOOTPRINT_DIR", ["/usr/share/kicad/footprints",
                  "/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints",
                  "C:/Program Files/KiCad/9.0/share/kicad/footprints",
                  "C:/Program Files/KiCad/8.0/share/kicad/footprints"])

work = tempfile.mkdtemp()
os.chdir(work)          # SKiDL 会写缓存和日志，放到临时目录

from skidl import *     # noqa: E402

set_default_tool(KICAD8)
lib_search_paths[KICAD8].append(str(SYM_DIR))

PLACEHOLDER = "占位，待数据表核对"


def P(lib, name, **kw):
    """带 tag 的 Part，避免 SKiDL 的随机标签警告"""
    return Part(lib, name, tag=kw.get("ref"), **kw)


FP_R = "Resistor_SMD:R_0603_1608Metric"
FP_C = "Capacitor_SMD:C_0805_2012Metric"
FP_C_SMALL = "Capacitor_SMD:C_0603_1608Metric"
FP_SOT235 = "Package_TO_SOT_SMD:SOT-23-5"
FP_USB = "Connector_USB:USB_C_Receptacle_GCT_USB4125-xx-x_6P_TopMnt_Horizontal"
FP_H4 = "Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical"
FP_H5 = "Connector_PinHeader_2.54mm:PinHeader_1x05_P2.54mm_Vertical"
FP_MCU = "Package_SO:TSSOP-20_4.4x6.5mm_P0.65mm"
FP_LED = "LED_SMD:LED_0603_1608Metric"
FP_SW = "Button_Switch_SMD:SW_Push_1P1T_NO_CK_KMR2"   # 占位；常见 6x6 按键(H9.5)放不进 6 mm 净空，高度待核实

# ---- 网络 ----
gnd, vbus, v5_fan, v3v3 = Net("GND"), Net("VBUS"), Net("V5_FAN"), Net("V3V3")
fan_en, fault_n, fan_pwm, fan_tach = Net("FAN_EN"), Net("FAULT_N"), Net("FAN_PWM"), Net("FAN_TACH")
for n in (gnd, vbus, v5_fan, v3v3):
    n.drive = POWER

# ---- USB-C 仅受电 ----
j1 = P("Connector", "USB_C_Receptacle_PowerOnly_6P", ref="J1", footprint=FP_USB, value="USB-C PowerOnly")
j1["VBUS"] += vbus
j1["GND"] += gnd
j1["SHIELD"] += gnd
for cc, name in (("CC1", "R1"), ("CC2", "R2")):
    r = P("Device", "R", ref=name, value="5.1k", footprint=FP_R)   # 受电端下拉，取值待规范核对
    j1[cc] += r[1]
    r[2] += gnd

# ---- VBUS 保护与储能 ----
d1 = P("Device", "D_TVS", ref="D1", value="TVS(单向，5V 轨，型号待选)", footprint="Diode_SMD:D_SMB")
d1[1] += vbus
d1[2] += gnd
c1 = P("Device", "C", ref="C1", value="10uF", footprint=FP_C)
c1[1] += vbus
c1[2] += gnd

# ---- 限流开关：控制风扇电源 ----
u1 = P("Power_Management", "TPS2051CDBV", ref="U1", value="TPS2051CDBV", footprint=FP_SOT235)
u1[5] += vbus        # IN
u1[1] += v5_fan      # OUT
u1[2] += gnd
u1[4] += fan_en      # EN：高有效（数据表已核对）
u1[3] += fault_n     # ~FLT：低有效开漏，过流/过温时拉低，约 9 ms 去抖（数据表已核对）
r3 = P("Device", "R", ref="R3", value="100k", footprint=FP_R)   # FAULT_N 上拉
r3[1] += v3v3
r3[2] += fault_n
c2 = P("Device", "C", ref="C2", value="10uF", footprint=FP_C)
c2[1] += v5_fan
c2[2] += gnd

# ---- 3.3V 稳压（MCU 供电，不受风扇开关影响）----
u2 = P("Regulator_Linear", "AP2112K-3.3", ref="U2", footprint=FP_SOT235)
u2[1] += vbus        # VIN
u2[3] += vbus        # EN 接 VIN，常开
u2[2] += gnd
u2[4] += NC
u2[5] += v3v3
for ref, net in (("C3", vbus), ("C4", v3v3)):
    c = P("Device", "C", ref=ref, value="1uF", footprint=FP_C_SMALL)
    c[1] += net
    c[2] += gnd

# ---- 风扇接口（引脚顺序待所选风扇确认）----
_spec = yaml.safe_load((ROOT / "spec/product.yaml").read_text(encoding="utf-8"))
j2 = P("Connector_Generic", "Conn_01x04", ref="J2", value="风扇接口(参考风扇引脚顺序)", footprint=FP_H4)
_fan_map = {"GND": gnd, "VCC": v5_fan, "TACH": fan_tach, "PWM": fan_pwm}
for _i, _nm in enumerate(_spec["electrical"]["load"]["fan"]["connector_pinout"], start=1):
    j2[_i] += _fan_map[_nm]
r4 = P("Device", "R", ref="R4", value="10k", footprint=FP_R)    # TACH 上拉
r4[1] += v3v3
r4[2] += fan_tach

# ---- MCU：接线由 spec 引脚表驱动 ----
mcu_data = yaml.safe_load((ROOT / "fw/data/stm32c011f6_tssop20.yaml").read_text(encoding="utf-8"))
spec = yaml.safe_load((ROOT / "spec/product.yaml").read_text(encoding="utf-8"))
u3 = P("MCU_ST_STM32C0", "STM32C011F6Px", ref="U3", value="STM32C011F6P6(暂定)", footprint=FP_MCU)
u3["VDD"] += v3v3
u3["VSS"] += gnd
nets = {n.name: n for n in (gnd, vbus, v5_fan, v3v3, fan_en, fault_n, fan_pwm, fan_tach)}
for p_ in spec["electrical"]["pins"]:
    if p_["net"] not in nets:
        nets[p_["net"]] = Net(p_["net"])
    u3[mcu_data["pins"][p_["pin"]]["tssop"]] += nets[p_["net"]]
for c_ in ("C5", "C6"):                       # 数据表 VDD 去耦：100 nF + 4.7 uF
    cc = P("Device", "C", ref=c_, value="100nF" if c_ == "C5" else "4.7uF",
           footprint=FP_C_SMALL if c_ == "C5" else FP_C)
    cc[1] += v3v3
    cc[2] += gnd

# SWD 调试口：3V3 / SWDIO / SWCLK / NRST / GND
swdio, swclk, nrst = Net("SWDIO"), Net("SWCLK"), Net("NRST")
for name_, net_ in (("PA13", swdio), ("PA14", swclk), ("PF2", nrst)):
    u3[mcu_data["pins"][name_]["tssop"]] += net_
j4 = P("Connector_Generic", "Conn_01x05", ref="J4", value="SWD(3V3,SWDIO,SWCLK,NRST,GND)", footprint=FP_H5)
for i, net_ in enumerate((v3v3, swdio, swclk, nrst, gnd), start=1):
    j4[i] += net_

# 未用引脚显式标为 NC（意图写入报告；固件保持复位默认的模拟输入状态）
used = {p_["pin"] for p_ in spec["electrical"]["pins"]} | {"PA13", "PA14", "PF2"}
unused = [n for n in mcu_data["pins"] if n not in used]
for n in unused:
    u3[mcu_data["pins"][n]["tssop"]] += NC

# 按键：按下接地，MCU 内部上拉
sw1 = P("Switch", "SW_Push", ref="SW1", value="按键(型号待选)", footprint=FP_SW)
sw1[1] += nets["BTN"]
sw1[2] += gnd

# LED：PA3 → 限流电阻 → LED → GND（假设高电平点亮；GPIO 驱动能力 ±6 mA 见数据表）
led_a = Net("LED_A")
r6 = P("Device", "R", ref="R6", value="330", footprint=FP_R)
r6[1] += nets["LED"]
r6[2] += led_a
d2 = P("Device", "LED", ref="D2", value="LED(颜色/Vf 待选)", footprint=FP_LED)
d2[2] += led_a
d2[1] += gnd

# FAN_EN 默认电平：外部下拉保证上电默认关断（TPS2051C 使能高有效，已核对）
r5 = P("Device", "R", ref="R5", value="100k(EN 高有效，默认下拉关断)", footprint=FP_R)
r5[1] += fan_en
r5[2] += gnd

# ================= 检查 =================
lines = []
bad = False


def log(s=""):
    print(s)
    lines.append(s)


def fault_input_for_erc():
    routes = [p for p in spec["electrical"]["pins"] if p["function"] == "FAULT_N" or p["net"] == "FAULT_N"]
    if len(routes) != 1:
        return None
    route = routes[0]
    if (route["function"], route["net"], route["direction"]) != ("FAULT_N", "FAULT_N", "in"):
        return None
    pin = u3[mcu_data["pins"][route["pin"]]["tssop"]]
    expected = {("U1", "3"), ("U3", str(pin.num)), ("R3", "2")}
    actual = {(p.part.ref, str(p.num)) for p in fault_n.pins}
    if (actual == expected and r3[1].net is v3v3 and u1[3].func == Pin.types.OPENCOLL
            and pin.func in (Pin.types.BIDIR, Pin.types.INPUT)):
        return pin
    return None


fault_input = fault_input_for_erc()
if fault_input is None:
    log("  [FAIL] FAULT_N 须由 U1 开漏输出驱动，经 R3 上拉至 V3V3，仅接 spec 指定的 MCU 输入")
    bad = True
    ERC()
else:
    # 仅在本次 ERC 中使用固件定义的方向，导出的网表保留官方符号的引脚类型。
    original_func = fault_input.func
    fault_input.func = Pin.types.INPUT
    try:
        ERC()
    finally:
        fault_input.func = original_func
try:
    ne, nw = erc_logger.error.count, erc_logger.warning.count
except Exception:
    ne = nw = -1
log(f"SKiDL ERC: {ne} 个错误, {nw} 个警告")
if fault_input is not None:
    log(f"  FAULT_N：U1 开漏输出经 R3 上拉至 V3V3，按 MCU {fault_input.name} 的输入用途执行 ERC")
log(f"  未用 MCU 引脚 {len(unused)} 个已显式标为 NC：{', '.join(unused)}；固件保持复位默认的模拟输入状态（待数据表核对）")
if ne != 0 or nw != 0:
    log("  [FAIL] ERC 仍有错误或警告，请查看原始检查日志")
    bad = True

generate_netlist(file_="power_block.net")


def pads_of(fp):
    lib, name = fp.split(":")
    f = FP_DIR / f"{lib}.pretty" / f"{name}.kicad_mod"
    if not f.exists():
        return None
    return set(re.findall(r'\(pad\s+"?([^"\s)]+)"?', f.read_text(encoding="utf-8")))


log("\n封装焊盘与符号引脚核对:")
for p in default_circuit.parts:
    fp = getattr(p, "footprint", None)
    if not fp:
        continue
    pads = pads_of(fp)
    if pads is None:
        log(f"  [FAIL] {p.ref}: 封装文件不存在 {fp}")
        bad = True
        continue
    pins = {str(x.num) for x in p.pins}
    missing = sorted(pins - pads)
    if missing:
        log(f"  [FAIL] {p.ref}: 符号引脚 {missing} 在封装 {fp} 中没有对应焊盘")
        bad = True
    else:
        log(f"  [ OK ] {p.ref}: {p.name} ↔ {fp.split(':')[1]}")

# ---- MCU 接线与 spec / 数据表交叉检查 ----
log("\nMCU 接线与 spec 引脚表交叉检查:")
sym_names = {str(x.num): x.name for x in u3.pins}
for p_ in spec["electrical"]["pins"]:
    num = mcu_data["pins"][p_["pin"]]["tssop"]
    pin_obj = u3[num]
    got = pin_obj.net.name if pin_obj.net is not None else None
    sym_ok = p_["pin"] in sym_names.get(str(num), "")
    if got == p_["net"] and sym_ok:
        log(f"  [ OK ] 脚{num:<3}{p_['pin']:<5} → {got:<9}（符号引脚名 {sym_names[str(num)]}）")
    else:
        log(f"  [FAIL] 脚{num} {p_['pin']}: 网络 {got} ≠ spec {p_['net']}，或符号引脚名 {sym_names.get(str(num))} 与数据表不符")
        bad = True
for name_ in ("PA13", "PA14", "PF2"):
    num = mcu_data["pins"][name_]["tssop"]
    if name_ not in sym_names.get(str(num), ""):
        log(f"  [FAIL] 保留脚 {name_} 的符号引脚名与数据表不符")
        bad = True
nets_now = {n.name for n in default_circuit.nets}
nets = nets_now

log("\nU1 限流开关引脚功能与数据表（5 脚封装）核对:")
ds_u1 = {1: "OUT", 2: "GND", 3: "FLT", 4: "EN", 5: "IN"}
u1_names = {int(x.num): x.name for x in u1.pins}
for n_, want in ds_u1.items():
    if want in u1_names.get(n_, ""):
        log(f"  [ OK ] 脚{n_} {want}")
    else:
        log(f"  [FAIL] 脚{n_}: 数据表 {want}，符号 {u1_names.get(n_)}")
        bad = True

# ---- 输出 ----
import json
circ = {"parts": [{"ref": p.ref, "name": p.name, "value": str(p.value), "footprint": p.footprint}
                  for p in default_circuit.parts],
        "nets": {n.name: [[pin.part.ref, str(pin.num)] for pin in n.pins]
                 for n in default_circuit.nets if n.pins and n.name not in ("NC", "__NOCONNECT")}}
Path("circuit.json").write_text(json.dumps(circ, ensure_ascii=False, indent=1), encoding="utf-8")
with open("power_block_bom.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["ref", "symbol", "value", "footprint", "status"])
    for p in sorted(default_circuit.parts, key=lambda x: x.ref):
        w.writerow([p.ref, p.name, p.value, p.footprint, PLACEHOLDER])
log(f"\n器件数: {len(default_circuit.parts)}  网络数: {len(nets_now)}")
log("结论: " + ("存在 FAIL，需处理" if bad else "ERC 与封装核对通过；KiCad 原生 ERC 需在 KiCad ≥ 8 环境运行"))

Path("report.txt").write_text("\n".join(lines), encoding="utf-8")
for fn in ("power_block.net", "power_block_bom.csv", "report.txt", "circuit.json"):
    shutil.copy(fn, OUT / fn)
sys.exit(1 if bad else 0)
