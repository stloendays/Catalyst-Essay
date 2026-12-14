"""Amendment A22 (user 2026-11-27): run-to-run consistency. On for V3.6+ builds stamped amendment >= "A22" (keeps
A16-A21). Generic: no reaction, catalyst or plant names. Motivated by two A21 builds of one reaction whose reference
costs differed by 11 % and whose cheapest catalysts differed (work/a22_upgrade/claude_findings_2026-11-27.md):

1 Program checks in check_model (they fail the gate):
  module_outputs     a value read from an agent module's output with .get(key, fallback) hides a wrong key: the model
                     silently used the fallback (the lab rate instead of the transferred plant rate);
  activity_transfer  a record measured away from the plant temperature must reach the plant through its lab
                     temperature: moving the record's T_K must move its plant cost;
  transfer_spread    records of one catalyst (one paper) at different lab temperatures map to one plant activity; a
                     spread above SPREAD_MAX means the transfer law disagrees with the paper's own data;
  separator_pressure a pressure-driven separator lets one stream down and keeps the other near the feed pressure;
  task_card          the reaction's task card fixes product purity and pressure, capacity, hours and whether fuel may
                     be bought; the model must deliver them;
  design_variables   a design-like parameter (temperature, pressure, recovery, purge, split, conversion) is type=design
                     and optimised; a fixed value needs a published/measured source or the task card.
  Records near equilibrium (X >= SAT_FRAC * X_eq at the record's own T, P) are lower bounds of the activity: they are
  costed but leave the ranking and the transfer checks.
2 Ranking by near-tie groups: catalysts whose best plant cost lies within TIE_REL of the cheapest form the leading group;
  the report gives the group and the catalyst share of the cost. Review impact counts a ranking change only when the
  leading groups before and after a fix do not overlap.
3 Finish: the reference plant is at the design optimum (optimize_design) within OPT_REL.
4 Review (user 2026-11-27): graded by impact; the lack of direct validation at plant conditions is not by itself a
  failure (modelling extrapolates); the extrapolation must be stated (data range, target, basis, bounds) and its effect
  on the conclusions bounded; minor issues may be deferred with a reason.
"""
import ast
import json
import math
import re
import shutil
from pathlib import Path
import development_gate

A22 = "A22"
HERE = Path(__file__).resolve().parent
CARD_DIR = HERE / "task_cards"
CARD_FILE = "task_card.json"
HELPER = "kinetics_fit.py"
SAT_FRAC = 0.9          # X >= 0.9 X_eq: near equilibrium, the record bounds the activity from below
SPREAD_MAX = 10.0       # plant activity of one catalyst from its lab temperature series
T_AWAY_K = 25.0         # records further than this from the plant temperature must be transferred
DT_PROBE_K = 20.0
MAX_SPREAD_CALLS = 400  # plant_cost calls of the spread check (check_model time)
TIE_REL = 0.01          # (A22 first version, kept for the record) leading group on the total plant cost
TIE_DEP_REL = 0.10      # leading group: catalyst-dependent cost within 10 % of the best catalyst's
DEP_FLOOR = 1e-6       # numerical tolerance of the catalyst-dependent cost, as a fraction of the ideal-catalyst plant
IDEAL_R = 1e4           # the catalyst-independent plant: the reference catalyst with 1e4 x activity, S = 1, no decay
OPT_REL = 0.01          # reference within 1 % of the design optimum at finish
SEP_KEEP = 0.8          # one outlet of a pressure-driven separator leaves at >= 0.8 x feed pressure
FIRED_TYPES = ("furnace", "fired_heater", "boiler", "heater", "burner")
HARNESS_FILES = {"unitops", "physics_gate", "unitops_equipment", "mkm_solver", "kinetics_fit", "correlations"}
DESIGN_KEYS = ("recovery", "purge_fraction", "split_fraction", "split_ratio", "reflux", "recycle_ratio", "per_pass",
               "reactor_t", "reactor_p")
NOT_DESIGN = ("capital", "price", "finance", "cost", "basis", "feed", "utilities", "kinetics", "thermo")

# Four design settings every build declares under these names, so replicate builds can be put on one setting
# (replicate_compare.py) and the optimiser stays in a general engineering envelope.
CANON = ("design.reactor_T_K", "design.reactor_P_bar", "design.per_pass_conversion", "design.product_recovery")
# Class-level envelopes (fractions; temperatures from the records). Basis: usual ranges of continuous gas-phase
# catalytic plants (Towler & Sinnott 2013 ch. 6, 16; Seider et al., Product and Process Design Principles, 4th ed.,
# ch. 6-9): product recovery of a purification step 0.80-0.995, heat recovery 0.5-0.95, purge 1e-4-0.2, and a
# per-pass conversion no closer to equilibrium than an approach of APPROACH_K (the usual 10-30 K approach-to-equilibrium
# specification of catalytic reactors; closer needs an unbounded catalyst volume).
APPROACH_K = 20.0
ENVELOPE = {"design.product_recovery": (0.80, 0.995), "design.per_pass_conversion": (0.02, 0.999),
            "heat_recovery": (0.50, 0.95), "purge": (1e-4, 0.20)}
T_WINDOW_K = (50.0, 100.0)    # reactor temperature within [coldest record - 50 K, hottest record + 100 K]
RECOMMENDED = """Recommended order of the plant decisions (A22; each step uses the previous ones):
1 battery limit, product purity/pressure, capacity and fuel policy from task_card.json;
2 route and separation train: compare at least two with unitops energy and capital (record_decision);
3 reactor temperature inside the window of the records (coldest - 50 K to hottest + 100 K) and pressure from
  equilibrium and the product pressure; per-pass conversion at most the equilibrium conversion with a 20 K approach;
4 product recovery 0.80-0.995 (start 0.90), purge 1e-4-0.2, heat recovery 0.5-0.95 (start 0.80);
5 optimize_design over these bounds and adopt the optimum; 6 rank the catalysts at that design.
Declare design.reactor_T_K, design.reactor_P_bar, design.per_pass_conversion and design.product_recovery under exactly
these names (type=design, or low = value = high with a note when the process has no such freedom)."""


def a22_on(h):
    import a21
    return a21.a21_on(h) and getattr(h, "amendment", "") >= A22


