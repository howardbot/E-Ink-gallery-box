"""Wooden "gallery box" frame for the 2.9" e-paper module + Pico carrier board.

Eleven 3 mm plywood layers are stacked and glued (33 mm deep), plus a small
sliding wooden button.  Every feature that has to meet the electronics (USB
opening, button slot, LED window, standoff holes, BOOTSEL hole) is computed
from build/geometry.json, i.e. from the real PCB layout.

Outputs (enclosure/):
  cut-files/<part>.svg / .dxf    one file per part, 1:1 mm, red = cut, blue = engrave
  cut-files/cut-sheet-600x300.svg   all parts nested on one 600 x 300 mm sheet
  template-1to1.pdf              print at 100 % to cut by hand (scroll saw / coping saw)
  enclosure.json                 geometry for the 3D preview
  renders/*.png                  drawings for the README

All coordinates are FRONT VIEW (looking at the picture), x right, y down,
origin = top-left corner of the frame, except the back panel, which is drawn
as seen from behind (its outside face), because that is how you handle it.
"""
import json, math, os
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.patches import Polygon as MplPoly, Circle as MplCircle

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "enclosure")
geo = json.load(open(os.path.join(ROOT, "build", "geometry.json")))

# ---------------------------------------------------------------- parameters
T = 3.0                    # plywood thickness (all layers)
OW, OH = 80.0, 120.0       # outside of the frame
CORNER = 2.0               # outside corner radius
RAIL = 9.0                 # wall width of the spacer rings
WIN_W, WIN_H = 46.0, 84.0  # opening in the front face (shows the mat)
# Waveshare 2.9" e-Paper (V2, SSD1680): picture area 29.06 x 66.90 mm,
# centred across the glass, 3.0 mm from the far end / 9.1 mm from the cable end.
AA_W, AA_H = 29.06, 66.90
MAT_OVERLAP = 0.25         # mat hides this much of the picture edge on each side
MOD_W, MOD_H = 38.0, 89.5  # module circuit board (measure yours!)
MOD_CLEAR = 0.3            # side clearance in the pocket
MOD_SLACK = 2.0            # up/down play so you can align the picture by eye
AA_SHIFT = 3.05            # picture centre sits this far above the module centre (cable end down)
PCB_CLEAR = 2.0            # gap between carrier board and the walls
STANDOFF = 8.0             # M2.5 standoffs between back panel and carrier board
KERF = 0.0                 # your laser's kerf (mm): the mat window, display pocket and button slot then come out at their nominal size

# Keyhole for wall hanging. The screw's head ends up inside the case, between the NEXT
# switch and the battery, so there is only room for a small one (checked below).
KEY_HEAD, KEY_SHANK = 6.5, 3.0   # largest screw head, screw thickness
KEY_TOP = 20.5                   # top end of the slot
KEY_DROP = 4.5                   # how far the frame slides down onto the screw
KEY_GAP = 2.0                    # least distance between the opening and the battery bay
KEY_OUT = 6.0                    # distance from the wall to the screw's head
KEY_HEAD_T = 2.5                 # thickness of the screw's head, at most
REAR_HEADS = 2.5                 # the heads of the back panel's own screws hold it off the wall by up to this

# BOOTSEL button on the Pico, relative to the Pico centre in board coordinates
# (USB pointing +x).  Estimated from KiCad's Pico 3D model; the hole is generous.
BOOTSEL_REL = (13.5, -3.6)

STACK = ["F1", "F2", "MAT", "DISP", "S1", "S2", "S3", "S4", "S5", "S6", "BACK"]
Z0 = {name: i * T for i, name in enumerate(STACK)}
DEPTH = len(STACK) * T
BACK_INNER_Z = Z0["BACK"]
PCB_TOP_Z = BACK_INNER_Z - STANDOFF          # component side of the carrier faces the back
USB_Z = PCB_TOP_Z + 1.0 + 1.3                 # Pico PCB + half the receptacle height
SW_Z = PCB_TOP_Z + 3.5                        # actuator centre of the right-angle switch

