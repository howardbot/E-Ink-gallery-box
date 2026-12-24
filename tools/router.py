"""Small two-layer grid router for the carrier board.

Reads build/geometry.json (pads, keep-outs, outline from gen_pcb.py place) and
writes build/routes.json (tracks + vias) for gen_pcb.py finish.

Method: A* on a 0.127 mm grid (2.54 mm pin rows land on grid), 8-way moves,
vias as layer changes.  Clearance is exact: every copper object is rasterised
as a distance field, and a cell is blocked for a net when it lies closer than
(half track width + clearance + margin) to copper of any other net.  Nets are
routed one by one; a net that fails is moved to the front and everything is
re-routed.  GND is left to the copper pours, with a stitching via next to
every surface-mount GND pad.
"""
import heapq, json, math, os, sys, time
import numpy as np
from matplotlib.path import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
G = 0.127                      # grid pitch (mm)
MARGIN = 0.06                  # extra clearance to cover diagonal steps between cell centres
VIA_COST = 35.0                # in grid steps (~4.4 mm of track)
TURN_COST = 0.35
FREE, MULTI = -1, -2

geo = json.load(open(os.path.join(ROOT, "build", "geometry.json")))
W, H = geo["board"]
CLR = geo["clearance"]
EDGE = geo["edge"]
VIA_D, VIA_DRILL = geo["via"]
NX, NY = int(round(W / G)) + 1, int(round(H / G)) + 1
XS = np.arange(NX) * G
YS = np.arange(NY) * G
LAYERS = ("F", "B")

net_names = sorted({p["net"] for p in geo["pads"] if p["net"]})
NET_ID = {n: i for i, n in enumerate(net_names)}
widths = {n: geo["widths"].get(n, geo["default_width"]) for n in net_names}
SCH = {d: s for s, d in geo["design_names"].items()}        # design name -> schematic net name
GND = SCH["GND"]
CLASSES = sorted(set(widths.values()) | {0.4})               # track widths in use
# occupancy arrays: [class][layer] -> int32 grid holding owning net id (FREE / MULTI)
occ = {w: [np.full((NY, NX), FREE, np.int32) for _ in LAYERS] for w in CLASSES}
occ_via = [np.full((NY, NX), FREE, np.int32) for _ in LAYERS]
# No via may sit in or right next to a surface-mount pad, not even one of the same net: the open
# hole would drain the solder away from the joint. The gap is from pad copper to the via's centre;
# it leaves 0.1 mm of solder mask between the pad and the via's ring.
VIA_PAD_GAP = VIA_D / 2 + 0.1
via_ban = np.zeros((NY, NX), bool)


def expand_of(w):
    return w / 2 + CLR + MARGIN


VIA_EXPAND = VIA_D / 2 + CLR + MARGIN


def window(x1, y1, x2, y2, e):
    i1 = max(int(math.floor((x1 - e) / G)), 0)
    i2 = min(int(math.ceil((x2 + e) / G)), NX - 1)
    j1 = max(int(math.floor((y1 - e) / G)), 0)
    j2 = min(int(math.ceil((y2 + e) / G)), NY - 1)
    return i1, i2, j1, j2


def seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    if L2 == 0:
        return np.hypot(px - ax, py - ay)
    t = np.clip(((px - ax) * dx + (py - ay) * dy) / L2, 0, 1)
    return np.hypot(px - (ax + t * dx), py - (ay + t * dy))


def poly_mask(pts, e, i1, i2, j1, j2):
    gx, gy = np.meshgrid(XS[i1:i2 + 1], YS[j1:j2 + 1])
    P = np.array(pts)
    inside = Path(P).contains_points(np.c_[gx.ravel(), gy.ravel()]).reshape(gx.shape)
    d = np.full(gx.shape, np.inf)
    for k in range(len(P)):
        a, b = P[k], P[(k + 1) % len(P)]
        d = np.minimum(d, seg_dist(gx, gy, a[0], a[1], b[0], b[1]))
    return inside | (d < e)


def mark(arr, mask, i1, j1, nid):
    sub = arr[j1:j1 + mask.shape[0], i1:i1 + mask.shape[1]]
    cur = sub[mask]
    new = np.where(cur == FREE, nid, np.where(cur == nid, nid, MULTI))
    sub[mask] = new