def _json(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


# ------------------------------------------------------------------ task card
# A36 (user 2026-12-14): a reaction can switch off catalyst property groups it does not need. The task card lists them
# under disabled_properties; the analysis skips them and plant_cost must not depend on their record fields.
DISABLEABLE = {"activity": ("r",), "stability": ("t_cycle_h", "kd_h"), "metal": ("components",)}
DISABLED_TEXT = {"activity": "catalyst activity (the measured rate r): size the reactor from the design residence time "
                             "or space velocity, not from each record's rate",
                 "stability": "catalyst stability (t_cycle_h, kd_h): no catalyst life or regeneration cycle per record",
                 "metal": "catalyst composition (components): no per-catalyst metal cost"}


def disabled(card):
    """Property groups switched off by the task card (validated against DISABLEABLE)."""
    groups = tuple((card or {}).get("disabled_properties") or ())
    unknown = [g for g in groups if g not in DISABLEABLE]
    if unknown:
        raise ValueError(f"task card disabled_properties {unknown}: choose from {sorted(DISABLEABLE)}")
    return groups


def _perturbed(rec, group):
    x = dict(rec)
    for field in DISABLEABLE[group]:
        if group == "metal":
            x[field] = []
            continue
        try:
            x[field] = float(rec.get(field)) * 2 if rec.get(field) not in (None, "") else 1000.0
        except (TypeError, ValueError):
            x[field] = 1000.0
    return x


def disabled_failures(m, ref, groups):
    """plant_cost of the reference record must not change when a disabled group's field changes."""
    rec = (ref or {}).get("record")
    if not groups or not isinstance(rec, dict):
        return []
    base = ref.get("cost_usd_per_t")
    fails = []
    for g in groups:
        field = "/".join(DISABLEABLE[g])
        try:
            c = m.plant_cost(_perturbed(rec, g))["cost_usd_per_t"]
        except Exception as e:  # noqa: BLE001
            fails.append(f"{g} is disabled for this reaction, but plant_cost fails when record field {field} changes "
                         f"({type(e).__name__}: {str(e)[:120]}); the model must not read {field}")
            continue
        if not (isinstance(c, (int, float)) and isinstance(base, (int, float))
                and abs(c - base) <= 1e-9 * max(1.0, abs(base))):
            fails.append(f"{g} is disabled for this reaction, but the reference cost moves from {base} to {c} USD/t when "
                         f"record field {field} changes; remove {field} from plant_cost")
    return fails


def install(h, build_key):
    """Copy the task card and the kinetics helper into the workspace; return the prompt text for the card."""
    src = CARD_DIR / f"{build_key}.json"
    if src.exists() and not (h.ws / CARD_FILE).exists():
        shutil.copyfile(src, h.ws / CARD_FILE)
    shutil.copyfile(HERE / HELPER, h.ws / HELPER)
    card = _json(h.ws / CARD_FILE)
    from a25 import enabled
    prompt = PROMPT
    if enabled(h):
        prompt = prompt.replace("one line after every turn", "a line when the summary changes").replace(
            LITERATURE_STOP,
            "When the catalyst-dependent share is low, stop broad searches once the leading group is set. "
            "Use targeted searches for specific open evidence or critique items.")
    return prompt + (card_text(card) if card else "")


def card_text(card):
    prod = card.get("product") or {}
    L = ["", "", "A22 task card (task_card.json; fixed by the task, not yours to change):"]
    L.append(f"- product {prod.get('species')}: purity >= {prod.get('purity_mol_frac')} mol fraction"
             + (f", delivered at >= {prod.get('P_bar')} bar" if prod.get("P_bar") is not None else
                ", delivery pressure your choice (state it)"))
    L.append(f"- capacity {card.get('capacity_t_per_y')} t product per year, {card.get('operating_hours_per_y')} h per year")
    if card.get("purchased_fuel") == "not_allowed":
        L.append("- purchased fuel is NOT allowed: process heat comes from process streams (off-gas, a share of the "
                 "feed burned and counted in the feed), recovered heat or electricity")
    else:
        L.append("- purchased fuel is allowed at the price-table price")
    for g in disabled(card):
        L.append(f"- not used for this reaction: {DISABLED_TEXT[g]}. plant_cost must give the same cost whatever this "
                 "field holds; records may leave it empty")
    if card.get("note"):
        L.append("- " + card["note"])
    # A36: the basis and source gates require a URL or DOI for type=published; every A33-A35.2 build (23/23) had its
    # first flowsheet refused for citing the card as published. The card is a fixed client specification: assumption.
    L.append("Cite these as type=assumption with source 'task_card.json', location the card field, and low = high = "
             "the card value.")
    return "\n".join(L)


def card_failures(card, out):
    """Task-card conditions on one plant_cost output (also used inside optimize_design)."""
    if not card:
        return []
    fails = []
    prod = card.get("product") or {}
    sp = prod.get("species")
    bp = ((out.get("physics") or {}).get("boundary") or {}).get("product") or {}
    got = bp.get(sp) if sp else None
    if sp and not isinstance(got, dict):
        fails.append(f"task card: physics.boundary.product must report {sp}")
    elif sp:
        if prod.get("purity_mol_frac") is not None and float(got.get("mol_frac") or 0) < float(prod["purity_mol_frac"]) - 1e-9:
            fails.append(f"task card: product purity {got.get('mol_frac')} < {prod['purity_mol_frac']}")
        if prod.get("P_bar") is not None and float(got.get("P_bar") or 0) < 0.99 * float(prod["P_bar"]):
            fails.append(f"task card: product delivered at {got.get('P_bar')} bar < {prod['P_bar']} bar")
    cap = (out.get("balances") or {}).get("capacity_t_per_y")
    if card.get("capacity_t_per_y") and (cap is None or abs(float(cap) - card["capacity_t_per_y"]) > 1e-6 * card["capacity_t_per_y"]):
        fails.append(f"task card: capacity_t_per_y {cap} != {card['capacity_t_per_y']}")
    if card.get("purchased_fuel") == "not_allowed":
        for u in (out.get("physics") or {}).get("units", []):
            bought = _thermal_purchase(u)       # any unit: purchased energy that is neither electricity nor cooling
            if bought > 1e-9:
                fails.append(f"task card: {u.get('name')} buys {bought:.3g} GJ/t of fuel or heat; purchased fuel is not "
                             "allowed (heat from off-gas, feed burned as fuel and counted in the feed, recovered heat or "
                             "electricity)")
    return fails


def basis_failures(card, basis):
    if not card:
        return []
    fails = []
    hrs = (basis.get("operating_hours_per_y") or {})
    hv = hrs.get("value") if isinstance(hrs, dict) else hrs
    if card.get("operating_hours_per_y") and (hv is None or abs(float(hv) - card["operating_hours_per_y"]) > 1e-6):
        fails.append(f"task card: basis operating_hours_per_y {hv} != {card['operating_hours_per_y']}")
    return fails


# ------------------------------------------------------------------ separators
def separator_failures(out, structured_only=True):
    fails = []
    for u in (out.get("physics") or {}).get("units", []):
        if u.get("type") != "separation" and u.get("energy_method") != "unitops.separator_energy":
            continue
        pin = u.get("P_in_bar") or (u.get("feed") or {}).get("P_bar")
        raw = u.get("outlet_pressures") or []
        if structured_only:
            outs = [o.get("P_out_bar") for o in raw]
        else:
            if u.get("energy_method") != "unitops.separator_energy":
                continue
            if not isinstance(raw, (list, tuple, dict)):
                fails.append(f"{u.get('name')}: outlet_pressures needs one pressure in bar per outlet")
                continue
            values = raw.values() if isinstance(raw, dict) else raw
            outs = [o.get("P_out_bar") if isinstance(o, dict) else o for o in values]
            if raw and any(isinstance(v, bool) or not isinstance(v, (int, float, str)) for v in outs):
                fails.append(f"{u.get('name')}: outlet_pressures needs a pressure in bar for each outlet")
                continue
        outs = outs or [o.get("P_bar") for o in (u.get("outlets") or [])]
        if not structured_only:
            try:
                if any(not math.isfinite(float(v)) or float(v) <= 0 for v in outs):
                    raise ValueError
            except (TypeError, ValueError):
                fails.append(f"{u.get('name')}: outlet pressures must be finite positive bar values")
                continue
        outs = [float(x) for x in outs if x is not None]
        if not pin or len(outs) < 2 or float(pin) <= 1.5:
            continue
        if u.get("energy_method") == "unitops.separator_energy" and max(outs) < SEP_KEEP * float(pin):
            fails.append(f"{u.get('name')}: every outlet leaves below {SEP_KEEP} x the feed pressure ({_r(pin)} bar; "
                         f"outlets {[_r(x) for x in outs]} bar). A pressure-driven separator lets one stream down; the "
                         "other (PSA product, membrane retentate) keeps the feed pressure. Set that outlet's P_out_bar "
                         "near the feed pressure instead of recompressing it")
    return fails


def _r(x):
    return round(float(x), 3)


# ------------------------------------------------------------------ module outputs
def module_output_failures(ws):
    """.get(key, fallback) on a value returned by an agent module (workspace modules/ or a workspace .py that is not a
    harness copy): a wrong key silently returns the fallback."""
    ws = Path(ws)
    p = ws / "model.py"
    try:
        tree = ast.parse(p.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return []
    local = {q.stem for q in (ws / "modules").glob("*.py")} | {q.stem for q in ws.glob("*.py")}
    local -= HARNESS_FILES | {"model", "atomic", "__init__"}
    alias = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.name.split(".")[-1] in local:
                    alias[a.asname or a.name] = a.name
        elif isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[-1] in local:
            for a in n.names:
                alias[a.asname or a.name] = n.module      # imported function: its calls return module output
    if not alias:
        return []

    def from_module(call):
        f = call.func
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
            return f.value.id in alias
        return isinstance(f, ast.Name) and f.id in alias

    results = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) and from_module(n.value):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    results.add(t.id)
    fails = []
    for n in ast.walk(tree):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "get" and len(n.args) >= 2):
            base = n.func.value
            direct = isinstance(base, ast.Call) and from_module(base)
            if direct or (isinstance(base, ast.Name) and base.id in results):
                key = n.args[0].value if isinstance(n.args[0], ast.Constant) else "?"
                fails.append(f"model.py line {n.lineno}: .get({key!r}, fallback) on a module output; read it as out[{key!r}] "
                             "so a wrong key raises instead of silently using the fallback")
    return sorted(set(fails))


