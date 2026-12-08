#!/bin/bash
# Regenerate the whole KiCad project from tools/design.py and check it.
#   1. schematic  -> ERC
#   2. netlist    -> board placement (gen_pcb.py place)
#   3. routing    (router.py, needs numpy/scipy/matplotlib)
#   4. routes + GND pours (gen_pcb.py finish) -> DRC with schematic parity
# Usage: tools/build_pcb.sh [path-to-python-with-numpy]
set -euo pipefail
cd "$(dirname "$0")/.."
KICAD=/Applications/KiCad/KiCad.app/Contents
KC="$KICAD/MacOS/kicad-cli"
KPY="$KICAD/Frameworks/Python.framework/Versions/3.9/bin/python3"
NPY="${1:-python3}"
mkdir -p build

echo "== schematic"
"$NPY" tools/gen_schematic.py
"$KC" sch upgrade pcb/eink-gallery-box.kicad_sch >/dev/null
"$KC" sch erc --severity-all --format report -o build/erc.rpt pcb/eink-gallery-box.kicad_sch >/dev/null
grep "ERC messages" build/erc.rpt
grep -q "Errors 0  Warnings 0" build/erc.rpt || { echo "ERC is not clean, see build/erc.rpt"; exit 1; }
"$KC" sch export netlist --format kicadsexpr -o build/netlist.net pcb/eink-gallery-box.kicad_sch >/dev/null

echo "== placement"
# (filters wxWidgets' harmless "create wxApp" assert; pipefail keeps the script's exit status)
"$KPY" tools/gen_pcb.py place 2>&1 | { grep -v -e assert -e traits || true; }

echo "== routing"
"$NPY" tools/router.py          # exits non-zero if any net could not be routed

echo "== finish + DRC"
"$KPY" tools/gen_pcb.py finish 2>&1 | { grep -v -e assert -e traits || true; }
rm -f build/drc.rpt
"$KC" pcb drc --schematic-parity --severity-all --format report -o build/drc.rpt pcb/eink-gallery-box.kicad_pcb >/dev/null || true
grep -E "^\*\* Found" build/drc.rpt
# The one accepted item: KiCad notes that the Pico footprint differs from its library copy
# (it does so for an untouched footprint too). Anything else fails the build.
if grep -E "^\[" build/drc.rpt | grep -v "^\[lib_footprint_mismatch\]" | grep -q .; then
  echo "DRC found problems, see build/drc.rpt"; exit 1
fi
