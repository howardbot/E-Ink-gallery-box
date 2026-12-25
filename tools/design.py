"""
E-Ink Gallery Box - Pico carrier board.

Single source of truth for the circuit: parts, footprints, values, supplier
numbers and every connection. gen_schematic.py and gen_pcb.py both read this,
so the schematic and the board cannot drift apart.

Signal map (e-paper pins match Waveshare's Pico e-Paper demo code, so their
examples run unchanged):
  e-paper  DIN GP11 | CLK GP10 | CS GP9 | DC GP8 | RST GP12 | BUSY GP13 | PWR GP14
  microSD  MISO GP4 | CS GP5 | SCK GP6 | MOSI GP7  (SPI0) | card-detect GP22 (internal pull-up)
  free GPIOs: GP0-GP3, GP16-GP21, GP27, GP28
  TPL5110 DONE  GP15, passed on at battery voltage by Q5/Q6  (drive high when finished -> power is cut)
  battery sense GP26/ADC0  (VBAT/2, only valid while running on battery)
"""

PROJECT = "eink-gallery-box"
TITLE = "E-Ink Gallery Box - Pico carrier"
REV = "1.3"
DATE = "2026-12-23"

# ---------------------------------------------------------------------------
# Parts.  sch = (x, y, rotation) on the A3 schematic sheet (mm).
# ---------------------------------------------------------------------------
R0805 = "Resistor_SMD:R_0805_2012Metric"
C0805 = "Capacitor_SMD:C_0805_2012Metric"

