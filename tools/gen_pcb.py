"""Build pcb/eink-gallery-box.kicad_pcb with KiCad's own Python (pcbnew).

  stage "place":  outline, footprints, nets, holes, silkscreen -> saves the board
                  and writes build/geometry.json for the router
  stage "finish": adds build/routes.json (tracks + vias), GND pours, fills zones

Run with KiCad's bundled interpreter, e.g.
  /Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/3.9/bin/python3 tools/gen_pcb.py place
"""
import json, math, os, sys, uuid
import pcbnew
sys.path.insert(0, os.path.dirname(__file__))
import design as D

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PCB = os.path.join(ROOT, "pcb", D.PROJECT + ".kicad_pcb")
BUILD = os.path.join(ROOT, "build")
FPLIB = "/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints/"
NS = uuid.UUID("6f1c0a52-3e0b-4c1e-9d55-2f3b8f0a9e11")   # same namespace as gen_schematic.py

# Board is placed at this offset on the KiCad page; all coordinates below are
# board-local millimetres, origin = top-left corner, y down.
OX, OY = 100.0, 40.0
W, H = 58.0, 98.0
CORNER = 1.5

# --- design rules (well inside JLCPCB / PCBWay standard 2-layer capability) ---
CLEARANCE = 0.2
TRACK = 0.25
VIA_D, VIA_DRILL = 0.6, 0.3
EDGE_CLEAR = 0.3
POWER_NETS = {"VBAT": 0.5, "BAT_RAW": 0.5, "VBAT_SW": 0.5, "VSYS": 0.4, "VBUS": 0.4, "3V3": 0.4, "GND": 0.4}

# --- placement: ref -> (x, y, rotation_deg) -----------------------------------
PLACE = {
    # Pico across the bottom, USB pointing right (toward the frame's side wall)
    "U1": (32.0, 86.0, 270),
    # wake button on the top edge, centred: pressed by the wooden button in the frame top
    "SW1": (26.75, 3.05, 0),
    # wake timer + load switch (top-left)
    "U2": (17.0, 7.0, 180), "R1": (21.5, 4.3, 0), "C3": (21.5, 9.4, 0),
    "R2": (12.2, 4.2, 90), "R3": (12.2, 8.6, 90), "Q2": (12.6, 13.6, 0),
    # DONE level shifter (GP15 -> Q5 -> Q6 -> DONE at battery voltage), left of the timer
    "Q6": (8.8, 8.4, 0), "R19": (5.4, 8.4, 270), "Q5": (8.6, 12.4, 0), "R20": (5.4, 12.4, 270),
    # charger + battery input (right column, beside the battery bay)
    "J4": (48.0, 23.0, 270), "Q1": (52.6, 22.6, 180), "U3": (52.0, 29.2, 0),
    "C2": (47.6, 29.6, 90), "C1": (56.6, 29.6, 90), "R4": (55.4, 26.4, 0),
    "R5": (49.4, 34.4, 180), "D2": (45.6, 34.4, 0),
    # reversed-battery detector that switches Q1 off (above the battery connector)
    "Q3": (47.4, 16.6, 0), "R17": (51.4, 16.6, 0), "Q4": (55.2, 16.6, 0), "R16": (56.8, 21.4, 270),
    # OR-ing diode, VSYS bulk cap, battery sense divider. The divider sits left of the
    # microSD card's way out (x 44.4-55.4, y 38.6-53.6), which is kept free of parts:
    # a card leaving the socket clears only about 0.8 mm above the board.
    "D1": (41.9, 38.2, 0), "C4": (38.6, 41.2, 90), "R6": (42.6, 41.6, 180),
    "R7": (42.6, 44.2, 0), "C5": (42.6, 46.8, 0),
    # microSD: card slides in from the top of the socket (rotated 180)
    "J1": (49.5, 62.5, 180),
    "R8": (38.2, 47.0, 90), "R9": (38.2, 50.6, 90), "R10": (38.2, 54.2, 90),
    "R11": (38.2, 57.8, 90), "R12": (38.2, 61.4, 90), "C6": (38.2, 65.0, 90), "C7": (38.2, 68.6, 90),
    # e-paper cable solder pads, pin 1 (VCC) on the right
    "J2": (31.5, 66.5, 270), "R14": (7.6, 66.5, 90),
    "R15": (35.4, 72.2, 0),
    # test points
    "TP1": (8.4, 17.2, 0), "TP2": (36.2, 37.0, 0), "TP3": (35.5, 47.0, 0), "TP4": (35.5, 50.4, 0),
    # mounting holes (M2.5 standoffs to the back panel). The standoffs stand on the
    # component side, so H4 sits above the microSD card's way out (the card leaves
    # the socket towards -y and needs y >= 38.6 to come out completely).
    "H1": (3.5, 3.5, 0), "H2": (54.5, 3.5, 0), "H3": (3.2, 72.3, 0), "H4": (55.5, 34.5, 0),
}