def add_polygon(pts, layer_idx, nid, tracks=True, vias=True):
    xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
    if tracks:
        for w in CLASSES:
            e = expand_of(w)
            i1, i2, j1, j2 = window(min(xs), min(ys), max(xs), max(ys), e)
            mark(occ[w][layer_idx], poly_mask(pts, e, i1, i2, j1, j2), i1, j1, nid)
    if vias:
        i1, i2, j1, j2 = window(min(xs), min(ys), max(xs), max(ys), VIA_EXPAND)
        mark(occ_via[layer_idx], poly_mask(pts, VIA_EXPAND, i1, i2, j1, j2), i1, j1, nid)


def add_circle(cx, cy, r, layer_idx, nid, extra=0.0):
    for w in CLASSES:
        e = expand_of(w) + r + extra
        i1, i2, j1, j2 = window(cx, cy, cx, cy, e)
        gx, gy = np.meshgrid(XS[i1:i2 + 1], YS[j1:j2 + 1])
        mark(occ[w][layer_idx], np.hypot(gx - cx, gy - cy) < e, i1, j1, nid)
    e = VIA_EXPAND + r + extra
    i1, i2, j1, j2 = window(cx, cy, cx, cy, e)
    gx, gy = np.meshgrid(XS[i1:i2 + 1], YS[j1:j2 + 1])
    mark(occ_via[layer_idx], np.hypot(gx - cx, gy - cy) < e, i1, j1, nid)


def add_segment(a, b, width, layer_idx, nid):
    for w in CLASSES:
        e = expand_of(w) + width / 2
        i1, i2, j1, j2 = window(min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]), e)
        gx, gy = np.meshgrid(XS[i1:i2 + 1], YS[j1:j2 + 1])
        mark(occ[w][layer_idx], seg_dist(gx, gy, a[0], a[1], b[0], b[1]) < e, i1, j1, nid)
    e = VIA_EXPAND + width / 2
    i1, i2, j1, j2 = window(min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]), e)
    gx, gy = np.meshgrid(XS[i1:i2 + 1], YS[j1:j2 + 1])
    mark(occ_via[layer_idx], seg_dist(gx, gy, a[0], a[1], b[0], b[1]) < e, i1, j1, nid)


def block_all(mask_fn, layers=(0, 1), tracks=True, vias=True):
    gx, gy = np.meshgrid(XS, YS)
    for li in layers:
        if tracks:
            for w in CLASSES:
                m = mask_fn(gx, gy, expand_of(w) - CLR - MARGIN + EDGE)
                occ[w][li][m] = MULTI
        if vias:
            m = mask_fn(gx, gy, VIA_D / 2 + EDGE)
            occ_via[li][m] = MULTI


# ---------------------------------------------------------------------------
def build_static():
    # board edge band
    block_all(lambda gx, gy, e: (gx < e) | (gy < e) | (gx > W - e) | (gy > H - e))
    for p in geo["pads"]:
        nid = NET_ID.get(p["net"], MULTI)
        for lname, polys in p["layers"].items():
            li = LAYERS.index(lname)
            for poly in polys:
                add_polygon(poly, li, nid)
                if "drill" not in p:
                    xs = [q[0] for q in poly]; ys = [q[1] for q in poly]
                    i1, i2, j1, j2 = window(min(xs), min(ys), max(xs), max(ys), VIA_PAD_GAP + G)
                    via_ban[j1:j2 + 1, i1:i2 + 1] |= poly_mask(poly, VIA_PAD_GAP + 0.01, i1, i2, j1, j2)
        if "drill" in p:
            x, y, d = p["drill"]
            for li in (0, 1):   # hole-to-copper clearance (NPTH has no ring)
                add_circle(x, y, d / 2, li, nid if p["layers"] else MULTI, extra=0.05)
    for k in geo["keepouts"]:
        for lname in k["layers"]:
            li = LAYERS.index(lname)
            add_polygon(k["pts"], li, MULTI, tracks=k["tracks"], vias=k["vias"])
            if k["vias"] and not k["tracks"]:
                pass
    # Pico body: no top-layer tracks and no vias under a flat-soldered module
    cx, cy = geo["pico"]["center"]
    body = [(cx - 25.5, cy - 10.5), (cx + 25.5, cy - 10.5), (cx + 25.5, cy + 10.5), (cx - 25.5, cy + 10.5)]
    add_polygon(body, 0, MULTI, tracks=True, vias=True)
    add_polygon(body, 1, MULTI, tracks=False, vias=True)


def free_masks(nid, w):
    f = [(occ[w][li] == FREE) | (occ[w][li] == nid) for li in (0, 1)]
    v = ((occ_via[0] == FREE) | (occ_via[0] == nid)) & ((occ_via[1] == FREE) | (occ_via[1] == nid)) & ~via_ban
    return f, v