PARTS = [
    # --- MCU -------------------------------------------------------------
    dict(ref="U1", lib="MCU_Module:RaspberryPi_Pico", value="Raspberry Pi Pico / Pico W / Pico 2 (W)",
         fp="Module:RaspberryPi_Pico_Common_Unspecified", mpn="SC0915 (Pico) / SC0918 (Pico W)",
         note="Solder flat via castellations; the case leaves no room for header sockets", sch=(210.82, 172.72, 0)),

    # --- battery, reverse protection, charger -----------------------------
    dict(ref="J4", lib="Connector_Generic:Conn_01x02", value="LiPo 3.7V (JST-PH)",
         fp="Connector_JST:JST_PH_S2B-PH-K_1x02_P2.00mm_Horizontal", mpn="S2B-PH-K-S(LF)(SN)", lcsc="C173752",
         note="Check battery polarity against the +/- silkscreen", sch=(40.64, 50.8, 0)),
    dict(ref="Q1", lib="Transistor_FET:AO3401A", value="AO3401A", fp="Package_TO_SOT_SMD:SOT-23",
         mpn="AO3401A", lcsc="C15127", note="Reverse-battery protection (switched off by Q4 if the plug is reversed)",
         sch=(63.5, 50.8, 0)),
    # Q1's gate is not simply tied to GND: with USB in, the charger would then turn Q1 on even with a
    # reversed cell. Q3 conducts only when BAT_RAW is below GND (reversed plug) and turns Q4 on, which
    # pulls Q1's gate up to its source. In normal use all four parts carry no current.
    # The resistor values matter:
    #  - R17 goes to VBAT, not to BAT_RAW. On BAT_RAW (rev 1.2) a low or tripped cell held Q4 on, so
    #    a battery plugged in after USB was not charged.
    #  - R16 is far smaller than R17. With a reversed cell and no USB they divide the cell voltage, and
    #    330R / 100k leaves VBAT about 0.01 V below ground (the chips on VBAT allow -0.3 V).
    #  - R16 also sets how fast Q1 lets go when a reversed cell is plugged in while USB is on. At 1M the
    #    gate charge keeps Q1 on for hundreds of microseconds with the cell shorted across it.
    dict(ref="Q3", lib="Transistor_FET:AO3400A", value="AO3400A", fp="Package_TO_SOT_SMD:SOT-23",
         mpn="AO3400A", lcsc="C20917", note="Reversed-battery detector", sch=(35.56, 83.82, 0)),
    dict(ref="R17", lib="Device:R", value="100k", fp=R0805, mpn="0805W8F1003T5E", lcsc="C149504",
         note="Keeps Q4 off", sch=(50.8, 83.82, 0)),
    dict(ref="Q4", lib="Transistor_FET:AO3401A", value="AO3401A", fp="Package_TO_SOT_SMD:SOT-23",
         mpn="AO3401A", lcsc="C15127", note="Holds Q1 off while the battery is reversed", sch=(73.66, 83.82, 180)),
    dict(ref="R16", lib="Device:R", value="330R", fp=R0805, mpn="0805W8F3300T5E", lcsc="C17630",
         note="Turns Q1 on (gate to GND); keep it far below R17", sch=(99.06, 83.82, 0)),
    dict(ref="U3", lib="Battery_Management:MCP73831-2-OT", value="MCP73831-2-OT",
         fp="Package_TO_SOT_SMD:SOT-23-5", mpn="MCP73831T-2ACI/OT", lcsc="C424093",
         note="LiPo charger, 4.20 V", sch=(109.22, 50.8, 0)),
    # U3 needs at least 4.7 uF at its input (C1) and output (C2). A 4.7 uF part can fall short of that: it has
    # 10 % tolerance, and ceramic capacitors lose some of their value at voltage. So 10 uF, same part as C4 and C6.
    dict(ref="C1", lib="Device:C", value="10uF", fp=C0805, mpn="CL21A106KAYNNNE", lcsc="C15850", sch=(81.28, 50.8, 0)),
    dict(ref="C2", lib="Device:C", value="10uF", fp=C0805, mpn="CL21A106KAYNNNE", lcsc="C15850", sch=(137.16, 50.8, 0)),
    dict(ref="R4", lib="Device:R", value="10k", fp=R0805, mpn="0805W8F1002T5E", lcsc="C17414",
         note="Charge current = 1000/R(kOhm) mA = 100 mA", sch=(86.36, 68.58, 0)),
    dict(ref="R5", lib="Device:R", value="1k", fp=R0805, mpn="0805W8F1001T5E", lcsc="C17513", sch=(152.4, 45.72, 0)),
    dict(ref="D2", lib="Device:LED", value="CHG (red)", fp="LED_SMD:LED_0805_2012Metric",
         mpn="NCD0805R1", lcsc="C84256", note="On while charging", sch=(139.7, 66.04, 180)),

    # --- power timer + load switch ---------------------------------------
    dict(ref="U2", lib="Timer:TPL5110", value="TPL5110", fp="Package_TO_SOT_SMD:SOT-23-6",
         mpn="TPL5110DDCR", lcsc="C2651358", note="Nano-power wake timer, cuts all power between updates",
         sch=(213.36, 58.42, 0)),
    dict(ref="C3", lib="Device:C", value="100nF", fp=C0805, mpn="CC0805KRX7R9BB104", lcsc="C49678", sch=(182.88, 43.18, 0)),
    dict(ref="R1", lib="Device:R", value="124k 1%", fp=R0805, mpn="CRCW0805124KFKEA", lcsc="C4135024",
         note="Wake interval: 124k=~1 h, 169k=~2 h, 92k=~30 min", sch=(190.5, 76.2, 90)),
    dict(ref="SW1", lib="Switch:SW_Push", value="NEXT (wake)",
         fp="Button_Switch_THT:SW_Tactile_SPST_Angled_PTS645Vx31-2LFS", mpn="PTS645VL31-2 LFS",
         note="Right-angle; pressed by the wooden button in the top of the frame", sch=(190.5, 88.9, 0)),
    dict(ref="R2", lib="Device:R", value="100k", fp=R0805, mpn="0805W8F1003T5E", lcsc="C149504", sch=(246.38, 86.36, 90)),
    # DONE level shifter: GP15 (3.3 V) high -> Q5 on -> Q6 on -> DONE = VBAT. The TPL5110's input
    # then never sees more than its own supply, however low the battery is.
    dict(ref="Q5", lib="Transistor_FET:AO3400A", value="AO3400A", fp="Package_TO_SOT_SMD:SOT-23",
         mpn="AO3400A", lcsc="C20917", note="GP15 side of the DONE level shifter", sch=(138.43, 167.64, 0)),
    dict(ref="R20", lib="Device:R", value="100k", fp=R0805, mpn="0805W8F1003T5E", lcsc="C149504",
         note="Keeps DONE low while the Pico is off or booting", sch=(116.84, 180.34, 0)),
    dict(ref="R19", lib="Device:R", value="100k", fp=R0805, mpn="0805W8F1003T5E", lcsc="C149504",
         note="Keeps Q6 off", sch=(154.94, 182.88, 0)),
    dict(ref="Q6", lib="Transistor_FET:AO3401A", value="AO3401A", fp="Package_TO_SOT_SMD:SOT-23",
         mpn="AO3401A", lcsc="C15127", note="Drives DONE at battery voltage", sch=(138.43, 203.2, 180)),
    dict(ref="R3", lib="Device:R", value="1M", fp=R0805, mpn="0805W8F1004T5E", lcsc="C17514", sch=(246.38, 43.18, 0)),
    dict(ref="Q2", lib="Transistor_FET:AO3401A", value="AO3401A", fp="Package_TO_SOT_SMD:SOT-23",
         mpn="AO3401A", lcsc="C15127", note="Battery-to-Pico switch driven by TPL5110", sch=(269.24, 58.42, 180)),
    dict(ref="D1", lib="Device:D_Schottky", value="B5819W", fp="Diode_SMD:D_SOD-123",
         mpn="B5819W", lcsc="C8598", note="OR-ing diode into VSYS (Pico datasheet 4.5)", sch=(281.94, 86.36, 180)),
    dict(ref="C4", lib="Device:C", value="10uF", fp=C0805, mpn="CL21A106KAYNNNE", lcsc="C15850", sch=(304.8, 88.9, 0)),
    dict(ref="R6", lib="Device:R", value="100k", fp=R0805, mpn="0805W8F1003T5E", lcsc="C149504", sch=(335.28, 45.72, 90)),
    dict(ref="R7", lib="Device:R", value="100k", fp=R0805, mpn="0805W8F1003T5E", lcsc="C149504", sch=(335.28, 55.88, 90)),
    dict(ref="C5", lib="Device:C", value="100nF", fp=C0805, mpn="CC0805KRX7R9BB104", lcsc="C49678", sch=(335.28, 66.04, 90)),
    dict(ref="R15", lib="Device:R", value="0R", fp=R0805, mpn="0805W8F0000T5E", lcsc="C17477",
         note="Ties the Pico's analog ground to GND", sch=(335.28, 76.2, 90)),

    # --- microSD -----------------------------------------------------------
    dict(ref="J1", lib="Connector:Micro_SD_Card_Det_Hirose_DM3AT", value="microSD (push-push)",
         fp="Connector_Card:microSD_HC_Hirose_DM3AT-SF-PEJM5", mpn="DM3AT-SF-PEJM5", lcsc="C114218",
         sch=(363.22, 182.88, 0)),
    dict(ref="R8", lib="Device:R", value="10k", fp=R0805, mpn="0805W8F1002T5E", lcsc="C17414", sch=(306.07, 137.16, 0)),
    dict(ref="R9", lib="Device:R", value="10k", fp=R0805, mpn="0805W8F1002T5E", lcsc="C17414", sch=(313.69, 137.16, 0)),
    dict(ref="R10", lib="Device:R", value="10k", fp=R0805, mpn="0805W8F1002T5E", lcsc="C17414", sch=(321.31, 137.16, 0)),
    dict(ref="R11", lib="Device:R", value="10k", fp=R0805, mpn="0805W8F1002T5E", lcsc="C17414", sch=(328.93, 137.16, 0)),
    dict(ref="R12", lib="Device:R", value="10k", fp=R0805, mpn="0805W8F1002T5E", lcsc="C17414", sch=(336.55, 137.16, 0)),
    dict(ref="C6", lib="Device:C", value="10uF", fp=C0805, mpn="CL21A106KAYNNNE", lcsc="C15850", sch=(361.95, 137.16, 0)),
    dict(ref="C7", lib="Device:C", value="100nF", fp=C0805, mpn="CC0805KRX7R9BB104", lcsc="C49678", sch=(374.65, 137.16, 0)),

    # --- e-paper -------------------------------------------------------------
    dict(ref="J2", lib="Connector_Generic:Conn_01x09", value="EPD (2.54 mm)",
         fp="Connector_PinHeader_2.54mm:PinHeader_1x09_P2.54mm_Vertical", mpn="solder the display cable wires here",
         note="Cut the Dupont ends off the Waveshare cable and solder: VCC GND DIN CLK CS DC RST BUSY (+PWR on newer modules)", sch=(63.5, 172.72, 0)),
    dict(ref="R14", lib="Device:R", value="10k", fp=R0805, mpn="0805W8F1002T5E", lcsc="C17414",
         note="Keeps PWR high (display on) unless firmware drives it", sch=(86.36, 205.74, 0)),

    # --- expansion, test points, holes --------------------------------------
    dict(ref="TP1", lib="Connector:TestPoint", value="VBAT", fp="TestPoint:TestPoint_Pad_D1.5mm", sch=(124.46, 236.22, 0)),
    dict(ref="TP2", lib="Connector:TestPoint", value="VSYS", fp="TestPoint:TestPoint_Pad_D1.5mm", sch=(139.7, 236.22, 0)),
    dict(ref="TP3", lib="Connector:TestPoint", value="3V3", fp="TestPoint:TestPoint_Pad_D1.5mm", sch=(154.94, 236.22, 0)),
    dict(ref="TP4", lib="Connector:TestPoint", value="GND", fp="TestPoint:TestPoint_Pad_D1.5mm", sch=(170.18, 236.22, 0)),
    dict(ref="H1", lib="Mechanical:MountingHole", value="M2.5", fp="MountingHole:MountingHole_2.7mm_M2.5", sch=(213.36, 243.84, 0)),
    dict(ref="H2", lib="Mechanical:MountingHole", value="M2.5", fp="MountingHole:MountingHole_2.7mm_M2.5", sch=(226.06, 243.84, 0)),
    dict(ref="H3", lib="Mechanical:MountingHole", value="M2.5", fp="MountingHole:MountingHole_2.7mm_M2.5", sch=(238.76, 243.84, 0)),
    dict(ref="H4", lib="Mechanical:MountingHole", value="M2.5", fp="MountingHole:MountingHole_2.7mm_M2.5", sch=(251.46, 243.84, 0)),
]

