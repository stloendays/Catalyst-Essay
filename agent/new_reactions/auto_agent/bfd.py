"""A27.4 block flow diagram (user, 2026-12-02: the agent draws a BFD at the end by calling harness code).

draw(ws) reads flowsheet.json (units, streams) and, when present, energy_ledger.csv and basis.json, and writes
fig_bfd.{svg,pdf,png} in the paper's visual system (figstyle), saved through Page.save so the figure stays editable in
FigureTweak (fig_bfd.tweaks.json). Generic: nothing here names a reaction, unit or species.

Layout (layered, left to right):
  1 recycle streams are the edges that close a cycle in a depth-first walk from the fresh feeds;
  2 every unit sits in the column of its longest forward path from a fresh feed; a feed terminal sits one column
    left of its unit and a battery-limit outlet one column right of its unit, so side streams stay short;
  3 a forward stream that skips columns runs through a gap kept for it in each skipped column;
  4 the order inside each column minimises crossings (barycentre sweeps), then blocks move towards their neighbours;
  5 streams are orthogonal: vertical runs only in the gaps between columns, each on its own track; recycle streams
    drop to a lane below the plant, run back and rise to their unit.
"""
import csv
import json
import math
import re
import sys
import textwrap
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE / "figstyle") not in sys.path:
    sys.path.insert(0, str(HERE / "figstyle"))

STEM = "fig_bfd"
BOX_W, GAP, TERM_W = 21.0, 10.0, 20.0          # mm
LINE_H, PAD, MIN_H = 2.45, 1.6, 8.0           # mm
V_SPACE, DUMMY_SPACE = 4.2, 2.2               # mm between stacked items in a column
FS_NAME, FS_SMALL = 6.0, 5.3                  # pt
WRAP = 15                                     # characters per line in a block


TYPE_FAMILY = {"reactor": "reaction", "regenerator": "other", "separation": "separation", "knockout": "separation",
               "column": "separation", "flash": "separation", "absorber": "separation", "heat_exchanger": "heat transfer",
               "furnace": "heat transfer", "heater": "heat transfer", "cooler": "heat transfer",
               "boiler": "heat transfer", "compressor": "pressure change", "pump": "pressure change",
               "expander": "pressure change", "turbine": "pressure change"}


def _style(utype, name):
    import style as S
    family = TYPE_FAMILY.get(str(utype).lower())
    looks = {"reaction": (S.RED, "#F8DADB", "reaction"), "separation": (S.RU, S.TINT_B, "separation"),
             "heat transfer": (S.AMB_D, S.AMB_P, "heat transfer"), "pressure change": (S.DARK_G, S.TINT_G, "pressure change"),
             "other": (S.MID, S.PAPER, "other")}
    if family:
        return looks[family]
    t = f"{utype} {name}".lower()
    if "reactor" in t:
        return S.RED, "#F8DADB", "reaction"
    if any(k in t for k in ("separat", "column", "splitter", "psa", "membrane", "knockout", "flash", "absorb",
                            "distill", "drum")):
        return S.RU, S.TINT_B, "separation"
    if any(k in t for k in ("exchang", "heater", "furnace", "cooler", "boiler", "vapori", "condens", "steam")):
        return S.AMB_D, S.AMB_P, "heat transfer"
    if any(k in t for k in ("compress", "pump", "expander", "blower", "turbine")):
        return S.DARK_G, S.TINT_G, "pressure change"
    return S.MID, S.PAPER, "other"


ACRONYMS = {"psa", "tsa", "sng", "lng", "lpg", "hrsg", "fcc", "cw", "hp", "mp", "lp", "voc", "co2", "h2", "h2o", "n2",
            "o2", "ch4", "nh3", "c2", "c3", "c4", "c5", "hx", "wgs", "atr", "smr", "mea", "pdh", "odh"}


def _pretty(s):
    words = str(s).replace("_", " ").strip().split()
    words = [w.upper() if w.lower() in ACRONYMS else w for w in words]
    out = " ".join(words)
    return out[:1].upper() + out[1:]