# ------------------------------------------------------------------ records near equilibrium
def x_eq(m, rec):
    """Equilibrium conversion of the key reactant at the record's own T and P; 1.0 when it cannot be computed."""
    try:
        from physics_gate import equilibrium_conversion
        R = m.REACTION
        y = float(rec.get("y_key") or 1.0)
        feed = {R["key"]: 1.0} if y >= 0.999 else {R["key"]: y, "Ar": 1.0 - y}
        return float(equilibrium_conversion(R["nu"], R["key"], feed, float(rec["T_K"]), max(float(rec.get("P_bar") or 1.0), 0.05)))
    except Exception:  # noqa: BLE001
        return 1.0


def saturated(m, rec):
    if getattr(m, "_a27_research", False):
        import a27
        return a27.equilibrium_status(a27.record_limit(m.REACTION, rec), rec.get("X")) == "lower_bound"
    try:
        return float(rec.get("X") or 0) >= SAT_FRAC * x_eq(m, rec)
    except (TypeError, ValueError):
        return False


def _catkey(c):
    return re.sub(r"\s+", "", str(c).lower())


# ------------------------------------------------------------------ transfer checks
def transfer_failures(m, recs, ref):
    """activity_transfer and transfer_spread on the records (at most 40 probes)."""
    live, spread = [], []
    Tp = (ref.get("operating") or {}).get("T_K")
    if not Tp:
        return live, spread
    sat = {i: saturated(m, r) for i, r in enumerate(recs)}
    away = [r for i, r in enumerate(recs) if not sat[i] and abs(float(r["T_K"]) - float(Tp)) > T_AWAY_K][:10]
    responds_r = responds_T = 0
    for r in away:
        try:
            c0 = m.plant_cost(r)["cost_usd_per_t"]
            if abs(m.plant_cost(dict(r, r=r["r"] * 2))["cost_usd_per_t"] - c0) > 1e-9 * abs(c0):
                responds_r += 1
                if abs(m.plant_cost(dict(r, T_K=float(r["T_K"]) + DT_PROBE_K))["cost_usd_per_t"] - c0) > 1e-9 * abs(c0):
                    responds_T += 1
        except Exception:  # noqa: BLE001
            continue
    if responds_r and not responds_T:
        live.append(f"{responds_r} records measured more than {T_AWAY_K:.0f} K from the plant temperature "
                    f"({_r(Tp)} K): their plant cost depends on the lab rate but not on the lab temperature, so the lab "
                    "rate is used as if measured at the plant. Transfer it (e.g. Arrhenius with the apparent activation "
                    "energy from kinetics_fit.apparent_Ea(rec, default))")
    groups = {}
    controlled = getattr(m, "_compare_transfer_conditions", False)
    nominal_temperatures, comparable = {}, set()
    for i, r in enumerate(recs):
        if not sat[i]:
            key = (r["paper"], _catkey(r["catalyst"]))
            if controlled:
                import a27
                nominal_temperatures.setdefault(key, set()).add(round(float(r["T_K"])))
                context = a27.transfer_context(m.REACTION, r)
                if context is None:
                    continue
                key += (context,)
            groups.setdefault(key, []).append(r)
    calls = 0
    for group, rs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        paper, cat = group[:2]
        if calls >= MAX_SPREAD_CALLS:
            break
        Ts = {round(float(r["T_K"])) for r in rs}
        if len(Ts) < 2 or max(Ts) - min(Ts) < 30:
            continue
        by_plant = {}
        limit = min(16, MAX_SPREAD_CALLS - calls) if controlled else 16
        for r in rs[:limit]:
            calls += 1
            try:
                # stability apart: the probe compares activity only (same catalyst, no cycle time)
                price = m.plant_cost(dict(r, t_cycle_h=None, **({"kd_h": None} if "kd_h" in r else {})))
                cc = float(price["parts"].get("catalyst") or 0)
            except Exception:  # noqa: BLE001
                continue
            if cc > 0:
                point = tuple((price.get("operating") or {}).get(k) for k in ("T_K", "P_bar", "per_pass_conversion")) if controlled else ()
                byT = by_plant.setdefault(point, {})
                byT.setdefault(round(float(r["T_K"])), []).append(math.log(cc))
        # one value per lab temperature (geometric mean): scatter at one temperature is data, not the transfer law
        for byT in by_plant.values():
            if len(byT) < 2 or (controlled and max(byT) - min(byT) < 30):
                continue
            vals = [(math.exp(sum(v) / len(v)), T) for T, v in byT.items()]
            if controlled:
                comparable.add((paper, cat))
            hi, lo = max(vals), min(vals)
            if hi[0] / lo[0] > SPREAD_MAX:
                spread.append(f"{paper} {rs[0]['catalyst']}: catalyst cost {lo[0]:.4g} (lab {lo[1]:.0f} K) to "
                              f"{hi[0]:.4g} (lab {hi[1]:.0f} K), {hi[0] / lo[0]:.1f}x > {SPREAD_MAX:.0f}x: one catalyst, one "
                              "plant activity. The transfer law disagrees with this paper's temperature series: convert "
                              "integral records with kinetics_fit.rate_constant(r, X, x_eq) and use the paper's own "
                              "apparent activation energy (kinetics_fit.apparent_Ea(rec, default, x_eq=...)), or anchor "
                              "the catalyst on kinetics_fit.nearest_record(rec, T_plant)")
        if len(spread) >= 8:
            break
    if controlled:
        series = {k for k, ts in nominal_temperatures.items() if max(ts) - min(ts) >= 30}
        m._temperature_transfer_coverage = dict(available_catalysts=len(series), compared_catalysts=len(comparable),
                                               untested=[dict(paper=p, catalyst=c) for p, c in sorted(series - comparable)])
    return live, spread


