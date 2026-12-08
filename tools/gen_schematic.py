"""Generate pcb/eink-gallery-box.kicad_sch from design.py.

Every pin gets a short wire stub ending in a net label (or a GND / +3V3 power
symbol), so the drawing stays readable and the netlist is exactly design.NETS.
Run with any Python 3; then `kicad-cli sch upgrade` normalises the file.
"""
import math, os, sys, uuid
sys.path.insert(0, os.path.dirname(__file__))
import design as D
from sexp import Sym, dump, find, findall
from symlib import get_symbol, pins as lib_pins

OUT = os.path.join(os.path.dirname(__file__), "..", "pcb", D.PROJECT + ".kicad_sch")
NS = uuid.UUID("6f1c0a52-3e0b-4c1e-9d55-2f3b8f0a9e11")
ROOT = str(uuid.uuid5(NS, "root-sheet"))
STUB = 2.54


def uid(key):
    return str(uuid.uuid5(NS, key))


def S(x):
    return Sym(x)


def r2(v):
    return round(v + 0.0, 4)


def xform(X, Y, R, px, py):
    c, s = math.cos(math.radians(R)), math.sin(math.radians(R))
    return r2(X + px * c - py * s), r2(Y - (px * s + py * c))


def stub_dir(angle, R):
    a = math.radians(angle + R + 180)
    dx, dy = round(math.cos(a)), round(math.sin(a))
    return dx, -dy  # schematic y grows downward


def font(size=1.27, bold=False):
    f = [S("font"), [S("size"), size, size]]
    if bold:
        f.append([S("bold"), S("yes")])
    return f


def effects(justify=None, hide=False, size=1.27, bold=False):
    e = [S("effects"), font(size, bold)]
    if justify:
        e.append([S("justify")] + [S(j) for j in justify.split()])
    return e


def prop(name, value, at, hide=False, justify=None, angle=0):
    p = [S("property"), name, value, [S("at"), at[0], at[1], angle]]
    if hide:
        p.append([S("hide"), S("yes")])
    p.append(effects(justify))
    return p


items = []          # schematic body items
lib_cache = {}      # lib_id -> flattened symbol
pwr_count = [0]
flag_count = [0]


def lib_symbol(lib_id):
    if lib_id not in lib_cache:
        lib, name = lib_id.split(":")
        s = get_symbol(lib, name)
        s[1] = lib_id
        lib_cache[lib_id] = s
    return lib_cache[lib_id]


def add_wire(p1, p2, key):
    items.append([S("wire"), [S("pts"), [S("xy"), p1[0], p1[1]], [S("xy"), p2[0], p2[1]]],
                  [S("stroke"), [S("width"), 0], [S("type"), S("default")]], [S("uuid"), uid("w" + key)]])


def add_label(net, at, d, key):
    angle, just = {(-1, 0): (180, "right bottom"), (1, 0): (0, "left bottom"),
                   (0, -1): (90, "left bottom"), (0, 1): (270, "right bottom")}[d]
    items.append([S("label"), net, [S("at"), at[0], at[1], angle], effects(just), [S("uuid"), uid("l" + key)]])


def field_override(lib_id, rot, name, X, Y):
    """Readable Reference/Value placement for small two/three-pin parts.

    Returns (position, angle, justify) as they should *look* on the sheet; tidy_field()
    converts them to KiCad's stored form, which is relative to the symbol's rotation.
    """
    if name not in ("Reference", "Value"):
        return None
    k = 0 if name == "Reference" else 1
    if lib_id in ("Device:R", "Device:C"):
        if rot % 180 == 0:   # vertical part: text to the right
            return (r2(X + 2.54), r2(Y - 1.27 + 2.54 * k)), 0, "left"
        return (r2(X), r2(Y - 2.54 + 5.08 * k)), 0, None   # horizontal: above / below
    if lib_id in ("Device:LED", "Device:D_Schottky"):
        return (r2(X), r2(Y - 2.54 + 5.08 * k)), 0, None
    if lib_id.startswith("Battery_Management:MCP73831"):   # body is X+-7.62, Y+-5.08
        if k == 0:
            return (r2(X - 7.62), r2(Y - 6.35)), 0, "left"     # above the top-left corner
        return (r2(X + 2.54), r2(Y + 7.62)), 0, "left"         # below, right of the VSS pin
    if lib_id.startswith("Transistor_FET:"):
        if rot == 0:
            return (r2(X + 5.08), r2(Y - 1.27 + 2.54 * k)), 0, "left"
        return (r2(X - 5.08), r2(Y - 1.27 + 2.54 * k)), 0, "right"
    return None