# ---------------------------------------------------------------- PCB-derived positions
PCB_W, PCB_H = geo["board"]
OFF = RAIL + PCB_CLEAR                       # PCB corner sits at (OFF, OFF) in back view
assert abs(OW - 2 * OFF - PCB_W) < 1e-6 and abs(OH - 2 * OFF - PCB_H) < 1e-6, "frame and PCB sizes disagree"


def pad(ref, num=None):
    ps = [p for p in geo["pads"] if p["ref"] == ref and (num is None or p["num"] == num)]
    xs = [p["pos"][0] for p in ps]; ys = [p["pos"][1] for p in ps]
    return sum(xs) / len(xs), sum(ys) / len(ys)


def back_xy(x_pcb, y_pcb):
    return OFF + x_pcb, OFF + y_pcb


def front_xy(x_pcb, y_pcb):
    return OW - (OFF + x_pcb), OFF + y_pcb


pico_c = geo["pico"]["center"]
usb_front = front_xy(PCB_W, pico_c[1])                     # USB opening (left wall in front view)
sw1 = (pad("SW1", "1")[0] + pad("SW1", "2")[0]) / 2
sw_front_x = front_xy(sw1, 0)[0]
sw_tip_y = OFF + pad("SW1", "1")[1] - 3.05                 # actuator tip (front view y)
led_back = back_xy(*pad("D2"))
boot_back = back_xy(pico_c[0] + BOOTSEL_REL[0], pico_c[1] + BOOTSEL_REL[1])
holes_back = [back_xy(*pad(h)) for h in ("H1", "H2", "H3", "H4")]

# ---------------------------------------------------------------- geometry helpers


def rect(x1, y1, x2, y2):
    return [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]


def rrect(x1, y1, x2, y2, r, n=6):
    if r <= 0:
        return rect(x1, y1, x2, y2)
    pts = []
    for cx, cy, a0 in ((x2 - r, y1 + r, -90), (x2 - r, y2 - r, 0), (x1 + r, y2 - r, 90), (x1 + r, y1 + r, 180)):
        for k in range(n + 1):
            a = math.radians(a0 + 90 * k / n)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def grow(poly_rect, d):
    (x1, y1), (x2, y2) = poly_rect
    return x1 - d, y1 - d, x2 + d, y2 + d


def circle_poly(cx, cy, r, n=40):
    return [(cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n)) for k in range(n)]


def keyhole_poly(cx, cy, r, half_slot, top, n=36):
    """Round hole with a slot above it, as one closed outline."""
    a0 = math.asin(half_slot / r)              # where the sides of the slot meet the circle
    pts = [(cx - half_slot, top), (cx + half_slot, top)]
    for k in range(n + 1):
        a = a0 + 2 * (math.pi - a0) * k / n
        pts.append((cx + r * math.sin(a), cy - r * math.cos(a)))
    return pts


class Part:
    def __init__(self, name, title, view="front", material="birch plywood 3 mm", color="#d9b98b"):
        self.name, self.title, self.view, self.material, self.color = name, title, view, material, color
        self.outline = rrect(0, 0, OW, OH, CORNER)
        self.cuts = []       # inner polygons
        self.circles = []    # (cx, cy, r)
        self.engrave = []    # (x, y, size, text, anchor)
        self.notch = []      # polygons merged into the outline (edge notches)
        self.z0 = Z0.get(name, 0.0)
        self.w, self.h = OW, OH


def top_mark(part, xs=(OW / 2,)):
    """Label along the top edge. Parts are cut and engraved as seen from the front, so the
    engraved side is the one that faces the front."""
    for x in xs:
        part.engrave.append((x, 5.5, 2.4, "%s  TOP  front side" % part.name, "middle"))


def corner_holes(part, d):
    for (x, y) in ((4.5, 4.5), (OW - 4.5, 4.5), (4.5, OH - 4.5), (OW - 4.5, OH - 4.5)):
        part.circles.append((x, y, d / 2))


