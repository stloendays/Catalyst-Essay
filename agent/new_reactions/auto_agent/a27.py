"""Decision evidence for autonomous catalyst selection. All calculations use the build's own data."""

from collections import Counter, defaultdict
from functools import lru_cache
import math

import a22
import a22_metrics


VERSION = "A27"
DECISION_VERSION = "A27.1"
ACCOUNT_VERSION = "A27.2"


def cost_bridge(lab, plant):
    """Explain a matched cost difference using the two actual plant accounts."""
    keys = {k for k in lab.keys() | plant.keys() if k.startswith("part_")}
    accounts = []
    for row in (lab, plant):
        parts = {k: number(row.get(k)) for k in keys}
        if not parts or None in parts.values() or abs(sum(parts.values()) - row["cost"]) > .01:
            return {"status": "incomplete accounts"}
        accounts.append(parts)
    return {"status": "reconciled", "delta_usd_per_t": {
        k[5:]: accounts[0][k] - accounts[1][k] for k in sorted(keys)}}
LAB = ("T_K", "P_bar", "y_key", "y_cofeed")
PLANT = ("plant_T_K", "plant_P_bar", "per_pass")
MEASURE = {
    "selectivity": "product selectivity",
    "activity": "productivity and conversion",
    "stability": "time to the same activity loss",
    "metal": "elemental loadings and catalyst composition",
}