def pad_cells(p, layer_idx):
    """Grid cells whose centre lies inside the pad copper on that layer."""
    cells = []
    for poly in p["layers"].get(LAYERS[layer_idx], []):
        xs = [q[0] for q in poly]; ys = [q[1] for q in poly]
        i1, i2, j1, j2 = window(min(xs), min(ys), max(xs), max(ys), 0)
        gx, gy = np.meshgrid(XS[i1:i2 + 1], YS[j1:j2 + 1])
        m = Path(np.array(poly)).contains_points(np.c_[gx.ravel(), gy.ravel()]).reshape(gx.shape)
        jj, ii = np.nonzero(m)
        cells += [(i1 + i, j1 + j) for j, i in zip(jj, ii)]
    return cells


DIRS = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)]


def astar(sources, targets, free, vfree, goal_xy, layer_bias=True, max_expand=2_500_000):
    """sources/targets: sets of (i, j, l). Returns list of (i, j, l) from source to target."""
    N = NX * NY
    gcost = np.full(2 * N, np.inf, np.float64)   # float64: compared against Python floats popped from the heap
    parent = np.full(2 * N, -1, np.int64)
    pdir = np.full(2 * N, -1, np.int8)
    tset = {(l * N + j * NX + i) for (i, j, l) in targets}
    gx, gy = goal_xy
    heap = []
    for (i, j, l) in sources:
        s = l * N + j * NX + i
        if gcost[s] > 0:
            gcost[s] = 0
            h = math.hypot(i * G - gx, j * G - gy) / G
            heapq.heappush(heap, (h, 0.0, s))
    fl = [free[0].ravel(), free[1].ravel()]
    vf = vfree.ravel()
    exp = 0
    while heap:
        f, gc, s = heapq.heappop(heap)
        if gc > gcost[s]:
            continue
        if s in tset:
            path = []
            while s != -1:
                l, r = divmod(s, N)
                j, i = divmod(r, NX)
                path.append((i, j, l))
                s = parent[s]
            return path[::-1]
        exp += 1
        if exp > max_expand:
            return None
        l, r = divmod(s, N)
        j, i = divmod(r, NX)
        d0 = pdir[s]
        for k, (di, dj) in enumerate(DIRS):
            ni, nj = i + di, j + dj
            if ni < 0 or nj < 0 or ni >= NX or nj >= NY:
                continue
            nr = nj * NX + ni
            if not fl[l][nr]:
                continue
            step = 1.4142 if (di and dj) else 1.0
            if layer_bias:   # top layer prefers horizontal, bottom prefers vertical
                if l == 0 and dj and not di:
                    step *= 1.15
                if l == 1 and di and not dj:
                    step *= 1.15
            if d0 >= 0 and d0 != k:
                turn = min((k - d0) % 8, (d0 - k) % 8)
                step += TURN_COST * turn
            ns = l * N + nr
            ng = gc + step
            if ng < gcost[ns]:
                gcost[ns] = ng
                parent[ns] = s
                pdir[ns] = k
                h = math.hypot(ni * G - gx, nj * G - gy) / G
                heapq.heappush(heap, (ng + h, ng, ns))
        # via
        if vf[r]:
            nl = 1 - l
            ns = nl * N + r
            if fl[nl][r]:
                ng = gc + VIA_COST
                if ng < gcost[ns]:
                    gcost[ns] = ng
                    parent[ns] = s
                    pdir[ns] = -1
                    h = math.hypot(i * G - gx, j * G - gy) / G
                    heapq.heappush(heap, (ng + h, ng, ns))
    return None


def path_to_geometry(path, net, width):
    """Merge grid path into straight segments and vias."""
    tracks, vias = [], []
    if not path:
        return tracks, vias
    def xy(c):
        return (round(c[0] * G, 4), round(c[1] * G, 4))
    run = [path[0]]
    for c in path[1:]:
        prev = run[-1]
        if c[2] != prev[2]:
            # layer change at same cell -> via
            if len(run) > 1:
                tracks += merge_run(run, net, width)
            vias.append(dict(at=xy(c), net=net))
            run = [c]
        else:
            run.append(c)
    if len(run) > 1:
        tracks += merge_run(run, net, width)
    return tracks, vias


