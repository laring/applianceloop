#!/usr/bin/env python3
"""一键运行整条垂直工程流水线，并生成 reports/run_all_report.md
顺序: 工具准备 → 产品定义检查 → 引脚校验 → 网表(ERC) → BOM → 自动布板(布线/DRC/Gerber)
      → 真实布板的结构装配检查 → 整机骨架包络 → 固件主机测试 → 固件 ARM 编译
用法: python scripts/run_all.py            # 全部
      python scripts/run_all.py --skip board   # 跳过某阶段（可重复）
      python scripts/run_all.py --only spec,pins   # 只运行指定阶段（逗号分隔）
退出码: 任一阶段 FAIL 则为 1；缺少工具的阶段为 SKIP，不算失败。
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime

import yaml
from pathlib import Path

ROOT = Path(os.environ["RUN_WORKSPACE"]).resolve() if "RUN_WORKSPACE" in os.environ else Path(__file__).resolve().parent.parent
PY = sys.executable
SKIP = {sys.argv[i + 1] for i, a in enumerate(sys.argv) if a == "--skip" and i + 1 < len(sys.argv)}
ONLY = {x for i, a in enumerate(sys.argv) if a == "--only" and i + 1 < len(sys.argv) for x in sys.argv[i + 1].split(",") if x}
TMP = Path(os.environ.get("RUN_TMP", "/tmp"))          # 每个任务独立的临时目录，避免并行互相覆盖
TMP.mkdir(parents=True, exist_ok=True)


def read(path):
    p = ROOT / path
    return p.read_text(encoding="utf-8", errors="ignore") if p.exists() else ""


def find_unity():
    for d in (os.environ.get("UNITY_DIR", ""), "/tmp/Unity", "/tmp/st/Unity"):
        if d and (Path(d) / "src/unity.c").exists():
            return d
    return None


def has_pcbnew():
    return subprocess.run([PY, "-c", "import pcbnew"], capture_output=True).returncode == 0


def jar_path():
    return Path(os.environ.get("FREEROUTING_JAR", "/tmp/frt/fr_v2.1.0.jar"))


def first(out, pat, default=""):
    m = re.search(pat, out, re.M)
    return m.group(0).strip() if m else default


def emit(stage, status, seconds=0, summary="", log=""):
    if os.environ.get("RUN_EVENTS") == "1":
        event = dict(name=stage["name"], title=stage["title"], status=status,
                     seconds=round(seconds, 1), summary=summary, log=log[-16000:])
        print("@@STAGE " + json.dumps(event, ensure_ascii=False), flush=True)


HOST_TEST = ("gcc -std=c99 -Wall -Wextra -Werror -Ifw/lib/lit_core -Ifw/include -I{u}/src fw/test/test_core/test_main.c "
             "fw/lib/lit_core/lit_core.c {u}/src/unity.c -o {t}/lit_test && {t}/lit_test")

STAGES = [
    dict(name="tools", title="外部工具准备", cmd=["sh", "scripts/setup_tools.sh"], soft=True,
         summary=lambda o: o.strip().splitlines()[-1] if o.strip() else ""),
    dict(name="spec", title="产品定义检查", cmd=[PY, "scripts/check_spec.py", "--strict"],
         summary=lambda o: "；".join(x for x in (first(o, r"== 闭环检查:.*=="), first(o, r"^\[WARN\].*")) if x)),
    dict(name="timing", title="灯珠时序与电流预算换算", cmd=[PY, "scripts/gen_led_timing.py"],
         summary=lambda o: first(o, r"时序:.*") or first(o, r"\[FAIL\].*")),
    dict(name="pins", title="引脚校验与头文件生成", cmd=[PY, "scripts/gen_pins.py"],
         summary=lambda o: "；".join(x for x in (first(o, r"引脚校验通过"), first(o, r"PWM \d+ Hz.*")) if x)),
    dict(name="netlist", title="SKiDL 网表与 ERC", cmd=[PY, "pcb/power_block.py"],
         summary=lambda o: first(read("pcb/poc_power/report.txt"), r"SKiDL ERC:[^\n（]*") + "；" +
         first(read("pcb/poc_power/report.txt"), r"器件数:.*")),
    dict(name="bom", title="BOM 同步", cmd=[PY, "scripts/sync_bom.py"], depends=["netlist"],
         summary=lambda o: first(o, r"BOM:.*")),
    dict(name="board", title="自动布板（摆放、布线、DRC、Gerber）", cmd=[PY, "pcb/build_board.py"], depends=["netlist"],
         needs=lambda: None if (has_pcbnew() and jar_path().exists() and shutil.which("java") and shutil.which("kicad-cli"))
         else "缺少 KiCad pcbnew / kicad-cli / Java / Freerouting（运行 scripts/setup_tools.sh）",
         summary=lambda o: first(read("pcb/poc_power/board_report.txt"), r"布线:.*") + "；" +
         first(read("pcb/poc_power/board_report.txt"), r"DRC:.*")),
    dict(name="assembly", title="结构装配检查（真实布板）", cmd=[PY, "mech/base_v02.py"], depends=["board"],
         needs=lambda: None if shutil.which("python3") and subprocess.run([PY, "-c", "import cadquery"], capture_output=True).returncode == 0
         else "缺少 cadquery",
         summary=lambda o: first(o, r"真实布板：.*") + "；" + first(o, r"干涉检查:.*")),
    dict(name="skeleton", title="整机骨架包络检查", cmd=[PY, "mech/build.py"],
         needs=lambda: None if subprocess.run([PY, "-c", "import cadquery"], capture_output=True).returncode == 0 else "缺少 cadquery",
         summary=lambda o: first(o, r"包络检查:.*")),
    dict(name="fw-test", title="固件主机单元测试", cmd=None, depends=["timing"],
         needs=lambda: None if shutil.which("gcc") and find_unity() else "缺少 gcc 或 Unity（运行 scripts/setup_tools.sh）",
         summary=lambda o: first(o, r"\d+ Tests \d+ Failures \d+ Ignored")),
    dict(name="fw-build", title="固件 ARM 独立编译", cmd=["sh", "fw/tools/arm_build_check.sh"], depends=["pins", "timing"],
         needs=lambda: None if shutil.which("arm-none-eabi-gcc") else "缺少 arm-none-eabi-gcc",
         summary=lambda o: (lambda m: f"Flash {int(m.group(1)) + int(m.group(2))} B / 32768 B，RAM {int(m.group(2)) + int(m.group(3))} B / 6144 B"
                            if m else "")(re.search(r"^\s*(\d+)\s+(\d+)\s+(\d+)\s+\d+\s+[0-9a-f]+\s+\S+lit\.elf", o, re.M))),
    dict(name="qualification", title="样机验证与放行条件", cmd=[PY, "scripts/qualification.py"],
         summary=lambda o: first(o, r"^\[WARN\].*") or o.strip()),
]

# 阶段清单：工作区有 pipeline.yaml 时按它的顺序与覆盖项运行，否则运行风扇的默认清单
DEFAULT = ["tools", "spec", "pins", "netlist", "bom", "board", "assembly", "skeleton", "fw-test", "fw-build"]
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
    STAGES.append(st)

results = {}
for st in STAGES:
    name = st["name"]
    t0 = time.time()
    if name in SKIP or (ONLY and name not in ONLY and name != "tools"):
        results[name] = ("SKIP", 0.0, "按参数跳过" if name in SKIP else "未选择")
        continue
    bad_dep = [d for d in st.get("depends", []) if d in results and
               (results[d][0] == "FAIL" or (results[d][0] == "SKIP" and results[d][2] != "未选择"))]
    if bad_dep:
        summary = f"前置阶段未完成: {', '.join(bad_dep)}"
        results[name] = ("SKIP", 0.0, summary)
        emit(st, "SKIP", summary=summary)
        continue
    miss = st["needs"]() if "needs" in st else None
    if miss:
        results[name] = ("SKIP", 0.0, miss)
        emit(st, "SKIP", summary=miss)
        continue
    if name == "fw-test":
        cmd = ["sh", "-c", HOST_TEST.format(u=find_unity(), t=TMP)]
    else:
        cmd = st["cmd"]
    print(f"▶ {st['title']} …", flush=True)
    emit(st, "RUNNING")
    try:
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=900)
        out = (r.stdout or "") + (r.stderr or "")
        ok = r.returncode == 0
    except subprocess.TimeoutExpired:
        out, ok = "超时", False
    except OSError as e:
        out, ok = str(e), False
    dt = time.time() - t0
    status = "PASS" if ok else ("WARN" if st.get("soft") else "FAIL")
    summ = (
        st["summary"](out) if ok else
        first(out, r"DRC:.*") if name == "board" else
        first(out, r"^\[FAIL\].*")
    ) or (out.strip().splitlines()[-1][:100] if out.strip() else "")
    if ok and (
        (name == "spec" and re.search(r"\b[1-9]\d* WARN\b", summ)) or
        (name == "netlist" and re.search(r"\b[1-9]\d* 个警告", summ)) or
        (name == "qualification" and summ.startswith("[WARN]"))
    ):
        status = "WARN"
    results[name] = (status, dt, summ)
    print(f"  {status}  {dt:4.1f}s  {summ}", flush=True)
    if not ok and status == "FAIL":
        (ROOT / "reports").mkdir(exist_ok=True)
        (ROOT / f"reports/{name}_fail.log").write_text(out[-4000:], encoding="utf-8")
    emit(st, status, dt, summ, out)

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
n_warn = sum(1 for v in results.values() if v[0] == "WARN")
conclusion = "存在失败" if n_fail else "已完成（有跳过项）" if n_skip else "通过（有警告）" if n_warn else "全部通过"
lines += ["", f"**结论：{conclusion}**（失败 {n_fail}，警告 {n_warn}，跳过 {n_skip}）", "", "## 本次产出",
          "- 产品定义 spec/、电路 pcb/（含 pcb/poc_power/board/ 下的制造文件）、结构 mech/、固件 fw/（头文件由 spec 生成）、报告 reports/", "",
          "## 仍未验证（本流水线无法覆盖）",
          "- PlatformIO 构建、实板时序、看门狗与限流动作",
          "- KiCad 原生 ERC（需 KiCad ≥ 8）；布板的信号完整性、EMC、热",
          "- BOM 价格、供货与占位器件选型",
          "- 模具 DFM、认证与合规（暂缓）；AI 生成结果仅作工程参考，须专业复核与实物测试"]
if "qualification" in titles:
    lines.append("- 加湿器的缺水、溢水、冷凝、触及防护和供电实测在样机验证记录中跟踪。")
(ROOT / "reports/run_all_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
print(f"\n报告: reports/run_all_report.md   失败 {n_fail}，跳过 {n_skip}")
sys.exit(1 if n_fail else 0)
