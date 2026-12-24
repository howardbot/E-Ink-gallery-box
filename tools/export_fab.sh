#!/bin/bash
# Fabrication outputs from the finished board (run after tools/build_pcb.sh).
#   pcb/fab/eink-gallery-box-gerbers.zip   upload this to JLCPCB / PCBWay / OSH Park
#   pcb/fab/bom-jlcpcb.csv + cpl-jlcpcb.csv  optional SMD assembly at JLCPCB
#   pcb/fab/bom-full.csv                    every part incl. hand-soldered ones
#   pcb/fab/eink-gallery-box.step           3D model (for checking the enclosure fit)
#   pcb/fab/schematic.pdf
set -euo pipefail
cd "$(dirname "$0")/.."
KC=/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli
NPY="${1:-python3}"
PCB=pcb/eink-gallery-box.kicad_pcb
SCH=pcb/eink-gallery-box.kicad_sch
OUT=pcb/fab
rm -rf "$OUT" && mkdir -p "$OUT/gerbers" build

"$KC" pcb export gerbers -o "$OUT/gerbers" \
  -l F.Cu,B.Cu,F.Paste,B.Paste,F.SilkS,B.SilkS,F.Mask,B.Mask,Edge.Cuts \
  --subtract-soldermask "$PCB" >/dev/null
"$KC" pcb export drill -o "$OUT/gerbers/" --format excellon --excellon-units mm \
  --generate-map --map-format gerberx2 "$PCB" >/dev/null
(cd "$OUT/gerbers" && zip -q -r ../eink-gallery-box-gerbers.zip .) && rm -rf "$OUT/gerbers"

"$KC" pcb export pos -o build/pos.csv --format csv --units mm --side front --exclude-dnp "$PCB" >/dev/null
"$KC" sch export bom -o build/bom-raw.csv \
  --fields 'Reference,Value,Footprint,LCSC,MPN,${QUANTITY},${DNP}' \
  --labels 'Refs,Value,Footprint,LCSC,MPN,Qty,DNP' \
  --group-by 'Value,Footprint,LCSC' --ref-range-delimiter '' "$SCH" >/dev/null
"$KC" pcb export step -o "$OUT/eink-gallery-box.step" --subst-models --no-dnp "$PCB" >/dev/null 2>&1 || echo "STEP export failed (optional)"
"$KC" sch export pdf -o "$OUT/schematic.pdf" "$SCH" >/dev/null

"$NPY" - "$OUT" <<'EOF'
import csv, sys, os
out = sys.argv[1]
SMD_PREFIX = ("Resistor_SMD", "Capacitor_SMD", "LED_SMD", "Diode_SMD", "Package_TO_SOT_SMD", "Connector_Card")
rows = list(csv.DictReader(open("build/bom-raw.csv")))
# full BOM (everything you need to buy)
with open(os.path.join(out, "bom-full.csv"), "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["Qty", "Refs", "Value", "Footprint", "MPN", "LCSC", "Assembly"])
    for r in rows:
        if r["DNP"].strip():
            continue
        if r["Refs"].startswith(("H", "TP")):
            continue
        smd = r["Footprint"].startswith(SMD_PREFIX)
        w.writerow([r["Qty"], r["Refs"], r["Value"], r["Footprint"], r["MPN"], r["LCSC"],
                    "SMD (JLCPCB can place)" if smd else "hand-solder"])
# JLCPCB assembly BOM: SMD parts only
smd_refs = {}      # ref -> LCSC number
with open(os.path.join(out, "bom-jlcpcb.csv"), "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["Comment", "Designator", "Footprint", "LCSC Part #"])
    for r in rows:
        if r["DNP"].strip() or not r["Footprint"].startswith(SMD_PREFIX):
            continue
        refs = r["Refs"]
        smd_refs.update((x.strip(), r["LCSC"]) for x in refs.split(","))
        w.writerow([r["Value"], refs, r["Footprint"].split(":")[1], r["LCSC"]])
# JLCPCB CPL from KiCad position file. JLCPCB turns each part from the zero position of its own
# library drawing, which for these parts is not KiCad's: degrees to add, by LCSC number. Found by
# comparing the pads of the two footprints; do that again when one of these parts is replaced.
JLC_TURN = {"C15127": 180, "C20917": 180, "C2651358": 180, "C424093": -90}   # Q1-Q6, U2, U3
pos = list(csv.DictReader(open("build/pos.csv")))
with open(os.path.join(out, "cpl-jlcpcb.csv"), "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
    for p in pos:
        if p["Ref"] in smd_refs:
            turn = JLC_TURN.get(smd_refs[p["Ref"]], 0)
            rot = "%.6f" % ((float(p["Rot"]) + turn) % 360) if turn else p["Rot"]
            w.writerow([p["Ref"], p["PosX"] + "mm", p["PosY"] + "mm", "Top", rot])
print("BOM groups:", len(rows), "| SMD placements:", len(smd_refs))
EOF
cp build/erc.rpt "$OUT/erc-report.txt"; cp build/drc.rpt "$OUT/drc-report.txt"
ls -la "$OUT"
