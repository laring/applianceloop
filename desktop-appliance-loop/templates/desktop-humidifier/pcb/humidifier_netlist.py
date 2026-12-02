#!/usr/bin/env python3
"""生成样机干腔控制板网表。配套高频雾化驱动板为独立组件。"""
import builtins
import json
import os
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "pcb/poc_power"
OUT.mkdir(parents=True, exist_ok=True)
os.chdir(OUT)

from skidl import (ERC, KICAD8, POWER, SKIDL, Net, Part, Pin,
                   erc_logger, generate_netlist, lib_search_paths, set_default_tool)

set_default_tool(KICAD8)
NC = builtins.NC
default_circuit = builtins.default_circuit
lib_search_paths[KICAD8].append(os.environ.get("KICAD_SYMBOL_DIR", "/usr/share/kicad/symbols"))
footprints = Path(os.environ.get("KICAD_FOOTPRINT_DIR", "/usr/share/kicad/footprints"))
spec = yaml.safe_load((ROOT / "spec/product.yaml").read_text(encoding="utf-8"))
pin_data = yaml.safe_load((ROOT / "fw/data/stm32c011f6_tssop20.yaml").read_text(encoding="utf-8"))["pins"]

FP_RES = "Resistor_SMD:R_0603_1608Metric"
FP_CAP = "Capacitor_SMD:C_0603_1608Metric"
FP_BULK = "Capacitor_SMD:C_0805_2012Metric"
FP_SOT = "Package_TO_SOT_SMD:SOT-23-5"


def part(lib, name, ref, footprint, pinout, value=None):
    item = Part(lib, name, ref=ref, tag=ref, footprint=footprint, value=value or name)
    for number, net in pinout.items():
        item[number] += net
    return item


def pair(name, ref, value, footprint, a, b):
    return part("Device", name, ref, footprint, {1: a, 2: b}, value)


def connector(ref, label, pins, footprint=None):
    count = len(pins)
    footprint = footprint or f"Connector_JST:JST_XH_B{count}B-XH-A_1x{count:02d}_P2.50mm_Vertical"
    return part("Connector_Generic", f"Conn_01x{count:02d}", ref, footprint,
                dict(enumerate(pins, start=1)), label)


gnd, vbus, logic, atom_power, atom_logic = [Net(s) for s in ("GND", "VBUS", "V3V3", "ATOM_5V", "ATOM_3V3")]
# VBUS/GND 由 USB 输入，其他电源由相应器件输出。
gnd.drive = vbus.drive = POWER
cc1, cc2, detect, scl, sda = [Net(s) for s in ("CC1", "CC2", "VBUS_DET", "SCL", "SDA")]
arm, float_ok, switch_en, fault, btn = [Net(s) for s in ("ARM", "FLOAT_OK", "SWITCH_EN", "FAULT_N", "BTN")]
tx, rx, tx_module, rx_module = [Net(s) for s in ("ATOM_TX", "ATOM_RX", "MODULE_RX", "MODULE_TX")]
cin1, cin2, shield, ilim, status_led, led_a = [
    Net(s) for s in ("LEVEL_CIN", "REF_CIN", "CAP_SHIELD", "ILIM", "STATUS_LED", "LED_A")]

j1 = Part("Connector", "USB_C_Receptacle_PowerOnly_6P", ref="J1", tag="J1", value="USB-C 5V Sink",
          footprint="Connector_USB:USB_C_Receptacle_GCT_USB4125-xx-x_6P_TopMnt_Horizontal")
j1["VBUS"] += vbus
j1["GND"] += gnd
j1["SHIELD"] += gnd
j1["CC1"] += cc1
j1["CC2"] += cc2

# TUSB320LAI 固定为 UFP、I²C 地址 0x47，设备自带 Rd。
part("Interface_USB", "TUSB320", "U3", "Package_DFN_QFN:Texas_X2QFN-12_1.6x1.6mm_P0.4mm",
     {1: cc1, 2: cc2, 3: gnd, 4: detect, 5: gnd, 6: NC, 7: sda, 8: scl,
      9: NC, 10: gnd, 11: gnd, 12: logic}, spec["electrical"]["power"]["cc_controller"])