# An opening grows by the kerf when it is cut, so fitted openings are drawn half a kerf
# smaller on every side (the cut runs along the line, removing KERF/2 on each side of it).
k2 = KERF / 2
parts = []

# --- F1 / F2: front face (two layers, 6 mm) -----------------------------------
wx1, wy1 = (OW - WIN_W) / 2, (OH - WIN_H) / 2
for name, title, mat, col in (("F1", "Front face (outer)", "nicest 3 mm plywood (e.g. walnut / oak veneer)", "#8a5a33"),
                              ("F2", "Front face (inner)", "birch plywood 3 mm", "#d9b98b")):
    p = Part(name, title, material=mat, color=col)
    p.cuts.append(rrect(wx1, wy1, wx1 + WIN_W, wy1 + WIN_H, 0.8))
    if name == "F2":
        corner_holes(p, 2.0)
        top_mark(p)
    parts.append(p)

# --- MAT: dark mat with the picture opening -------------------------------------
cx, cy = OW / 2, OH / 2
mw, mh = AA_W - 2 * MAT_OVERLAP, AA_H - 2 * MAT_OVERLAP
p = Part("MAT", "Mat (paint or stain black)", color="#1d1d1f")
p.cuts.append(rect(cx - mw / 2 + k2, cy - mh / 2 + k2, cx + mw / 2 - k2, cy + mh / 2 - k2))
corner_holes(p, 2.0)
top_mark(p)
parts.append(p)

# --- DISP: pocket that locates the display module -------------------------------
mod_cy = cy + AA_SHIFT
p = Part("DISP", "Display pocket")
pw, ph = MOD_W + 2 * MOD_CLEAR, MOD_H + 2 * MOD_SLACK
p.cuts.append(rrect(cx - pw / 2 + k2, mod_cy - ph / 2 + k2, cx + pw / 2 - k2, mod_cy + ph / 2 - k2, 0.6))
corner_holes(p, 2.0)
top_mark(p)
p.engrave.append((OW / 2, OH - 4.0, 2.0, "display cable end down", "middle"))
parts.append(p)

# --- S1..S6: spacer rings with the USB opening and the button slot --------------
usb_y = usb_front[1]
for i in range(1, 7):
    name = "S%d" % i
    p = Part(name, "Spacer ring %d" % i)
    p.cuts.append(rrect(RAIL, RAIL, OW - RAIL, OH - RAIL, 1.0))
    corner_holes(p, 2.0)
    z0, z1 = Z0[name], Z0[name] + T
    if z1 > USB_Z - 5.0 and z0 < USB_Z + 5.0:            # USB plug opening in the left wall
        p.notch.append(rect(-1, usb_y - 6.5, RAIL + 0.5, usb_y + 6.5))
    if z0 <= SW_Z <= z1:                                  # slot for the sliding button
        p.notch.append(rect(sw_front_x - 3.25 + k2, -1, sw_front_x + 3.25 - k2, RAIL + 0.5))
        p.has_button = True
        top_mark(p, ((RAIL + sw_front_x) / 2, (OW - RAIL + sw_front_x) / 2))   # one on each piece
    else:
        top_mark(p)
    parts.append(p)

# --- BACK panel (drawn as seen from behind) --------------------------------------
p = Part("BACK", "Back panel (outside face shown)", view="back")
corner_holes(p, 2.9)                                        # wood screws into the stack
for (x, y) in holes_back:
    p.circles.append((x, y, 1.45))                          # M2.5 to the PCB standoffs