def merge_run(run, net, width):
    out = []
    layer = LAYERS[run[0][2]]
    start = run[0]
    prevd = None
    for a, b in zip(run, run[1:]):
        d = (b[0] - a[0], b[1] - a[1])
        if prevd is not None and d != prevd:
            out.append(dict(a=(round(start[0] * G, 4), round(start[1] * G, 4)), b=(round(a[0] * G, 4), round(a[1] * G, 4)),
                            w=width, layer=layer, net=net))
            start = a
        prevd = d
    end = run[-1]
    out.append(dict(a=(round(start[0] * G, 4), round(start[1] * G, 4)), b=(round(end[0] * G, 4), round(end[1] * G, 4)),
                    w=width, layer=layer, net=net))
    return out


def commit(tracks, vias, nid):
    for t in tracks:
        add_segment(t["a"], t["b"], t["w"], LAYERS.index(t["layer"]), nid)
    for v in vias:
        for li in (0, 1):
            add_circle(v["at"][0], v["at"][1], VIA_D / 2, li, nid)


def route_net(net, log):
    nid = NET_ID[net]
    w = widths[net]
    pads = [p for p in geo["pads"] if p["net"] == net and p["layers"]]
    # merge pads of the same pin (e.g. Pico castellation + through hole) into one terminal
    terms = {}
    for p in pads:
        terms.setdefault((p["ref"], p["num"]), []).append(p)
    terms = list(terms.values())
    free, vfree = free_masks(nid, w)
    def cells_of(term):
        s = set()
        for p in term:
            for li, ln in enumerate(LAYERS):
                if ln in p["layers"]:
                    s |= {(i, j, li) for (i, j) in pad_cells(p, li)}
        return s
    tree = cells_of(terms[0])
    remaining = terms[1:]
    tracks, vias = [], []
    while remaining:
        # nearest remaining terminal to the tree
        tc = np.array([(c[0] * G, c[1] * G) for c in tree])
        best = None
        for t in remaining:
            px, py = t[0]["pos"]
            d = np.min(np.hypot(tc[:, 0] - px, tc[:, 1] - py))
            if best is None or d < best[0]:
                best = (d, t)
        _, term = best
        targets = cells_of(term)
        targets = {c for c in targets if (free[c[2]][c[1], c[0]])}
        src = {c for c in tree if free[c[2]][c[1], c[0]]}
        if not targets or not src:
            log.append(f"{net}: terminal {term[0]['ref']}.{term[0]['num']} has no free cell")
            return None
        path = astar(src, targets, free, vfree, term[0]["pos"])
        if path is None:
            log.append(f"{net}: no path to {term[0]['ref']}.{term[0]['num']}")
            return None
        t2, v2 = path_to_geometry(path, net, w)
        tracks += t2; vias += v2
        tree |= set(path) | cells_of(term)
        remaining.remove(term)
    return tracks, vias


def gnd_stitch(log):
    """Short track + via from every surface-mount-only GND pad to the bottom pour.

    The via must sit in open copper (nothing else within 0.6 mm on either layer)
    so both pours surround it; a GND through-hole pad nearby is accepted too.
    """
    nid = NET_ID[GND]
    tracks, vias = [], []
    tht_pins = {(p["ref"], p["num"]) for p in geo["pads"] if "B" in p["layers"]}
    tht_gnd = [p for p in geo["pads"] if p["net"] == GND and "B" in p["layers"]]
    rr = int(math.ceil(0.6 / G))
    for p in geo["pads"]:
        if p["net"] != GND or not p["layers"] or "B" in p["layers"] or (p["ref"], p["num"]) in tht_pins:
            continue
        free, vfree = free_masks(nid, 0.4)
        cells = {(i, j, 0) for (i, j) in pad_cells(p, 0) if free[0][j, i]}
        if not cells:
            log.append(f"GND stitch: no free cell in {p['ref']}.{p['num']}")
            continue
        px, py = p["pos"]
        i1, i2, j1, j2 = window(px, py, px, py, 4.0)
        open_ok = np.zeros_like(vfree)
        sub = vfree[j1:j2 + 1, i1:i2 + 1]
        jj, ii = np.nonzero(sub)
        for j, i in zip(jj + j1, ii + i1):
            if rr <= i < NX - rr and rr <= j < NY - rr:
                b0 = occ_via[0][j - rr:j + rr + 1, i - rr:i + rr + 1]
                b1 = occ_via[1][j - rr:j + rr + 1, i - rr:i + rr + 1]
                if ((b0 == FREE) | (b0 == nid)).all() and ((b1 == FREE) | (b1 == nid)).all():
                    open_ok[j, i] = True
        targ = {(i, j, 0) for j, i in zip(*np.nonzero(open_ok))}
        near = [q for q in tht_gnd if math.hypot(q["pos"][0] - px, q["pos"][1] - py) < 6]
        for q in near:
            targ |= {(i, j, 0) for (i, j) in pad_cells(q, 0) if free[0][j, i]}
        if not targ:
            log.append(f"GND stitch: no via spot near {p['ref']}.{p['num']}")
            continue
        path = astar(cells, targ, free, np.zeros_like(vfree), (px, py), layer_bias=False, max_expand=300000)
        if path is None:
            log.append(f"GND stitch: no path {p['ref']}.{p['num']}")
            continue
        t2, _ = path_to_geometry(path, GND, 0.4)
        end = path[-1]
        new_v = []
        if open_ok[end[1], end[0]]:
            new_v = [dict(at=(round(end[0] * G, 4), round(end[1] * G, 4)), net=GND)]
        commit(t2, new_v, nid)
        tracks += t2; vias += new_v
    return tracks, vias