# Power flags tell ERC that a net is driven from outside the schematic.
PWR_FLAGS = [("VSYS", (314.96, 81.28)), ("BAT_RAW", (48.26, 38.1))]

# ---------------------------------------------------------------------------
# Connectivity.  Pins are (ref, pin-number).
# ---------------------------------------------------------------------------
U1_GND = [("U1", p) for p in ("3", "8", "13", "18", "23", "28", "38")]

NETS = {
    "GND": U1_GND + [
        ("U2", "2"), ("U3", "2"), ("J1", "6"), ("J1", "SH"), ("J1", "9"),
        ("J2", "2"), ("J4", "2"), ("Q3", "1"), ("R16", "2"), ("Q5", "2"), ("R20", "2"),
        ("R1", "2"), ("R2", "2"), ("R4", "2"), ("R7", "2"), ("C5", "2"), ("R15", "2"),
        ("C1", "2"), ("C2", "2"), ("C3", "2"), ("C4", "2"), ("C6", "2"), ("C7", "2"),
        ("TP4", "1"),
    ],
    "AGND": [("U1", "33"), ("R15", "1")],
    "3V3": [
        ("U1", "36"), ("J1", "4"), ("C6", "1"), ("C7", "1"),
        ("R8", "1"), ("R9", "1"), ("R10", "1"), ("R11", "1"), ("R12", "1"), ("R14", "1"),
        ("J2", "1"), ("TP3", "1"),
    ],
    # battery path
    "BAT_RAW": [("J4", "1"), ("Q1", "3"), ("Q3", "2")],
    "VBAT": [("Q1", "2"), ("U3", "3"), ("C2", "1"), ("U2", "1"), ("U2", "6"), ("C3", "1"),
             ("SW1", "1"), ("R3", "1"), ("Q2", "2"), ("TP1", "1"), ("Q4", "2"), ("R17", "2"), ("Q6", "2"), ("R19", "2")],
    "Q1_GATE": [("Q1", "1"), ("Q4", "3"), ("R16", "1")],
    "Q4_GATE": [("Q4", "1"), ("Q3", "3"), ("R17", "1")],
    "VBUS": [("U1", "40"), ("U3", "4"), ("C1", "1"), ("R5", "1")],
    "PROG": [("U3", "5"), ("R4", "1")],
    "CHG_STAT": [("U3", "1"), ("D2", "1")],
    "CHG_LED": [("D2", "2"), ("R5", "2")],
    # wake timer / load switch
    "TPL_DELAY": [("U2", "3"), ("R1", "1"), ("SW1", "2")],
    "TPL_DRV": [("U2", "5"), ("R3", "2"), ("Q2", "1")],
    "TPL_DONE": [("U2", "4"), ("R2", "1"), ("Q6", "3")],
    "PICO_DONE": [("U1", "20"), ("Q5", "1"), ("R20", "1")],    # GP15
    "Q6_GATE": [("Q6", "1"), ("Q5", "3"), ("R19", "1")],
    "VBAT_SW": [("Q2", "3"), ("D1", "2"), ("R6", "1")],
    "VSYS": [("D1", "1"), ("U1", "39"), ("C4", "1"), ("TP2", "1")],
    "VBAT_SENSE": [("R6", "2"), ("R7", "1"), ("C5", "1"), ("U1", "31")],  # GP26/ADC0
    # e-paper (Waveshare order)
    "EPD_DIN": [("U1", "15"), ("J2", "3")],   # GP11 SPI1 TX
    "EPD_CLK": [("U1", "14"), ("J2", "4")],   # GP10 SPI1 SCK
    "EPD_CS": [("U1", "12"), ("J2", "5")],    # GP9
    "EPD_DC": [("U1", "11"), ("J2", "6")],    # GP8
    "EPD_RST": [("U1", "16"), ("J2", "7")],   # GP12
    "EPD_BUSY": [("U1", "17"), ("J2", "8")],  # GP13
    "EPD_PWR": [("U1", "19"), ("J2", "9"), ("R14", "2")],  # GP14
    # microSD, SPI0 on GP4-GP7 (all on the Pico's inner pin row)
    "SD_MISO": [("U1", "6"), ("J1", "7"), ("R10", "2")],   # GP4 SPI0 RX  -> DAT0
    "SD_CS": [("U1", "7"), ("J1", "2"), ("R8", "2")],      # GP5 SPI0 CSn -> DAT3/CD
    "SD_SCK": [("U1", "9"), ("J1", "5")],                  # GP6 SPI0 SCK -> CLK
    "SD_MOSI": [("U1", "10"), ("J1", "3"), ("R9", "2")],   # GP7 SPI0 TX  -> CMD
    "SD_DAT1": [("J1", "8"), ("R11", "2")],
    "SD_DAT2": [("J1", "1"), ("R12", "2")],
    "SD_DET": [("U1", "29"), ("J1", "10")],                # GP22, use the internal pull-up
}