# Reference-designator positions where the footprint default collides with neighbours
REF_POS = {
    "R8": (40.3, 47.0, 90), "R9": (40.3, 50.6, 90), "R10": (40.3, 54.2, 90), "R11": (40.3, 57.8, 90),
    "R12": (40.3, 61.4, 90), "C6": (40.3, 65.0, 90), "C7": (40.3, 68.6, 90),
    "R6": (45.3, 41.6, 0), "R7": (45.3, 44.2, 0), "C5": (45.3, 46.8, 0),
    "U1": (4.4, 86.0, 90), "R16": (55.3, 21.4, 90),
    "R19": (3.6, 8.4, 90), "R20": (3.6, 12.4, 90), "Q5": (8.6, 14.75, 0), "R3": (13.85, 8.6, 90),
    "TP1": (10.6, 17.2, 0),
}
# THT ground pads that get a solid (not thermal) pour connection
SOLID_GND_PADS = {"J2": {"2"}, "J4": {"2"}}

# Battery bay (no components; LiPo is taped here)
BAY = (2.0, 21.0, 34.0, 63.0)     # x1, y1, x2, y2


def mm(v):
    return pcbnew.FromMM(v)


def P(x, y):
    return pcbnew.VECTOR2I(mm(OX + x), mm(OY + y))


def uid(key):
    return str(uuid.uuid5(NS, key))


def add_line(board, a, b, layer, width=0.12):
    s = pcbnew.PCB_SHAPE(board)
    s.SetShape(pcbnew.SHAPE_T_SEGMENT)
    s.SetStart(P(*a)); s.SetEnd(P(*b))
    s.SetLayer(layer); s.SetWidth(mm(width))
    board.Add(s)
    return s


def add_arc(board, center, start, angle_deg, layer, width=0.12):
    s = pcbnew.PCB_SHAPE(board)
    s.SetShape(pcbnew.SHAPE_T_ARC)
    s.SetCenter(P(*center)); s.SetStart(P(*start))
    s.SetArcAngleAndEnd(pcbnew.EDA_ANGLE(angle_deg, pcbnew.DEGREES_T), True)
    s.SetLayer(layer); s.SetWidth(mm(width))
    board.Add(s)


def add_text(board, txt, x, y, size=1.0, layer=pcbnew.F_SilkS, angle=0, bold=False, justify=None):
    t = pcbnew.PCB_TEXT(board)
    t.SetText(txt)
    t.SetPosition(P(x, y))
    t.SetLayer(layer)
    t.SetTextSize(pcbnew.VECTOR2I(mm(size), mm(size)))
    t.SetTextThickness(mm(size * (0.2 if bold else 0.15)))
    t.SetTextAngle(pcbnew.EDA_ANGLE(angle, pcbnew.DEGREES_T))
    if justify == "left":
        t.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_LEFT)
    elif justify == "right":
        t.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_RIGHT)
    if layer == pcbnew.B_SilkS:
        t.SetMirrored(True)
    board.Add(t)
    return t


def outline(board):
    r = CORNER
    L = pcbnew.Edge_Cuts
    add_line(board, (r, 0), (W - r, 0), L, 0.1)
    add_line(board, (W, r), (W, H - r), L, 0.1)
    add_line(board, (W - r, H), (r, H), L, 0.1)
    add_line(board, (0, H - r), (0, r), L, 0.1)
    add_arc(board, (W - r, r), (W - r, 0), 90, L, 0.1)
    add_arc(board, (W - r, H - r), (W, H - r), 90, L, 0.1)
    add_arc(board, (r, H - r), (r, H), 90, L, 0.1)
    add_arc(board, (r, r), (0, r), 90, L, 0.1)