p.circles.append((led_back[0], led_back[1], 1.6))           # charge LED window
p.circles.append((boot_back[0], boot_back[1], 2.5))         # BOOTSEL access (toothpick)
kx, hang_y = OW / 2, KEY_TOP + KEY_SHANK / 2                # keyhole: where the screw sits when the frame hangs
ky, key_r = hang_y + KEY_DROP, KEY_HEAD / 2 + 0.25          # round hole the screw's head goes in by
p.keyhole = (KEY_TOP, ky + key_r)
for ref, (x1, y1, x2, y2) in geo["courtyards"].items():
    assert (OFF + x1 > kx + KEY_HEAD / 2 or OFF + x2 < kx - KEY_HEAD / 2 or
            OFF + y1 > p.keyhole[1] or OFF + y2 < hang_y - KEY_HEAD / 2), "a screw in the keyhole would hit " + ref
assert p.keyhole[1] + KEY_GAP <= OFF + geo["bay"][1] + 1e-6, "keyhole too close to the battery"
# The head has to clear the back panel when that stands off the wall on its screw heads, and the
# carrier board when it lies flat on the wall (countersunk screws).
assert REAR_HEADS + T < KEY_OUT and KEY_OUT + KEY_HEAD_T + 1.0 <= T + STANDOFF, "wall screw does not fit behind the board"
p.cuts.append(keyhole_poly(kx, ky, key_r, KEY_SHANK / 2 + 0.2, KEY_TOP))
p.engrave += [(OW / 2, 9.0, 3.2, "E-INK GALLERY BOX", "middle"),
              (led_back[0] - 3.0, led_back[1] + 0.9, 2.0, "CHG", "end"),
              (boot_back[0] - 3.6, boot_back[1] + 0.9, 2.0, "BOOT", "end"),
              (OW - 3.0, usb_y + 0.9, 2.2, "USB >", "end"),
              (OW / 2, OH - 6.0, 2.0, "open: 4 corner screws", "middle"),
              (kx, ky + 7.5, 2.0, "wall hook, 3 mm screw", "middle")]
parts.append(p)

# --- BUTTON: T-shaped wooden button that slides in S5's slot ---------------------
bx = sw_front_x
stem_w, head_w, barb_w = 6.0, 14.0, 9.0
head_top, head_bot = -4.2, -1.2
barb_top, tip = RAIL + 0.6, sw_tip_y - 0.4
btn = [(bx - head_w / 2, head_top + 1.2), (bx - head_w / 2 + 1.2, head_top), (bx + head_w / 2 - 1.2, head_top),
       (bx + head_w / 2, head_top + 1.2), (bx + head_w / 2, head_bot), (bx + stem_w / 2, head_bot),
       (bx + stem_w / 2, barb_top), (bx + barb_w / 2, barb_top), (bx + barb_w / 2, tip),
       (bx - barb_w / 2, tip), (bx - barb_w / 2, barb_top), (bx - stem_w / 2, barb_top),
       (bx - stem_w / 2, head_bot), (bx - head_w / 2, head_bot)]
p = Part("BUTTON", "Sliding button (sand both faces until it slides freely)")
p.outline = btn
p.z0 = Z0["S5"]
p.w, p.h = head_w, tip - head_top
parts.append(p)

# Notches that cut through a rail open into the cavity, so the ring's inner hole
# and the notch merge; describe them as one closed cut path per part.
def cut_paths(p):
    """Return list of closed polygons to cut (outer path first) for this part."""
    if not p.notch:
        return [p.outline] + p.cuts
    # Ring with notches: the outer boundary runs into the cavity through each notch,
    # so the whole part is a single closed path.
    x1, y1, x2, y2 = RAIL, RAIL, OW - RAIL, OH - RAIL
    r = CORNER
    full = rrect(0, 0, OW, OH, r, 6)
    TR, BR, BL, TL = full[0:7], full[7:14], full[14:21], full[21:28]
    inner = rrect(x1, y1, x2, y2, 1.0, 4)
    iTR, iBR, iBL, iTL = inner[0:5], inner[5:10], inner[10:15], inner[15:20]
    top = [n for n in p.notch if n[0][1] < 0]
    left = [n for n in p.notch if n[0][0] < 0]
    if top and not left:
        (a, _), (b, _) = top[0][0], top[0][1]
        path = [(b, 0)] + TR + BR + BL + TL + [(a, 0), (a, y1), ] + list(reversed(iTL)) + list(reversed(iBL)) + \
            list(reversed(iBR)) + list(reversed(iTR)) + [(b, y1)]
        return [path]
    if left and not top:
        c, d = left[0][0][1], left[0][2][1]
        path = [(0, c)] + TL + TR + BR + BL + [(0, d), (x1, d)] + list(reversed(iBL)) + list(reversed(iBR)) + \
            list(reversed(iTR)) + list(reversed(iTL)) + [(x1, c)]
        return [path]
    # both: top slot and left opening split the ring into one C-shaped path
    (a, _), (b, _) = top[0][0], top[0][1]
    c, d = left[0][0][1], left[0][2][1]
    path = [(b, 0)] + TR + BR + BL + [(0, d), (x1, d)] + list(reversed(iBL)) + list(reversed(iBR)) + \
        list(reversed(iTR)) + [(b, y1)]
    path2 = [(a, y1)] + list(reversed(iTL)) + [(x1, c), (0, c)] + TL + [(a, 0)]
    return [path, path2]