pair("R", "R1", "900k", FP_RES, vbus, detect)
pair("D_TVS", "D1", "SMAJ5.0A", "Diode_SMD:D_SMA", vbus, gnd)

part("Regulator_Linear", "AP2112K-3.3", "U1", FP_SOT,
     {1: vbus, 2: gnd, 3: vbus, 4: NC, 5: logic})
part("Regulator_Linear", "AP2112K-3.3", "U6", FP_SOT,
     {1: atom_power, 2: gnd, 3: atom_power, 4: NC, 5: atom_logic})

names = {n.name: n for n in (scl, sda, arm, float_ok, fault, btn, tx, rx, status_led)}
pinout = {pin_data[row["pin"]]["tssop"]: names[row["net"]] for row in spec["electrical"]["pins"]}
swdio, swclk, nrst = Net("SWDIO"), Net("SWCLK"), Net("NRST")
for pin, net in (("PA13", swdio), ("PA14", swclk), ("PF2", nrst)):
    pinout[pin_data[pin]["tssop"]] = net
for pin in pin_data.values():
    pinout.setdefault(pin["tssop"], NC)
mcu = part("MCU_ST_STM32C0", "STM32C011F6Px", "U2", "Package_SO:TSSOP-20_4.4x6.5mm_P0.65mm",
           pinout, spec["electrical"]["mcu"])
mcu["VDD"] += logic
mcu["VSS"] += gnd
for row in spec["electrical"]["pins"]:
    if row["direction"] in ("in", "out"):
        mcu[pin_data[row["pin"]]["tssop"]].func = (
            Pin.types.INPUT if row["direction"] == "in" else Pin.types.OUTPUT)
connector("J2", "SWD (3V3, DIO, CLK, NRST, GND)", (logic, swdio, swclk, nrst, gnd),
          "Connector_PinHeader_2.54mm:PinHeader_1x05_P2.54mm_Vertical")
part("Switch", "SW_Push", "SW1", "Button_Switch_SMD:SW_Push_1P1T_NO_CK_KMR2", {1: btn, 2: gnd})

# 两个外贴感应面加屏蔽。干区的常开浮子触点闭合才允许硬件使能。
part("Sensor_Proximity", "FDC1004DGS", "U4", "Package_SO:TSSOP-10_3x3mm_P0.5mm",
     {1: shield, 2: cin1, 3: cin2, 4: NC, 5: NC, 6: NC, 7: gnd, 8: logic, 9: scl, 10: sda})
connector("J3", "常开低水位磁浮子 (3V3, FLOAT_OK)", (logic, float_ok))
connector("J4", "外贴液位电极 (LEVEL, REF, SHIELD, GND)", (cin1, cin2, shield, gnd))
part("74xGxx", "74LVC1G08", "U8", FP_SOT, {1: arm, 2: float_ok, 3: gnd, 4: switch_en, 5: logic})

# 数据表的 DRV Pin Functions。官方库尚无该型号，保持热焊盘 7 接地。
limit = Part(name="TPS25200", tool=SKIDL, ref_prefix="U", ref="U5", tag="U5",
             value=spec["electrical"]["load_switch"]["part"],
             footprint="Package_SON:WSON-6-1EP_2x2mm_P0.65mm_EP1x1.6mm")
for no, (name, kind, net) in enumerate(
    (("OUT", "PWROUT", atom_power), ("ILIM", "OUTPUT", ilim), ("FAULT", "OPENCOLL", fault),
     ("EN", "INPUT", switch_en), ("GND", "PWRIN", gnd), ("IN", "PWRIN", vbus), ("PAD", "PASSIVE", gnd)), 1
):
    limit.add_pins(Pin(num=str(no), name=name, func=Pin.types[kind]))
    limit[no] += net