def source_failures(rows):
    """A design-like parameter with type assumption must be optimised (type=design) or fixed by the task card."""
    fails = []
    for row in rows:
        key = (row.get("parameter") or "")
        typ = (row.get("type") or "").strip().lower()
        k = key.lower()
        designish = k.startswith(("design.", "design_")) or (not k.startswith(NOT_DESIGN) and any(w in k for w in DESIGN_KEYS))
        if typ == "assumption" and designish and "task_card" not in (row.get("note") or "") + (row.get("source") or ""):
            fails.append(f"{key}: a design choice is type=design with low/high and is set by optimize_design; a fixed "
                         "value needs a measured/published source or the task card")
    return fails


def ideal_plant(m, ref=None, candidates=None):
    """plant_cost output with an ideal catalyst at the same design: a catalyst made ideal (IDEAL_R x activity, S = 1,
    no deactivation) from the reference catalyst and from the candidate records (the cheapest ones), the lowest of
    these. Because the plant cost falls with activity and selectivity (check_model), it lies below every candidate's
    own cost, so the catalyst-dependent cost of a ranked catalyst is never negative."""
    ref = ref or m.reference()
    best = None
    for rec in [ref.get("record")] + list(candidates or []):
        if not rec:
            continue
        x = dict(rec)
        x.update(r=float(x.get("r") or 1.0) * IDEAL_R, S=1.0, t_cycle_h=None)
        x.update({k: v for k, v in (("kd_h", None), ("S_by", {})) if k in x})   # A36.2: no decay, no by-products
        try:
            out = m.plant_cost(x)
            if getattr(m, "_a25_accounting", False):
                from a25 import engineering_costed
                engineering_costed(out)
            c = float(out["cost_usd_per_t"])
        except Exception:  # noqa: BLE001
            continue
        if math.isfinite(c) and (best is None or c < best[0]):
            best = (c, out)
    return best[1] if best else None


def ideal_candidates(m, df, n=20):
    """The n cheapest records not near equilibrium, as plant_cost inputs (for ideal_plant)."""
    keep = ("paper", "idx", "catalyst", "T_K", "P_bar", "X", "S", "r", "y_key", "y_cofeed", "t_cycle_h", "components",
            "S_by", "kd_h", "kd_order")
    rows = df.sort_values("cost").to_dict("records")
    out = []
    for r in rows:
        rec = {k: r.get(k) for k in keep if k in r}
        if not saturated(m, rec):
            out.append(rec)
        if len(out) >= n:
            break
    return out


def ideal_cost(m, ref=None, candidates=None):
    """Plant cost with an ideal catalyst at the same design; cost - ideal_cost is the catalyst-dependent cost."""
    out = ideal_plant(m, ref, candidates)
    try:
        return float(out["cost_usd_per_t"]) if out else None
    except (KeyError, TypeError, ValueError):
        return None


