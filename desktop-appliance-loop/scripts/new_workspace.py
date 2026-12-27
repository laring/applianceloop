#!/usr/bin/env python3
"""由「共享件 + 品类专属件」合成产品工作区。
用法: python scripts/new_workspace.py <模板名> <目标目录>      模板位于 templates/<模板名>/
共享件来自本仓库根目录（流水线引擎、MCU 引脚工具、布板器、固件工具链）；专属件覆盖其上。"""
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SHARED = ["scripts/spec_common.py", "scripts/run_all.py", "scripts/kicad_tools.py", "scripts/gen_pins.py", "scripts/setup_tools.sh", "scripts/sync_bom.py",
          "pcb/build_board.py", "fw/tools", "fw/data", "fw/include/stm32c0xx_hal_conf.h"]
IGN = shutil.ignore_patterns("__pycache__", "*.pyc")


def make(template: str, dest: Path):
    if template == "lit-fan":
        # Keep the root fan as the only source of truth. Never copy generated assets.
        for sub in ("spec", "scripts", "mech", "pcb", "fw", "id"):
            shutil.copytree(REPO / sub, dest / sub, ignore=shutil.ignore_patterns(
                "__pycache__", "poc_power", "*.step", "*.png", "*.zip", "*.pyc", "lit-a-validation.json"))
        (dest / "reports").mkdir(exist_ok=True)
        return
    if not template or Path(template).name != template or template == "..":
        raise SystemExit(f"未知模板: {template}")
    src = REPO / "templates" / template
    if not src.is_dir():
        raise SystemExit(f"未知模板: {template}")
    shared = SHARED + (["scripts/humidifier_measurements.py"] if template == "desktop-humidifier" else [])
    if template in {"ambient-lamp", "humidifier"}:
        shared.extend(["fw/lib/common", "fw/test/test_common"])
    for rel in shared:
        s, d = REPO / rel, dest / rel
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(s, d, ignore=IGN) if s.is_dir() else shutil.copy2(s, d)
    shutil.copytree(src, dest, dirs_exist_ok=True, ignore=IGN)
    (dest / "reports").mkdir(exist_ok=True)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    make(sys.argv[1], Path(sys.argv[2]))
    print("工作区已生成:", sys.argv[2])
