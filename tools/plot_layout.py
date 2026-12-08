"""Quick matplotlib view of build/geometry.json (+ routes.json if present)."""
import json, os, sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon, Rectangle, Circle

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
geo = json.load(open(os.path.join(ROOT, "build", "geometry.json")))
routes_path = os.path.join(ROOT, "build", "routes.json")
routes = json.load(open(routes_path)) if os.path.exists(routes_path) and "--no-routes" not in sys.argv else None
out = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else os.path.join(ROOT, "build", "layout.png")

W, H = geo["board"]
fig, ax = plt.subplots(figsize=(8, 13), dpi=110)
ax.add_patch(Rectangle((0, 0), W, H, fill=False, lw=1.5, ec="k"))
bx1, by1, bx2, by2 = geo["bay"]
ax.add_patch(Rectangle((bx1, by1), bx2 - bx1, by2 - by1, fill=True, fc="#f3eadb", ec="#b59b6b", lw=1, ls="--"))
for k in geo["keepouts"]:
    ax.add_patch(Polygon(k["pts"], closed=True, fc="#ffd0d0", ec="r", lw=0.4, alpha=0.5))
for ref, (x1, y1, x2, y2) in geo["courtyards"].items():
    ax.add_patch(Rectangle((x1, y1), x2 - x1, y2 - y1, fill=False, ec="#c0c", lw=0.4))
    ax.text((x1 + x2) / 2, y1 - 0.2, ref, fontsize=5, ha="center", va="bottom", color="#606")
nets = sorted({p["net"] for p in geo["pads"] if p["net"]})
cmap = plt.get_cmap("tab20")
col = {n: cmap(i % 20) for i, n in enumerate(nets)}
col["GND"] = (0.3, 0.3, 0.3, 1)
if routes:
    for t in routes["tracks"]:
        c = col.get(t["net"], "k")
        ls = "-" if t["layer"] == "F" else (0, (2, 1))
        ax.plot([t["a"][0], t["b"][0]], [t["a"][1], t["b"][1]], color=c, lw=t["w"] * 4, ls=ls,
                alpha=0.95 if t["layer"] == "F" else 0.6, solid_capstyle="round")
    for v in routes["vias"]:
        ax.add_patch(Circle(v["at"], 0.3, fc="#ddd", ec="k", lw=0.5))
for p in geo["pads"]:
    c = col.get(p["net"], (0.85, 0.85, 0.85, 1))
    for lname, polys in p["layers"].items():
        for poly in polys:
            ax.add_patch(Polygon(poly, closed=True, fc=c, ec="k", lw=0.2, alpha=0.9 if lname == "F" else 0.4))
    if "drill" in p:
        x, y, d = p["drill"]
        ax.add_patch(Circle((x, y), d / 2, fc="w", ec="k", lw=0.2))
ax.set_xlim(-2, W + 2)
ax.set_ylim(H + 2, -2)
ax.set_aspect("equal")
ax.set_xticks(range(0, int(W) + 1, 5))
ax.set_yticks(range(0, int(H) + 1, 5))
ax.grid(lw=0.2)
ax.tick_params(labelsize=6)
plt.tight_layout()
plt.savefig(out)
print("saved", out)