def number(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


@lru_cache(maxsize=2048)
def _equilibrium(nu, key, feed, temperature, pressure):
    from physics_gate import equilibrium_conversion
    return equilibrium_conversion(dict(nu), key, dict(feed), temperature, pressure)


def record_limit(reaction, rec):
    """Ideal-gas primary-path equilibrium at the recorded feed. Balance gas is treated as inert."""
    key, cofeed, nu = reaction["key"], reaction.get("cofeed"), reaction["nu"]
    y, z, temp, pressure = (number(rec.get(k)) for k in ("y_key", "y_cofeed", "T_K", "P_bar"))
    if rec.get("lab_pressure_reported") is False:
        return None
    if y is None or not 0 < y <= 1 or not temp or temp <= 0 or not pressure or pressure <= 0:
        return None
    if cofeed and cofeed != "none":
        if z is None or z < 0 or y + z > 1 + 1e-6 or cofeed == key:
            return None
        feed = {key: y, cofeed: min(z, 1 - y)}
    else:
        if z not in (None, 0):
            return None
        feed = {key: y}
    if any(s not in feed for s, v in nu.items() if v < 0):
        return None
    if any(v < 0 and feed[s] == 0 for s, v in nu.items()) and not any(
            v > 0 and feed.get(s, 0) for s, v in nu.items()):
        return 0.0
    remainder = 1 - sum(feed.values())
    if remainder > 0:
        feed["Ar"] = feed.get("Ar", 0) + remainder
    try:
        return _equilibrium(tuple(sorted(nu.items())), key, tuple(sorted(feed.items())), temp, pressure)
    except (KeyError, ValueError, ArithmeticError):
        return None


def equilibrium_status(limit, conversion):
    conversion = number(conversion)
    if limit is None or conversion is None:
        return "unassessed"
    return "lower_bound" if conversion >= a22.SAT_FRAC * limit else "below_limit"


def _space_velocity(row):
    parts = str(row.get("sv") or "").split()
    if not parts or number(parts[0]) is None:
        return None
    return " ".join([*parts, str(row.get("sv_basis") or "unspecified basis")])


def _mass_basis(row):
    contact, basis = number(row.get("mass_contact_g_min_ml")), row.get("flow_volume_basis")
    return (basis, float(f"{contact:.10g}")) if contact is not None and basis else ("", 0.0)


def transfer_context(reaction, row):
    """Controls for testing a temperature transfer independently of feed, contact and catalyst age."""
    pressure, key, cofeed = (number(row.get(k)) for k in ("P_bar", "y_key", "y_cofeed"))
    if cofeed is None and reaction.get("cofeed") in (None, "", "none"):
        cofeed = 0.0
    if not row.get("lab_pressure_reported") or None in (pressure, key, cofeed):
        return None
    return (float(f"{pressure:.4g}"), round(key, 8), round(cofeed, 8), _mass_basis(row),
            _space_velocity(row), number(row.get("time_on_stream_h")))


def _point(row):
    return {k: row.get(k) for k in ("paper", "idx", "catalyst", "page", "location", "r", "r_src", "X", "S", "cost")}


def _group_choice(rows):
    """Give every lab co-leader its cheapest entry before calling a catalyst switch."""
    fastest = max(row["r"] for row in rows)
    leaders = [row for row in rows if math.isclose(row["r"], fastest, rel_tol=1e-12, abs_tol=1e-12)]
    lab_keys = {a22._catkey(row["catalyst"]) for row in leaders}
    order = lambda row: (row["cost"], a22._catkey(row["catalyst"]), row["idx"])
    lab = min((r for r in rows if a22._catkey(r["catalyst"]) in lab_keys), key=order)
    plant = min(rows, key=order)
    if math.isclose(lab["cost"], plant["cost"], rel_tol=1e-9, abs_tol=1e-9):
        return None
    rate = min((r for r in leaders if a22._catkey(r["catalyst"]) == a22._catkey(lab["catalyst"])), key=order)
    return lab, plant, rate


def _equal_cost_target(property_name, plant, lab, substituted_cost, cost_at_point):
    """Find one reproducible crossing strictly within the measured scalar range."""
    from scipy.optimize import brentq

    if property_name not in ("selectivity", "stability") or substituted_cost < lab["cost"]:
        return None
    field, = a22_metrics.GROUPS[property_name]
    start, end = number(plant.get(field)), number(lab.get(field))
    if start is None or end is None or start == end:
        return None
    lo, hi = sorted((start, end))
    if lo <= 0 or (field == "S" and hi > 1):
        return None
    costs = {start: plant["cost"], end: substituted_cost}

    def residual(value):
        if value not in costs:
            costs[value] = cost_at_point(dict(plant, **{field: value}))
        return costs[value] - lab["cost"] if costs[value] is not None else math.nan

    try:
        value, result = brentq(residual, lo, hi, xtol=1e-9, maxiter=24, full_output=True, disp=False)
        difference = residual(value)
    except ValueError:  # An intermediate property value may be outside the plant model's domain.
        return None
    if not result.converged or not math.isfinite(difference) or abs(difference) > .01:
        return None
    return dict(field=field, value=value, bracket=[lo, hi], residual_usd_per_t=difference)


def _property_test(m, lab, plant, *, crossover=False, disabled=()):
    """Equalise one recorded property in the cheaper option. Keep the model's realised plant point fixed."""
    from a25 import engineering_costed

    def cost_at_point(rec):
        inputs = {k: v for k, v in rec.items() if k in model_fields}
        try:
            out = engineering_costed(m.plant_cost(inputs))
            op = out["operating"]
            if all(math.isclose(float(op[k]), rec[p], rel_tol=1e-8, abs_tol=1e-8)
                   for k, p in zip(("T_K", "P_bar", "per_pass_conversion"), PLANT)):
                c = number(out["cost_usd_per_t"])
                return c if c is not None and c > 0 else None
        except Exception as error:  # User-written model may reject a hypothetical combination.
            if type(error).__name__ == "ToolTimeout":
                raise
        return None

    model_fields = {"paper", "idx", "catalyst", "page", "location", "sv", "sv_basis", "time_on_stream_h",
                    "mass_contact_g_min_ml", "flow_volume_basis", "extracted_pressure_bar", "total_pressure_evidence",
                    "lab_pressure_reported", "r_src"}
    model_fields.update(k for fields in a22_metrics.GROUPS.values() for k in fields)
    gap = lab["cost"] - plant["cost"]
    trials = []
    result = dict(trials=trials, priority=None, original_gap_usd_per_t=gap)
    for row in (lab, plant):
        c = cost_at_point(row)
        if c is None or not math.isclose(c, row["cost"], rel_tol=1e-7, abs_tol=1e-7):
            return dict(result, status="original costs or operating points did not reproduce")
    for group, fields in a22_metrics.GROUPS.items():
        if group in disabled or all(lab.get(k) == plant.get(k) for k in fields):
            continue
        if group == "stability" and any(number(r.get("t_cycle_h")) is None for r in (lab, plant)):
            continue
        if group == "metal" and any(not r.get("components") or any(len(e) < 2 or number(e[1]) is None
                                    for e in r["components"]) for r in (lab, plant)):
            continue
        c = cost_at_point(a22_metrics._swap(plant, lab, [group]))
        if c is None:
            continue
        trials.append(dict(property=group, cost_usd_per_t=c, increase_usd_per_t=c - plant["cost"],
                           remaining_gap_usd_per_t=lab["cost"] - c))
    best = max(trials, key=lambda t: t["increase_usd_per_t"], default=None)
    if best and best["increase_usd_per_t"] > 1e-9:
        result["priority"] = best["property"]
        if crossover:
            target = _equal_cost_target(best["property"], plant, lab, best["cost_usd_per_t"], cost_at_point)
            if target:
                result["equal_cost_target"] = target
    return dict(result, status="evaluated")


def matched_choices(m, rows, *, amendment=VERSION, matched_groups=None, disabled=()):
    """Compare productivity and plant cost within a paper and reported lab/realised plant settings."""
    groups, excluded = defaultdict(list), Counter()
    for row in rows:
        status = row["lab_equilibrium_status"]
        if status != "below_limit":
            excluded[status] += 1
            continue
        axes = [number(row.get(k)) for k in LAB + PLANT]
        if m.REACTION.get("cofeed") in (None, "", "none") and axes[3] is None:
            axes[3] = 0.0
        if None in axes or number(row.get("r")) is None or number(row.get("cost")) is None or row["cost"] <= 0:
            excluded["missing_comparison_data"] += 1
            continue
        # Rounding removes only numerical solver noise, not experimental variation.
        mass_basis = _mass_basis(row) if amendment >= DECISION_VERSION else ("", 0.0)
        key = (row["paper"], *(round(v, 8) for v in axes), mass_basis, _space_velocity(row), number(row.get("time_on_stream_h")))
        groups[key].append(row)
    matched = {k: rs for k, rs in groups.items() if len({a22._catkey(r["catalyst"]) for r in rs}) >= 2}
    if matched_groups is not None:
        matched_groups.extend(matched.values())
    excluded["no_second_catalyst"] = sum(len(rs) for k, rs in groups.items() if k not in matched)
    switches = []
    for key, rs in matched.items():
        pair = _group_choice(rs)
        if pair:
            lab, plant, rate = pair
            switches.append((lab["cost"] - plant["cost"], key, lab, plant, rate))
    result = dict(input_records=len(rows), matched_records=sum(map(len, matched.values())), excluded_records=dict(excluded),
                  groups=len(matched), groups_with_space_velocity=sum(k[-2] is not None for k in matched),
                  groups_with_time_on_stream=sum(k[-1] is not None for k in matched),
                  papers=len({k[0] for k in matched}), switches=len(switches),
                  above_5pct=sum(gap / plant["cost"] > 0.05 + 1e-12 for gap, _, _, plant, _ in switches))
    if amendment >= DECISION_VERSION:
        result["groups_with_mass_contact"] = sum(bool(k[-3][0]) for k in matched)
        result["total_pressure_reconciled"] = dict(Counter(r["paper"] for r in rows if r.get("total_pressure_evidence")))
    if switches:
        switches.sort(key=lambda s: (s[0], s[1][:-2], s[1][-2] or "", s[1][-1] if s[1][-1] is not None else -1))
        gap, key, lab, plant, rate = switches[(len(switches) - 1) // 2]
        conditions = dict(zip(LAB + PLANT, key[1:-3]), sv=key[-2], time_on_stream_h=key[-1])
        if amendment >= DECISION_VERSION and key[-3][0]:
            conditions.update(mass_contact_g_min_ml=key[-3][1], flow_volume_basis=key[-3][0])
        result["example"] = dict(selection="lower median switch by USD/t", paper=key[0], conditions=conditions,
                                 lab_choice=_point(lab), plant_choice=_point(plant), lab_rate_record=_point(rate),
                                 gap_usd_per_t=gap, gap_pct=100 * gap / plant["cost"],
                                 property_test=_property_test(m, lab, plant, crossover=amendment >= DECISION_VERSION,
                                                               disabled=disabled))
        if amendment >= ACCOUNT_VERSION:
            result["example"]["cost_bridge"] = cost_bridge(lab, plant)
    return result


def report_lines(result):
    if not result:
        return []
    lines = ["## Does the fastest catalyst also minimise plant cost?", ""]
    if result["groups"]:
        lines += [f"Matched {result['matched_records']}/{result['input_records']} costed records in {result['groups']} "
                  f"within-paper groups from {result['papers']} papers. The productivity leader cost more in "
                  f"{result['switches']}/{result['groups']} groups, with a plant-cost premium above 5% in "
                  f"{result['above_5pct']}/{result['groups']}.", ""]
    else:
        lines += [f"Of {result['input_records']} costed records, none formed a matched comparison of distinct catalysts.", ""]
    lines += ["Groups share reported lab temperature, pressure and feed fractions, and realised plant temperature, pressure "
              f"and single-pass conversion. They also match space velocity and time on stream where reported "
              f"({result['groups_with_space_velocity']} and {result['groups_with_time_on_stream']} groups respectively). "
              "Near-equilibrium rates are lower bounds.", ""]
    if "groups_with_mass_contact" in result and result["groups"]:
        lines += [f"In {result['groups_with_mass_contact']}/{result['groups']} groups, the source also gives catalyst "
                  "mass and total flow. These groups use the same catalyst mass per volumetric feed rate "
                  "on the same gas volume basis.", ""]
    if corrections := result.get("total_pressure_reconciled"):
        lines += [f"For {sum(corrections.values())} costed records, the source methods identify the extracted pressure "
                  "as a reactant partial pressure. The total pressure and supporting passage are recorded in costs.csv.", ""]
    ex = result.get("example")
    if not ex:
        return lines
    lab, plant, rate, cond = (ex[k] for k in ("lab_choice", "plant_choice", "lab_rate_record", "conditions"))
    lines += [f"In the lower-median switch by cost premium, {lab['catalyst']} leads on productivity in the compared "
              f"records of {ex['paper']} (record {rate['idx']}, {rate['r']:.4g} kg product/kg catalyst/h, "
              f"{rate['r_src'] or 'source record'}). Its cheapest matched record "
              f"({lab['idx']}) costs {lab['cost']:.2f} USD/t. {plant['catalyst']} (record {plant['idx']}) costs "
              f"{plant['cost']:.2f} USD/t. The modelled premium is {ex['gap_usd_per_t']:.2f} USD/t ({ex['gap_pct']:.2f}%).",
              "", f"Lab conditions were {cond['T_K']:g} K and {cond['P_bar']:g} bar. The model used "
              f"{cond['plant_T_K']:g} K and {cond['plant_P_bar']:g} bar at {cond['per_pass']:.4g} single-pass conversion.", ""]
    bridge = ex.get("cost_bridge", {})
    if bridge.get("status") == "reconciled":
        parts = sorted(bridge["delta_usd_per_t"].items(), key=lambda item: -abs(item[1]))
        lines += ["Cost of the productivity leader minus the plant choice (USD/t): " +
                  ", ".join(f"{k} {v:+.2f}" for k, v in parts) + ".", ""]
    elif bridge:
        lines += ["The component accounts did not reconcile to both endpoint costs within 0.01 USD/t.", ""]
    probe = ex["property_test"]
    if probe["priority"]:
        top = next(t for t in probe["trials"] if t["property"] == probe["priority"])
        measure = MEASURE[top["property"]]
        experiment = ("Assay the elemental loadings of both catalyst batches and repeat the cost comparison."
                      if top["property"] == "metal" else
                      f"A paired measurement of {measure} at the modelled {cond['plant_T_K']:g} K and "
                      f"{cond['plant_P_bar']:g} bar, with the same feed, contact time and catalyst age, tests this explanation.")
        lines += [f"Giving the plant choice the lab choice's {MEASURE[top['property']]} in the model changes its cost by "
                  f"{top['increase_usd_per_t']:+.2f} USD/t. Its remaining advantage is {top['remaining_gap_usd_per_t']:+.2f} "
                  f"USD/t. {experiment}", ""]
        if target := probe.get("equal_cost_target"):
            value = f"{100 * target['value']:.2f}%" if target["field"] == "S" else f"{target['value']:.2f} h"
            lines += [f"With its other inputs fixed, {plant['catalyst']} matches the cost of {lab['catalyst']} "
                      f"at {value} {measure} within the measured range.", ""]
    elif probe["status"] != "evaluated":
        lines += [f"The property comparison was unavailable because the {probe['status']}.", ""]
    else:
        lines += ["The evaluated single-property substitutions did not reduce the cost advantage. A paired run "
                  "at the same feed and contact time would test whether the productivity ordering transfers.", ""]
    return lines
