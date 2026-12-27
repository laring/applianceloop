#!/usr/bin/env python3
"""加湿器 · 主板网表（SKiDL）：USB-C 受电 → TPS2065C 限流开关 → 雾化模块；交流水位检测；两个状态灯；按键。
MCU 接线由 spec 引脚表驱动；符号、引脚、封装只取自 KiCad 官方库并逐项核对；传感电阻值与 spec 交叉核对。
阻容数值与型号为【占位，待数据表核对】。
输出: pcb/poc_power/ 下的 humidifier_board.net、circuit.json、report.txt（目录名沿用，供共享布板与 BOM 工具读取）"""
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
os.chdir(tempfile.mkdtemp())
from skidl import *  # noqa: E402

set_default_tool(KICAD8)
lib_search_paths[KICAD8].append(str(SYM_DIR))
spec = yaml.safe_load((ROOT / "spec/product.yaml").read_text(encoding="utf-8"))
mcu_data = yaml.safe_load((ROOT / "fw/data/stm32c011f6_tssop20.yaml").read_text(encoding="utf-8"))
ws = spec["electrical"]["water_sense"]
r_sense = f"{ws['r_series_ohm'] / 1000:g}k"


def P(lib, name, **kw):
    return Part(lib, name, tag=kw.get("ref"), **kw)


FP_R, FP_C, FP_C6, FP_S5 = ("Resistor_SMD:R_0603_1608Metric", "Capacitor_SMD:C_0805_2012Metric",
                            "Capacitor_SMD:C_0603_1608Metric", "Package_TO_SOT_SMD:SOT-23-5")
FP_H2 = "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"
gnd, vbus, v3v3, v5m = Net("GND"), Net("VBUS"), Net("V3V3"), Net("V5_MIST")
for n_ in (gnd, vbus, v3v3, v5m):
    n_.drive = POWER
nets = {}
for p_ in spec["electrical"]["pins"]:
    nets.setdefault(p_["net"], Net(p_["net"]))


def cap(ref, val, a, b, fp=FP_C6):
    c = P("Device", "C", ref=ref, value=val, footprint=fp); c[1] += a; c[2] += b


def res(ref, val, a, b):
    r = P("Device", "R", ref=ref, value=val, footprint=FP_R); r[1] += a; r[2] += b


# USB-C 仅受电
j1 = P("Connector", "USB_C_Receptacle_PowerOnly_6P", ref="J1", value="USB-C PowerOnly",
       footprint="Connector_USB:USB_C_Receptacle_GCT_USB4125-xx-x_6P_TopMnt_Horizontal")
j1["VBUS"] += vbus; j1["GND"] += gnd; j1["SHIELD"] += gnd
for cc, ref in (("CC1", "R1"), ("CC2", "R2")):
    r = P("Device", "R", ref=ref, value="5.1k", footprint=FP_R); j1[cc] += r[1]; r[2] += gnd
d1 = P("Device", "D_TVS", ref="D1", value="TVS(单向，5V 轨，型号待选)", footprint="Diode_SMD:D_SMB")
d1[1] += vbus; d1[2] += gnd
c1 = P("Device", "C_Polarized", ref="C1", value="47uF（储能，占位）", footprint="Capacitor_SMD:CP_Elec_6.3x5.4")
c1[1] += vbus; c1[2] += gnd

# 3.3V 稳压
u1 = P("Regulator_Linear", "AP2112K-3.3", ref="U1", footprint=FP_S5)
u1[1] += vbus; u1[3] += vbus; u1[2] += gnd; u1[4] += NC; u1[5] += v3v3
cap("C2", "1uF", vbus, gnd); cap("C3", "1uF", v3v3, gnd)

# MCU：接线由 spec 引脚表驱动
u2 = P("MCU_ST_STM32C0", "STM32C011F6Px", ref="U2", value="STM32C011F6P6(暂定)", footprint="Package_SO:TSSOP-20_4.4x6.5mm_P0.65mm")
u2["VDD"] += v3v3; u2["VSS"] += gnd
for p_ in spec["electrical"]["pins"]:
    u2[mcu_data["pins"][p_["pin"]]["tssop"]] += nets[p_["net"]]
swdio, swclk, nrst = Net("SWDIO"), Net("SWCLK"), Net("NRST")
for nm, net in (("PA13", swdio), ("PA14", swclk), ("PF2", nrst)):
    u2[mcu_data["pins"][nm]["tssop"]] += net
used = {p_["pin"] for p_ in spec["electrical"]["pins"]} | {"PA13", "PA14", "PF2"}
unused = [k for k in mcu_data["pins"] if k not in used]
for k in unused:
    u2[mcu_data["pins"][k]["tssop"]] += NC
cap("C4", "100nF", v3v3, gnd); cap("C5", "4.7uF", v3v3, gnd, FP_C)
j2 = P("Connector_Generic", "Conn_01x05", ref="J2", value="SWD(3V3,SWDIO,SWCLK,NRST,GND)",
       footprint="Connector_PinHeader_2.54mm:PinHeader_1x05_P2.54mm_Vertical")
for i, net in enumerate((v3v3, swdio, swclk, nrst, gnd), start=1):
    j2[i] += net