# 缓冲器与模块 I/O 参考由雾化支路供电。Ioff 隔断主控 UART 经 I/O 反向供电。
buffer = part("74xGxx", "74LVC2G125", "U7", "Package_SO:VSSOP-8_2.3x2mm_P0.5mm",
              {1: gnd, 2: tx, 3: rx, 4: gnd, 5: rx_module, 6: tx_module, 7: gnd, 8: atom_logic},
              "SN74LVC2G125DCUR")
for pin in (3, 6):
    buffer[pin].func = Pin.types.OUTPUT  # Both OE pins are tied low.
module = connector("J5", "BM52D5021-1 (5V, GND, IOREF, RX, TX)",
                   (atom_power, gnd, atom_logic, tx_module, rx_module))
module[5].func = Pin.types.OUTPUT

for ref, value, a, b in (
    ("R2", "4.7k", scl, logic), ("R3", "4.7k", sda, logic),
    ("R4", f"{spec['electrical']['load_switch']['current_limit_resistor_ohm']}R 1%", ilim, gnd),
    ("R5", "10k", fault, logic), ("R6", "10k", float_ok, gnd), ("R7", "10k", arm, gnd),
    ("R8", "10k", atom_logic, gnd), ("R9", "10k", switch_en, gnd), ("R10", "1k", status_led, led_a),
):
    pair("R", ref, value, FP_RES, a, b)
pair("LED", "D2", "运行指示灯", "LED_SMD:LED_0603_1608Metric", gnd, led_a)
for ref, value, net in (
    ("C1", "1uF", vbus), ("C2", "1uF", vbus), ("C3", "1uF", logic),
    ("C4", "100nF", logic), ("C5", "4.7uF", logic), ("C6", "100nF", logic),
    ("C7", "100nF", logic), ("C8", "100nF", vbus), ("C9", "10uF", atom_power),
    ("C10", "1uF", atom_power), ("C11", "1uF", atom_logic), ("C12", "100nF", atom_logic),
    ("C13", "100nF", logic),
):
    pair("C", ref, value, FP_BULK if value in ("4.7uF", "10uF") else FP_CAP, net, gnd)

ERC()
errors = erc_logger.error.count
warnings = erc_logger.warning.count
report = [f"SKiDL ERC: {errors} 个错误, {warnings} 个警告"]
for item in default_circuit.parts:
    library, name = item.footprint.split(":")
    path = footprints / f"{library}.pretty" / f"{name}.kicad_mod"
    pads = set(re.findall(r'\(pad\s+"?([^"\s)]+)', path.read_text(encoding="utf-8"))) if path.is_file() else set()
    missing = {str(pin.num) for pin in item.pins} - pads
    if missing:
        report.append(f"[FAIL] {item.ref} 封装 {name} 缺少焊盘 {', '.join(sorted(missing))}")
for row in spec["electrical"]["pins"]:
    pin = mcu[pin_data[row["pin"]]["tssop"]]
    if row["pin"] not in pin.name or pin.net.name != row["net"]:
        report.append(f"[FAIL] MCU 线序与产品定义不符: {row['pin']}")

circuit = {
    "parts": [{"ref": p.ref, "name": p.name, "value": str(p.value), "footprint": p.footprint}
              for p in default_circuit.parts],
    "nets": {n.name: [[p.part.ref, str(p.num)] for p in n.pins]
             for n in default_circuit.nets if n.pins and n.name not in ("NC", "__NOCONNECT")},
}
report.append(f"器件数: {len(circuit['parts'])} 网络数: {len(circuit['nets'])}")
report.append("原厂 UART 雾化驱动板与雾化片在 J5 外，PCB DRC 仅覆盖控制板。")
Path("report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
print("\n".join(report))
if errors or any(line.startswith("[FAIL]") for line in report):
    sys.exit(1)
generate_netlist(file_="humidifier_board.net")
Path("circuit.json").write_text(json.dumps(circuit, ensure_ascii=False, indent=1), encoding="utf-8")
