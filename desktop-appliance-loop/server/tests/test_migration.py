"""Cross-template checks run against disposable workspaces only."""
import csv
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
import yaml

from scripts.spec_common import Report

ROOT = Path(__file__).resolve().parents[2]


def execute(ws, script, *args, expected=0):
    result = subprocess.run([sys.executable, f"scripts/{script}.py", *args], cwd=ws,
                            capture_output=True, encoding="utf-8", errors="replace")
    assert result.returncode == expected, result.stdout + result.stderr
    return result.stdout + result.stderr


def save(ws, spec):
    (ws / "spec").mkdir(exist_ok=True)
    (ws / "spec/product.yaml").write_text(yaml.safe_dump(spec), encoding="utf-8")


@pytest.mark.parametrize("hazard", ["water", "heat", "battery", "mains"])
def test_hazard_requires_review(tmp_path, hazard):
    save(tmp_path, {"meta": {"hazards": [hazard]}, "compliance": {"safety_review_required": False}})
    report = Report(tmp_path)
    report.safety()
    assert any(level == "FAIL" and hazard in msg for level, msg, _ in report.issues)


def test_adc_and_bom_compatibility(tmp_path):
    for directory in ("scripts", "fw/data"):
        shutil.copytree(ROOT / directory, tmp_path / directory)
    board = tmp_path / "pcb/poc_power"
    board.mkdir(parents=True)
    (board / "circuit.json").write_text('{"parts":[]}', encoding="utf-8")
    (board.parent / "mpn_map.yaml").write_text("{}", encoding="utf-8")
    pin = dict(pin="PA0", net="SENSE_A", function="SENSE_A", direction="adc_in", periph="ADC_IN0")
    part = dict(ref="X1", description="probe")
    spec = dict(electrical=dict(pins=[pin], external_parts=[part]), external_parts=[part])
    save(tmp_path, spec)
    execute(tmp_path, "sync_bom")
    with (tmp_path / "spec/bom.csv").open(encoding="utf-8") as stream:
        assert [row["ref"] for row in csv.DictReader(stream)] == ["X1"]
    spec["external_parts"] = [dict(part, qty=2)]
    save(tmp_path, spec)
    assert "X1" in execute(tmp_path, "sync_bom", expected=1)
    for wrong in ("ADC_IN1", "ADC_INx"):
        pin["periph"] = wrong
        save(tmp_path, spec)
        assert wrong in execute(tmp_path, "gen_pins", "--check", expected=1)