def _formula(sp):
    """C3H8 -> C$_3$H$_8$ (mathtext subscripts); names that are not formulas pass through."""
    sp = str(sp)
    if not re.fullmatch(r"(?:[A-Z][a-z]?\d*)+[+-]?", sp):
        return sp
    return re.sub(r"(\d+)", r"$_{\1}$", sp)


def _species(species, limit=4):
    sp = list(species or [])
    shown = ", ".join(_formula(s) for s in sp[:limit])
    return shown + (", …" if len(sp) > limit else "")


def _ledger(ws):
    """Short duty line per unit from energy_ledger.csv (GJ per t product)."""
    p = Path(ws) / "energy_ledger.csv"
    out = {}
    if not p.exists():
        return out
    with open(p, encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            def f(k):
                try:
                    v = float(r.get(k) or 0)
                    return v if math.isfinite(v) else 0.0
                except ValueError:
                    return 0.0
            parts = []
            if f("shaft_power_GJ_per_t") > 1e-3:
                parts.append(f"W {f('shaft_power_GJ_per_t'):.2f}")
            elif f("purchased_energy_GJ_per_t") > 1e-3:
                parts.append(f"E {f('purchased_energy_GJ_per_t'):.2f}")
            if f("recovered_heat_GJ_per_t") > 1e-3:
                parts.append(f"Q$_{{rec}}$ {f('recovered_heat_GJ_per_t'):.2f}")
            if f("cooling_duty_GJ_per_t") > 1e-3:
                parts.append(f"Q$_{{c}}$ {f('cooling_duty_GJ_per_t'):.2f}")
            if parts:
                out[r["unit"]] = " · ".join(parts[:2]) + " GJ/t"
    return out


def _product_species(ws):
    try:
        b = json.loads((Path(ws) / "basis.json").read_text(encoding="utf-8"))
        return str((b.get("product") or {}).get("species") or next(iter(b.get("product") or {}), ""))
    except (OSError, ValueError, StopIteration, AttributeError):
        return ""


def layout(flowsheet):
    """Columns, order, recycle edges and dummy chains. Returns a dict used by draw (and by the tests)."""
    units = [u["name"] for u in flowsheet["units"]]
    known = set(units)
    edges = []                                       # (src node, dst node, stream)
    for s in flowsheet["streams"]:
        a = s["from"] if s["from"] in known else ("in", s["name"])
        b = s["to"] if s["to"] in known else ("out", s["name"])
        if a in known or b in known:
            edges.append((a, b, s))
    succ = defaultdict(list)
    for a, b, s in edges:
        succ[a].append((b, s))
    # 1 recycle edges: depth-first from the fresh feeds (stream order), then from any unit not reached
    state, back = {}, set()

    def dfs(n):
        state[n] = 1
        for m, s in succ[n]:
            if state.get(m) == 1:
                back.add(s["name"])
            elif m not in state:
                dfs(m)
        state[n] = 2
    sys.setrecursionlimit(max(1000, 10 * len(edges) + 100))
    for a, _, _ in edges:
        if isinstance(a, tuple) and a not in state:
            dfs(a)
    for u in units:
        if u not in state:
            dfs(u)
    # 2 columns: longest forward path from a fresh feed (Bellman-Ford style on the acyclic forward graph). A stream
    #   between units that alone pushes its unit three or more columns further right (a fuel or purge return from the
    #   back end) is routed below the plant like a recycle instead, so the main line stays compact.
    longs = set()

    def ranks():
        fwd = [(a, b, s) for a, b, s in edges if s["name"] not in back and s["name"] not in longs]
        rk = {u: 1 for u in units}
        for _ in range(len(units) + 1):
            changed = False
            for a, b, s in fwd:
                if a in known and b in known and rk[b] < rk[a] + 1:
                    rk[b] = rk[a] + 1
                    changed = True
            if not changed:
                break
        return fwd, rk

    fwd, rank = ranks()
    for _ in range(len(edges)):
        worst = None
        for b in units:
            inc = [(rank[a] + 1, s) for a, bb, s in fwd if bb == b and a in known]
            if len(inc) < 2:
                continue
            inc.sort(key=lambda t: -t[0])
            gain = inc[0][0] - inc[1][0]
            if gain >= 3 and (worst is None or gain > worst[0]):
                worst = (gain, inc[0][1]["name"])
        if worst is None:
            break
        longs.add(worst[1])
        fwd, rank = ranks()
    for a, b, s in edges:
        if isinstance(a, tuple):
            rank[a] = max(0, rank[b] - 1)
        if isinstance(b, tuple):
            rank[b] = rank[a] + 1
    # a unit fed only by the boundary sits in column 1 even if its feed terminal could share column 0
    # 3 dummy chains for forward edges that skip columns
    chains = []
    for a, b, s in fwd:
        nodes = [a] + [("d", s["name"], c) for c in range(rank[a] + 1, rank[b])] + [b]
        for d in nodes[1:-1]:
            rank[d] = d[2]
        chains.append((nodes, s))
    cols = defaultdict(list)
    seen = set()
    order_hint = []
    for nodes, _ in chains:                         # discovery order as the start
        for n in nodes:
            if n not in seen:
                seen.add(n)
                order_hint.append(n)
    for n in list(units) + [b for _, b, _ in edges] + [a for a, _, _ in edges]:
        if n not in seen:
            seen.add(n)
            order_hint.append(n)
    for n in order_hint:
        cols[rank[n]].append(n)
    # 4 crossing reduction: barycentre sweeps over the forward segments
    nbr_l, nbr_r = defaultdict(list), defaultdict(list)
    for nodes, _ in chains:
        for x, y in zip(nodes, nodes[1:]):
            nbr_r[x].append(y)
            nbr_l[y].append(x)
    ncol = max(cols) + 1

    def sweep(c, other, nbr):
        pos = {n: i for i, n in enumerate(cols[other])}
        here = {n: i for i, n in enumerate(cols[c])}

        def key(n):
            ms = [pos[m] for m in nbr[n] if m in pos]
            return (sum(ms) / len(ms) if ms else here[n], here[n])
        cols[c].sort(key=key)

    for _ in range(12):
        for c in range(1, ncol):
            sweep(c, c - 1, nbr_l)
        for c in range(ncol - 2, -1, -1):
            sweep(c, c + 1, nbr_r)
    return dict(units=units, edges=edges, back=back | longs, cycles=back, longs=longs, rank=rank, cols=[cols[c] for c in range(ncol)], chains=chains,
                nbr_l=nbr_l, nbr_r=nbr_r)


def _crossings(lay):
    """Forward segment crossings between adjacent columns (a quality measure for the tests)."""
    pos = {n: i for col in lay["cols"] for i, n in enumerate(col)}
    segs = defaultdict(list)
    for nodes, _ in lay["chains"]:
        for a, b in zip(nodes, nodes[1:]):
            segs[lay["rank"][a]].append((pos[a], pos[b]))
    return sum(1 for ss in segs.values() for i, (a1, b1) in enumerate(ss) for a2, b2 in ss[i + 1:]
               if (a1 - a2) * (b1 - b2) < 0)


def draw(ws, title=None):
    """Render fig_bfd.{svg,pdf,png} from the workspace files. Returns a short summary dict."""
    import matplotlib.patches as mpatches
    import style as S
    ws = Path(ws)
    flowsheet = json.loads((ws / "flowsheet.json").read_text(encoding="utf-8"))
    lay = layout(flowsheet)
    units = {u["name"]: u for u in flowsheet["units"]}
    duty = _ledger(ws)
    product = _product_species(ws)
    outlets = [s for a, b, s in lay["edges"] if isinstance(b, tuple) and b[0] == "out"]
    firsts = [s for s in outlets if list(s.get("species") or [])[:1] == [product]] or              [s for s in outlets if product in (s.get("species") or [])]
    main_out = next((s["name"] for s in firsts if "product" in s["name"].lower()), firsts[0]["name"] if firsts else None)
    cols, rank = lay["cols"], lay["rank"]
    ncol = len(cols)

    # node sizes (mm)
    def lines_of(n):
        if isinstance(n, tuple) and n[0] == "d":
            return []
        if isinstance(n, tuple):
            s = next(s for a, b, s in lay["edges"] if (a == n or b == n))
            return textwrap.wrap(_pretty(s["name"]), 19)[:2]
        return textwrap.wrap(_pretty(n), WRAP)[:3]

    size = {}
    for col in cols:
        for n in col:
            if isinstance(n, tuple) and n[0] == "d":
                size[n] = (0.0, 0.0)
            elif isinstance(n, tuple):
                size[n] = (TERM_W, LINE_H * (len(lines_of(n)) + 1) + 0.6)
            else:
                extra = 1 if n in duty else 0
                size[n] = (BOX_W, max(MIN_H, LINE_H * (len(lines_of(n)) + extra) + 2 * PAD))
    term_only = [all(isinstance(n, tuple) and n[0] != "d" for n in col) for col in cols]
    width = [TERM_W if t else BOX_W for t in term_only]
    xs, x = [], 4.0
    for c in range(ncol):
        xs.append(x + width[c] / 2)
        x += width[c] + GAP
    W = x + 2.0                                      # the gap right of the last column holds recycle tracks

    # vertical placement: stack, then relax towards neighbours, keeping order and spacing
    y = {}
    for col in cols:
        t = 0.0
        for n in col:
            h = size[n][1]
            y[n] = -(t + h / 2)
            t += h + (DUMMY_SPACE if size[n][1] == 0 else V_SPACE)

    def space(a, b):
        return (size[a][1] + size[b][1]) / 2 + (DUMMY_SPACE if 0 in (size[a][1], size[b][1]) else V_SPACE)

    for it in range(40):
        for col in (cols if it % 2 == 0 else cols[::-1]):
            want = {}
            for n in col:
                nb = lay["nbr_l"][n] + lay["nbr_r"][n]
                if nb:
                    want[n] = sum(y[m] for m in nb) / len(nb)
            for n in col:
                if n in want:
                    y[n] += 0.6 * (want[n] - y[n])
            for i in range(1, len(col)):                     # push down to keep order and spacing
                a, b = col[i - 1], col[i]
                if y[a] - y[b] < space(a, b):
                    y[b] = y[a] - space(a, b)
            for i in range(len(col) - 2, -1, -1):            # and back up where there is room
                a, b = col[i], col[i + 1]
                if y[a] - y[b] < space(a, b):
                    y[a] = y[b] + space(a, b)
    # snap nearly aligned neighbours so straight runs stay straight
    for nodes, _ in lay["chains"]:
        for a, b in zip(nodes, nodes[1:]):
            if abs(y[a] - y[b]) < 0.9:
                col = cols[rank[b]]
                i = col.index(b)
                lo = y[col[i + 1]] + space(b, col[i + 1]) if i + 1 < len(col) else -1e9
                hi = y[col[i - 1]] - space(col[i - 1], b) if i > 0 else 1e9
                if lo <= y[a] <= hi:
                    y[b] = y[a]

    # ports: inlets on the left face, outlets on the right face, ordered by the other end's height
    def face_ports(n, items, side):
        h = size[n][1]
        if not items:
            return {}
        items = sorted(items, key=lambda kv: -kv[1])
        if size[n][1] == 0 or len(items) == 1:
            return {k: y[n] for k, _ in items}
        span = min(h - 2.0, 2.2 * (len(items) - 1))
        return {k: y[n] + span / 2 - i * span / (len(items) - 1) for i, (k, _) in enumerate(items)}

    back = [(a, b, s) for a, b, s in lay["edges"] if s["name"] in lay["back"]]

    def ports():
        ins, outs = defaultdict(list), defaultdict(list)
        for nodes, s in lay["chains"]:
            for a, b in zip(nodes, nodes[1:]):
                outs[a].append(((s["name"], b), y[b]))
                ins[b].append(((s["name"], a), y[a]))
        lane = min(y[n] - size[n][1] / 2 for col in cols for n in col) - 4.0
        for k, (a, b, s) in enumerate(back):
            outs[a].append(((s["name"], "back"), lane - 3 * k))
            ins[b].append(((s["name"], "back"), lane - 3 * k))
        return lane, {n: face_ports(n, v, "r") for n, v in outs.items()}, {n: face_ports(n, v, "l") for n, v in ins.items()}

    lane0, port_out, port_in = ports()
    # a feed or outlet terminal sits exactly at its unit's port, so its stub is one straight line; the other items of
    # its column make room (pinned items keep their height, the rest are pushed away in order)
    for _ in range(4):
        pinned = {}
        for nodes, s in lay["chains"]:
            if len(nodes) == 2 and isinstance(nodes[0], tuple):
                pinned[nodes[0]] = port_in[nodes[1]][(s["name"], nodes[0])]
            elif len(nodes) == 2 and isinstance(nodes[1], tuple):
                pinned[nodes[1]] = port_out[nodes[0]][(s["name"], nodes[1])]
        moved = False
        for t, want in pinned.items():
            moved |= abs(y[t] - want) > 0.05
            y[t] = want
        for col in cols:
            for i in range(1, len(col)):
                a, b = col[i - 1], col[i]
                if y[a] - y[b] < space(a, b) and b not in pinned:
                    y[b] = y[a] - space(a, b)
            for i in range(len(col) - 2, -1, -1):
                a, b = col[i], col[i + 1]
                if y[a] - y[b] < space(a, b) and a not in pinned:
                    y[a] = y[b] + space(a, b)
        lane0, port_out, port_in = ports()
        if not moved:
            break

    def right(n):
        return xs[rank[n]] + (size[n][0] / 2 if size[n][0] else 0)

    def left(n):
        return xs[rank[n]] - (size[n][0] / 2 if size[n][0] else 0)

    # gap tracks: every vertical run in the gap right of column c gets its own x
    gap_runs = defaultdict(list)                             # c -> [(key, y_from, y_to)]
    paths = []
    for nodes, s in lay["chains"]:
        pts = []
        for a, b in zip(nodes, nodes[1:]):
            ya, yb = port_out[a][(s["name"], b)], port_in[b][(s["name"], a)]
            key = (s["name"], a)
            if abs(ya - yb) > 0.05:
                gap_runs[rank[a]].append((key, ya, yb))
            pts.append((a, b, ya, yb, key))
        paths.append((s, pts))
    for k, (a, b, s) in enumerate(back):
        lane = lane0 - 3 * k
        gap_runs[rank[a]].append(((s["name"], "down"), port_out[a][(s["name"], "back")], lane))
        gap_runs[rank[b] - 1].append(((s["name"], "up"), lane, port_in[b][(s["name"], "back")]))
    track = {}
    for c, runs in gap_runs.items():
        runs.sort(key=lambda r: (min(r[1], r[2]), max(r[1], r[2])))
        x0 = xs[c] + width[c] / 2 if c >= 0 else xs[0] - width[0] / 2 - GAP
        n = len(runs)
        for i, (key, _, _) in enumerate(runs):
            track[key] = x0 + GAP * (0.5 if n == 1 else 0.25 + 0.5 * i / (n - 1))
    lane_bottom = lane0 - 3 * max(0, len(back) - 1)
    top = max(y[n] + size[n][1] / 2 for col in cols for n in col) + 2.0
    bottom = (lane_bottom - 3.5) if back else (lane0 + 1.0)
    H_mm = top - bottom + 6.0 + (5.0 if title else 0.0)
    pg = S.Page(W, H_mm)
    ax = pg.canvas(0, 0, W, H_mm)
    dy = -bottom + 3.0

    def P(xx, yy):
        return xx, yy + dy

    arrow = dict(arrowstyle="-|>,head_length=0.55,head_width=0.24", mutation_scale=6, color=S.INK, lw=0.6,
                 shrinkA=0, shrinkB=0)

    def poly(points, head=True, color=S.INK, lw=0.6):
        pts = [P(*p) for p in points]
        clean = [pts[0]]
        for p in pts[1:]:
            if abs(p[0] - clean[-1][0]) > 1e-6 or abs(p[1] - clean[-1][1]) > 1e-6:
                clean.append(p)
        if len(clean) > 2:
            ax.plot([p[0] for p in clean[:-1]], [p[1] for p in clean[:-1]], color=color, lw=lw,
                    solid_joinstyle="miter", solid_capstyle="butt")
        if head and len(clean) >= 2:
            ax.annotate("", xy=clean[-1], xytext=clean[-2], arrowprops=dict(arrow, color=color, lw=lw))
        elif len(clean) >= 2:
            ax.plot([clean[-2][0], clean[-1][0]], [clean[-2][1], clean[-1][1]], color=color, lw=lw)

    # forward streams
    for s, pts in paths:
        route = []
        for a, b, ya, yb, key in pts:
            xa, xb = right(a), left(b)
            if not route:
                route.append((xa, ya))
            if abs(ya - yb) > 0.05:
                tx = track[key]
                route += [(tx, ya), (tx, yb)]
            route.append((xb, yb))
        last = pts[-1][1]
        poly(route, head=not (isinstance(last, tuple) and last[0] == "out"))
        if isinstance(last, tuple) and last[0] == "out":
            ax.plot(*zip(P(*route[-2]), P(*route[-1])), color=S.INK, lw=0.6)
    # recycle streams; each label goes in the widest stretch of its lane that no other recycle riser crosses
    risers = [(track[(s["name"], "down")], lane0 - 3 * k) for k, (_, _, s) in enumerate(back)] +              [(track[(s["name"], "up")], lane0 - 3 * k) for k, (_, _, s) in enumerate(back)]
    for k, (a, b, s) in enumerate(back):
        lane = lane0 - 3 * k
        ya, yb = port_out[a][(s["name"], "back")], port_in[b][(s["name"], "back")]
        xd, xu = track[(s["name"], "down")], track[(s["name"], "up")]
        tone = S.DARK_B if s["name"] in lay["cycles"] else S.INK
        poly([(right(a), ya), (xd, ya), (xd, lane), (xu, lane), (xu, yb), (left(b), yb)], color=tone)
        lo_x, hi_x = sorted((xd, xu))
        cuts = sorted([lo_x, hi_x] + [rx for rx, rl in risers if rl < lane - 0.1 and lo_x < rx < hi_x])
        a0, a1 = max(zip(cuts, cuts[1:]), key=lambda ab: ab[1] - ab[0])
        lx = (a0 + a1) / 2
        ax.text(*P(lx, lane + 0.5), _pretty(s["name"]) + "  (" + _species(s.get("species"), 3) + ")",
                ha="center", va="bottom", fontsize=FS_SMALL, color=tone)

    # blocks and terminals
    legend = {}
    for col in cols:
        for n in col:
            if isinstance(n, tuple) and n[0] == "d":
                continue
            cx, cy = P(xs[rank[n]], y[n])
            w, h = size[n]
            if isinstance(n, tuple):                          # feed or battery-limit outlet
                s = next(s for a, b, s in lay["edges"] if a == n or b == n)
                is_in = n[0] == "in"
                main = not is_in and s["name"] == main_out
                tx = cx + w / 2 - 0.6 if is_in else cx - w / 2 + 0.6
                ha = "right" if is_in else "left"
                name_lines = lines_of(n)
                ax.text(tx, cy + 0.15, "\n".join(name_lines), ha=ha, va="bottom", fontsize=FS_NAME,
                        fontweight="bold" if main or is_in else "normal", linespacing=1.05,
                        color=S.RED if main else S.INK)
                ax.text(tx, cy - 0.45, _species(s.get("species")), ha=ha, va="top", fontsize=FS_SMALL, color=S.INK)
                continue
            u = units[n]
            edge, fill, label = _style(u.get("type", ""), n)
            legend[label] = (edge, fill)
            ax.add_patch(mpatches.FancyBboxPatch((cx - w / 2, cy - h / 2), w, h,
                                                 boxstyle="round,pad=0,rounding_size=1.2", fc=fill, ec=edge, lw=0.8))
            text = "\n".join(lines_of(n))
            if n in duty:
                ax.text(cx, cy + LINE_H / 2, text, ha="center", va="center", fontsize=FS_NAME, fontweight="bold",
                        linespacing=1.05)
                ax.text(cx, cy - h / 2 + PAD * 0.75, duty[n], ha="center", va="bottom", fontsize=FS_SMALL)
            else:
                ax.text(cx, cy, text, ha="center", va="center", fontsize=FS_NAME, fontweight="bold", linespacing=1.05)
    # legend row (unit families present) and title
    lx = 4.0
    ly = H_mm - 3.0
    if title:
        ax.text(4.0, H_mm - 2.0, title, ha="left", va="top", fontsize=7, fontweight="bold")
        ly -= 5.0
    order = ["reaction", "heat transfer", "pressure change", "separation", "other"]
    for lab in [o for o in order if o in legend]:
        e, f = legend[lab]
        ax.add_patch(mpatches.FancyBboxPatch((lx, ly - 1.6), 4.0, 2.4, boxstyle="round,pad=0,rounding_size=0.6",
                                             fc=f, ec=e, lw=0.6))
        ax.text(lx + 5.0, ly - 0.4, lab, ha="left", va="center", fontsize=FS_SMALL)
        lx += 7.0 + 1.25 * len(lab)
    if lay["cycles"]:
        ax.plot([lx, lx + 5.0], [ly - 0.4] * 2, color=S.DARK_B, lw=0.6)
        ax.text(lx + 6.0, ly - 0.4, "recycle", ha="left", va="center", fontsize=FS_SMALL, color=S.DARK_B)
        lx += 16.0
    if duty:
        ax.text(lx, ly - 0.4, "W shaft power · E purchased energy · Q$_{rec}$ recovered heat · Q$_{c}$ cooling (GJ/t product)",
                ha="left", va="center", fontsize=FS_SMALL)
    # the canvas must hold the legend row
    with S.scripts_at_least(FS_SMALL):
        pg.save(str(ws), STEM)
    import matplotlib.pyplot as plt
    plt.close(pg.fig)
    return dict(figure=f"{STEM}.png", units=len(units), streams=len(lay["edges"]), recycles=sorted(lay["cycles"]),
                routed_below=sorted(lay["longs"]),
                columns=ncol, crossings=_crossings(lay), size_mm=[round(W, 1), round(H_mm, 1)])


def current(ws):
    """fig_bfd.png exists and is newer than flowsheet.json and energy_ledger.csv."""
    ws = Path(ws)
    png = ws / f"{STEM}.png"
    if not png.exists():
        return False
    t = png.stat().st_mtime
    return all(not (ws / n).exists() or (ws / n).stat().st_mtime <= t for n in ("flowsheet.json", "energy_ledger.csv"))


def report_lines(ws):
    if not (Path(ws) / f"{STEM}.png").exists():
        return []
    return ["## Block flow diagram (drawn by the harness from flowsheet.json)", "", f"![{STEM}.png]({STEM}.png)", "",
            "Blocks are the flowsheet units coloured by family, with their energy duty per tonne of product from "
            "energy_ledger.csv; feeds enter on the left of their unit and battery-limit outlets leave on its right "
            "(the main product in red); blue lines below the plant are recycle streams.", ""]