def setup_rules(board):
    ds = board.GetDesignSettings()
    ds.SetCopperLayerCount(2)
    ds.SetBoardThickness(mm(1.6))
    ds.m_MinClearance = mm(CLEARANCE)
    ds.m_TrackMinWidth = mm(0.2)
    ds.m_ViasMinSize = mm(VIA_D)
    ds.m_MinThroughDrill = mm(VIA_DRILL)
    ds.m_CopperEdgeClearance = mm(EDGE_CLEAR)
    ds.m_HoleToHoleMin = mm(0.25)
    ds.m_HoleClearance = mm(0.25)
    ds.m_SilkClearance = mm(0.0)
    nc = ds.m_NetSettings.GetDefaultNetclass()
    nc.SetClearance(mm(CLEARANCE))
    nc.SetTrackWidth(mm(TRACK))
    nc.SetViaDiameter(mm(VIA_D))
    nc.SetViaDrill(mm(VIA_DRILL))
    # predefined widths so the board opens with sensible choices in the editor
    try:
        tw = ds.m_TrackWidthList
        for w_ in (0.25, 0.4, 0.5, 0.8):
            tw.append(mm(w_))
    except Exception:
        pass


def sch_name(net):
    """Net name exactly as KiCad's schematic netlist spells it."""
    if net in D.POWER_SYMBOL:
        return D.POWER_SYMBOL[net].split(":")[1]
    return "/" + net


def read_netlist():
    """build/netlist.net (exported by kicad-cli) -> {(ref,pin): net}, {ref: {field: value}}."""
    from sexp import parse, find, findall
    root = parse(open(os.path.join(BUILD, "netlist.net")).read())[0]
    pinnet = {}
    for n in findall(find(root, "nets"), "net"):
        name = find(n, "name")[1]
        for node in findall(n, "node"):
            pinnet[(find(node, "ref")[1], find(node, "pin")[1])] = name
    fields = {}
    for c in findall(find(root, "components"), "comp"):
        f = {}
        for fl in findall(find(c, "fields"), "field"):
            f[find(fl, "name")[1]] = fl[2] if len(fl) > 2 and not isinstance(fl[2], list) else ""
        fields[find(c, "ref")[1]] = f
    return pinnet, fields


def place(board):
    pinnet, fields = read_netlist()
    # sanity: the exported netlist must be the design's netlist
    for net, pins in D.NETS.items():
        for p in pins:
            assert pinnet.get(p) == sch_name(net), (p, pinnet.get(p), sch_name(net))
    nets = {}
    for name in sorted(set(pinnet.values())):
        n = pcbnew.NETINFO_ITEM(board, name)
        board.Add(n)
        nets[name] = n
    for part in D.PARTS:
        ref = part["ref"]
        lib, name = part["fp"].split(":")
        fp = pcbnew.FootprintLoad(FPLIB + lib + ".pretty", name)
        assert fp is not None, part["fp"]
        fp.SetReference(ref)
        fp.SetValue(part["value"])
        fp.SetFPIDAsString(part["fp"])
        x, y, rot = PLACE[ref]
        fp.SetPosition(P(x, y))
        fp.SetOrientationDegrees(rot)
        fp.SetPath(pcbnew.KIID_PATH("/" + uid("sym" + ref)))
        for fname, fval in fields.get(ref, {}).items():
            if fname in ("Footprint", "Reference", "Value"):
                continue
            fp.SetField(fname, fval)
            fld = fp.GetField(fname)
            fld.SetVisible(False)
            fld.SetLayer(pcbnew.F_Fab)
        if part.get("dnp"):
            fp.SetDNP(True); fp.SetExcludedFromBOM(True); fp.SetExcludedFromPosFiles(True)
        if ref.startswith("TP") or ref.startswith("H"):
            fp.SetExcludedFromBOM(True); fp.SetExcludedFromPosFiles(True)
        # tidy reference text
        rf = fp.Reference()
        rf.SetTextSize(pcbnew.VECTOR2I(mm(0.8), mm(0.8)))
        rf.SetTextThickness(mm(0.12))
        if ref in REF_POS:
            rx, ry, ra = REF_POS[ref]
            rf.SetPosition(P(rx, ry))
            rf.SetTextAngle(pcbnew.EDA_ANGLE(ra, pcbnew.DEGREES_T))
        if ref.startswith("H"):
            rf.SetVisible(False)
        if ref == "J2":            # bare solder pads for the display cable: no header model
            fp.Models().clear()
        board.Add(fp)
        if ref in SOLID_GND_PADS:
            for pad in fp.Pads():
                if pad.GetNumber() in SOLID_GND_PADS[ref]:
                    pad.SetLocalZoneConnection(pcbnew.ZONE_CONNECTION_FULL)
        for pad in fp.Pads():
            net = pinnet.get((ref, pad.GetNumber()))
            if net:
                pad.SetNet(nets[net])
    return nets