def fix_cut_paths():
    for p in parts:
        p.paths = cut_paths(p)


fix_cut_paths()

# ---------------------------------------------------------------- writers


def svg_doc(w, h, body, ox=0, oy=0):
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<svg xmlns="http://www.w3.org/2000/svg" width="%.2fmm" height="%.2fmm" viewBox="%.3f %.3f %.3f %.3f">\n%s</svg>\n'
            % (w, h, ox, oy, w, h, body))


def part_svg_body(p, dx=0.0, dy=0.0, label=True):
    s = []
    for poly in p.paths:
        d = "M " + " L ".join("%.3f %.3f" % (x + dx, y + dy) for x, y in poly) + " Z"
        s.append('<path d="%s" fill="none" stroke="#ff0000" stroke-width="0.1"/>' % d)
    for (x, y, r) in p.circles:
        s.append('<circle cx="%.3f" cy="%.3f" r="%.3f" fill="none" stroke="#ff0000" stroke-width="0.1"/>' % (x + dx, y + dy, r))
    for (x, y, size, txt, anchor) in p.engrave:
        s.append('<text x="%.2f" y="%.2f" font-family="Helvetica, Arial, sans-serif" font-size="%.2f" text-anchor="%s" '
                 'fill="none" stroke="#0000ff" stroke-width="0.1">%s</text>' % (x + dx, y + dy, size, anchor, txt))
    return "\n".join(s) + "\n"


def bbox(p):
    xs = [x for poly in p.paths for x, _ in poly]; ys = [y for poly in p.paths for _, y in poly]
    return min(xs), min(ys), max(xs), max(ys)


