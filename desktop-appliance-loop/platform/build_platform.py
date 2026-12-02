#!/usr/bin/env python3
"""由仓库当前数据生成网页平台（单文件 HTML）：python platform/build_platform.py [输出路径]"""
import base64, csv, io, json, re, sys
from datetime import date
from pathlib import Path
import yaml
from PIL import Image
R = Path(__file__).resolve().parent.parent
spec = yaml.safe_load((R / "spec/product.yaml").read_text(encoding="utf-8"))
mcu = yaml.safe_load((R / "fw/data/stm32c011f6_tssop20.yaml").read_text(encoding="utf-8"))
rd = lambda p: (R / p).read_text(encoding="utf-8", errors="ignore") if (R / p).exists() else ""
rep = rd("reports/run_all_report.md")
stages = [[c.strip() for c in l.strip().strip("|").split("|")] for l in rep.splitlines()
          if l.startswith("|") and not l.startswith("|---") and "阶段" not in l.split("|")[1]]
g = lambda pat, t: (re.search(pat, t) or [None, "—"])[1]
brd = rd("pcb/poc_power/board_report.txt")
fwsum = next((s[3] for s in stages if "ARM" in s[0]), "")
tsum = next((s[3] for s in stages if "单元测试" in s[0]), "")
npass = sum(1 for s in stages if s[1] == "PASS")
openq = [q for q in spec["open_questions"] if q["status"] == "open"]
m, e, pc, fan = spec["mech"], spec["mech"]["envelope_mm"], spec["electrical"]["pcb"], spec["electrical"]["load"]["fan"]
img = Image.open(R / "reports/board_preview.png").convert("RGB")
img.thumbnail((900, 900))
buf = io.BytesIO(); img.quantize(64).save(buf, "PNG", optimize=True)
D = {
 "built": "数据生成于 " + str(date.today()),
 "stats": [["流水线通过", f"{npass}/{len(stages)}"], ["DRC 违规 / 未连接", f"{g(r'违规 (\d+)', brd)} / {g(r'未连接项 (\d+)', brd)}"],
           ["固件 Flash", g(r"Flash (\d+) B", fwsum) + " B"], ["单元测试", g(r"(\d+) Tests", tsum) + " 项通过"], ["待确认问题", str(len(openq))]],
 "stages": stages, "unverified": ["PlatformIO 构建本身；任何实物行为（时钟、PWM、TACH、看门狗、限流动作）", "KiCad 原生 ERC（需 KiCad ≥ 8）；布板的 EMC、热与信号完整性", "真实风扇型号、器件数值与价格；成本、合规、认证（暂缓）"],
 "reqs": [[r["id"], r["text"], r["priority"], r["verify"], r["owner"]] for r in spec["requirements"]["items"]],
 "qs": [[q["id"], q["status"], q.get("answer") or q.get("text", "")] for q in spec["open_questions"]],
 "log": [[c["date"], c["section"], c["reason"]] for c in reversed(spec["change_log"])],
 "board": [["PCB", f"{pc['size_mm']['l']}×{pc['size_mm']['w']} mm"], ["走线 / 过孔", g(r"走线段 (\d+)", brd) + " / " + g(r"过孔 (\d+)", brd)], ["层数", str(pc["layers"])], ["器件数", "21"]],
 "img": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode(),
 "pins": [[p["function"], p["net"], p["pin"], mcu["pins"][p["pin"]]["tssop"], p["direction"], p.get("periph", "")] for p in spec["electrical"]["pins"]],
 "bom": [[r["ref"], r["mpn"], r["description"], r["package"], r["qty"], r["status"]] for r in csv.DictReader(open(R / "spec/bom.csv", encoding="utf-8"))],
 "mech": [["整机包络 l×w×h", f"{e['l']}×{e['w']}×{e['h']} mm"], ["风扇框架", f"{fan['size_mm']}×{fan['size_mm']}×{fan['thickness_mm']} mm（参考 {fan['current_max_a']} A 满速）"], ["底座", f"Ø{m['stack']['base_dia_mm']} × {m['stack']['base_h_mm']} mm，立柱 {m['stack']['neck_mm']} mm"], ["壁厚 / 拔模（假设）", f"{m['wall_thickness_mm']} mm / {m['draft_angle_deg']}°"], ["PCB 悬挂净空", f"{m['base_layout']['pcb_gap_to_top_mm']} mm，按键限高 {m['base_layout']['button_max_height_mm']} mm"]],
 "loops": [["120 mm 风扇与 190 mm 整机高度冲突", "几何自检", "改用 92 mm 风扇，包络放宽到 210 mm"], ["USB-C 缩进 7.3 mm 超限", "底座结构检查", "PCB 前角倒角 14 mm"], ["ISENSE 无法由限流开关提供", "网表与引脚表交叉检查", "改为 FAN_EN / FAULT_N"], ["6×6 按键高 9.5 mm 放不进 6 mm 净空", "选型核对", "按键限高 ≤ 5 mm"], ["未用引脚被伪网络连在一起", "布板 DRC 复核", "从源头排除 NC 伪网络"]],
 "fwstats": [["Flash", fwsum.split("/")[0].replace("Flash", "").strip() or "—"], ["RAM", g(r"RAM (\d+ B)", fwsum)], ["PWM", f"{spec['firmware']['pwm_freq_hz']} Hz"], ["档位", f"{spec['firmware']['speed_levels']} 档"]],
 "fsm": [["关机", "上电默认；高档再按键", "使能关、占空比 0、LED 灭"], ["低 / 高", "按键循环", "软启动；LED 闪 1 / 2 次后常亮"], ["故障", "2 s 无测速脉冲（堵转）或 FAULT_N 低持续（过流）", "使能关；LED 快闪；锁存"], ["清故障", "故障源消失后按键", "回到关机"]],
 "path": [["0 产品定义", "填 product.yaml，登记假设", "需求有 ID 与验证方法"], ["1 造型", "效果图与选型清单评审", "注塑可行、风道、PCB 位置"], ["2 约束求解", "几何与电气自检", "包络、风扇、电流无冲突"], ["3 并行开发", "结构 / 电路 / 固件", "各自门禁通过"], ["4 耦合检查", "跨专业接口对账", "PCB↔结构、网表↔引脚表↔固件一致"], ["5 制造输出", "Gerber、BOM、坐标、STEP", "输出全部来自源码"], ["6 实物验证", "原型测试，回填占位参数", "占位参数全部关闭"], ["7 量产准备", "模具 DFM、认证、成本", "专业机构复核"]],
 "road": ["选定真实风扇型号，核对数据表（Q21）", "KiCad ≥ 8 原生 ERC 与 KiBot 接入 CI", "本机 PlatformIO 构建并上板验证", "造型图按 92 mm 比例重做，细化外壳", "恢复暂缓项：成本、合规、包装"]}
t = (R / "platform/template.html").read_text(encoding="utf-8")
out = Path(sys.argv[1] if len(sys.argv) > 1 else "/mnt/user-data/outputs/lit-platform.html")
out.write_text(t.replace("/*DATA*/null", json.dumps(D, ensure_ascii=False, default=str).replace("</", "<\\/")), encoding="utf-8")
print("生成:", out, out.stat().st_size // 1024, "KB")