def silkscreen(board):
    F = pcbnew.F_SilkS
    x1, y1, x2, y2 = BAY
    for a, b in (((x1, y1), (x2, y1)), ((x2, y1), (x2, y2)), ((x2, y2), (x1, y2)), ((x1, y2), (x1, y1))):
        add_line(board, a, b, F, 0.15)
    cx = (x1 + x2) / 2
    add_text(board, "LiPo CELL", cx, y1 + 13, 1.6, bold=True)
    add_text(board, "3.7 V, with protection PCB", cx, y1 + 16.2, 0.9)
    add_text(board, "max 32 x 42 x 6 mm", cx, y1 + 18.2, 0.9)
    add_text(board, "(503040 / 603040, 500-800 mAh)", cx, y1 + 20.2, 0.9)
    add_text(board, "double-sided foam tape", cx, y1 + 23.0, 0.9)
    add_text(board, "E-INK GALLERY BOX", cx, y1 + 30.0, 1.2, bold=True)
    add_text(board, "Pico carrier  rev " + D.REV + "  " + D.DATE, cx, y1 + 32.2, 0.8)
    # J2 pin names (pin 1 on the right)
    jx, jy, _ = PLACE["J2"]
    names = ["3V3", "GND", "DIN", "CLK", "CS", "DC", "RST", "BUSY", "PWR"]
    for i, nm in enumerate(names):
        add_text(board, nm, jx - 2.54 * i, jy + 1.6, 0.8, angle=90, justify="right")
    add_text(board, "E-PAPER CABLE (solder from below)", jx - 10.16, jy + 6.4, 0.8)
    # battery connector polarity
    bx, by, _ = PLACE["J4"]
    add_text(board, "+", bx + 1.8, by, 1.0, bold=True)
    add_text(board, "-", bx + 1.8, by + 2.0, 1.0, bold=True)
    add_text(board, "BATT", bx - 3.5, by - 3.4, 0.8)
    sx, sy, _ = PLACE["SW1"]
    add_text(board, "NEXT", sx + 2.25, sy + 6.0, 0.8)
    lx, ly, _ = PLACE["D2"]
    add_text(board, "CHG", lx, ly + 1.8, 0.8)
    add_text(board, "USB >", 52.0, 74.2, 0.8)
    # back side: orientation hint
    add_text(board, "THIS SIDE FACES THE DISPLAY", W / 2, 17.0, 1.0, layer=pcbnew.B_SilkS)
    add_text(board, "TOP OF FRAME", W / 2, 13.5, 1.0, layer=pcbnew.B_SilkS)


def export_geometry(board, path):
    pads = []
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            entry = dict(ref=fp.GetReference(), num=pad.GetNumber(), net=pad.GetNetname(),
                         attr=int(pad.GetAttribute()), layers={})
            for lname, lid in (("F", pcbnew.F_Cu), ("B", pcbnew.B_Cu)):
                if not pad.IsOnLayer(lid):
                    continue
                poly = pad.GetEffectivePolygon(lid, pcbnew.ERROR_INSIDE)
                pts = []
                for oi in range(poly.OutlineCount()):
                    o = poly.Outline(oi)
                    pts.append([(pcbnew.ToMM(o.CPoint(i).x) - OX, pcbnew.ToMM(o.CPoint(i).y) - OY)
                                for i in range(o.PointCount())])
                entry["layers"][lname] = pts
            dr = pad.GetDrillSize()
            if dr.x > 0:
                pos = pad.GetPosition()
                entry["drill"] = [pcbnew.ToMM(pos.x) - OX, pcbnew.ToMM(pos.y) - OY, pcbnew.ToMM(max(dr.x, dr.y))]
            pos = pad.GetPosition()
            entry["pos"] = [pcbnew.ToMM(pos.x) - OX, pcbnew.ToMM(pos.y) - OY]
            pads.append(entry)
    keepouts = []
    zones = [(fp.GetReference(), z) for fp in board.GetFootprints() for z in fp.Zones()]
    zones += [("board", z) for z in board.Zones()]
    for ref, z in zones:
        if not z.GetIsRuleArea():
            continue
        o = z.Outline().Outline(0)
        pts = [(pcbnew.ToMM(o.CPoint(i).x) - OX, pcbnew.ToMM(o.CPoint(i).y) - OY) for i in range(o.PointCount())]
        layers = [l for l, lid in (("F", pcbnew.F_Cu), ("B", pcbnew.B_Cu)) if z.GetLayerSet().Contains(lid)]
        keepouts.append(dict(ref=ref, name=z.GetZoneName(), pts=pts, layers=layers,
                             tracks=bool(z.GetDoNotAllowTracks()), vias=bool(z.GetDoNotAllowVias())))
    courtyards = {}
    for fp in board.GetFootprints():
        bb = fp.GetBoundingBox(False)
        courtyards[fp.GetReference()] = [pcbnew.ToMM(bb.GetLeft()) - OX, pcbnew.ToMM(bb.GetTop()) - OY,
                                         pcbnew.ToMM(bb.GetRight()) - OX, pcbnew.ToMM(bb.GetBottom()) - OY]
    widths = {sch_name(n): POWER_NETS.get(n, TRACK) for n in D.NETS}
    data = dict(board=[W, H], corner=CORNER, clearance=CLEARANCE, edge=EDGE_CLEAR, via=[VIA_D, VIA_DRILL],
                widths=widths, design_names={sch_name(n): n for n in D.NETS}, default_width=TRACK,
                pads=pads, keepouts=keepouts, courtyards=courtyards,
                pico=dict(center=PLACE["U1"][:2]), bay=BAY)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=1)