def tidy_field(lib_id, rot, name, X, Y):
    """field_override() in stored form: KiCad turns field text with the symbol (so a
    horizontal resistor needs angle 90 to read horizontally) and mirrors left/right
    justification on symbols turned by 180 degrees."""
    t = field_override(lib_id, rot, name, X, Y)
    if t is None:
        return None
    pos, angle, just = t
    angle = (angle - rot) % 180
    if just and rot % 360 == 180:
        just = {"left": "right", "right": "left"}[just]
    return pos, angle, just


def add_symbol_instance(lib_id, ref, value, at, rot, fields=None, key=None, in_bom=True, on_board=True, dnp=False):
    sym = lib_symbol(lib_id)
    props = {p[1]: p for p in findall(sym, "property")}
    X, Y = at
    inst = [S("symbol"), [S("lib_id"), lib_id], [S("at"), X, Y, rot], [S("unit"), 1],
            [S("exclude_from_sim"), S("no")], [S("in_bom"), S("yes" if in_bom else "no")],
            [S("on_board"), S("yes" if on_board else "no")], [S("dnp"), S("yes" if dnp else "no")],
            [S("uuid"), uid("sym" + (key or ref))]]
    base = {"Reference": ref, "Value": value, "Footprint": "", "Datasheet": "", "Description": ""}
    if props.get("Datasheet"):
        base["Datasheet"] = props["Datasheet"][2]
    if props.get("Description"):
        base["Description"] = props["Description"][2]
    base.update(fields or {})
    for name, val in base.items():
        lp = props.get(name)
        if lp is not None:
            at_l = find(lp, "at")
            px, py = float(at_l[1]), float(at_l[2])
            ang = float(at_l[3]) if len(at_l) > 3 else 0
            hidden = any(isinstance(x, list) and x and x[0] == "hide" for x in lp) or \
                any(isinstance(x, list) and x and x[0] == "effects" and any(isinstance(y, list) and y and y[0] == "hide" for y in x) for x in lp)
        else:
            px, py, ang, hidden = 0, 0, 0, True
        if name not in ("Reference", "Value"):
            hidden = True
        if ref.startswith("#"):
            hidden = name != "Value"
        tx, ty = xform(X, Y, rot, px, py)
        ang = (ang + rot) % 180
        just = None
        tidy = tidy_field(lib_id, rot, name, X, Y)
        if tidy:
            (tx, ty), ang, just = tidy
        inst.append(prop(name, val, (tx, ty), hide=hidden, angle=ang, justify=just))
    seen = set()
    for p in lib_pins(sym):
        if p["number"] in seen:
            continue
        seen.add(p["number"])
        inst.append([S("pin"), p["number"], [S("uuid"), uid("pin" + (key or ref) + p["number"])]])
    inst.append([S("instances"), [S("project"), D.PROJECT,
                 [S("path"), "/" + ROOT, [S("reference"), ref], [S("unit"), 1]]]])
    items.append(inst)


def add_power(net, at, d, key):
    lib_id = D.POWER_SYMBOL[net]
    if net == "GND":
        rot = {(0, 1): 0, (1, 0): 90, (0, -1): 180, (-1, 0): 270}[d]
    else:  # +3V3 style: body points "up" at rot 0
        rot = {(0, -1): 0, (-1, 0): 90, (0, 1): 180, (1, 0): 270}[d]
    pwr_count[0] += 1
    ref = "#PWR%03d" % pwr_count[0]
    value = {p[1]: p[2] for p in findall(lib_symbol(lib_id), "property")}["Value"]
    add_symbol_instance(lib_id, ref, value, at, rot, key="pwr" + key, in_bom=False, on_board=False)


