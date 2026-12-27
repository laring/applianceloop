#!/usr/bin/env python3
"""一键运行整条垂直工程流水线，并生成 reports/run_all_report.md
顺序: 工具准备 → 产品定义检查 → 引脚校验 → 网表(ERC) → BOM → 自动布板(布线/DRC/Gerber)
      → 真实布板的结构装配检查 → 整机骨架包络 → 固件主机测试 → 固件 ARM 编译
用法: python scripts/run_all.py            # 全部
      python scripts/run_all.py --skip board   # 跳过某阶段（可重复）
      python scripts/run_all.py --only spec,pins   # 只运行指定阶段（逗号分隔）
发布验证: 添加 --require-pass，要求所有选中的工程阶段为 PASS。
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime

import yaml
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent
PY = sys.executable
from kicad_tools import board_command, has_pcbnew, tool_environment

os.environ.update(tool_environment())
parser = argparse.ArgumentParser(description="运行产品工程阶段")
parser.add_argument("--skip", action="append", default=[])
parser.add_argument("--only")
parser.add_argument("--require-pass", action="store_true")
parser.add_argument("--workspace", type=Path, default=Path(os.environ.get("RUN_WORKSPACE", SOURCE)))
args = parser.parse_args()
ROOT = args.workspace.resolve()
temp = None if os.environ.get("RUN_TMP") else tempfile.TemporaryDirectory(prefix="iiinnow-")
TMP = Path(temp.name if temp else os.environ["RUN_TMP"]).resolve()
TMP.mkdir(parents=True, exist_ok=True)


def read(path):
    p = ROOT / path
    return p.read_text(encoding="utf-8", errors="ignore") if p.exists() else ""


def find_unity():
    for d in (os.environ.get("UNITY_DIR", ""), "/tmp/Unity", "/tmp/st/Unity"):
        if d and (Path(d) / "src/unity.c").exists():
            return d
    return None


def jar_path():
    return Path(os.environ.get("FREEROUTING_JAR", "/tmp/frt/fr_v2.1.0.jar"))


def first(out, pat, default=""):
    m = re.search(pat, out, re.M)
    return m.group(0).strip() if m else default


def host_test_commands():
    unity = Path(find_unity()).resolve() / "src"
    flags = ["gcc", "-std=c99", "-Wall", "-Wextra", "-Werror",
             "-Ifw/lib/lit_core", "-Ifw/include", f"-I{unity}"]
    sources = [str(unity / "unity.c")]
    suites = {"lit_test": ["fw/test/test_core/test_main.c", "fw/lib/lit_core/lit_core.c"]}
    # Existing workspaces may predate the shared button module.
    if (ROOT / "fw/lib/common/button.c").is_file():
        flags.insert(1, "-Ifw/lib/common")
        sources.append("fw/lib/common/button.c")
        if (ROOT / "fw/test/test_common/test_button.c").is_file():
            suites["button_test"] = ["fw/test/test_common/test_button.c"]
    commands = []
    for name, files in suites.items():
        exe = str(TMP / (name + (".exe" if os.name == "nt" else "")))
        commands.extend([flags + files + sources + ["-o", exe], [exe]])
    return commands

STAGES = [
    dict(name="tools", title="外部工具准备", cmd=["sh", "scripts/setup_tools.sh"], soft=True,
         summary=lambda o: o.strip().splitlines()[-1] if o.strip() else ""),
    dict(name="spec", title="产品定义检查", cmd=[PY, "scripts/check_spec.py", "--strict"],
         summary=lambda o: first(o, r"== 闭环检查:.*==")),
    dict(name="timing", title="灯珠时序与电流预算换算", cmd=[PY, "scripts/gen_led_timing.py"],
         summary=lambda o: first(o, r"(?:时序|传感):.*") or first(o, r"\[FAIL\].*")),
    dict(name="pins", title="引脚校验与头文件生成", cmd=[PY, "scripts/gen_pins.py"],
         summary=lambda o: "；".join(x for x in (first(o, r"引脚校验通过"), first(o, r"PWM \d+ Hz.*")) if x)),
    dict(name="netlist", title="SKiDL 网表与 ERC", cmd=[PY, "pcb/power_block.py"],
         summary=lambda o: first(read("pcb/poc_power/report.txt"), r"SKiDL ERC:[^\n（]*") + "；" +
         first(read("pcb/poc_power/report.txt"), r"器件数:.*")),
    dict(name="bom", title="BOM 同步", cmd=[PY, "scripts/sync_bom.py"], depends=["netlist"],
         summary=lambda o: first(o, r"BOM:.*")),
    dict(name="board", title="自动布板（摆放、布线、DRC、Gerber）", cmd=board_command(str(SOURCE / "pcb/build_board.py")), depends=["netlist"],
         needs=lambda: None if (has_pcbnew() and jar_path().exists() and shutil.which("java") and shutil.which("kicad-cli"))
         else "缺少 KiCad pcbnew / kicad-cli / Java / Freerouting（运行 scripts/setup_tools.sh）",
         summary=lambda o: first(read("pcb/poc_power/board_report.txt"), r"布线:.*") + "；" +
         first(read("pcb/poc_power/board_report.txt"), r"DRC:.*")),
    dict(name="assembly", title="结构装配检查（真实布板）", cmd=[PY, "mech/base_v02.py"], depends=["board"],
         needs=lambda: None if subprocess.run([PY, "-c", "import cadquery"], capture_output=True).returncode == 0
         else "缺少 cadquery",
         summary=lambda o: first(o, r"真实布板：.*") + "；" + first(o, r"干涉检查:.*")),
    dict(name="skeleton", title="整机骨架包络检查", cmd=[PY, "mech/build.py"],
         needs=lambda: None if subprocess.run([PY, "-c", "import cadquery"], capture_output=True).returncode == 0 else "缺少 cadquery",
         summary=lambda o: first(o, r"包络检查:.*")),
    dict(name="fan-guards", title="候选 A 前后网罩 STEP",
         cmd=[PY, str(SOURCE / "mech/build_fan_guards.py"), "spec/product.yaml", "mech"],
         needs=lambda: None if subprocess.run([PY, "-c", "import cadquery"], capture_output=True).returncode == 0 else "缺少 cadquery",
         summary=lambda o: first(o, r"网罩检查:.*")),
    dict(name="fw-test", title="固件主机单元测试", cmd=None, depends=["timing"],
         needs=lambda: None if shutil.which("gcc") and find_unity() else "缺少 gcc 或 Unity（运行 scripts/setup_tools.sh）",
         summary=lambda o: " + ".join(re.findall(r"\d+ Tests \d+ Failures \d+ Ignored", o))),
    dict(name="fw-build", title="固件 ARM 独立编译", cmd=["sh", "fw/tools/arm_build_check.sh"], depends=["pins", "timing"],
         needs=lambda: None if shutil.which("arm-none-eabi-gcc") else "缺少 arm-none-eabi-gcc",
         summary=lambda o: (lambda m: f"Flash {int(m.group(1)) + int(m.group(2))} B / 32768 B，RAM {int(m.group(2)) + int(m.group(3))} B / 6144 B"
                            if m else "")(re.search(r"^\s*(\d+)\s+(\d+)\s+(\d+)\s+\d+\s+[0-9a-f]+\s+\S+lit\.elf", o, re.M))),
    dict(name="qualification", title="样机验证与放行条件", cmd=[PY, "scripts/qualification.py"],
         summary=lambda o: first(o, r"^\[WARN\].*") or o.strip()),
]

# 阶段清单：工作区有 pipeline.yaml 时按它的顺序与覆盖项运行，否则运行风扇的默认清单
DEFAULT = ["tools", "spec", "pins", "netlist", "bom", "board", "assembly", "skeleton", "fan-guards", "fw-test", "fw-build"]
REG = {s["name"]: s for s in STAGES}
manifest = (yaml.safe_load(read("pipeline.yaml")) or {}).get("stages") if read("pipeline.yaml") else None
STAGES = []
for e in (manifest or [{"name": n} for n in DEFAULT]):
    st = dict(REG[e["name"]])
    for k in ("title", "depends"):
        if k in e:
            st[k] = e[k]
    if "cmd" in e:
        st["cmd"] = [PY if c in ("python", "python3") else c for c in e["cmd"]]
    if st["cmd"]:
        shared_scripts = {"scripts/setup_tools.sh", "fw/tools/arm_build_check.sh"}
        st["cmd"] = [str(SOURCE / part) if part in shared_scripts else part for part in st["cmd"]]
    STAGES.append(st)

available = {stage["name"]: stage for stage in STAGES}
selected = {name.strip() for name in args.only.split(",") if name.strip()} if args.only is not None else set(available)
skipped = set(args.skip)
invalid = (selected | skipped) - available.keys()
if invalid or not selected:
    parser.error(f"未知或空的阶段选择: {', '.join(sorted(invalid))}")

def dependencies(name):
    deps = available[name].get("depends", [])
    for dep in deps:
        if dep != "timing" and dep not in available:
            parser.error(f"阶段 {name} 缺少依赖 {dep}")
    # 仅按模板声明引入灯珠或水位参数换算。
    return [dep for dep in deps if dep in available]

pending = list(selected)
while pending:
    for dep in dependencies(pending.pop()):
        if dep not in selected:
            selected.add(dep)
            pending.append(dep)

if "tools" in available and selected.intersection({"board", "fw-test"}):
    selected.add("tools")

def emit(stage, status, seconds=0, summary="", log=""):
    if os.environ.get("RUN_EVENTS") == "1":
        event = dict(name=stage["name"], title=stage["title"], status=status,
                     seconds=round(seconds, 1), summary=summary, log=log[-16000:])
        print("@@STAGE " + json.dumps(event, ensure_ascii=False), flush=True)

results = {}
feedback = {}
for st in STAGES:
    name = st["name"]
    t0 = time.time()
    if name in skipped or name not in selected:
        results[name] = ("SKIP", 0.0, "按参数跳过" if name in skipped else "未选择")
        continue
    bad_dep = [dep for dep in dependencies(name) if results.get(dep, ("",))[0] != "PASS"]
    if bad_dep:
        results[name] = ("SKIP", 0.0, f"依赖阶段未通过: {', '.join(bad_dep)}")
        continue
    miss = st["needs"]() if "needs" in st else None
    if miss:
        results[name] = ("SKIP", 0.0, miss)
        continue
    commands = host_test_commands() if name == "fw-test" else [st["cmd"]]
    emit(st, "RUNNING")
    print(f"▶ {st['title']} …", flush=True)
    try:
        out = ""
        for cmd in commands:
            r = subprocess.run(cmd, cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace",
                               env={**os.environ, "PYTHONUTF8": "1", "IIINNOW_PIPELINE_PYTHON": PY.replace(os.sep, "/"), "IIINNOW_PIPELINE_WORKSPACE": ROOT.as_posix()}, timeout=900)
            out += r.stdout + r.stderr
            ok = r.returncode == 0
            if not ok:
                break
    except (subprocess.TimeoutExpired, OSError) as error:
        out, ok = str(error), False
    dt = time.time() - t0
    status = "PASS" if ok else ("WARN" if st.get("soft") else "FAIL")
    summ = st["summary"](out) or (out.strip().splitlines()[-1][:100] if out.strip() else "")
    results[name] = (status, dt, summ)
    emit(st, status, dt, summ, out)
    if name == "spec":
        feedback[name] = [
            {"severity": level, "message": message, "return_to": target}
            for level, message, target in re.findall(r"^\[(FAIL|WARN)\] (.+)\n[ \t]+→ 回流到: (.+)$", out, re.M)
        ]
    print(f"  {status}  {dt:4.1f}s  {summ}", flush=True)
    if not ok and status == "FAIL":
        (ROOT / "reports").mkdir(exist_ok=True)
        (ROOT / f"reports/{name}_fail.log").write_text(out[-4000:], encoding="utf-8")

# ---------- 报告 ----------
(ROOT / "reports").mkdir(exist_ok=True)
titles = {s["name"]: s["title"] for s in STAGES}
lines = [f"# 垂直工程流水线报告", "", f"运行时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}", "",
         "| 阶段 | 状态 | 耗时 | 摘要 |", "|---|---|---|---|"]
for st in STAGES:
    s, dt, summ = results[st["name"]]
    lines.append(f"| {titles[st['name']]} | {s} | {dt:.1f}s | {summ} |")
n_fail = sum(1 for v in results.values() if v[0] == "FAIL")
n_skip = sum(1 for v in results.values() if v[0] == "SKIP")
blocked = [name for name in available if name in selected and not available[name].get("soft")
           and results[name][0] != "PASS"]
gate_failed = args.require_pass and bool(blocked)
verdict = "存在失败" if n_fail else "必选阶段未通过" if gate_failed else "部分完成" if n_skip else "全部通过"
lines += ["", f"**结论：{verdict}**"
          f"（失败 {n_fail}，跳过 {n_skip}）", "", "## 本次产出",
          "- 产品定义 spec/、电路 pcb/（含 pcb/poc_power/board/ 下的制造文件）、结构 mech/、固件 fw/（头文件由 spec 生成）、报告 reports/", "",
          "## 仍未验证（本流水线无法覆盖）",
          "- PlatformIO 构建、实板时序、看门狗与限流动作",
          "- KiCad 原生 ERC（需 KiCad ≥ 8）；布板的信号完整性、EMC、热",
          "- BOM 价格、供货与占位器件选型",
          "- 模具 DFM、认证与合规（暂缓）；AI 生成结果仅作工程参考，须专业复核与实物测试"]
if feedback.get("spec"):
    lines.extend(["", "## 规格问题回流"])
for issue in feedback.get("spec", []):
    lines.append(f"- [{issue['severity']}] {issue['message']} → {issue['return_to']}")
if "qualification" in titles:
    lines.append("- 加湿器的缺水、溢水、冷凝、触及防护和供电实测在样机验证记录中跟踪。")
(ROOT / "reports/run_all_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
status_rows = [
    {"name": name, "title": titles[name], "status": status, "seconds": round(seconds, 2),
     "summary": summary, "feedback": feedback.get(name, [])}
    for name, (status, seconds, summary) in results.items()
]
(ROOT / "reports/run_all_status.json").write_text(json.dumps(status_rows, ensure_ascii=False), encoding="utf-8")
print(f"\n报告: reports/run_all_report.md   失败 {n_fail}，跳过 {n_skip}")
if gate_failed:
    print("必选阶段未通过: " + ", ".join(blocked), file=sys.stderr)
sys.exit(1 if n_fail or gate_failed else 0)