def gnd_zones(board):
    for layer in (pcbnew.F_Cu, pcbnew.B_Cu):
        z = pcbnew.ZONE(board)
        z.SetLayer(layer)
        z.SetNet(board.FindNet("GND"))
        z.SetZoneName("GND_" + ("F" if layer == pcbnew.F_Cu else "B"))
        z.SetLocalClearance(mm(0.25))
        z.SetMinThickness(mm(0.2))
        z.SetThermalReliefGap(mm(0.3))
        z.SetThermalReliefSpokeWidth(mm(0.35))
        z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
        z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
        z.SetAssignedPriority(0)
        o = z.Outline()
        o.NewOutline()
        for (x, y) in ((0, 0), (W, 0), (W, H), (0, H)):
            o.Append(mm(OX + x), mm(OY + y))
        board.Add(z)


def keepout_rect(board, x1, y1, x2, y2, name, tracks=True, vias=True, pours=True, layers=("F", "B")):
    z = pcbnew.ZONE(board)
    z.SetIsRuleArea(True)
    z.SetZoneName(name)
    ls = pcbnew.LSET()
    for l in layers:
        ls.AddLayer(pcbnew.F_Cu if l == "F" else pcbnew.B_Cu)
    z.SetLayerSet(ls)
    z.SetDoNotAllowTracks(tracks)
    z.SetDoNotAllowVias(vias)
    z.SetDoNotAllowZoneFills(pours)
    z.SetDoNotAllowPads(False)
    z.SetDoNotAllowFootprints(False)
    o = z.Outline()
    o.NewOutline()
    for (x, y) in ((x1, y1), (x2, y1), (x2, y2), (x1, y2)):
        o.Append(mm(OX + x), mm(OY + y))
    board.Add(z)


def stage_place():
    board = pcbnew.CreateEmptyBoard()
    setup_rules(board)
    outline(board)
    nets = place(board)
    silkscreen(board)
    # keep copper away from the metal standoffs around the mounting holes
    for h in ("H1", "H2", "H3", "H4"):
        x, y, _ = PLACE[h]
        keepout_rect(board, x - 3.0, y - 3.0, x + 3.0, y + 3.0, "standoff " + h, pours=True)
    pcbnew.SaveBoard(PCB, board)
    export_geometry(board, os.path.join(BUILD, "geometry.json"))
    print("placed", len(D.PARTS), "parts ->", PCB)


def stage_finish():
    board = pcbnew.LoadBoard(PCB)
    with open(os.path.join(BUILD, "routes.json")) as f:
        routes = json.load(f)
    for t in routes["tracks"]:
        tr = pcbnew.PCB_TRACK(board)
        tr.SetStart(P(*t["a"])); tr.SetEnd(P(*t["b"]))
        tr.SetWidth(mm(t["w"]))
        tr.SetLayer(pcbnew.F_Cu if t["layer"] == "F" else pcbnew.B_Cu)
        tr.SetNet(board.FindNet(t["net"]))
        board.Add(tr)
    for v in routes["vias"]:
        via = pcbnew.PCB_VIA(board)
        via.SetPosition(P(*v["at"]))
        via.SetWidth(mm(VIA_D))
        via.SetDrill(mm(VIA_DRILL))
        via.SetViaType(pcbnew.VIATYPE_THROUGH)
        via.SetNet(board.FindNet(v["net"]))
        board.Add(via)
    gnd_zones(board)
    filler = pcbnew.ZONE_FILLER(board)
    filler.Fill(board.Zones())
    pcbnew.SaveBoard(PCB, board)
    print("routed: %d tracks, %d vias -> %s" % (len(routes["tracks"]), len(routes["vias"]), PCB))


if __name__ == "__main__":
    stage = sys.argv[1] if len(sys.argv) > 1 else "place"
    {"place": stage_place, "finish": stage_finish}[stage]()
