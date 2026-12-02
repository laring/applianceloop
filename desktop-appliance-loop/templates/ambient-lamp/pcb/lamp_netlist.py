#!/usr/bin/env python3
"""氛围灯 · 主板网表（SKiDL）：USB-C 受电 → LDO(3.3V) → STM32C011F6；MCU 数据脚经电平转换后驱动 12 颗灯珠串联。
灯珠数量取自 spec；MCU 接线由 spec 引脚表驱动；符号、引脚、封装只取自 KiCad 官方库并逐项核对。
阻容数值与电平转换芯片的引脚定义均为【占位，待数据表核对】。
输出: pcb/poc_power/ 下的 lamp_board.net、circuit.json、report.txt（目录名沿用，供共享的布板与 BOM 工具读取）
退出码: 有 ERC 错误、封装焊盘不匹配或接线与 spec 不一致时为 1"""
import json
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


def find_dir(env, cands):
    if os.environ.get(env):
        return Path(os.environ[env])
    for c in cands:
        if Path(c).exists():
            return Path(c)
    sys.exit(f"找不到 KiCad 库目录，请设置 {env}")


SYM_DIR = find_dir("KICAD_SYMBOL_DIR", ["/usr/share/kicad/symbols"])
FP_DIR = find_dir("KICAD_FOOTPRINT_DIR", ["/usr/share/kicad/footprints"])
work = tempfile.mkdtemp()
os.chdir(work)
from skidl import *  # noqa: E402

set_default_tool(KICAD8)
lib_search_paths[KICAD8].append(str(SYM_DIR))
spec = yaml.safe_load((ROOT / "spec/product.yaml").read_text(encoding="utf-8"))
mcu_data = yaml.safe_load((ROOT / "fw/data/stm32c011f6_tssop20.yaml").read_text(encoding="utf-8"))
N = int(spec["electrical"]["led"]["count"])


def P(lib, name, **kw):
    return Part(lib, name, tag=kw.get("ref"), **kw)


FP_R, FP_C, FP_C6, FP_S5 = ("Resistor_SMD:R_0603_1608Metric", "Capacitor_SMD:C_0805_2012Metric",
                            "Capacitor_SMD:C_0603_1608Metric", "Package_TO_SOT_SMD:SOT-23-5")
gnd, vbus, v3v3 = Net("GND"), Net("VBUS"), Net("V3V3")
for n_ in (gnd, vbus, v3v3):
    n_.drive = POWER
mcu_led, led_line, led_din, btn = Net("MCU_LED"), Net("LED_LINE"), Net("LED_DIN"), Net("BTN")

# USB-C 仅受电
j1 = P("Connector", "USB_C_Receptacle_PowerOnly_6P", ref="J1", value="USB-C PowerOnly",
       footprint="Connector_USB:USB_C_Receptacle_GCT_USB4125-xx-x_6P_TopMnt_Horizontal")
j1["VBUS"] += vbus; j1["GND"] += gnd; j1["SHIELD"] += gnd
for cc, ref in (("CC1", "R1"), ("CC2", "R2")):
    r = P("Device", "R", ref=ref, value="5.1k", footprint=FP_R)
    j1[cc] += r[1]; r[2] += gnd
d1 = P("Device", "D_TVS", ref="D1", value="TVS(单向，5V 轨，型号待选)", footprint="Diode_SMD:D_SMB")
d1[1] += vbus; d1[2] += gnd
c1 = P("Device", "C_Polarized", ref="C1", value="100uF（灯珠储能，占位）", footprint="Capacitor_SMD:CP_Elec_6.3x5.4")
c1[1] += vbus; c1[2] += gnd

# 3.3V 稳压
u1 = P("Regulator_Linear", "AP2112K-3.3", ref="U1", footprint=FP_S5)
u1[1] += vbus; u1[3] += vbus; u1[2] += gnd; u1[4] += NC; u1[5] += v3v3
for ref, net in (("C2", vbus), ("C3", v3v3)):
    c = P("Device", "C", ref=ref, value="1uF", footprint=FP_C6)
    c[1] += net; c[2] += gnd

# MCU：接线由 spec 引脚表驱动
u2 = P("MCU_ST_STM32C0", "STM32C011F6Px", ref="U2", value="STM32C011F6P6(暂定)", footprint="Package_SO:TSSOP-20_4.4x6.5mm_P0.65mm")
u2["VDD"] += v3v3; u2["VSS"] += gnd
nets = {"MCU_LED": mcu_led, "BTN": btn}
for p_ in spec["electrical"]["pins"]:
    u2[mcu_data["pins"][p_["pin"]]["tssop"]] += nets[p_["net"]]
swdio, swclk, nrst = Net("SWDIO"), Net("SWCLK"), Net("NRST")
for nm, net in (("PA13", swdio), ("PA14", swclk), ("PF2", nrst)):
    u2[mcu_data["pins"][nm]["tssop"]] += net
used = {p_["pin"] for p_ in spec["electrical"]["pins"]} | {"PA13", "PA14", "PF2"}
unused = [k for k in mcu_data["pins"] if k not in used]
for k in unused:
    u2[mcu_data["pins"][k]["tssop"]] += NC
for ref, val, fp in (("C4", "100nF", FP_C6), ("C5", "4.7uF", FP_C)):
    c = P("Device", "C", ref=ref, value=val, footprint=fp)
    c[1] += v3v3; c[2] += gnd
j2 = P("Connector_Generic", "Conn_01x05", ref="J2", value="SWD(3V3,SWDIO,SWCLK,NRST,GND)",
       footprint="Connector_PinHeader_2.54mm:PinHeader_1x05_P2.54mm_Vertical")
