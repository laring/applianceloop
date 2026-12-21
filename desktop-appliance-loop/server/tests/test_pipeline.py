import os
from pathlib import Path
import shutil
import subprocess
import sys

import yaml


def test_required_stage_skip_fails_release_gate(tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    source = Path(__file__).resolve().parents[2] / "scripts/run_all.py"
    shutil.copy2(source, scripts)
    shutil.copy2(source.with_name("kicad_tools.py"), scripts)
    (scripts / "check_spec.py").write_text('print("fixture")', encoding="utf-8")
    yaml_parent = str(Path(yaml.__file__).resolve().parents[1])
    entry = (
        "import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); "
        "sys.path.insert(0, 'scripts'); sys.argv[0] = 'scripts/run_all.py'; runpy.run_path(sys.argv[0], run_name='__main__')"
    )
    cmd = [sys.executable, "-B", "-c", entry, yaml_parent, "--only", "spec", "--skip", "tools", "--require-pass"]
    env = {**os.environ, "RUN_TMP": str(tmp_path / "tmp")}
    ok = subprocess.run(cmd, cwd=tmp_path, env=env, capture_output=True)
    assert ok.returncode == 0, ok.stderr
    blocked = subprocess.run([*cmd, "--skip", "spec"], cwd=tmp_path, env=env, capture_output=True)
    assert blocked.returncode == 1, blocked.stderr
    assert b"SKIP" in (tmp_path / "reports/run_all_report.md").read_bytes()


    (scripts / "check_spec.py").write_text("raise SystemExit(1)", encoding="utf-8")
    failed = subprocess.run(cmd, cwd=tmp_path, env=env, capture_output=True)
    assert failed.returncode == 1, failed.stderr
    assert b"FAIL" in (tmp_path / "reports/run_all_report.md").read_bytes()