# Pins deliberately left open (get a no-connect flag in the schematic).
NO_CONNECT = [("U1", p) for p in ("1", "2", "4", "5", "21", "22", "24", "25", "26", "27", "30", "32", "34", "35", "37")]

# Nets drawn with KiCad power symbols instead of labels.
POWER_SYMBOL = {"GND": "power:GND", "3V3": "power:+3V3"}

NOTES = [
    ((22.86, 279.4), "Power: a LiPo (with protection circuit) feeds the TPL5110 timer only. Every wake interval, or when NEXT is pressed,\n"
                     "the timer turns Q2 on and the Pico boots, shows the next picture, then drives GP15 high to cut its own power (Q5/Q6 pass DONE on at battery level).\n"
                     "Standby draw is well under 1 uA from the timer. USB on the Pico charges the cell (100 mA) and powers the Pico directly.\n"
                     "Q1 blocks a reversed battery. Q3 detects a reversed plug and turns Q4 on, which holds Q1 off even while the charger runs."),
]

BLOCKS = [  # (x1, y1, x2, y2, title) dashed frames on the schematic
    (17.78, 25.4, 162.56, 104.14, "Battery, reverse protection, charger"),
    (165.1, 25.4, 368.3, 104.14, "Wake timer, power switch, battery sense"),
    (165.1, 111.76, 271.78, 226.06, "Raspberry Pi Pico"),
    (281.94, 111.76, 400.05, 226.06, "microSD (SPI0)"),
    (17.78, 144.78, 106.68, 226.06, "E-paper module (SPI1)"),
    (110.49, 144.78, 162.56, 226.06, "DONE level shifter"),
    (17.78, 228.6, 271.78, 265.43, "Test points, mounting holes"),
]


def pin_net_map():
    m = {}
    for net, pins in NETS.items():
        for p in pins:
            assert p not in m, f"pin {p} on two nets: {m.get(p)} and {net}"
            m[p] = net
    return m
