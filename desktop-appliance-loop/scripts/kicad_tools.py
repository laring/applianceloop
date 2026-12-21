"""Resolve KiCad's board interpreter without mixing its native bindings with the API Python."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import yaml


def kicad_bin():
    executable = shutil.which("kicad-cli")
    if executable:
        return Path(executable).resolve().parent
    if os.name != "nt":
        return None
    roots = [Path(value) for name in ("ProgramFiles", "ProgramFiles(x86)")
             if (value := os.environ.get(name))]
    roots.append(Path(Path(sys.executable).anchor) / "Program Files")
    candidates = [cli for root in roots for cli in (root / "KiCad").glob("*/bin/kicad-cli.exe")]
    return max(candidates, key=lambda cli: tuple(int(part) for part in cli.parents[1].name.split(".")
                                                if part.isdigit())).parent if candidates else None


def tool_environment():
    env = os.environ.copy()
    binary = kicad_bin()
    if binary and os.name == "nt":
        env["PATH"] = str(binary) + os.pathsep + env.get("PATH", "")
        libraries = binary.parent / "share/kicad"
        for kind in ("symbols", "footprints"):
            candidate = libraries / kind
            if candidate.is_dir():
                env.setdefault("KICAD_" + ("SYMBOL" if kind == "symbols" else "FOOTPRINT") + "_DIR", str(candidate))
    return env


def board_command(script=None):
    binary = kicad_bin()
    bundled = binary / "python.exe" if binary and os.name == "nt" else None
    configured = os.environ.get("KICAD_PYTHON")
    interpreter = configured or (str(bundled) if bundled and bundled.is_file() else sys.executable)
    dependencies = os.environ.get("KICAD_PYTHONPATH")
    if not dependencies and interpreter != sys.executable:
        dependencies = str(Path(yaml.__file__).resolve().parent.parent)
    if script is None:
        prefix = "import sys; sys.path.append(sys.argv[1]); " if dependencies else ""
        return [interpreter, "-B", "-c", prefix + "import pcbnew, yaml", *([dependencies] if dependencies else [])]
    if not dependencies:
        return [interpreter, "-B", script]
    bootstrap = ("import runpy, sys; sys.path.append(sys.argv.pop(1)); "
                 "sys.argv.pop(0); runpy.run_path(sys.argv[0], run_name='__main__')")
    return [interpreter, "-B", "-c", bootstrap, dependencies, script]


def has_pcbnew():
    try:
        return subprocess.run(board_command(), capture_output=True, timeout=15,
                              env=tool_environment()).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False
