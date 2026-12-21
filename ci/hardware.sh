#!/bin/sh
set -eu
root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
source="$root/desktop-appliance-loop"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/fan" "$work/home"
export HOME="$work/home"
tar -C "$source" --exclude=./.venv --exclude=./server/data --exclude=__pycache__ -cf "$work/source.tar" .
tar -C "$work/fan" -xf "$work/source.tar"
cd "$work/fan"

export PYTHONUTF8=1
export ST_DIR="$work/st" UNITY_DIR="$work/Unity" FREEROUTING_JAR="$work/frt/freerouting.jar"
python -m pytest -q server/tests
python scripts/new_workspace.py ambient-lamp "$work/lamp"
python scripts/new_workspace.py desktop-humidifier "$work/humidifier"

RUN_TMP="$work/fan-tmp" OUT_DIR="$work/fan-build" python scripts/run_all.py --require-pass \
  --only spec,pins,netlist,bom,board,assembly,skeleton,fan-guards,fw-test,fw-build
cd "$work/lamp"
RUN_TMP="$work/lamp-tmp" OUT_DIR="$work/lamp-build" python scripts/run_all.py --require-pass \
  --only spec,timing,pins,netlist,bom,board,assembly,fw-test,fw-build


cd "$work/humidifier"
RUN_TMP="$work/humidifier-tmp" OUT_DIR="$work/humidifier-build" python scripts/run_all.py --require-pass \
  --only spec,pins,netlist,bom,board,assembly,fw-test,fw-build
