# E-Ink-gallery-box

A small wooden picture frame with a 2.9" e-paper display that shows a new photo from a microSD card every hour (or when you press the button on top), running for a long time on a small LiPo.

![Concept: Pico + 2.9" e-paper + microSD on a breadboard, and the finished frame](images/demo.png)

This repo now contains a complete, checked design for both halves of the concept:

| | |
|---|---|
| ![Carrier board, 3D render](docs/overview/img/pcb-iso.jpg) | ![All case parts](docs/overview/img/frame-parts.png) |
| **Carrier PCB** (KiCad 10): Pico + microSD + LiPo charger + nano-power wake timer | **Case**: eleven laser-cut 3 mm plywood layers + a wooden button |

| Spec | |
|---|---|
| Frame | 80 × 120 × 33 mm, picture area 29 × 67 mm (296 × 128 px) |
| Board | 58 × 98 mm, 2 layers, 1.6 mm, 28 SMD parts (JLCPCB part numbers included) |
| Display | Waveshare 2.9inch e-Paper Module (V2, SSD1680), black/white |
| Brain | Raspberry Pi Pico, Pico W, Pico 2 or Pico 2 W (same footprint) |
| Power | LiPo 3.7 V up to 32 × 42 × 6 mm (e.g. 503040, 500-800 mAh), charged over the Pico's USB |
| Standby | the TPL5110 timer cuts *all* power between pictures (timer itself: 35 nA typical) |
| Checks | ERC 0 errors / 0 warnings; DRC 0 errors, 0 unconnected, schematic and board in sync |

## How it works

```
 LiPo ─ Q1 (reverse guard) ─┬─ TPL5110 timer ─ Q2 switch ─ D1 ─> Pico VSYS ─> 3V3 ─> e-paper + microSD
                            │        ▲  ▲
                            │   NEXT │  └── GP15 "DONE" from the Pico (cuts the power)
                            │  button┘
 Pico USB ─> VBUS ─> MCP73831 charger (213 mA, red LED) ─┘
```

1. Every ~59 minutes (set by R1) or when **NEXT** on top of the frame is pressed, the TPL5110 switches the battery onto the Pico.
2. The Pico boots, reads the next image from the microSD card, draws it, puts the display to sleep and sets **GP15 high**.
3. The timer immediately switches everything off again. The e-paper keeps the picture with no power.

When USB is plugged in, the Pico runs from USB (for programming / copying photos) and the battery charges.

Change the wake interval by changing R1: 124 kΩ ≈ 59 min, 169 kΩ ≈ 2 h (maximum), 93.1 kΩ ≈ 30 min. For longer intervals, let the firmware skip wake-ups.

### Pin map (for your firmware)

| Function | Pico pin | Notes |
|---|---|---|
| E-paper DIN / CLK | GP11 / GP10 | SPI1 |
| E-paper CS / DC / RST / BUSY | GP9 / GP8 / GP12 / GP13 | same pins as Waveshare's Pico e-Paper demo code |
| E-paper PWR | GP14 | 10k pull-up; only newer 9-pin modules have this pin |
| microSD MISO / CS / SCK / MOSI | GP4 / GP5 / GP6 / GP7 | SPI0 |
| microSD card detect | GP22 | enable the internal pull-up |
| Power off ("DONE") | GP15 | drive high when finished |
| Battery voltage | GP26 / ADC0 | reads VBAT ÷ 2 (valid while running on battery) |
| USB present | GP24 (Pico) / WL_GPIO2 (Pico W) | built into the Pico |
| Free | GP0-GP3, GP16-GP21, GP27, GP28 | not routed |

## Build it

### 1. Order the board
Upload [`pcb/fab/eink-gallery-box-gerbers.zip`](pcb/fab/eink-gallery-box-gerbers.zip) to JLCPCB / PCBWay / OSH Park: 2 layers, 1.6 mm, default options.

Optional: let JLCPCB place the small parts with [`bom-jlcpcb.csv`](pcb/fab/bom-jlcpcb.csv) and [`cpl-jlcpcb.csv`](pcb/fab/cpl-jlcpcb.csv) (check part rotations in their preview, as usual). Everything else is in [`bom-full.csv`](pcb/fab/bom-full.csv).

### 2. Buy the rest
- Raspberry Pi Pico (or Pico W / Pico 2 / Pico 2 W)
- Waveshare 2.9inch e-Paper Module (296 × 128) with its cable
- LiPo 3.7 V **with protection board** and JST-PH 2.0 plug, max 32 × 42 × 6 mm
- C&K PTS645VL31-2 LFS right-angle tactile switch, JST S2B-PH-K-S side-entry socket
- 4 × M2.5 × 8 mm standoffs + 8 × M2.5 × 5 mm screws, 4 × M2.5 × 10 mm (or #2 × 3/8") wood screws
- 3 mm plywood (one 600 × 300 mm sheet), wood glue, black paint, foam tape, a microSD card

### 3. Cut the case
- Laser: send [`enclosure/cut-files/cut-sheet-600x300.svg`](enclosure/cut-files/cut-sheet-600x300.svg) (red = cut, blue = optional engrave) in 3 mm plywood. Single parts are there as SVG and DXF too.
- By hand: print [`enclosure/template-1to1.pdf`](enclosure/template-1to1.pdf) at **100 %** (check the 50 mm bar), glue onto plywood, cut with a scroll saw.

Stack order, front to back: `F1` (front, use your nicest wood) · `F2` · `MAT` (paint matte black) · `DISP` (display pocket) · `S1`-`S6` (spacer rings) · `BACK`. `S5` holds the sliding wooden `BUTTON` and is cut in two pieces.

![Cross-section](docs/overview/img/cross-section.png)

### 4. Assemble
1. Solder the SMD parts (if not assembled), then the Pico flat by its castellated edge (headers also fit), the switch and the battery socket.
2. Glue `F1`→`S6` using toothpicks in the corner holes for alignment. Put the button into `S5`'s slot before gluing `S6` on, and keep glue away from it.
3. Cut the Dupont ends off the Waveshare cable and solder the wires into **J2** from the back of the board, following the labels (3V3 GND DIN CLK CS DC RST BUSY PWR).
4. Place the display in the `DISP` pocket, picture facing forward, cable end down.
5. Screw the board to the back panel on the standoffs, tape the LiPo into the marked bay, plug it in (red wire to **+**).
6. Show a test image, slide the display until the picture is square in the mat, tape it, add a strip of soft foam between display and board, and screw the back on.

The USB port is reachable through the opening in the left side (seen from the front). The back panel has a hole to watch the charge LED, a hole to press the Pico's BOOTSEL button with a toothpick (hold it while plugging in USB to flash firmware), and a keyhole for wall hanging.

## Check before you cut / known caveats
- **Measure your display module.** The pocket assumes the 38.0 × 89.5 mm board Waveshare lists, with ±2 mm of up/down play so you can centre the picture by eye. Change `MOD_W` / `MOD_H` in `tools/gen_enclosure.py` if yours differs.
- **Battery polarity:** JST-PH LiPos are sold with both polarities; match red to **+**. Q1 protects against a reversed cell only while USB is unplugged.
- **Button feel:** if the wooden button doesn't click, sand the underside of its head a little; if it clicks too early, add a paper shim.
- KiCad's DRC lists one warning: the Pico footprint "does not match library". This happens even with an untouched footprint from KiCad 10's own library.
- This is revision 1.0 and has not been built yet. Order the 5-board minimum and test one before relying on it.

## Repository layout

| Path | What |
|---|---|
| `pcb/` | KiCad 10 project (schematic + board) - open `eink-gallery-box.kicad_pro` |
| `pcb/fab/` | Gerbers + drill (zip), BOMs, pick-and-place, 3D STEP, schematic PDF, ERC/DRC reports |
| `enclosure/` | laser-cut SVG/DXF files, 1:1 printable template, drawings |
| `docs/overview/` | design overview page with an interactive 3D exploded view (serve the folder with any static web server) |
| `tools/` | the generators that produced all of the above |

### Changing the design
Everything is generated from code, so edits stay consistent:

```bash
tools/build_pcb.sh /path/to/python-with-numpy   # schematic -> ERC -> placement -> routing -> DRC
```
```bash
tools/export_fab.sh /path/to/python-with-numpy  # Gerbers, BOMs, STEP, PDF
```
```bash
python3 tools/gen_enclosure.py                   # case files (reads the board's real positions)
```

- `tools/design.py`: parts, values, supplier numbers and every connection (the single source of truth)
- `tools/gen_pcb.py`: placement, outline, silkscreen (runs in KiCad's bundled Python)
- `tools/router.py`: a small two-layer A* router with exact clearance checking
- `tools/gen_enclosure.py`: case parameters at the top (sizes, clearances, kerf)

Requires KiCad 10 (paths in the scripts assume `/Applications/KiCad`) and a Python 3 with numpy, scipy and matplotlib for routing and the case.