def canonical_map(params, product=None):
    """{canonical key: [PARAMS keys]} for a model: exact canonical names first, otherwise the generic name patterns
    (reactor temperature/pressure, per-pass conversion, recovery of the product) used before A22."""
    keys = list(params)
    low = {k: k.lower() for k in keys}
    prod = (product or "").lower()
    out = {}
    for c in CANON:
        if c in params:
            out[c] = [c]
    pats = {"design.reactor_T_K": (r"(reactor|reaction|bed)_?(t_k|temperature)", r"max|min|inlet|outlet|ambient|feed"),
            "design.reactor_P_bar": (r"(reactor|reaction|bed)_?(p_bar|pressure)", r"drop|max|min|feed|tail"),
            "design.per_pass_conversion": (r"(per_pass|single_pass|pass)_?conversion|conversion_?per_pass", r"max|min"),
            "design.product_recovery": (r"recovery", r"heat|energy|tail|purge|reactant")}
    import re as _re
    for c, (pat, neg) in pats.items():
        if c in out:
            continue
        hits = [k for k in keys if (low[k].startswith(("design", "process", "reactor", "separation", "psa")) or "design" in low[k])
                and _re.search(pat, low[k]) and not _re.search(neg, low[k])]
        if c == "design.product_recovery":
            named = [k for k in hits if prod and _re.search(r"(^|[._])" + _re.escape(prod) + r"([._]|$)", low[k])]
            generic = [k for k in hits if _re.search(r"(^|[._])product_recovery|recovery_product", low[k])]
            hits = named or generic or (hits if len(hits) == 1 else [])
        if hits:
            out[c] = hits
    return out


def envelope_failures(rows, m, ref, recs):
    """The four canonical settings are declared; design bounds stay inside the general envelopes; the reactor
    temperature stays near the records; the per-pass conversion keeps a margin to equilibrium."""
    fails = []
    by = {r.get("parameter"): r for r in rows}
    for c in CANON:
        if c not in by:
            fails.append(f"{c}: declare it in sources.csv under this name (type=design with low/high, or low = value = "
                         "high with a note when the process has no such freedom) and read it from PARAMS")
        elif c not in m.PARAMS:
            fails.append(f"{c}: in sources.csv but not in PARAMS")
    Ts = [float(r["T_K"]) for r in recs if r.get("T_K")]
    env = dict(ENVELOPE)
    if Ts:
        env["design.reactor_T_K"] = (min(Ts) - T_WINDOW_K[0], max(Ts) + T_WINDOW_K[1])
    for key, row in by.items():
        k = (key or "").lower()
        typ = (row.get("type") or "").strip().lower()
        if typ in ("measured", "published"):
            continue                      # a cited value or range may lie outside the general envelope
        lim = env.get(key) or next((v for w, v in env.items() if not w.startswith("design.") and w in k
                                    and k.startswith(("design", "process", "separation", "heat"))), None)
        if not lim:
            continue
        lo, hi = lim
        vals = [row.get(x) for x in ("low", "value", "high")]
        try:
            vals = [float(v) for v in vals if v not in (None, "")]
        except ValueError:
            continue
        if vals and (min(vals) < lo - 1e-12 or max(vals) > hi + 1e-12):
            fails.append(f"{key}: low/value/high {vals} outside the general range [{lo:.4g}, {hi:.4g}] "
                         "(A22 envelope; a measured/published source may set a wider range)")
    # a canonical setting declared with a range must act on the plant (declared but unused is a silent fixed value)
    for c in CANON:
        row = by.get(c)
        if not row or c not in m.PARAMS or (row.get("type") or "").strip().lower() != "design":
            continue
        try:
            lo, hi = float(row["low"]), float(row["high"])
        except (KeyError, TypeError, ValueError):
            continue
        if hi - lo <= 1e-12 * max(1.0, abs(hi)):
            continue
        old = m.PARAMS[c]
        try:
            costs = []
            for v in (lo, hi):
                m.PARAMS[c] = v
                try:
                    costs.append(float(m.reference()["cost_usd_per_t"]))
                except Exception:  # noqa: BLE001
                    costs.append(None)
        finally:
            m.PARAMS[c] = old
        if None not in costs and abs(costs[0] - costs[1]) <= 1e-9 * abs(costs[0]):
            fails.append(f"{c}: moving it over its range [{lo:g}, {hi:g}] does not change the reference cost; the model "
                         "must read it from PARAMS where the plant uses it (or declare low = value = high)")
    try:
        T, P = (ref.get("operating") or {}).get("T_K"), (ref.get("operating") or {}).get("P_bar")
        X = (ref.get("operating") or {}).get("per_pass_conversion")
        reaction_ledger = ((ref.get("accounting") or {}).get("engineering") or {}).get("reaction")
        if reaction_ledger:
            X = reaction_ledger["primary_conversion"]
        if T and P and X:
            if getattr(m, "_a27_research", False):
                from physics_gate import equilibrium_conversion
                feed = ref["physics"]["reactor"]["feed_mol_frac"]
                xe = min(equilibrium_conversion(m.REACTION["nu"], m.REACTION["key"], feed, probe, P)
                         for probe in (T - APPROACH_K, T + APPROACH_K))
                feed_basis = "reactor inlet feed"
            else:
                xe = min(x_eq(m, dict(T_K=T - APPROACH_K, P_bar=P, y_key=1.0)), x_eq(m, dict(T_K=T + APPROACH_K, P_bar=P, y_key=1.0)))
                feed_basis = "pure key feed"
            if X > xe + 1e-9:
                fails.append(f"per-pass conversion {X:.4g} > {xe:.4g}, the equilibrium conversion with a "
                             f"{APPROACH_K:.0f} K approach at the plant ({T:.1f} K, {P:.3g} bar, {feed_basis})")
    except Exception:  # noqa: BLE001
        pass
    return fails


def hours(ws):
    card = _json(Path(ws) / CARD_FILE) or {}
    return float(card.get("operating_hours_per_y") or 8000.0)


def wrap_model(m, ws):
    """A22: capital of every plant_cost / reference output from the fixed program (capex_fixed.py); A23 builds get the
    harness equipment list and accounting instead (a23.wrap_model)."""
    import a23
    if a23.on_ws(ws):
        return a23.wrap_model(m, ws)
    import capex_fixed
    return capex_fixed.wrap(m, hours(ws))


HEAT_TYPES = ("furnace", "fired_heater", "heater", "boiler", "regenerator")
ENERGY_TOL = (0.05, 0.5)        # relative, absolute USD/t


def _thermal_purchase(u):
    """Purchased energy of a unit that is not electricity: GJ/t."""
    bought = float(u.get("purchased_energy_GJ_per_t") or 0)
    power = float(u.get("power_GJ_per_t") or u.get("electricity_GJ_per_t") or 0)
    cooling = u.get("service") == "cooling" or float(u.get("cooling_duty_GJ_per_t") or 0) > 0
    return 0.0 if (bought <= 1e-9 or power > 1e-12 or cooling) else bought


