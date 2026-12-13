"""Amendment A23 (user 2026-11-28): harness equipment list, independent engineering accounting and systematic error
handling. On for V3.6+ builds stamped amendment >= "A23" (keeps A16-A22, which stay on). Generic: no reaction, catalyst
or plant names. Motivated by the A22 blind round (nh3dec_a22_r1b/r2/r3; evaluation/blind3_a22, PROJECT_STATE 2026-11-28):

1 Equipment list and accounting by the harness (equipment_auto.py): the equipment is identified from the unit fields,
  the reactor, the heat and pressure closures and the unit-operation trace, not from the agent's type labels; capital,
  energy (one primary basis), balances and the cost total are written by the harness. Closure items and material traced
  unit operations without a physics unit fail check_model ('equipment').
2 Cross-run contamination (model_isolation.py): every load of a build's model.py runs on fresh private copies of the
  library; a model that replaces a library function or table fails check_model ('library_patch'); evaluators load every
  build in isolation and with the accounting of the build's own amendment.
3 Numerical cliffs (impact map): a parameter is moved by +-10 % only inside its valid range; when a step leaves the
  range the model refuses (a recovery above 1, a conversion past equilibrium, a separator outlet above its feed), the
  step is shortened (5, 2, 1 %) or the elasticity is taken from the valid side, and the refusal is recorded as the
  parameter's domain limit. UNSTABLE ("model breaks") is kept for a model that fails on both sides at 1 % or whose
  elasticity exceeds 100.
4 Exception handling: one build or one target that raises in an evaluation is recorded with its error and the others
  are evaluated; the accounting records its failures instead of raising where the plant output is still priceable.
"""
import json
from contextvars import ContextVar
from pathlib import Path

import a32

A23 = "A23"
FURNACE_DUTY_AMENDMENT = "A23.1"
HERE = Path(__file__).resolve().parent
STEPS = (1.0, 0.5, 0.2, 0.1)          # fractions of the base step tried in turn on each side


def stamp(ws):
    try:
        return json.loads((Path(ws) / "build_version.json").read_text(encoding="utf-8")).get("amendment", "") or ""
    except (OSError, ValueError):
        return ""


def a23_on(h):
    import a22
    return a22.a22_on(h) and getattr(h, "amendment", "") >= A23


def on_ws(ws):
    return stamp(ws) >= A23


