"""Harness helper (A22, read-only copy in the workspace): apparent activation energy of one catalyst from its own
temperature series in records.csv next to this file (the workspace). Generic: no reaction, catalyst or plant names.

rate_constant(r, X, x_eq) -> first-order rate constant of an integral record in the approach to equilibrium.
apparent_Ea(rec, default_J_per_mol, x_eq=None) -> J/mol. Fits ln k = a - Ea/(R T) over the usable records of the same
paper and catalyst below 0.9 X_eq (k = rate_constant when the function x_eq(rec) is given, else the lab rate below
X = 0.9). Needs >= 2 temperatures spanning >= 30 K; otherwise returns the default. Clipped to [EA_MIN, EA_MAX]. Records
at different feed composition or pressure are fitted together: the result is an apparent value for the paper's
conditions. Typical use in plant_cost: k_lab = rate_constant(r, X, x_eq_lab); k_plant = k_lab * exp(-Ea/R (1/T_plant -
1/T_lab)); the plant rate follows from k_plant and the plant reactor's own approach to equilibrium.
"""
import csv
import math
import re
from pathlib import Path

R = 8.314462618
EA_MIN, EA_MAX = 10e3, 300e3
_CACHE = {}


def _key(paper, catalyst):
    return (str(paper), re.sub(r"\s+", "", str(catalyst).lower()))


def _rows(ws):
    p = (Path(ws) if ws else Path(__file__).resolve().parent) / "records.csv"
    try:
        key = (p, p.stat().st_mtime_ns)
    except OSError:
        return []
    if key not in _CACHE:
        with open(p, encoding="utf-8") as fh:
            _CACHE[key] = list(csv.DictReader(fh))
    return _CACHE[key]


def _f(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def rate_constant(r, X, x_eq=1.0):
    """Integral (plug-flow) record -> first-order rate constant in the approach to equilibrium, per unit of the lab rate
    basis: k = (r / X) * x_eq * -ln(1 - X / x_eq). For X << x_eq it equals r; near equilibrium it removes the
    saturation of the measured average rate. None when X >= x_eq or X <= 0."""
    if r is None or X is None or r <= 0 or X <= 0 or x_eq is None or x_eq <= 0 or X >= x_eq:
        return None
    return (r / X) * x_eq * -math.log(1.0 - X / x_eq)


def _row_rec(row):
    return {k: (_f(row.get(k)) if k in ("T_K", "P_bar", "X", "r", "y_key") else row.get(k))
            for k in ("paper", "catalyst", "T_K", "P_bar", "X", "r", "y_key")}


def fit(paper, catalyst, ws=None, x_eq=None):
    """(Ea_J_per_mol or None, n_points, T_span_K). x_eq: optional function rec -> equilibrium conversion at the record's
    own T and P; with it the fit uses the first-order rate constant of each record (rate_constant), otherwise the lab
    rate of records below X = 0.9."""
    pts = []
    for row in _rows(ws):
        if _key(row.get("paper"), row.get("catalyst")) != _key(paper, catalyst):
            continue
        if str(row.get("usable", "True")) not in ("True", "true", "1"):
            continue
        rec = _row_rec(row)
        T, r, X = rec["T_K"], rec["r"], rec["X"]
        if not T or not r or r <= 0:
            continue
        if x_eq is not None:
            xe = x_eq(rec)
            if X is None or X >= 0.9 * xe:
                continue
            k = rate_constant(r, X, xe)
        else:
            if X is not None and X >= 0.9:
                continue
            k = r
        if k and k > 0:
            pts.append((1.0 / T, math.log(k), T))
    Ts = {round(p[2]) for p in pts}
    if len(Ts) < 2 or max(Ts) - min(Ts) < 30:
        return None, len(pts), (max(Ts) - min(Ts)) if Ts else 0
    n = len(pts)
    mx = sum(p[0] for p in pts) / n
    my = sum(p[1] for p in pts) / n
    sxx = sum((p[0] - mx) ** 2 for p in pts)
    sxy = sum((p[0] - mx) * (p[1] - my) for p in pts)
    return min(EA_MAX, max(EA_MIN, -sxy / sxx * R)), n, max(Ts) - min(Ts)


def apparent_Ea(rec, default_J_per_mol, ws=None, x_eq=None):
    ea, _, _ = fit(rec.get("paper"), rec.get("catalyst"), ws, x_eq)
    return ea if ea is not None else float(default_J_per_mol)


def nearest_record(rec, T_target_K, ws=None, x_eq=None):
    """The usable record of the same paper and catalyst nearest T_target_K that is below 0.9 X_eq (or X < 0.9): anchor a
    catalyst on its measurement closest to the plant so that all its records map to one plant activity. Returns a dict
    with paper, catalyst, T_K, P_bar, X, r, y_key, or None."""
    best = None
    for row in _rows(ws):
        if _key(row.get("paper"), row.get("catalyst")) != _key(rec.get("paper"), rec.get("catalyst")):
            continue
        if str(row.get("usable", "True")) not in ("True", "true", "1"):
            continue
        q = _row_rec(row)
        if not q["T_K"] or not q["r"] or q["r"] <= 0 or q["X"] is None:
            continue
        if q["X"] >= 0.9 * (x_eq(q) if x_eq else 1.0):
            continue
        d = abs(q["T_K"] - T_target_K)
        if best is None or d < best[0]:
            best = (d, q)
    if best:
        return best[1]
    q = _row_rec(rec)                 # A34: a record outside records.csv (an evaluation record) anchors on itself
    if q["T_K"] and q["r"] and q["r"] > 0 and q["X"] is not None:
        return q
    return None