def energy_failures(out, ws):
    """Purchased heat sits in a heating unit; the energy part prices the energy ledger at the price table."""
    fails = []
    units = (out.get("physics") or {}).get("units", [])
    for u in units:
        t = _thermal_purchase(u)
        typ = str(u.get("type", "")).lower()
        if t > 1e-9 and typ not in HEAT_TYPES and u.get("boundary_role") not in ("utilities",):
            fails.append(f"{u.get('name')} ({typ}) buys {t:.3g} GJ/t of heat: purchased heat belongs to a fired heater, "
                         "boiler or utility unit (type furnace/heater/boiler), not to a heat exchanger or process unit")
    pr = (_json(Path(ws) / "prices.json", {}) or {}).get("prices") or {}

    def price(*names):
        for n in names:
            v = pr.get(n)
            if isinstance(v, dict) and isinstance(v.get("value"), (int, float)):
                return float(v["value"]), str(v.get("unit", ""))
        return None, ""
    pe, ue = price("electricity")
    pf, uf = price("natural_gas", "fuel_gas")
    if pe is None or pf is None:
        return fails
    pe_gj = pe / 3.6 if "mwh" in ue.lower() else pe / 0.0036 if "kwh" in ue.lower() else pe
    elec = sum(float(u.get("power_GJ_per_t") or u.get("electricity_GJ_per_t") or 0) for u in units)
    heat = sum(_thermal_purchase(u) for u in units)
    expect = elec * pe_gj + heat * pf
    got = float((out.get("parts") or {}).get("energy") or 0)
    if expect > 0 and abs(got - expect) > max(ENERGY_TOL[0] * expect, ENERGY_TOL[1]):
        fails.append(f"parts.energy {got:.4g} USD/t differs from the energy ledger priced at the price table "
                     f"({elec:.4g} GJ/t electricity x {pe_gj:.4g} USD/GJ + {heat:.4g} GJ/t purchased heat x {pf:.4g} USD/GJ "
                     f"= {expect:.4g} USD/t): price final electricity (power, not primary energy) and purchased fuel once; "
                     "report an energy item that is neither (steam, refrigeration) in its unit's power or purchased fields")
    return fails


# Attention rule (user 2026-11-27: use the agent's strengths, no over-defence, spend tokens where they change the result).
# Value of information of an item = V = |C(high) - C(low)| / C_ref over its stated range (sensitivity / assumption probe).
VOI_ACT, VOI_NOTE = 5.0, 1.0      # % of the reference cost: >= 5 act (evidence or model work), 1-5 one check, < 1 accept
OUT_OF_RANGE_PCT = 1e4           # a swing above 100 x the reference: the model fails inside the stated range


def tier(swing_pct, ranking_changes=False):
    if swing_pct is None:
        return "check"
    if swing_pct >= OUT_OF_RANGE_PCT:
        return "model_breaks"
    if swing_pct >= VOI_ACT or ranking_changes:
        return "act"
    return "check" if swing_pct >= VOI_NOTE else "accept"


def focus(sens):
    """Priority list from sensitivity.json: largest value of information first; < 1 % items are summarised, not listed."""
    rows = []
    for p in sens.get("parameters", []) or []:
        sw = p.get("cost_swing_pct")
        ch = bool(p.get("cheapest_changes") or p.get("matched_changes")) or (
            p.get("min_spearman") is not None and p["min_spearman"] < 0.9)
        rows.append(dict(parameter=p.get("parameter"), cost_swing_pct=sw, ranking_changes=ch, tier=tier(sw, ch)))
    order = {"model_breaks": 0, "act": 1, "check": 2, "accept": 3}
    rows.sort(key=lambda r: (order[r["tier"]], -(r["cost_swing_pct"] or 0)))
    return dict(rule="V = |C(high) - C(low)| / C_ref over the stated range: >= 5 % or a changed ranking -> act (evidence "
                     "or model work); 1-5 % -> one check; < 1 % -> accepted as a stated uncertainty, no turn needed; "
                     "> 100 x C_ref -> the model fails inside the stated range: fix the model or narrow the range with "
                     "evidence",
                items=[r for r in rows if r["tier"] != "accept"][:12],
                accepted=sum(1 for r in rows if r["tier"] == "accept"))


def focus_debts(items, previous_items):
    """Evidence-debt items below the 1 % value-of-information threshold are kept as stated uncertainties by the
    harness; an item answered before keeps its answer while its cost swing stays within 20 % (relative) of the swing it
    was answered at, so a model edit does not reopen every answered item."""
    prev = {x.get("item"): x for x in previous_items or []}
    for x in items:
        if x.get("status") != "open":
            continue
        sw = float(x.get("cost_swing_pct") or 0)
        p = prev.get(x.get("item"))
        if p and p.get("status") in ("kept_as_uncertainty", "narrowed"):
            psw = float(p.get("cost_swing_pct") or 0)
            if abs(sw - psw) <= max(0.2 * abs(psw), 0.5):
                x.update({k: p[k] for k in ("status", "note", "evidence") if k in p})
                x["carried_over"] = True
                continue
        if sw < VOI_NOTE:
            x.update(status="kept_as_uncertainty", carried_over=False,
                     note=f"A22 focus: cost swing {sw:.2f} % of the reference over the stated range is below the 1 % "
                          "value-of-information threshold; kept as a stated uncertainty",
                     evidence="assess_assumptions probe (harness)")
        elif sw >= OUT_OF_RANGE_PCT:
            x["note"] = ("the model fails inside the stated range (cost swing above 100 x the reference): fix the model "
                         "or narrow the range with evidence")
    return items