def stitch_field(step=4.0):
    """Extra GND vias on a grid wherever both layers are open, to tie the pours together."""
    nid = NET_ID[GND]
    vias = []
    # require a generous empty neighbourhood so the via lands inside solid pour
    r = int(round(1.2 / G))
    for y in np.arange(step / 2, H, step):
        for x in np.arange(step / 2, W, step):
            i, j = int(round(x / G)), int(round(y / G))
            if r <= i < NX - r and r <= j < NY - r:
                blk = (occ_via[0][j - r:j + r + 1, i - r:i + r + 1] == FREE) & (occ_via[1][j - r:j + r + 1, i - r:i + r + 1] == FREE)
                if blk.all():
                    v = dict(at=(round(i * G, 4), round(j * G, 4)), net=GND)
                    commit([], [v], nid)
                    vias.append(v)
    return vias


ORDER = ["VSYS", "VBUS", "3V3", "AGND", "VBAT_SENSE", "SD_DET",
         "SD_MOSI", "SD_SCK", "SD_CS", "SD_MISO", "SD_DAT1", "SD_DAT2",
         "EPD_PWR", "EPD_BUSY", "EPD_RST", "EPD_DIN", "EPD_CLK", "EPD_CS", "EPD_DC",
         "PICO_DONE", "TPL_DONE", "Q6_GATE", "TPL_DELAY", "TPL_DRV", "VBAT", "BAT_RAW", "Q1_GATE", "Q4_GATE", "VBAT_SW",
         "PROG", "CHG_STAT", "CHG_LED"]


def snapshot():
    return ({w: [a.copy() for a in occ[w]] for w in CLASSES}, [a.copy() for a in occ_via])


def restore(snap):
    global occ, occ_via
    occ = {w: [a.copy() for a in snap[0][w]] for w in CLASSES}
    occ_via = [a.copy() for a in snap[1]]


def main():
    t0 = time.time()
    build_static()
    print("static obstacles built in %.1fs (grid %dx%d)" % (time.time() - t0, NX, NY))
    # reserve a ground escape (stub + via) for every SMD-only GND pad before anything else
    log = []
    gt, gv = gnd_stitch(log)
    base = snapshot()
    print("GND escapes: %d vias, issues: %s" % (len(gv), log))
    order = [SCH[n] for n in ORDER]
    multi = {n for n in net_names if len({(p["ref"], p["num"]) for p in geo["pads"] if p["net"] == n}) > 1}
    order += sorted(multi - set(order) - {GND})
    for attempt in range(8):
        restore(base)
        log = []
        all_tracks, all_vias, failed = [], [], []
        for net in order:
            t1 = time.time()
            res = route_net(net, log)
            if res is None:
                failed.append(net)
                continue
            tr, vi = res
            commit(tr, vi, NET_ID[net])
            all_tracks += tr; all_vias += vi
            print("  %-11s %3d segs %2d vias  %.1fs" % (net, len(tr), len(vi), time.time() - t1))
        if not failed:
            break
        print("attempt", attempt, "failed:", failed, log)
        order = failed + [n for n in order if n not in failed]
    sv = stitch_field()
    all_tracks += gt; all_vias += gv + sv
    out = dict(tracks=all_tracks, vias=all_vias, failed=failed, log=log)
    with open(os.path.join(ROOT, "build", "routes.json"), "w") as f:
        json.dump(out, f, indent=0)
    print("done in %.0fs: %d segments, %d vias (%d GND stitch, %d field), failed=%s" %
          (time.time() - t0, len(all_tracks), len(all_vias), len(gv), len(sv), failed))
    for l in log:
        print("  log:", l)
    if failed:
        sys.exit("routing failed for: " + ", ".join(failed))


if __name__ == "__main__":
    main()
