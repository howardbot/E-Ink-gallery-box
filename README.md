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
| Board | 58 × 98 mm, 2 layers, 1.6 mm, 36 SMD parts (JLCPCB part numbers included) |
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
 Pico USB ─> VBUS ─> MCP73831 charger (100 mA, red LED) ─┘
```

1. Every ~59 minutes (set by R1) or when **NEXT** on top of the frame is pressed, the TPL5110 switches the battery onto the Pico.
2. The Pico boots, reads the next image from the microSD card, draws it, puts the display to sleep and sets **GP15 high**.
3. The timer immediately switches everything off again. The e-paper keeps the picture with no power.

When USB is plugged in, the Pico runs from USB (for programming / copying photos) and the battery charges at about 100 mA, so an empty 600 mAh cell takes around 7 hours.

- **Charge from a phone charger.** From the moment it is plugged in, the board draws those 100 mA plus what the Pico needs. The USB rules allow only 100 mA in all until the computer has set the device up, and 2.5 mA while the computer sleeps. A computer's own ports normally supply 500 mA either way, but an unpowered hub may not.
- **Charge at room temperature.** The board doesn't measure how warm the cell is. A LiPo cell must only be charged within the limits in its data sheet, usually 0 to 45 °C, so keep the frame out of the sun, the cold and the heat of a radiator while it charges.
- **To charge more slowly**, change R4: 10 kΩ gives 100 mA, 20 kΩ gives 50 mA.

Change the wake interval by changing R1: 124 kΩ ≈ 59 min, 169 kΩ ≈ 2 h (maximum), 93.1 kΩ ≈ 30 min. The firmware does not skip wake-ups to make the gap longer (see *Known limitations* under *Firmware*).

### Pin map (for your firmware)

| Function | Pico pin | Notes |
|---|---|---|
| E-paper DIN / CLK | GP11 / GP10 | SPI1 |
| E-paper CS / DC / RST / BUSY | GP9 / GP8 / GP12 / GP13 | same pins as Waveshare's Pico e-Paper demo code |
| E-paper PWR | GP14 | 10k pull-up; only newer 9-pin modules have this pin |
| microSD MISO / CS / SCK / MOSI | GP4 / GP5 / GP6 / GP7 | SPI0 |
| microSD card detect | GP22 | enable the internal pull-up |
| Power off ("DONE") | GP15 | drive high when finished (Q5/Q6 pass it on to the timer at battery voltage; 100 kΩ pull-down on the board) |
| Battery voltage | GP26 / ADC0 | reads VBAT ÷ 2 (valid while running on battery) |
| USB present | GP24 (Pico) / WL_GPIO2 (Pico W) | built into the Pico |
| Free | GP0-GP3, GP16-GP21, GP27, GP28 | not routed |

## Build it

### 1. Order the board
Upload [`pcb/fab/eink-gallery-box-gerbers.zip`](pcb/fab/eink-gallery-box-gerbers.zip) to JLCPCB / PCBWay / OSH Park: 2 layers, 1.6 mm, default options.

Optional: let JLCPCB place the small parts with [`bom-jlcpcb.csv`](pcb/fab/bom-jlcpcb.csv) and [`cpl-jlcpcb.csv`](pcb/fab/cpl-jlcpcb.csv). The placement file already turns Q1-Q6, U2 and U3 to match JLCPCB's own part drawings; still compare pin 1 of those and the direction of J1, D1 and D2 with the board in their preview. Everything else is in [`bom-full.csv`](pcb/fab/bom-full.csv).

### 2. Buy the rest
- Raspberry Pi Pico (or Pico W / Pico 2 / Pico 2 W)
- Waveshare 2.9inch e-Paper Module (296 × 128) with its cable
- LiPo 3.7 V **with protection board** and JST-PH 2.0 plug, max 32 × 42 × 6 mm. Its data sheet should list a charge voltage of 4.20 V, a charge current of 100 mA or more, and protection against over-charge, over-discharge and over-current. Best is a pack that also stops charging when it gets too hot or too cold, because the board can't do that.
- C&K PTS645VL31-2 LFS right-angle tactile switch, JST S2B-PH-K-S side-entry socket
- 4 × M2.5 × 8 mm standoffs + 8 × M2.5 × 5 mm screws, 4 × M2.5 × 10 mm (or #2 × 3/8") wood screws
- 3 mm plywood (one 600 × 300 mm sheet), wood glue, black paint, foam tape, a microSD card

### 3. Cut the case
- Laser: send [`enclosure/cut-files/cut-sheet-600x300.svg`](enclosure/cut-files/cut-sheet-600x300.svg) (red = cut, blue = optional engrave) in 3 mm plywood. Single parts are there as SVG and DXF too.
- By hand: print [`enclosure/template-1to1.pdf`](enclosure/template-1to1.pdf) at **100 %** (check the 50 mm bar), glue onto plywood, cut with a scroll saw.

Stack order, front to back: `F1` (front, use your nicest wood) · `F2` · `MAT` (paint matte black) · `DISP` (display pocket) · `S1`-`S6` (spacer rings) · `BACK`. `S5` holds the sliding wooden `BUTTON` and is cut in two pieces.

![Cross-section](docs/overview/img/cross-section.png)

### 4. Assemble
1. Solder the SMD parts (if not assembled), then the Pico flat by its castellated edge (header sockets don't fit in the case), the switch and the battery socket.
2. Stack `F1`→`S6` without glue first. The labels go to the front and to the top. Seen from the front, the button slot in `S5` must be at the top and the USB opening on the left. Then glue, using toothpicks in the corner holes for alignment. Put the button into `S5`'s slot before gluing `S6` on, and keep glue away from it.
3. Cut the Dupont ends off the Waveshare cable and solder the wires into **J2** from the back of the board, following the labels (3V3 GND DIN CLK CS DC RST BUSY PWR).
4. Place the display in the `DISP` pocket, picture facing forward, cable end down.
5. Flash the Pico and try the board over USB, still without the battery (see *Firmware*). Unplug USB again.
6. Connect the LiPo while the board is still loose. Check that its red wire meets the **+** on the board, push the plug in, and only then tape the cell into the marked bay: next to a 32 mm wide cell there is less than 1 mm to spare for the plug.
7. Screw the board to the back panel on the standoffs. No wire may be pinched, and the cell must not press against the panel.
8. Show a test image, slide the display until the picture is square in the mat, tape it, add a strip of soft foam between display and board, and screw the back on.

The USB port is reachable through the opening in the left side (seen from the front). The back panel has a hole to watch the charge LED, a hole to press the Pico's BOOTSEL button with a toothpick (hold it while plugging in USB to flash firmware), and a keyhole for wall hanging.

To hang the frame, use a 3 mm screw with a head at most 6.5 mm wide and 2.5 mm thick, and leave 6 mm (no more than 7) between the head and the wall. The back panel takes 3 mm of that, and the heads of its own screws hold it up to 2.5 mm off the wall. The head goes into the case between the NEXT switch and the battery, so don't enlarge the keyhole, and keep the battery inside its marked bay.

To swap the microSD card, unscrew the back panel and lift it out with the board still on it. The card pops out towards the top of the board, clear of the standoffs.

## Firmware

MicroPython firmware is in [`firmware/`](firmware/). It has not run on a real board yet; see *What has been tested* at the end of this section.

| File | What |
|---|---|
| `main.py` | runs at every power-up and starts `gallery.main()`; if that fails it still drives DONE high |
| `gallery.py` | what the frame does: pictures, messages, battery, USB |
| `epd2in9.py` | small driver for the Waveshare 2.9" V2 panel (SSD1680), written from the datasheet |
| `sdcard.py` | micropython-lib's SD card driver (MIT licence), with fixes to its writes: a 1 s limit on waits, an error (then CMD12 in a multi-block write) when the card rejects data, and the card kept selected through a single-block write |
| `config.py` | settings |
| `tools/convert.py` | photo converter, runs on your computer |
| `tests/test_firmware.py` | runs the firmware on your computer with simulated hardware; don't copy it to the Pico |

### 1. Flash MicroPython
1. Download the UF2 file for your board from [micropython.org/download](https://micropython.org/download/): **RPI_PICO** (Pico), **RPI_PICO_W** (Pico W), **RPI_PICO2** (Pico 2) or **RPI_PICO2_W** (Pico 2 W). Take a recent release (1.23 or newer). For the Pico 2, take the normal build, not the RISC-V one.
2. Hold BOOTSEL (through the hole in the back panel) while plugging in USB. A drive called `RPI-RP2` (Pico, Pico W) or `RP2350` (Pico 2, Pico 2 W) appears.
3. Copy the `.uf2` file onto it. The Pico restarts into MicroPython.

### 2. Copy the firmware
With [mpremote](https://docs.micropython.org/en/latest/reference/mpremote.html) (`pip install mpremote`), from the `firmware` folder:

```bash
mpremote cp main.py gallery.py epd2in9.py sdcard.py config.py :
```
```bash
mpremote reset
```

Or in Thonny: open each of the five files and use *File → Save as… → Raspberry Pi Pico* with the same name.

### 3. Prepare the microSD card
- Format it **FAT32**. Cards up to 32 GB usually come that way; bigger cards come as exFAT, which MicroPython cannot read.
- Make a folder `images` at the top of the card and put the converted `.bmp` files in it (without that folder, the frame looks at the top of the card).
- The frame shows the pictures in name order (A to Z, ignoring case), one per wake-up, and starts again at the beginning after the last one. It writes the name of the picture it showed to `gallery-state.txt` on the card; delete that file to start from the first picture again.
- Files that are not 128 × 296 1-bit BMPs are skipped, up to 60 per wake-up. After a longer run of them the frame shows *No images* once and carries on after them at the next wake-up. Hidden files, such as the `._` files macOS leaves on cards, are ignored.

### 4. Convert photos
```bash
pip install Pillow
```
```bash
python3 firmware/tools/convert.py ~/Pictures/frame/*.jpg -o /Volumes/CARD/images
```

The converter turns each photo upright (EXIF), crops the middle to the frame's portrait shape, scales it to 128 × 296, stretches the contrast, sharpens it a little and dithers it to black and white (Floyd–Steinberg). Folders work as inputs too; HEIC photos need `pip install pillow-heif` as well. It never writes over your files. The only thing it replaces is its own earlier output from the same photo (same folder, same file name), and only if that file hasn't been changed since. If anything else already has the name, the new file gets `-2`, `-3`, … instead.

| Option | Effect |
|---|---|
| `--fit contain` | the whole photo with bars, instead of cropping (`--background white` for white bars) |
| `--focus 0.5,0.3` | which part to keep when cropping, X,Y from 0 to 1 (default: the centre) |
| `--dither atkinson` | other dithering: `atkinson` (more contrast, less noise) or `threshold` (none) |
| `--brightness`, `--contrast`, `--gamma`, `--sharpen` | tone tweaks; 1 = unchanged, gamma above 1 darkens the mid-tones, `--sharpen 0` turns sharpening off |
| `--no-autocontrast` | keep the photo's own black and white points |
| `--number` | names the files `001-…`, `002-…` so the frame keeps the command-line order |

The files are ordinary Windows BMPs: 128 × 296 pixels, 1 bit per pixel, uncompressed, two-colour palette (0 = black, 1 = white), 4806 bytes each. The last 8 bytes are a tag by which the converter knows its own files; the frame and image viewers ignore it. Any image viewer shows exactly what the frame will show. The firmware also accepts top-down BMPs and the opposite palette order.

### 5. What the frame does
- **On battery** (timer or NEXT): it mounts the card, reads the next picture, refreshes the panel (with a black border) and puts the panel into deep sleep. Then it writes the picture's name to `gallery-state.txt`, unmounts the card and drives GP15 (DONE) high. The name is only saved once the panel has reported a complete refresh (BUSY goes high, then low again), so a failed refresh doesn't skip a picture. Most of the 3-4 s awake time (an estimate) is the panel's own refresh.
- **Battery low** (below 3.45 V): it shows *Please charge* instead and leaves the card alone. Later wake-ups don't redraw that screen, to save the last of the charge, until the battery is above 3.60 V again. A reading below 1.8 V is ignored: the Pico can't run from less, so it can only be a measurement problem such as a missing divider.
- **No card, a card it can't use (not FAT32, full or failing, so `gallery-state.txt` can't be saved), no pictures**: a message on the panel. The same message is not redrawn at every wake-up; the Pico remembers what is on screen in `gallery-screen.txt` on its own flash.
- **On USB** (GP24, or WL_GPIO2 on the W boards): the Pico stays on and the picture changes every `USB_INTERVAL_MIN` minutes. Ctrl-C stops the slideshow and gives you the REPL. mpremote's `cp` and `exec` interrupt it by themselves; in Thonny, or after `mpremote repl`, press Ctrl-C (or Thonny's Stop button). After swapping the card, a picture from the new card appears about a second later, also when the swap was quick or came during a refresh. If you put the same card back just as a picture is due, the frame still moves on by one picture only. If the card is taken out during a refresh, the frame doesn't try to save to it.
- **Unplugging USB**: pull the plug only when the picture has been still for a few seconds, because the frame writes to the card right after each change. After a battery wake-up the timer keeps the battery switched off until the next one; unplug USB in that time and the power is gone at once, which can damage a file being written. Otherwise the frame ends with DONE, like a battery wake-up.
- **Errors**: the error is shown on the panel and DONE still goes high. If the firmware hangs anyway, the TPL5110 should switch the power off at the end of its interval, since it never received DONE.

### 6. Settings (`config.py`)
| Setting | Default | |
|---|---|---|
| `FLIP_180` | `False` | `True` turns every picture and message by 180°, for a panel mounted upside down |
| `USB_INTERVAL_MIN` | `60` | minutes between pictures while on USB, at least 3 |
| `LOW_BATTERY_V` | `3.45` | below this, show *Please charge* |
| `BLACK_BORDER` | `True` | border around the picture area: black, or white with `False` |

Copy `config.py` to the Pico again after changing it.

### Changing the picture cycle while on USB
On battery, R1 sets the interval (see *How it works*). On USB the timer chip doesn't restart the Pico, so the firmware times the pictures itself:
- To change it for good, set `USB_INTERVAL_MIN` in `config.py` (for example `15`), copy the file over and run `mpremote reset`. The least is 3 minutes: the display's maker asks for at least that long between refreshes.
- To try a cycle without changing files, stop the slideshow in the REPL (Thonny's shell, or `mpremote repl` and Ctrl-C) and type:
  ```python
  import gallery
  gallery.USB_INTERVAL_MIN = 5
  gallery.main()
  ```
- `gallery.show_next()` shows the next picture straight away.

### Useful at the REPL
- `gallery.test_pattern()`: a frame along the panel edges, corner marks and an arrow to the top, for step 8 of *Assemble*. If the arrow does not point to the top, change `FLIP_180`.
- `gallery.status()`: board, USB, battery voltage, card-detect level, number of pictures, last picture shown.
- `gallery.mount_sd()` and `gallery.unmount_sd()`: mount the card at `/sd`, for example to copy pictures over USB instead of with a card reader. Run this in the folder with the converted files; the `images` folder must already exist on the card:
  ```bash
  mpremote exec "import gallery; gallery.mount_sd()" cp *.bmp :/sd/images/ + exec "import gallery; gallery.unmount_sd()" reset
  ```

### What has been tested
- `python3 firmware/tests/test_firmware.py` runs the firmware under CPython with fake `machine`, `framebuf`, SD card and panel modules (51 tests). The tests cover picture order and wrap-around, BMP variants, the SSD1680 command sequence and black border, `FLIP_180`, the battery reading and the low-battery hysteresis. For the battery reading, the fake ADC copies MicroPython 1.22/1.23, where `ADC(26)` leaves the pin's pull-down on. They also cover the card and image messages, a failed refresh, a refresh that never starts, long runs of unusable files, a card that can't save `gallery-state.txt`, and the order of SD card write commands, including rejected writes. USB mode (timer, Ctrl-C, card swaps including quick ones, during a refresh and just as a picture is due, the 3-minute minimum, unplugging) and DONE always being last are covered too, as is the converter never writing over a file it didn't make or another photo's picture. The simulation can't cut the power in the middle of a save. The converter tests need Pillow.
- The converter has been run on generated test images.
- Not tested: anything on real hardware. That includes which way up the panel is (`FLIP_180`), the black border value (`0x3C` = `0x04`, taken from the SSD1680 datasheet), real timings and current draw, and MicroPython's own modules on a Pico.

### Known limitations
- The NEXT button only reaches the TPL5110, so on USB it doesn't change the picture. Use `gallery.show_next()` or wait for the timer.
- Black and white only. The panel can show four greys with a custom waveform table, which is not included.
- The firmware cannot skip wake-ups to make the interval longer. The Pico can't tell a timer wake-up from a NEXT press, so skipping wake-ups would also skip button presses.
- The card-detect switch (GP22) has unknown polarity, so the firmware never relies on its level. It always tries the card, and only uses a *change* on GP22 while on USB.
- On the Pico W and Pico 2 W, reading VBUS starts the radio chip, which probably adds a fraction of a second to each wake-up.

## Check before you cut / known caveats
- **Measure your display module.** The pocket assumes the 38.0 × 89.5 mm board Waveshare lists, with ±2 mm of up/down play so you can centre the picture by eye. Change `MOD_W` / `MOD_H` in `tools/gen_enclosure.py` if yours differs.
- **Battery polarity:** JST-PH LiPos are sold with both polarities; match red to **+**. A reversed cell is blocked with or without USB: Q3 notices the reversed plug and Q4 holds Q1 off. The frame only runs once the plug is the right way round; until then the charge light can still come on.
- **Button feel:** if the wooden button doesn't click, sand the underside of its head a little; if it clicks too early, add a paper shim.
- KiCad's DRC lists one warning: the Pico footprint "does not match library". This happens even with an untouched footprint from KiCad 10's own library.
- This is revision 1.3 and has not been built yet. Order the 5-board minimum and test one before relying on it. Flash and try it over USB before plugging the battery in for the first time. Then check on that board:
  - the charge light goes out once the cell is full, at about 4.2 V between TP1 and TP4;
  - between pictures, the current in the battery's red wire is a few µA at most;
  - NEXT and the timer both start it, and it switches itself off again after each picture;
  - your microSD card works without errors. If *Card error* comes up, try a lower `SD_BAUDRATE` in `gallery.py`, for example `2_000_000`.

## Repository layout

| Path | What |
|---|---|
| `pcb/` | KiCad 10 project (schematic + board) - open `eink-gallery-box.kicad_pro` |
| `pcb/fab/` | Gerbers + drill (zip), BOMs, pick-and-place, 3D STEP, schematic PDF, ERC/DRC reports |
| `enclosure/` | laser-cut SVG/DXF files, 1:1 printable template, drawings |
| `firmware/` | MicroPython firmware for the Pico, the photo converter and its tests |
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