def check(h, m, ref, recs):
    """All A22 gate failures for check_model: {name: [messages]}."""
    import csv
    card = _json(h.ws / CARD_FILE)
    out = {"module_outputs": module_output_failures(h.ws), "separator_pressure": separator_failures(
               ref, structured_only=getattr(h, "amendment", "") < development_gate.A276),
           "capital_sizing": list((ref.get("capex_program") or {}).get("unsized") or []),
           "energy_ledger": energy_failures(ref, h.ws),
           "task_card": card_failures(card, ref) + basis_failures(card, _json(h.ws / "basis.json", {}) or {})}
    if getattr(h, "amendment", "") < "A27.6":
        out["high_impact_sources"] = __import__("a22_impact").high_assumptions(h.ws)
    off = disabled(card)
    if "activity" not in off:          # A36: no rate transfer check when activity is switched off
        live, spread = transfer_failures(m, recs, ref)
        out["activity_transfer"], out["transfer_spread"] = live, spread
    out["disabled_properties"] = disabled_failures(m, ref, off)
    sp = h.ws / "sources.csv"
    if sp.exists():
        with sp.open(encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        out["design_variables"] = source_failures(rows)
        out["design_envelope"] = envelope_failures(rows, m, ref, recs)
    return {k: v for k, v in out.items() if v}


# ------------------------------------------------------------------ ranking
def ranking(m, df, ref):
    """Near-tie group over catalysts (best non-saturated record each), catalyst share of the cost."""
    import pandas as pd
    d = df.copy()
    modern = getattr(m, "_a27_research", False)
    d["saturated"] = (d.lab_equilibrium_status == "lower_bound" if modern and "lab_equilibrium_status" in d
                      else [saturated(m, r) for r in d.to_dict("records")])
    d["catkey"] = [_catkey(c) for c in d.catalyst]
    ok = d[~d.saturated]
    if ok.empty:
        empty = dict(status="no unsaturated record", n_saturated=int(d.saturated.sum()))
        if modern:
            empty["n_costed"] = len(d)
        return empty
    best = ok.loc[ok.groupby(["paper", "catkey"]).cost.idxmin()].sort_values("cost")
    c0 = float(best.cost.iloc[0])
    ideal = ideal_cost(m, ref, ideal_candidates(m, d))
    if ideal is None or ideal > c0 * (1 + 1e-9):
        ideal = 0.0                       # no ideal plant: rank on the total cost
    ideal = min(ideal, c0)
    dep0 = c0 - ideal                     # 0 when the cheapest catalyst is already ideal at this design
    tie = best[best.cost - ideal <= dep0 * (1 + TIE_DEP_REL) + DEP_FLOOR * ideal]
    share = lambda row: (float(getattr(row, "part_catalyst", 0) or 0) / float(row.cost)) if row.cost else None   # noqa: E731
    group = [dict(paper=r.paper, catalyst=r.catalyst, T_C=round(float(r.T_K) - 273.15), cost=round(float(r.cost), 2),
                  catalyst_dependent=round(float(r.cost) - ideal, 3),
                  catalyst_share=round(share(r), 5) if share(r) is not None else None) for r in tie.itertuples()]
    ref_parts = ref.get("parts") or {}
    rc = float(ref.get("cost_usd_per_t") or 0)
    deps = (best.cost - ideal).tolist()
    coverage = {}
    if modern and "lab_equilibrium_status" in d:
        coverage = dict(n_unassessed=int((d.lab_equilibrium_status == "unassessed").sum()),
                        leading_unassessed=int((tie.lab_equilibrium_status == "unassessed").sum()))
    return dict(**coverage, tie_rel=TIE_DEP_REL, basis="catalyst-dependent cost = plant cost - plant cost with an ideal catalyst",
                ideal_plant_cost=round(ideal, 2), ideal_plant_cost_exact=ideal, n_costed=int(len(d)), n_saturated=int(d.saturated.sum()),
                n_catalysts=int(len(best)), cheapest_cost=round(c0, 2), best_catalyst_dependent=round(dep0, 3),
                catalyst_dependent_median=round(float(sorted(deps)[len(deps) // 2]), 3),
                catalyst_dependent_share_of_cost=round(dep0 / c0, 5) if c0 else None,
                leading_group=group if modern else group[:30], leading_group_size=len(group),
                runner_up_outside=(dict(catalyst=best.iloc[len(tie)].catalyst, paper=best.iloc[len(tie)].paper,
                                        cost=round(float(best.iloc[len(tie)].cost), 2),
                                        catalyst_dependent=round(float(best.iloc[len(tie)].cost) - ideal, 3))
                                   if len(best) > len(tie) else None),
                reference_catalyst_share=round(float(ref_parts.get("catalyst", 0) or 0) / rc, 5) if rc else None,
                spread_best_to_median_pct=round(100 * (float(best.cost.median()) - c0) / c0, 3),
                note=("catalysts in the leading group differ by less than the tie tolerance; the group, not a single "
                      "catalyst, is the result"))


def group_of(costs, ideal=0.0, tol=TIE_DEP_REL):
    """Leading group of a list [(catalyst, cost)] on the catalyst-dependent cost (cost - ideal)."""
    ok = [(c, v) for c, v in costs if v is not None]
    if not ok:
        return set()
    best = {}
    for c, v in ok:
        best[_catkey(c)] = min(v, best.get(_catkey(c), math.inf))
    c0 = min(best.values())
    ideal = min(ideal, c0) if (ideal is not None and ideal <= c0 * (1 + 1e-9)) else 0.0
    return {k for k, v in best.items() if v - ideal <= (c0 - ideal) * (1 + tol) + DEP_FLOOR * ideal}


def rank_changed(before, after, ideal_before=0.0, ideal_after=0.0):
    """A fix changes the ranking only when the leading groups (catalyst-dependent cost) before and after do not
    overlap."""
    return not (group_of(before, ideal_before) & group_of(after, ideal_after))


# ------------------------------------------------------------------ finish
def finish_errors(h):
    errs = []
    d = _json(h.ws / "design_opt.json")
    if d is None:
        return ["run optimize_design and adopt its optimum (A22: the reference plant is at the design optimum)"]
    if d.get("status") != "ok" or not d.get("optimum"):
        why = (d.get("rejected_points") or [{}])[0].get("reason", "")[:200]
        return [f"optimize_design found no feasible point ({d.get('status')}; first rejection: {why}): fix the model or "
                "the design bounds and rerun optimize_design"]
    opt = (d.get("optimum") or {}).get("cost_usd_per_t")
    mc = _json(h.ws / "model_check.json", {}) or {}
    rc = ((mc.get("reference") or {}).get("cost"))
    if opt and rc and rc > opt * (1 + OPT_REL):
        errs.append(f"reference cost {rc:.6g} is more than {100 * OPT_REL:.0f} % above the design optimum {opt:.6g} "
                    "(design_opt.json): adopt the optimum in sources.csv, or rerun optimize_design if the model changed")
    import a22_impact
    fingerprint = h._fingerprint() if getattr(h, "amendment", "") >= "A27.6" else None
    errs += a22_impact.high_assumptions(h.ws, fingerprint)
    an = _json(h.ws / "analysis.json", {}) or {}
    rk = an.get("a22_ranking") or {}
    all_lower_bounds = (getattr(h, "amendment", "") >= "A27" and rk.get("status") == "no unsaturated record"
                        and rk.get("n_costed", 0) > 0 and rk["n_costed"] == rk.get("n_saturated"))
    if "ideal_plant_cost" not in rk and not all_lower_bounds:
        errs.append("rerun run_analysis (A22 near-tie ranking missing)")
    return errs


def report_lines(ws):
    an = _json(Path(ws) / "analysis.json", {}) or {}
    rk = an.get("a22_ranking") or {}
    if not rk.get("leading_group"):
        if rk.get("n_costed") and rk.get("status") == "no unsaturated record":
            return [f"All {rk['n_costed']} costed records have near-equilibrium rates. Their plant costs remain in costs.csv.", ""]
        return []
    L = ["## Leading group (A22, catalyst-dependent cost)", "",
         f"Catalyst-dependent cost = plant cost minus the plant cost with an ideal catalyst ({rk.get('ideal_plant_cost')} "
         f"USD/t at the same design). Best catalyst: {rk.get('best_catalyst_dependent')} USD/t "
         f"({100 * (rk.get('catalyst_dependent_share_of_cost') or 0):.3g} % of its plant cost); median catalyst "
         f"{rk.get('catalyst_dependent_median')} USD/t. Leading group (within {100 * rk['tie_rel']:.0f} % of the best "
         f"catalyst-dependent cost): {rk['leading_group_size']} of {rk['n_catalysts']}; records near equilibrium (lower "
         f"bounds, not ranked): {rk['n_saturated']} of {rk['n_costed']}.", ""]
    if rk.get("n_unassessed"):
        L += [f"The measured feed or pressure was insufficient for an equilibrium assessment in {rk['n_unassessed']} "
              f"costed records. The leading group contains {rk['leading_unassessed']} entries with that status.", ""]
    L += ["| catalyst | paper | lab T (°C) | catalyst-dependent (USD/t) | plant cost (USD/t) |" if "n_unassessed" in rk
          else "| catalyst | paper | T (°C) | catalyst-dependent (USD/t) | plant cost (USD/t) |", "|---|---|---|---|---|"]
    L += [f"| {g['catalyst']} | {g['paper']} | {g['T_C']} | {g.get('catalyst_dependent')} | {g['cost']} |"
          for g in rk["leading_group"][:15]]
    ru = rk.get("runner_up_outside")
    if ru:
        L += ["", f"First catalyst outside the group: {ru['catalyst']} ({ru['paper']}), catalyst-dependent "
                  f"{ru.get('catalyst_dependent')} USD/t."]
    return L + [""]


# ------------------------------------------------------------------ review
CHECKLIST_C3 = ("C3", "Kinetics and extrapolation: the rate law and its parameters have sources; the report states the "
                "range of the records (T, P, conversion), the plant condition, the basis of the extrapolation and its "
                "bounds (program_checks P6). The absence of direct measurements at the plant condition is NOT a "
                "failure: modelling extrapolates. fail only when the extrapolation is not stated, or when it is "
                "physically inconsistent (wrong sign or order of magnitude against the records), or when the sensitivity "
                "results show the reference cost moving by >= 5 % or the leading group changing over the stated range "
                "and the report does not bound its conclusion accordingly.")
CRITIC_ADD = """
Grade by consequence (A22): fail an item only for a defect that could change physical feasibility, the reference cost
by more than about 1 %, the leading group of catalysts, or a main conclusion. 'impact_map' lists the HIGH parameters
(elasticity |E| >= 0.1 or moving the ranking) and HIGH cost parts: a remark on anything else goes to notes. Missing direct validation at the plant
condition, small deviations and wording go to notes. Do not ask for experiments or data that the literature does not
contain."""

LITERATURE_STOP = ("When the catalyst-dependent cost is below 1 % and the leading\n"
                   "group is set, the literature tools are closed: more papers cannot change the result.")
PROMPT = """

A22 consistency: check_model also checks that values read from your modules use out['key'] (no .get fallback), that
records measured away from the plant temperature are transferred through their lab temperature, that one catalyst's
temperature series maps to one plant activity (spread <= 10x; kinetics_fit.apparent_Ea(rec, default) gives the
apparent activation energy fitted on that paper's own records), that a pressure-driven separator keeps one outlet near
the feed pressure, and the task card. kinetics_fit.py (read-only, in the workspace) has rate_constant(r, X, x_eq) for
integral records, apparent_Ea(rec, default, x_eq=f) fitted on the paper's own temperature series, and
nearest_record(rec, T_plant) to anchor a catalyst on its measurement nearest the plant. Records near equilibrium (X >= 0.9 X_eq) are lower bounds and are not ranked.
Design choices (temperatures, pressures, recoveries, splits, conversions) are type=design and set by optimize_design;
finish needs the reference within 1 % of the design optimum. Ranking is on the catalyst-dependent cost (plant cost minus
the plant cost with an ideal catalyst at the same design); the result is the leading group (within 10 % of the best
catalyst-dependent cost), not a single catalyst. Cost metrics have three names, never one 'attribution': variance
attribution (share of the spread of the record costs), one-factor perturbation (USD/t for one fixed step at the
reference) and counterfactual contribution (Shapley split of a catalyst's cost difference to the reference); run_analysis
computes all three and draws the cost-breakdown and ranking figures; quote them by these names in the report. Review: answer major issues by fixing or rejecting with evidence; minor
issues may be deferred with a one-line reason; a missing direct validation of an extrapolation is not a defect when the
extrapolation and its bounds are stated.

Impact map (after check_model passes; impact_map.json, run_state.json, one line after every turn): cost-part shares,
elasticity E = (C(1.1 p) - C(0.9 p)) / (0.2 C) of every parameter, the parameters that move the ranking. HIGH (|E| >= 0.1
or moves the ranking): measured/published source, or type=design (optimised); LOW: a typical value with a one-line note
is enough (no low/high). Take review issues in map order. """ + LITERATURE_STOP + """
Attention rule (value of information): V = |C(high) - C(low)| / C_ref of an item over its stated range, as
run_sensitivity and assess_assumptions report it (focus.json lists the items in order). V >= 5 % or a changed ranking:
worth evidence or model work; 1-5 %: one check; < 1 %: the harness keeps it as a stated uncertainty, do not spend turns
on it; a swing above 100 x C_ref means the model breaks inside the range: fix that first. check_model gates come before
everything. Prefer one decisive calculation to many small reads, and short report text to caveats: state the result and
the numbers that bound it.
Capital is computed by the harness (capex_fixed.py): it sizes every unit from your physics fields (compressor/pump
power_GJ_per_t; heater duty; exchanger duty; reactor catalyst_kg or inlet_kmol_per_t; separation feed {kmol_per_t,
P_bar}; columns also stages and reflux_ratio) and prices it with Turton correlations; do not spend turns on capital
shares or plant totals. Purchased heat belongs to a heater/boiler unit; parts.energy is the ledger priced at the price
table (final electricity, purchased fuel).

""" + RECOMMENDED