for i, net in enumerate((v3v3, swdio, swclk, nrst, gnd), start=1):
    j2[i] += net
sw1 = P("Switch", "SW_Push", ref="SW1", value="按键(型号待选)", footprint="Button_Switch_SMD:SW_Push_1P1T_NO_CK_KMR2")
sw1[1] += btn; sw1[2] += gnd

# 电平转换（灯珠 VIH=0.7×VDD 高于 MCU 输出）：5 脚缓冲器，引脚 1=OE(低有效)、2=A、3=GND、4=Y、5=VCC（待数据表核对）
u3 = P("74xGxx", "74AHCT1G125", ref="U3", value="74AHCT1G125(电平转换，占位)", footprint=FP_S5)
u3[5] += vbus; u3[3] += gnd; u3[1] += gnd; u3[2] += mcu_led; u3[4] += led_line
c6 = P("Device", "C", ref="C6", value="100nF", footprint=FP_C6)
c6[1] += vbus; c6[2] += gnd
r3 = P("Device", "R", ref="R3", value="330", footprint=FP_R)         # 串联电阻，抑制数据线反射
r3[1] += led_line; r3[2] += led_din
r4 = P("Device", "R", ref="R4", value="10k", footprint=FP_R)         # 复位期间保持数据线为低
r4[1] += mcu_led; r4[2] += gnd

# 灯珠链：LED1.DIN ← LED_DIN；LEDk.DOUT → LED(k+1).DIN；最后一颗 DOUT 悬空
prev = led_din
for k in range(1, N + 1):
    led = P("LED", "WS2812B", ref=f"LED{k}", value="WS2812B兼容(型号待选)", footprint="LED_SMD:LED_WS2812B_PLCC4_5.0x5.0mm_P3.2mm")
    led[1] += vbus; led[3] += gnd; led[4] += prev
    if k < N:
        prev = Net(f"DCHAIN{k}")
        led[2] += prev
    else:
        led[2] += NC
    c = P("Device", "C", ref=f"CL{k}", value="100nF", footprint=FP_C6)
    c[1] += vbus; c[2] += gnd

# ================= 检查 =================
lines, bad = [], False


def log(s=""):
    print(s)
    lines.append(s)


ERC()
ne, nw = erc_logger.error.count, erc_logger.warning.count
log(f"SKiDL ERC: {ne} 个错误, {nw} 个警告")
if ne or nw:
    bad = True
generate_netlist(file_="lamp_board.net")


def pads_of(fp):
    lib, name = fp.split(":")
    f = FP_DIR / f"{lib}.pretty" / f"{name}.kicad_mod"
    return set(re.findall(r'\(pad\s+"?([^"\s)]+)"?', f.read_text(encoding="utf-8"))) if f.exists() else None


log("\n封装焊盘与符号引脚核对:")
for p in default_circuit.parts:
    pads = pads_of(p.footprint)
    if pads is None:
        log(f"  [FAIL] {p.ref}: 封装文件不存在 {p.footprint}"); bad = True; continue
    miss = sorted({str(x.num) for x in p.pins} - pads)
    if miss:
        log(f"  [FAIL] {p.ref}: 符号引脚 {miss} 在封装中没有对应焊盘"); bad = True
log(f"  已核对 {len(default_circuit.parts)} 个器件")

log("\nMCU 与 spec 引脚表、数据表核对:")
sym = {str(x.num): x.name for x in u2.pins}
for p_ in spec["electrical"]["pins"]:
    num = mcu_data["pins"][p_["pin"]]["tssop"]
    got = u2[num].net.name if u2[num].net is not None else None
    if got == p_["net"] and p_["pin"] in sym.get(str(num), ""):
        log(f"  [ OK ] 脚{num:<3}{p_['pin']:<5} → {got}")
    else:
        log(f"  [FAIL] 脚{num} {p_['pin']}: 网络 {got} ≠ spec {p_['net']}，或符号引脚名 {sym.get(str(num))} 不符"); bad = True

log("\n与 spec 的一致性:")
n_led = sum(1 for p in default_circuit.parts if p.ref.startswith("LED"))
log(f"  [{' OK ' if n_led == N else 'FAIL'}] 灯珠数 {n_led}（spec {N}）"); bad |= n_led != N
has_ls = any(p.name == "74AHCT1G125" for p in default_circuit.parts)
need_ls = spec["electrical"]["logic"]["level_shifter"]
log(f"  [{' OK ' if has_ls == bool(need_ls) else 'FAIL'}] 电平转换：spec {'要求' if need_ls else '不要求'}，网表{'有' if has_ls else '无'}"); bad |= has_ls != bool(need_ls)

circ = {"parts": [{"ref": p.ref, "name": p.name, "value": str(p.value), "footprint": p.footprint} for p in default_circuit.parts],
        "nets": {n.name: [[pin.part.ref, str(pin.num)] for pin in n.pins] for n in default_circuit.nets
                 if n.pins and n.name not in ("NC", "__NOCONNECT")}}
Path("circuit.json").write_text(json.dumps(circ, ensure_ascii=False, indent=1), encoding="utf-8")
log(f"\n器件数: {len(default_circuit.parts)}  网络数: {len(circ['nets'])}")
log("结论: " + ("存在 FAIL，需处理" if bad else "ERC 与封装核对通过；KiCad 原生 ERC 需在 KiCad ≥ 8 环境运行"))
Path("report.txt").write_text("\n".join(lines), encoding="utf-8")
for fn in ("lamp_board.net", "circuit.json", "report.txt"):
    shutil.copy(fn, OUT / fn)
sys.exit(1 if bad else 0)