def write_dxf(p, path):
    out = ["0", "SECTION", "2", "HEADER", "9", "$INSUNITS", "70", "4", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    for poly in p.paths:
        for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
            out += ["0", "LINE", "8", "CUT", "10", "%.4f" % x1, "20", "%.4f" % -y1, "30", "0",
                    "11", "%.4f" % x2, "21", "%.4f" % -y2, "31", "0"]
    for (x, y, r) in p.circles:
        out += ["0", "CIRCLE", "8", "CUT", "10", "%.4f" % x, "20", "%.4f" % -y, "30", "0", "40", "%.4f" % r]
    for (x, y, size, txt, anchor) in p.engrave:
        just = {"start": 0, "middle": 1, "end": 2}[anchor]
        out += ["0", "TEXT", "8", "ENGRAVE", "10", "%.4f" % x, "20", "%.4f" % -y, "30", "0", "40", "%.3f" % size,
                "1", txt, "72", str(just), "11", "%.4f" % x, "21", "%.4f" % -y, "31", "0"]
    out += ["0", "ENDSEC", "0", "EOF"]
    open(path, "w").write("\n".join(out) + "\n")


def write_cut_files():
    d = os.path.join(OUT, "cut-files")
    os.makedirs(d, exist_ok=True)
    for i, p in enumerate(parts):
        x1, y1, x2, y2 = bbox(p)
        m = 2.0
        fn = "%02d_%s" % (i + 1, p.name)
        open(os.path.join(d, fn + ".svg"), "w").write(
            svg_doc(x2 - x1 + 2 * m, y2 - y1 + 2 * m, part_svg_body(p, -x1 + m, -y1 + m)))
        write_dxf(p, os.path.join(d, fn + ".dxf"))
    # one nested sheet, 600 x 300 mm, 5 mm gaps
    body, x, y, col = [], 5.0, 5.0, 0
    for p in parts:
        if p.name == "BUTTON":
            continue
        body.append(part_svg_body(p, x, y))
        body.append('<text x="%.1f" y="%.1f" font-size="3" fill="#888">%s</text>' % (x, y + OH + 4, p.name))
        x += OW + 5
        if x + OW > 600:
            x, y = 5.0, y + OH + 12
    bt = [p for p in parts if p.name == "BUTTON"][0]
    bx1, by1, _, _ = bbox(bt)
    body.append(part_svg_body(bt, x - bx1, y - by1))
    open(os.path.join(d, "cut-sheet-600x300.svg"), "w").write(svg_doc(600, 300, "\n".join(body)))


def write_pdf_template():
    path = os.path.join(OUT, "template-1to1.pdf")
    A4W, A4H = 210.0, 297.0
    pages = [parts[i:i + 4] for i in range(0, len(parts), 4)]
    with PdfPages(path) as pdf:
        for pi, group in enumerate(pages):
            fig = plt.figure(figsize=(A4W / 25.4, A4H / 25.4))
            ax = fig.add_axes([0, 0, 1, 1])
            ax.set_xlim(0, A4W); ax.set_ylim(A4H, 0); ax.axis("off")
            slots = [(15, 25), (110, 25), (15, 160), (110, 160)]
            for p, (sx, sy) in zip(group, slots):
                x1, y1, _, _ = bbox(p)
                dx, dy = sx - x1, sy - y1
                for poly in p.paths:
                    ax.add_patch(MplPoly([(x + dx, y + dy) for x, y in poly], closed=True, fill=False, lw=0.6, ec="k"))
                for (x, y, r) in p.circles:
                    ax.add_patch(MplCircle((x + dx, y + dy), r, fill=False, lw=0.6, ec="k"))
                    ax.plot([x + dx - 0.8, x + dx + 0.8], [y + dy, y + dy], lw=0.3, c="k")
                    ax.plot([x + dx, x + dx], [y + dy - 0.8, y + dy + 0.8], lw=0.3, c="k")
                for (x, y, size, txt, anchor) in p.engrave:
                    ax.text(x + dx, y + dy, txt, fontsize=size * 2.2, ha={"start": "left", "middle": "center", "end": "right"}[anchor],
                            va="baseline", color="#3355cc")
                ax.text(sx, sy - 4, "%s - %s" % (p.name, p.title), fontsize=7, weight="bold")
                ax.text(sx, sy - 1.5, p.material + ("  (seen from behind)" if p.view == "back" else ""), fontsize=5.5, color="#555")
            ax.plot([15, 65], [287, 287], c="k", lw=1.2)
            for xx in (15, 65):
                ax.plot([xx, xx], [285, 289], c="k", lw=1.2)
            ax.text(70, 288.2, "50 mm - check this with a ruler; print at 100 % (no 'fit to page')", fontsize=7)
            ax.text(15, 12, "E-Ink Gallery Box - 1:1 cutting template, page %d of %d" % (pi + 1, len(pages)), fontsize=9, weight="bold")
            pdf.savefig(fig)
            plt.close(fig)


def write_json():
    data = dict(outer=[OW, OH, DEPTH], thickness=T, parts=[])
    from matplotlib.path import Path as MPath
    for p in parts:
        flip = (lambda poly: [(OW - x, y) for x, y in poly][::-1]) if p.view == "back" else (lambda poly: poly)
        circles = [flip(circle_poly(x, y, r, 28)) for (x, y, r) in p.circles]
        if p.notch:      # each closed path is its own piece; corner holes go to the piece around them
            shapes = [dict(outer=flip(path), holes=[]) for path in p.paths]
            for c in circles:
                cx_, cy_ = sum(q[0] for q in c) / len(c), sum(q[1] for q in c) / len(c)
                for sh in shapes:
                    if MPath(sh["outer"]).contains_point((cx_, cy_)):
                        sh["holes"].append(c)
                        break
        else:
            shapes = [dict(outer=flip(p.paths[0]), holes=[flip(q) for q in p.paths[1:]] + circles)]
        rnd = lambda poly: [[round(x, 3), round(y, 3)] for x, y in poly]
        data["parts"].append(dict(name=p.name, title=p.title, material=p.material, color=p.color, z0=p.z0, t=T,
                                  shapes=[dict(outer=rnd(sh["outer"]), holes=[rnd(h) for h in sh["holes"]]) for sh in shapes]))
    # electronics for the preview (front-view coordinates)
    data["pcb"] = dict(x=RAIL + PCB_CLEAR, y=RAIL + PCB_CLEAR, w=PCB_W, h=PCB_H, z=PCB_TOP_Z - 1.6, t=1.6)
    data["module"] = dict(cx=OW / 2, cy=mod_cy, w=MOD_W, h=MOD_H, z=Z0["DISP"], t=2.8,
                          aa=[OW / 2 - AA_W / 2, OH / 2 - AA_H / 2, AA_W, AA_H])
    data["usb"] = [usb_front[0], usb_front[1], USB_Z]
    data["button_z"] = SW_Z
    open(os.path.join(OUT, "enclosure.json"), "w").write(json.dumps(data))


def write_drawings():
    d = os.path.join(OUT, "renders")
    os.makedirs(d, exist_ok=True)
    # all parts overview
    fig, axs = plt.subplots(2, 6, figsize=(18, 8.4))
    for ax, p in zip(axs.ravel(), parts):
        for poly in p.paths:
            ax.add_patch(MplPoly(poly, closed=True, fc=p.color, ec="k", lw=0.6, alpha=0.9))
        for (x, y, r) in p.circles:
            ax.add_patch(MplCircle((x, y), r, fc="w", ec="k", lw=0.5))
        if not p.notch:
            for poly in p.cuts:
                ax.add_patch(MplPoly(poly, closed=True, fc="w", ec="k", lw=0.6))
        for (x, y, size, txt, anchor) in p.engrave:
            ax.text(x, y, txt, fontsize=4.5, ha={"start": "left", "middle": "center", "end": "right"}[anchor], color="#2244aa")
        x1, y1, x2, y2 = bbox(p)
        ax.set_xlim(min(-6, x1 - 3), max(OW + 6, x2 + 3)); ax.set_ylim(max(OH + 6, y2 + 3), min(-8, y1 - 3))
        ax.set_aspect("equal"); ax.set_xticks([]); ax.set_yticks([])
        ax.set_title("%s\n%s" % (p.name, p.title), fontsize=8)
    plt.tight_layout()
    plt.savefig(os.path.join(d, "parts.png"), dpi=110)
    plt.close(fig)
    # side cross-section of the stack (cut through the centre line, x = OW/2)
    fig, ax = plt.subplots(figsize=(6.5, 7.5))
    for p in parts:
        if p.name == "BUTTON":
            continue
        z0 = p.z0
        # material present along x = centre line, as y-intervals
        if p.name in ("F1", "F2"):
            iv = [(0, wy1), (wy1 + WIN_H, OH)]
        elif p.name == "MAT":
            iv = [(0, cy - mh / 2), (cy + mh / 2, OH)]
        elif p.name == "DISP":
            iv = [(0, mod_cy - ph / 2), (mod_cy + ph / 2, OH)]
        elif p.name == "BACK":
            iv = [(0, p.keyhole[0]), (p.keyhole[1], OH)]
        else:
            iv = [(0, RAIL), (OH - RAIL, OH)] if not getattr(p, "has_button", False) else [(OH - RAIL, OH)]
        for a, b in iv:
            ax.add_patch(plt.Rectangle((z0, a), T, b - a, fc=p.color, ec="k", lw=0.5))
        ax.text(z0 + T / 2, -2.5, p.name, rotation=90, fontsize=6.5, ha="center", va="bottom")
    # display module, PCB, battery, Pico
    ax.add_patch(plt.Rectangle((Z0["DISP"] + 0.1, mod_cy - MOD_H / 2), 2.7, MOD_H, fc="#cfd3d6", ec="k", lw=0.5))
    ax.add_patch(plt.Rectangle((Z0["DISP"] + 2.8, mod_cy - MOD_H / 2 + 6), 4.5, MOD_H - 12, fc="none", ec="#999", lw=0.5, ls="--"))
    ax.add_patch(plt.Rectangle((PCB_TOP_Z - 1.6, OFF), 1.6, PCB_H, fc="#2f6b3a", ec="k", lw=0.5))
    ax.add_patch(plt.Rectangle((PCB_TOP_Z, OFF + 21), 6.0, 42, fc="#5a7fa8", ec="k", lw=0.5, alpha=0.8))
    ax.add_patch(plt.Rectangle((PCB_TOP_Z, OFF + pico_c[1] - 10.5), 1.0, 21, fc="#2a9d4b", ec="k", lw=0.5))
    ax.add_patch(plt.Rectangle((PCB_TOP_Z, OFF + 0.0), 3.5, 7.5, fc="#444", ec="k", lw=0.5))
    ax.text(Z0["DISP"] + 1.4, OH / 2, "e-paper module", rotation=90, fontsize=7, ha="center", va="center")
    ax.text(PCB_TOP_Z - 0.8, OH / 2 + 22, "carrier PCB", rotation=90, fontsize=7, ha="center", va="center", color="w")
    ax.text(PCB_TOP_Z + 3.0, OFF + 42, "LiPo", rotation=90, fontsize=7, ha="center", va="center", color="w")
    ax.text(PCB_TOP_Z + 4.5, OFF + pico_c[1], "Pico", rotation=90, fontsize=7, ha="center", va="center")
    ax.text(PCB_TOP_Z + 4.6, OFF + 3.5, "NEXT\nswitch", fontsize=6, va="center")
    ax.annotate("front (picture)", (0, OH + 4), fontsize=8)
    ax.annotate("back panel", (Z0["BACK"] - 4, OH + 4), fontsize=8)
    ax.set_xlim(-3, DEPTH + 3); ax.set_ylim(OH + 8, -12)
    ax.set_aspect("equal"); ax.set_xlabel("depth (mm)"); ax.set_ylabel("height (mm)")
    ax.set_title("Cross-section through the centre (front on the left)", fontsize=9)
    plt.tight_layout()
    plt.savefig(os.path.join(d, "cross-section.png"), dpi=130)
    plt.close(fig)


if __name__ == "__main__":
    write_cut_files()
    write_pdf_template()
    write_json()
    write_drawings()
    print("frame %.0f x %.0f x %.0f mm, %d parts" % (OW, OH, DEPTH, len(parts)))
    print("USB opening centre (front view): x=%.1f y=%.1f z=%.1f" % (usb_front[0], usb_front[1], USB_Z))
    print("button x=%.1f, actuator tip y=%.2f, z=%.1f (layer %s)" %
          (sw_front_x, sw_tip_y, SW_Z, [p.name for p in parts if getattr(p, "has_button", False)]))
    print("back panel: LED", tuple(round(v, 1) for v in led_back), "BOOTSEL", tuple(round(v, 1) for v in boot_back),
          "standoffs", [tuple(round(v, 1) for v in h) for h in holes_back])