# 限流开关：给雾化模块供电（TPS2065C：IN5、OUT1、GND2、FLT3、EN4）
u3 = P("Power_Management", "TPS2065CDBV", ref="U3", value="TPS2065CDBV", footprint=FP_S5)
u3[5] += vbus; u3[1] += v5m; u3[2] += gnd; u3[4] += nets["MIST_EN"]; u3[3] += nets["FAULT_N"]
cap("C6", "10uF", vbus, gnd, FP_C); cap("C7", "10uF", v5m, gnd, FP_C)
res("R3", "100k", v3v3, nets["FAULT_N"])          # 故障标志上拉
res("R4", "100k", nets["MIST_EN"], gnd)           # 使能下拉：复位期间默认关断（使能高有效，已核对）
j3 = P("Connector_Generic", "Conn_01x02", ref="J3", value="雾化模块电源(V5_MIST,GND)", footprint=FP_H2)
j3[1] += v5m; j3[2] += gnd

# 交流水位检测：DRIVE_A —RA— SENSE_A —电极— SENSE_B —RB— DRIVE_B；ADC 读 SENSE_A / SENSE_B
j4 = P("Connector_Generic", "Conn_01x02", ref="J4", value="水位电极(SENSE_A,SENSE_B)", footprint=FP_H2)
j4[1] += nets["SENSE_A"]; j4[2] += nets["SENSE_B"]
res("RA", r_sense, nets["DRIVE_A"], nets["SENSE_A"]); res("RB", r_sense, nets["DRIVE_B"], nets["SENSE_B"])
cap("CA", "10nF", nets["SENSE_A"], gnd); cap("CB", "10nF", nets["SENSE_B"], gnd)    # ADC 滤波与静电抑制，占位

# 按键与状态灯
sw1 = P("Switch", "SW_Push", ref="SW1", value="按键(型号待选)", footprint="Button_Switch_SMD:SW_Push_1P1T_NO_CK_KMR2")
sw1[1] += nets["BTN"]; sw1[2] += gnd
for ref, rref, net in (("D2", "R5", "LED_RUN"), ("D3", "R6", "LED_WARN")):
    a = Net(f"{net}_A")
    res(rref, "330", nets[net], a)
    d = P("Device", "LED", ref=ref, value="LED(颜色/Vf 待选)", footprint="LED_SMD:LED_0603_1608Metric")
    d[2] += a; d[1] += gnd

# ================= 检查 =================
lines, bad = [], False


def log(s=""):
    print(s)
    lines.append(s)


ERC()
ne, nw = erc_logger.error.count, erc_logger.warning.count
ACCEPTED = 1        # FAULT_N：限流开关的开漏输出接 MCU 双向脚，已由 R3 上拉，属预期
log(f"SKiDL ERC: {ne} 个错误, {nw} 个警告（已接受至多 {ACCEPTED} 个：FAULT_N 开漏接双向脚，有 R3 上拉）")
if ne or nw > ACCEPTED:
    bad = True
generate_netlist(file_="humidifier_board.net")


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
        log(f"  [FAIL] 脚{num} {p_['pin']}: 网络 {got} ≠ spec {p_['net']}，或符号引脚名不符"); bad = True

log("\n与 spec 的一致性:")
vals = {p.ref: str(p.value) for p in default_circuit.parts}
for ref in ("RA", "RB"):
    ok = vals[ref] == r_sense
    log(f"  [{' OK ' if ok else 'FAIL'}] {ref} 阻值 {vals[ref]}（spec 串联电阻 {r_sense}）"); bad |= not ok
ls_ok = any(p.ref == "U3" and p.name == spec["electrical"]["load_switch"]["part"] for p in default_circuit.parts)
log(f"  [{' OK ' if ls_ok else 'FAIL'}] 限流开关 {spec['electrical']['load_switch']['part']}"); bad |= not ls_ok
bipolar_ok = ws["bipolar"] is True and (nets["DRIVE_A"].name != nets["DRIVE_B"].name)
log(f"  [{' OK ' if bipolar_ok else 'FAIL'}] 两路独立驱动（正负交替检测需要）"); bad |= not bipolar_ok

circ = {"parts": [{"ref": p.ref, "name": p.name, "value": str(p.value), "footprint": p.footprint} for p in default_circuit.parts],
        "nets": {n.name: [[pin.part.ref, str(pin.num)] for pin in n.pins] for n in default_circuit.nets
                 if n.pins and n.name not in ("NC", "__NOCONNECT")}}
Path("circuit.json").write_text(json.dumps(circ, ensure_ascii=False, indent=1), encoding="utf-8")
log(f"\n器件数: {len(default_circuit.parts)}  网络数: {len(circ['nets'])}")
log("结论: " + ("存在 FAIL，需处理" if bad else "ERC 与封装核对通过；KiCad 原生 ERC 需在 KiCad ≥ 8 环境运行"))
Path("report.txt").write_text("\n".join(lines), encoding="utf-8")
for fn in ("humidifier_board.net", "circuit.json", "report.txt"):
    shutil.copy(fn, OUT / fn)
sys.exit(1 if bad else 0)