def connect(net, pt, d, key):
    end = (r2(pt[0] + d[0] * STUB), r2(pt[1] + d[1] * STUB))
    add_wire(pt, end, key)
    if net in D.POWER_SYMBOL:
        add_power(net, end, d, key)
    else:
        add_label(net, end, d, key)


def main():
    pinnet = D.pin_net_map()
    nc = set(D.NO_CONNECT)
    used = set()
    for part in D.PARTS:
        ref = part["ref"]
        X, Y, R = part["sch"]
        fields = {"Footprint": part["fp"]}
        if part.get("lcsc"):
            fields["LCSC"] = part["lcsc"]
        if part.get("mpn"):
            fields["MPN"] = part["mpn"]
        if part.get("note"):
            fields["Note"] = part["note"]
        is_mech = part["lib"].startswith("Mechanical:") or ref.startswith("TP")
        add_symbol_instance(part["lib"], ref, part["value"], (X, Y), R, fields,
                            in_bom=not is_mech, dnp=part.get("dnp", False))
        done_points = {}
        for p in lib_pins(lib_symbol(part["lib"])):
            key = (ref, p["number"])
            pt = xform(X, Y, R, p["x"], p["y"])
            net = pinnet.get(key)
            if key in nc:
                assert net is None, key
                items.append([S("no_connect"), [S("at"), pt[0], pt[1]], [S("uuid"), uid("nc" + ref + p["number"])]])
                used.add(key)
                continue
            if net is None:
                raise SystemExit(f"pin {key} ({p['name']}) has no net and is not marked no-connect")
            used.add(key)
            if pt in done_points:  # stacked pins (e.g. Pico GND) share one stub
                assert done_points[pt] == net, (key, net, done_points[pt])
                continue
            done_points[pt] = net
            connect(net, pt, stub_dir(p["angle"], R), ref + "_" + p["number"])
    missing = set(pinnet) - used
    assert not missing, f"nets reference unknown pins: {missing}"

    # power flags
    for i, (net, (x, y)) in enumerate(D.PWR_FLAGS):
        flag_count[0] += 1
        add_symbol_instance("power:PWR_FLAG", "#FLG%02d" % flag_count[0], "PWR_FLAG", (x, y), 0,
                            key="flag" + net, in_bom=False, on_board=False)
        connect(net, (x, y), (0, 1), "flag" + net)

    # block frames + titles + notes
    for i, (x1, y1, x2, y2, title) in enumerate(D.BLOCKS):
        items.append([S("rectangle"), [S("start"), x1, y1], [S("end"), x2, y2],
                      [S("stroke"), [S("width"), 0], [S("type"), S("dash")]], [S("fill"), [S("type"), S("none")]],
                      [S("uuid"), uid("rect%d" % i)]])
        items.append([S("text"), title, [S("exclude_from_sim"), S("no")], [S("at"), x1 + 1.27, y1 + 3.81, 0],
                      effects("left bottom", size=2.0, bold=True), [S("uuid"), uid("rtitle%d" % i)]])
    for i, ((x, y), txt) in enumerate(D.NOTES):
        items.append([S("text"), txt, [S("exclude_from_sim"), S("no")], [S("at"), x, y, 0],
                      effects("left bottom"), [S("uuid"), uid("note%d" % i)]])

    sch = [S("kicad_sch"), [S("version"), 20250114], [S("generator"), "eeschema"], [S("generator_version"), "9.0"],
           [S("uuid"), ROOT], [S("paper"), "A3"],
           [S("title_block"), [S("title"), D.TITLE], [S("date"), D.DATE], [S("rev"), D.REV],
            [S("comment"), 1, "Generated by tools/gen_schematic.py from tools/design.py - edit design.py, not this file"]],
           [S("lib_symbols")] + [lib_cache[k] for k in sorted(lib_cache)]]
    sch += items
    sch.append([S("sheet_instances"), [S("path"), "/", [S("page"), "1"]]])
    sch.append([S("embedded_fonts"), S("no")])
    with open(OUT, "w") as f:
        f.write(dump(sch) + "\n")
    print("wrote", os.path.abspath(OUT), "symbols:", len(D.PARTS), "power symbols:", pwr_count[0])


if __name__ == "__main__":
    main()