def _card(ws):
    try:
        return json.loads((Path(ws) / "task_card.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def wrap_model(m, ws):
    """Make m.plant_cost and m.reference return the harness accounting (idempotent)."""
    import equipment_auto
    import model_isolation as mi
    import a24
    import a25
    import a35
    import a26
    import a27
    import development_gate
    import fresh_feed
    if getattr(m, "_a23_wrapped", False):
        return m
    card = _card(ws)
    hours = float(card.get("operating_hours_per_y") or 8000.0)
    cap = card.get("capacity_t_per_y")
    version = stamp(ws)
    furnace_duty = version >= FURNACE_DUTY_AMENDMENT
    engineering = version >= a24.A24
    fresh = version >= a25.VERSION
    physical_routing = version >= a26.VERSION
    issued = ContextVar("harness_accounting", default=None)
    if engineering:
        flowsheet = json.loads((Path(ws) / "flowsheet.json").read_text(encoding="utf-8"))
        prices = json.loads((Path(ws) / "prices.json").read_text(encoding="utf-8"))["prices"]
    revision_351 = a35.revision_351(version)
    common_feed_prices = development_gate.at_least(version, 30)
    if common_feed_prices:
        feed_params = fresh_feed.parameters(Path(ws) / "sources.csv")
    if physical_routing:
        feeds = equipment_auto._basis_feeds(ws)

    def wrapped(fn, reference=False):
        def call(*a, **k):
            results = issued.get() if fresh else None
            token = issued.set([]) if fresh and results is None else None
            try:
                return account_call(results if token is None else issued.get(), *a, **k)
            finally:
                if token is not None:
                    issued.reset(token)

        def account_call(results, *a, **k):
            outer = mi.trace_active()
            if not outer:
                mi.start_trace()
            try:
                out = fn(*a, **k)
                calls = mi.peek()
            finally:
                if not outer:
                    mi.stop_trace()
            closure, suppressed = None, ()
            if results is not None and isinstance(out, dict) and out.get("accounting"):
                acc = out["accounting"]
                if all(acc is not item for item in results):
                    out = dict(out)
                    out.pop("accounting")
            if engineering and isinstance(out, dict) and not out.get("accounting"):
                rec = out.get("record", {}) if reference else (a[0] if a else k.get("rec", {}))
                closure, suppressed = a24.diagnose(out, m.REACTION, rec, m.PARAMS, prices, flowsheet,
                                                   fixed_prices=revision_351)
                if common_feed_prices:
                    closure["fresh_feed"] = fresh_feed.account(out["physics"]["boundary"], prices, m.PARAMS, feed_params)
                if physical_routing:
                    a26.apply(closure, suppressed, out["physics"], flowsheet, feeds,
                              named_reactor=version >= development_gate.A276,
                              reactants=(a32.reactants(m.REACTION)          # A32: reactants only
                                         if development_gate.at_least(version, 32) else None))
            evaluated_capacity = getattr(m, "_comparison_capacity_t_per_y", None) or cap
            result = equipment_auto.account(out, ws, hours, evaluated_capacity, calls, furnace_duty=furnace_duty,
                                            engineering=closure, suppressed=suppressed, size_knockout=physical_routing,
                                            declared_services=revision_351)
            if physical_routing and closure is not None:
                closure["capital_scope"] = a26.capital_scope(result["physics"], result["accounting"]["equipment"])
            if results is not None and isinstance(result, dict):
                results.append(result.get("accounting"))
            return result
        call.__name__ = getattr(fn, "__name__", "plant_cost")
        call.__wrapped__ = fn
        return call
    m.plant_cost, m.reference = wrapped(m.plant_cost), wrapped(m.reference, reference=True)
    m._a25_accounting = fresh
    m._a27_research = version >= a27.VERSION
    m._compare_transfer_conditions = version >= a27.DECISION_VERSION
    m._a23_wrapped = True
    m._capex_fixed = True
    return m


def load_build(ws, name=None, quiet=True):
    """A build's model loaded in isolation and wrapped by its own amendment's accounting (A23 accounting, A22 capital
    program, or none)."""
    import model_isolation as mi
    m = mi.load(ws, name=name, quiet=quiet)
    s = stamp(ws)
    if s >= A23:
        wrap_model(m, ws)
    elif s >= "A22" and (Path(ws) / "task_card.json").exists():
        import capex_fixed
        capex_fixed.wrap(m, float(_card(ws).get("operating_hours_per_y") or 8000.0))
    return m


def check(h, m, ref):
    """A23 gate failures for check_model: {name: [messages]}."""
    out = {}
    patches = getattr(m, "_library_patches", None) or []
    if patches:
        out["library_patch"] = [f"model.py replaces the harness library ({', '.join(patches[:6])}): library functions and "
                                "tables are read-only; write your own function in model.py or modules/ instead"]
    acc = (ref or {}).get("accounting") or {}
    if acc.get("failures"):
        out["equipment"] = list(acc["failures"])
    return out


# ------------------------------------------------------------------ bounded impact-map steps
def bounded_elasticity(m, k, v, C, step, cost_fn):
    """(E or None, unstable, note): +-step inside the valid range of parameter k (value v, reference cost C)."""
    side = {}
    errs = {}
    for sgn in (1, -1):
        for f in STEPS:
            s = step * f
            m.PARAMS[k] = v * (1 + sgn * s)
            try:
                c, err = cost_fn(m)
            finally:
                m.PARAMS[k] = v
            if c is not None:
                side[sgn] = (s, c)
                break
            errs.setdefault(sgn, err)
    if not side or not C:
        return None, True, "model fails on both sides within 1 % of this value: " + "; ".join(
            f"{'+' if s > 0 else '-'}: {e}" for s, e in errs.items())[:300]
    if 1 in side and -1 in side:
        (sp, cp), (sm, cm) = side[1], side[-1]
        E = (cp - cm) / ((sp + sm) * C)
    else:
        sgn = next(iter(side))
        s, c = side[sgn]
        E = (c - C) / (sgn * s * C)
    note = ""
    lim = [f"{'+' if s > 0 else '-'}{100 * step:g} % refused ({e})" for s, e in errs.items()]
    if lim:
        used = ", ".join(f"{'+' if s > 0 else '-'}{100 * side[s][0]:.3g} %" for s in sorted(side, reverse=True))
        note = "domain limit: " + "; ".join(lim)[:260] + f"; elasticity from {used}"
    import a22_impact
    unstable = abs(E) > a22_impact.UNSTABLE_E
    if unstable:
        note = (note + "; " if note else "") + "model explodes within the valid range"
    return E, unstable, note


PROMPT = """
A23 (harness equipment list and accounting): the harness identifies the equipment from your physics units and prices it;
you do not write equipment lists, capital totals or balance totals, and the type label of a unit does not decide its
price. It reads each unit's physical fields: shaft power (power_GJ_per_t) -> compressor or pump; fuel burned
(internal_fuel_GJ_per_t, fuel_fired_GJ_per_t, purchased_fuel_GJ_per_t) -> fired heater on heat_duty_GJ_per_t; electricity
that drives no shaft and cools nothing (electricity_GJ_per_t) -> electric heater; recovered_heat_GJ_per_t and
cooling_duty_GJ_per_t -> heat exchangers; separation feed {kmol_per_t, P_bar} with outlets -> vessels (columns: stages);
the physics reactor -> reactor vessel (catalyst_kg). It also closes the balances: the heat that enters an endothermic
reactor needs heating units, a reactor above the fresh-feed pressure needs a pump or compressor, and every unitops
compressor/pump/fired_heater/heat_recovery/cooling_utility/steam_generation call your plant_cost makes must appear as a
physics unit of the same size; what is missing is priced and fails check_model ('equipment').
Energy is put on one basis by the harness: electricity in electricity_GJ_per_t (final, as bought), fuel in the fuel
fields; balances.energy_GJ_per_t = purchased fuel + electricity / 0.38; parts.energy = final electricity x electricity
price + purchased fuel x fuel price. balances.capex_usd, capacity, hours and parts.capital come from the harness too.
The library (unitops, unitops_equipment, physics_gate, mkm_solver, kinetics_fit) is read-only: replacing one of its
functions or tables fails check_model ('library_patch'); write your own function instead.
The impact map moves a parameter by +-10 % only inside its valid range and reports where your model refuses a value
(domain limit); UNSTABLE means the model fails or explodes inside its valid range.
"""


def install(h):
    import a24
    import a26
    import a35
    if getattr(h, "amendment", "") >= FURNACE_DUTY_AMENDMENT:
        furnace = ("\nFor a fired heater, record absorbed thermal duty as heat_duty_GJ_per_t. "
                         "Record the fuel split separately and use power_GJ_per_t only for actual shaft work. "
                         "Furnace capital is checked against absorbed duty, including heat supplied by internal fuel.\n")
        engineering = a24.PROMPT if h.amendment >= a24.A24 else ""
        if a35.revision_351(h.amendment):
            engineering = engineering.replace(a24.LEGACY_PRICING, a24.FIXED_PRICING)
        return (PROMPT + furnace + engineering
                + (a26.PROMPT if h.amendment >= a26.VERSION else ""))
    return PROMPT
