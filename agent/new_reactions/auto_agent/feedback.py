"""Amendment A16 (user, 2026-11-23): actionable error feedback for the build agent.

1. Errors carry their location: file, line and the last frames of the call chain, plus who needs a missing file or key
   and which tool writes it.
2. Every check type has one fixed hint: field path, legal values and a minimal example.
3. Each check is compared with the previous one of the same tool: fixed / new / still failing (Nth time); after three
   consecutive failures of the same item the check's source lines (or a sample file) are attached.
4. A list of common problems and fixes, aggregated from the development-set runs only (dev_common_problems.json),
   is shown once when the agent first enters a modeling stage.

Everything here is phrased by unit type, unit and field. It holds no reaction, catalyst or plant data, and it changes no
threshold: the gates decide exactly as before, only their messages say more.
"""
from __future__ import annotations

import difflib
import json
import re
import traceback
from pathlib import Path

try:
    from . import physics_gate as pg
except ImportError:
    import physics_gate as pg

HERE = Path(__file__).resolve().parent
PERSIST_SNIPPET_AT = 3          # consecutive failures of one item before its check source is attached
MODEL_STAGES = ("reactor_flowsheet", "parameters", "model_code")

# ------------------------------------------------------------------ 1. who writes which file
PRODUCERS = {
    "flowsheet.json": "you write it (write_file), then submit_flowsheet accepts it",
    "basis.json": "you write it (write_file); submit_flowsheet and check_model validate it",
    "model.py": "you write it (write_file); model_skeleton.py from submit_flowsheet is an optional start",
    "atomic.py": "you write it (write_file) when the atomic layer is used",
    "sources.csv": "you write it (write_file): columns parameter,value,unit,type,source,location,low,high",
    "report.md": "you write it (write_file) at the end",
    "modules/": "you write experimental modules as modules/<name>.py; validate_module tests them",
    "flowsheet.md": "submit_flowsheet",
    "model_skeleton.py": "submit_flowsheet",
    "model_check.json": "check_model",
    "interface_check.json": "check_model",
    "module_coverage.json": "check_model",
    "energy_ledger.csv": "check_model",
    "capex_ledger.csv": "check_model",
    "costs.csv": "run_analysis",
    "analysis.json": "run_analysis",
    "decisions.jsonl": "record_decision",
    "evidence_debt.json": "assess_assumptions (after check_model passes)",
    "critique.json": "request_critique (after assess_assumptions)",
    "sensitivity.json": "run_sensitivity",
    "atomic_check.json": "check_atomic",
    "three_optima.json": "run_three_optima",
    "design_opt.json": "optimize_design",
    "idaes_check.json": "idaes_check",
    "workflow/": "plan_workflow writes workflow/rev_0.json; revise_workflow adds rev_<n>.json",
    "workflow_events.jsonl": "plan_workflow / revise_workflow",
    "extracted/": "extract_papers",
    "ocr/": "ocr_papers",
    "pdf/": "download_papers",
    "prices.json": "provided by the harness at start (read only; cite it in sources.csv with type price_table)",
    "physics_gate.py": "provided by the harness (read only)",
    "unitops.py": "provided by the harness (read only)",
    "unitops_equipment.py": "provided by the harness (read only)",
    "mkm_solver.py": "provided by the harness (read only)",
}
NOT_A_FILE = {
    "records.csv": "no tool writes records.csv: records are normalised from extracted/ in memory; check_records reports them "
                   "and model.py receives one record dict per plant_cost(rec) call",
    "records.jsonl": "no tool writes records.jsonl: use check_records (records come from extracted/)",
}

# which contract asks for a key, where it lives, who produces it
FIELD_OWNERS = {
    "inlet_kmol_per_t": ("out['physics']['reactor']['inlet_kmol_per_t'] = {species formula: kmol per t product}",
                         "reactor_to_process interface contract", "your model.py plant_cost() output"),
    "outlet_kmol_per_t": ("out['physics']['reactor']['outlet_kmol_per_t'] = {species formula: kmol per t product}",
                          "reactor_to_process interface contract", "your model.py plant_cost() output"),
    "per_pass_conversion": ("out['physics']['reactor']['per_pass_conversion'] and out['operating']['per_pass_conversion'] (fraction 0-1)",
                            "equilibrium check and conversion_range", "your model.py plant_cost() output"),
    "feed_mol_frac": ("out['physics']['reactor']['feed_mol_frac'] = {species: mole fraction}, sums to 1",
                      "equilibrium check", "your model.py plant_cost() output"),
    "heat_duty_GJ_per_t": ("out['physics']['reactor']['heat_duty_GJ_per_t'] (negative = heat removed)",
                           "reaction_heat check", "your model.py plant_cost() output"),
    "in_t_per_t": ("out['physics']['boundary']['in_t_per_t'] = {species formula: t per t product}",
                   "element_balance boundary_mass", "your model.py plant_cost() output"),
    "out_t_per_t": ("out['physics']['boundary']['out_t_per_t'] = {species formula: t per t product}",
                    "element_balance boundary_mass", "your model.py plant_cost() output"),
    "product": ("out['physics']['boundary']['product'] = {species: {'P_bar': .., 'mol_frac': ..}} (also basis.product)",
                "process_to_tea interface contract", "your model.py output and basis.json"),
    "primary_efficiency": ("basis.utilities.primary_efficiency = {'value': 0.4, 'unit': '-', 'evidence': {...}}",
                           "process_to_tea interface contract", "basis.json (you)"),
    "battery_limit": ("basis.battery_limit = 'text naming what is inside the plant boundary'",
                      "basis gate and process_to_tea", "basis.json (you)"),
    "capacity_t_per_y": ("basis.capacity_t_per_y = {'value': .., 'unit': 't/y', 'evidence': {...}}; out['balances']['capacity_t_per_y'] equal to it",
                         "basis gate, capital checks, process_to_tea", "basis.json (you) and model.py"),
    "operating_hours_per_y": ("basis.operating_hours_per_y = {'value': <= 8784, 'unit': 'h/y', 'evidence': {...}}",
                              "basis gate, process_to_tea", "basis.json (you) and model.py"),
    "ranking_strategy": ("basis.ranking_strategy = 'shared_design' or 'reference_reconstruction'",
                         "ranking_strategy check", "basis.json (you)"),
    "computed_by": ("out['physics']['units'][i]['computed_by'] = '<module_id>@<version>' from list_modules, or 'experimental:<name>'",
                    "module_coverage check", "your model.py plant_cost() output"),
    "capex_basis": ("out['physics']['units'][i]['capex_basis'] = {'method': one of CAPEX_METHODS, 'cost_year': 2020, 'installed': true, ...}",
                    "ledger capital_basis and process_to_tea", "your model.py plant_cost() output"),
    "cost_year": ("out['physics']['units'][i]['capex_basis']['cost_year'] (integer year)",
                  "ledger capital_basis and process_to_tea", "your model.py plant_cost() output"),
    "boundary_role": ("out['physics']['units'][i]['boundary_role'] in BOUNDARY_ROLES", "ledger boundary_role", "your model.py output"),
    "zero_duty_evidence": ("basis.zero_duty_evidence.<unit name> = {'type': 'measured'|'published', 'source': URL/DOI, 'location': 'page/table'}",
                           "zero_duty check", "basis.json (you)"),
    "tof_unit": ("atomic.ATOMIC['tof_unit'] in 's^-1', '1/s', 'site^-1 s^-1'", "mkm_to_reactor interface contract", "atomic.py (you)"),
    "energy_reference_state": ("atomic.ATOMIC['energy_reference_state'] = 'text naming the zero of energy'",
                               "dft_to_mkm interface contract", "atomic.py (you)"),
    "temperature_range_K": ("atomic.ATOMIC['temperature_range_K'] = [low_K, high_K]", "mkm_to_reactor interface contract", "atomic.py (you)"),
    "evidence": ("every basis leaf {'value': .., 'unit': .., 'evidence': {'type': 'published', 'source': 'https://doi.org/..', 'location': 'Table 2'}} "
                 "or {'type': 'assumption', 'low': .., 'high': ..}", "basis gate", "basis.json (you)"),
    "nu": ("model.REACTION['nu'] = {species formula: signed coefficient}, element-balanced, key < 0 < product",
           "element_balance reaction", "your model.py"),
    "side_reactions": ("model.REACTION['side_reactions'] = [{species formula: coefficient}, ...], each element-balanced",
                       "reactor_to_process interface contract", "your model.py"),
    "PARAMS": ("model.PARAMS = {parameter: value} with the values of sources.csv/basis, read inside plant_cost() at call time",
               "params check and run_sensitivity", "your model.py"),
}


def _harness_or_workspace(path: str, ws: Path | None) -> bool:
    p = Path(path)
    try:
        return (ws is not None and p.resolve().is_relative_to(ws.resolve())) or p.resolve().is_relative_to(HERE)
    except (OSError, ValueError):
        return False


def locate(exc: BaseException, ws: Path | None = None, frames: int = 4) -> str:
    """File, line and the last frames of the call chain (workspace and harness files only; library frames dropped)."""
    tb = traceback.extract_tb(exc.__traceback__)
    keep = [f for f in tb if _harness_or_workspace(f.filename, ws)] or list(tb)
    keep = keep[-frames:]
    if not keep:
        return ""
    def name(f):
        p = Path(f.filename)
        try:
            return str(p.resolve().relative_to(ws.resolve())) if ws is not None else p.name
        except (OSError, ValueError):
            return p.name if p.resolve().is_relative_to(HERE) else str(p)
    last = keep[-1]
    lines = [f"at {name(last)}:{last.lineno} in {last.name}()" + (f": {last.line.strip()}" if last.line else "")]
    if len(keep) > 1:
        lines.append("call chain (last frames): " + " -> ".join(f"{name(f)}:{f.lineno} {f.name}()" for f in keep))
    return "\n".join(lines)


def missing_hint(text: str) -> str:
    """For 'No such file' and KeyError texts: who needs it and which tool writes it."""
    out = []
    for m in re.finditer(r"No such file or directory: '([^']+)'", text):
        rel = m.group(1).replace("\\\\", "/").replace("\\", "/")
        base = rel.rsplit("/", 1)[-1]
        top = next((k for k in PRODUCERS if k.endswith("/") and f"/{k}" in "/" + rel), None)
        if base in NOT_A_FILE:
            out.append(f"{base}: {NOT_A_FILE[base]}")
        elif base in PRODUCERS:
            loc = "" if not rel.count("/") or rel.endswith("agent_runs/" + base) else " (expected at the workspace top level)"
            out.append(f"{base} is written by {PRODUCERS[base]}; call that first{loc}")
        elif top:
            out.append(f"{rel}: files under {top} are written by {PRODUCERS[top]}")
        else:
            near = difflib.get_close_matches(base, list(PRODUCERS) + list(NOT_A_FILE), n=2, cutoff=.5)
            out.append(f"{base}: no harness tool writes this name" + (f"; did you mean {' or '.join(near)}?" if near else ""))
    for m in re.finditer(r"KeyError: '?\"?([A-Za-z_][A-Za-z0-9_]*)", text):
        k = m.group(1)
        if k in FIELD_OWNERS:
            path, who, src = FIELD_OWNERS[k]
            out.append(f"missing key '{k}': required by {who}; expected {path}; produced by {src}")
    return "\n".join(dict.fromkeys(out))


def explain_exception(exc: BaseException, ws: Path | None = None) -> str:
    """Suffix for an ERROR line: location, call chain and producer/owner hints."""
    text = f"{type(exc).__name__}: {exc}"
    if isinstance(exc, KeyError):
        text = f"KeyError: {exc.args[0]!r}" if exc.args else text
    parts = [locate(exc, ws), missing_hint(text)]
    return "".join("\n" + p for p in parts if p)


# ------------------------------------------------------------------ 2. one fixed hint per check type
def _h(fields, legal, example):
    return dict(fields=fields, legal=legal, example=example)


ROLES = ", ".join(pg.BOUNDARY_ROLES)
CHECK_HINTS = {
    # physics gate (labels as written by physics_gate.check_physics / ledger_checks / design_checks)
    "physics contract": _h("out['physics'] = {'reactor': {...}, 'boundary': {...}, 'units': [...]}",
                           "reactor and boundary nonempty mappings; units a nonempty list of mappings, one per flowsheet unit",
                           "{'reactor': {'T_K': 600, 'P_bar': 20, 'feed_mol_frac': {'A': .25, 'B': .75}, 'per_pass_conversion': .3, "
                           "'heat_duty_GJ_per_t': -1.2, 'inlet_kmol_per_t': {...}, 'outlet_kmol_per_t': {...}}, 'boundary': "
                           "{'in_t_per_t': {...}, 'out_t_per_t': {...}, 'product': {...}}, 'units': [{'name': 'R1', 'type': 'reactor', ...}]}"),
    "element_balance reaction": _h("model.REACTION['nu'] (species formula -> signed coefficient)",
                                   "every element sums to 0; nu[key] < 0 < nu[product]; keys are chemical formulas",
                                   "{'A2': -1, 'B2': -3, 'AB3': 2}"),
    "element_balance boundary_mass": _h("out['physics']['boundary']['in_t_per_t'] and ['out_t_per_t'] (t per t product)",
                                        "keys are chemical formulas (no names like X_vent or X_recycle); total mass in = out within 1 %; "
                                        "each element in = out within 1 %; product out >= 0.99 t/t",
                                        "{'in_t_per_t': {'A2': 0.83, 'B2': 0.18}, 'out_t_per_t': {'AB3': 1.0, 'A2': 0.01}} "
                                        "(purge, vent and by-products appear on the out side under their formulas)"),
    "equilibrium": _h("out['physics']['reactor'] T_K, P_bar, feed_mol_frac, per_pass_conversion",
                      "per_pass_conversion <= equilibrium conversion at (T_K, P_bar, feed_mol_frac) + 0.03",
                      "lower the per-pass conversion or change T/P/feed; recycle supplies the overall conversion"),
    "reaction_heat heat_supply": _h("out['physics']['reactor']['heat_duty_GJ_per_t'] (GJ per t product); units[*] purchased_energy_GJ_per_t, internal_fuel_GJ_per_t",
                                    "same sign as the reaction enthalpy at T_K and at least 0.9 of its magnitude per t product; "
                                    "for an endothermic reactor the purchased + internal fuel of all units >= duty",
                                    "exothermic: heat_duty_GJ_per_t = -1.1 when the reaction heat is -1.2 GJ/t"),
    "compression/separation": _h("compressor: kmol_per_t, T_in_K, P_in_bar, P_out_bar, power_GJ_per_t, purchased_energy_GJ_per_t; "
                                 "separation: feed {kmol_per_t, mol_frac}, outlets [{kmol_per_t, mol_frac}], purchased_energy_GJ_per_t",
                                 f"compressor P_out > P_in, isothermal minimum <= power <= {pg.COMPRESSOR_MAX_ISOTHERMAL} x minimum, "
                                 f"power <= purchased <= power / {pg.MIN_PRIMARY_EFFICIENCY}; separation components balance within 2 %, "
                                 "mole fractions >= 0 summing to 1, energy >= ideal mixing minimum",
                                 "unitops.compressor(kmol_per_t=..., T_in_K=..., P_in_bar=..., P_out_bar=...) and "
                                 "unitops.separator_energy(...) return these fields"),
    "accounting": _h("out['balances']['energy_GJ_per_t'], ['capex_usd']; out['parts']['energy']",
                     "sum of units[*].purchased_energy_GJ_per_t = balances.energy_GJ_per_t (within max(0.05, 1 %)); "
                     "sum of units[*].capex_usd = balances.capex_usd; parts.energy > 0 when energy > 0.05 GJ/t",
                     "balances = {'energy_GJ_per_t': sum(u['purchased_energy_GJ_per_t'] for u in units), 'capex_usd': sum(u['capex_usd'] for u in units), ...}"),
    "flowsheet_consistency": _h("out['physics']['units'][*].name and .type", "the same unit names and types as flowsheet.json units",
                                "build physics.units by iterating over the flowsheet units"),
    "boundary_feed_state": _h("basis.feeds.<species>.T_K / P_bar; first compressor on a boundary inlet: T_in_K / P_in_bar",
                              f"equal within {pg.BOUNDARY_STATE_RTOL:.0%}; every boundary inlet species is a key of basis.feeds",
                              "compressor fed by boundary stream with A2 at 1 bar, 298 K: P_in_bar = basis.feeds.A2.P_bar.value"),
    "exothermic_preheat": _h("basis.purchased_preheat_reason; units of type furnace / heat_exchanger / other without service 'cooling'",
                             f"an exothermic reactor may buy at most {pg.EXOTHERMIC_PREHEAT_FRACTION:.0%} of |duty| as preheat unless "
                             "basis.purchased_preheat_reason is measured/published evidence",
                             "recover reactor heat in a heat_exchanger with recovered_heat_GJ_per_t instead of a furnace"),
    "capital_plausibility": _h("units[*].capex_usd of compressors and furnaces; basis capacity and operating hours",
                               f"compressor {pg.COMPRESSOR_CAPEX_PER_KW[0]}-{pg.COMPRESSOR_CAPEX_PER_KW[1]} USD per shaft kW, furnace "
                               f"{pg.FURNACE_CAPEX_PER_KW[0]}-{pg.FURNACE_CAPEX_PER_KW[1]} USD per duty kW (kW = GJ/t x t/y / h/y / 0.0036)",
                               "check kW vs MW and per-unit vs total plant cost; unitops.scaled_capex scales a source cost"),
    "zero_duty": _h("basis.zero_duty_evidence.<unit name>", f"unit types {pg.ZERO_DUTY_TYPES} with zero duty need "
                    "{'type': 'measured'|'published', 'source': URL/DOI, 'location': ...}; otherwise compute the duty",
                    "{'zero_duty_evidence': {'S1': {'type': 'published', 'source': 'https://doi.org/10.xxxx/yyy', 'location': 'Table 3'}}}"),
    "ledger boundary_role": _h("units[*].boundary_role", f"one of: {ROLES}", "{'name': 'C1', 'type': 'compressor', 'boundary_role': 'feed_conditioning', ...}"),
    "cooling": _h("units[*] cooling_duty_GJ_per_t, cooling_medium, T_process_out_K, purchased_energy_GJ_per_t",
                  f"cooling_medium in {pg.COOLING_MEDIA}; purchased energy only the fan/pump/refrigeration power "
                  f"(cooling_water {pg.COOLING_MAX_ELECTRIC_FRACTION['cooling_water']}, air {pg.COOLING_MAX_ELECTRIC_FRACTION['air']} of duty, "
                  f"/ {pg.MIN_PRIMARY_EFFICIENCY}); below ambient + approach use refrigeration",
                  "unitops.cooling_utility(duty_GJ_per_t=..., medium='cooling_water', T_process_out_K=...)"),
    "separation": _h("units[*] energy_method, purchased_energy_GJ_per_t, power_GJ_per_t, feed.P_bar, source_feed_P_bar",
                     f"energy_method in {pg.SEPARATION_ENERGY_METHODS}; a published factor needs a source feed pressure >= "
                     f"{pg.SOURCE_PRESSURE_RATIO_MIN} x the unit's feed pressure; outlets of a pressure-driven separator not above feed pressure",
                     "unitops.separator_energy(feed=..., outlets=..., ...) with the actual stream pressures"),
    "capital_basis": _h("units[*].capex_basis {method, cost_year, installed, installation_factor, share, plant_cost_usd, source_cost_usd, source_capacity, scale_exponent}",
                        f"method in {pg.CAPEX_METHODS}; installed true/false; an installed cost is not multiplied by an installation "
                        "factor again; plant_specific_cost_share: shares of one plant cost sum <= 1 and plant_cost_usd = source cost scaled to the model capacity",
                        "{'method': 'plant_specific_cost_share', 'cost_year': 2020, 'installed': True, 'share': .3, 'plant_cost_usd': scaled, "
                        "'source_cost_usd': 5e7, 'source_capacity': 1e5, 'scale_exponent': .6}"),
    "design": _h("basis design variables; units[*].capex_basis.scale_exponent; product boundary pressure",
                 "scale_exponent in [0.5, 0.95] unless measured/published exponent_evidence; product leaves at the basis product pressure",
                 "see docs of optimize_design; design parameters are typed design / design_int in sources.csv"),
    # check_model categories
    "flowsheet": _h("flowsheet.json {units: [{name, type, purpose, inlets, outlets}], streams: [{name, from, to, species}], checklist, diagram}",
                    f"type in {sorted(pg.UNIT_TYPES)}; species are chemical formulas only (heat, utilities and catalyst moves are unit fields, "
                    f"not streams); a unit's inlets/outlets equal the streams pointing to/from it; checklist keys exactly "
                    f"{sorted(pg.CATEGORIES)}, each {{'included': [unit names]}} or {{'excluded': '>= 40 characters of reason'}}",
                    "{'units': [{'name': 'R1', 'type': 'reactor', 'purpose': 'convert feed', 'inlets': ['s1'], 'outlets': ['s2']}], "
                    "'streams': [{'name': 's1', 'from': 'boundary', 'to': 'R1', 'species': ['A2', 'B2']}, "
                    "{'name': 's2', 'from': 'R1', 'to': 'boundary', 'species': ['AB3', 'A2', 'B2']}], 'checklist': {...}, 'diagram': 'boundary -> R1 -> boundary'}"),
    "error": _h("model.py import and reference()", "model.py imports without error and reference() returns the output dict",
                "run_python a short script: import model; print(model.reference()['cost_usd_per_t'])"),
    "finite_positive": _h("out['cost_usd_per_t']", "finite and > 0 for the reference and every usable record",
                          "return float(total) with total > 0; raise with the failed constraint instead of returning nan"),
    "parts_sum": _h("out['parts'] (USD per t by item) and out['cost_usd_per_t']", "sum of parts within 0.5 % of cost_usd_per_t",
                    "parts = {'feed': .., 'energy': .., 'capital': .., 'catalyst': .., 'fixed_om': ..}; cost = sum(parts.values())"),
    "conversion_range": _h("out['operating']['per_pass_conversion']", "0 < x <= 1 (a fraction, not a percent)", "0.35, not 35"),
    "stoichiometry": _h("out['balances']['key_feed_t_per_t']", "at least 0.99 x the stoichiometric minimum MW[key] / MW[product] (t per t product)",
                        "key feed in t per t product, including purge and losses, not kmol and not per t feed"),
    "monotone_selectivity": _h("plant_cost(rec) with rec['S'] + 0.05", "cost must not increase when selectivity rises",
                               "selectivity must lower the feed and separation load, not raise any cost term"),
    "inventory_saturation": _h("reactor catalyst_kg and operating.per_pass_conversion per catalyst",
                               "catalysts of different activity get different inventories or conversions",
                            "catalyst_kg = production / (rate * utilization), no min/max clamp on the inventory"),
    "internal_fuel_first": _h("reference physics: boundary out_t_per_t, units internal_fuel_GJ_per_t / purchased fuel / "
                                "electric heating duty",
                                "no fuel value leaves unburned while process heat is bought",
                                "f = unitops.fired_heater(duty, internal_fuel_available_GJ_per_t=unitops.stream_lhv(tail_gas)); "
                                "send the tail gas to the heater, use f['purchased_fuel_GJ_per_t'] once, and link the fuel streams"),
    "feed_price": _h("out['parts']['feed'] and physics.boundary.in_t_per_t of each reactant",
                      "feed cost >= 0.9 x fresh reactants at prices.json, in USD per t product",
                      "feed = h2_t_per_t * p['price.hydrogen'] * 1000 + co2_t_per_t * p['price.carbon_dioxide']  # USD/kg x 1000"),
    "record_portability": _h("plant_cost(rec) with rec = {T_K, P_bar, X, S, r, y_key, y_cofeed, components, t_cycle_h, catalyst}",
                              "no exception and a positive cost without paper, idx or a records.csv lookup",
                              "anchor = nearest_record(rec, T) or rec  # use the record itself when no row matches"),
    "reactant_loss": _h("reference physics: boundary in_t_per_t and out_t_per_t of each reactant",
                         "at most 10 % of each fresh reactant leaves unreacted",
                         "purge_fraction as a design variable in optimize_design; recycle = (1 - purge) x unreacted"),
    "monotone_activity": _h("plant_cost(rec) with rec['r'] x 2", "cost must not increase when activity doubles",
                            "activity must lower catalyst mass / reactor size, not raise any cost term"),
    "deterministic": _h("plant_cost(rec)", "the same input gives the same cost", "no random numbers, no global state changed between calls"),
    "exception": _h("plant_cost(rec) for each usable record", "no exception for any usable record",
                    "if a record has no feasible operating point within the declared bounds, say which bound or constraint failed"),
    "balances_fields": _h("out['balances'] energy_GJ_per_t, capex_usd, capacity_t_per_y", "present, finite, >= 0",
                          "{'energy_GJ_per_t': 3.2, 'capex_usd': 2.1e8, 'capacity_t_per_y': 5e5, 'key_feed_t_per_t': 0.83}"),
    "sources": _h("sources.csv columns parameter,value,unit,type,source,location,low,high",
                  "type in measured | published | assumption | price_table | design | design_int; measured/published need a URL/DOI "
                  "and an exact location (>= 4 characters); assumption needs low and high; price_table values equal prices.json; "
                  "a basis value that is a free design choice is type design (design_int: integer with bounds), otherwise its note "
                  "(>= 40 characters) says why the process fixes it",
                  "parameter,value,unit,type,source,location,low,high\n"
                  "reactor.T_K,600,K,published,https://doi.org/10.xxxx/yyy,Table 2,,\n"
                  "compressor.eta,0.75,-,assumption,engineering judgement,,0.7,0.85"),
    "basis": _h("basis.json {battery_limit, capacity_t_per_y, operating_hours_per_y, feeds, product, utilities, ...}",
                "every numeric leaf {'value', 'unit', 'evidence'}; feeds.<formula> needs T_K, P_bar, purity_mol_frac; product.<formula> "
                "needs P_bar, purity_mol_frac; utilities carry a unit and no prices (prices come from prices.json)",
                "{'battery_limit': '...', 'capacity_t_per_y': {'value': 1e5, 'unit': 't/y', 'evidence': {'type': 'assumption', 'low': 5e4, 'high': 2e5}}, "
                "'feeds': {'A2': {'T_K': {...}, 'P_bar': {...}, 'purity_mol_frac': {...}}}, 'product': {...}, 'utilities': {...}}"),
    "params": _h("model.PARAMS", "every parameter of sources.csv/basis appears in PARAMS with the same value, and plant_cost reads "
                 "PARAMS at call time (sensitivity changes PARAMS and expects the cost to move)",
                 "PARAMS = {'reactor.T_K': 600.0, ...}; inside plant_cost: T = PARAMS['reactor.T_K']"),
    "decisions": _h("decisions.jsonl via record_decision", "one decision each for mechanism, kinetics, reactor, separation, boundary; "
                    "with design variables the reactor and separation decisions list >= 2 named alternatives, each with "
                    "unitops-computed energy_GJ_per_t and capex_usd, and exactly one chosen=true",
                    "record_decision(topic='reactor', choice='...', alternatives=['...'], reason='...', evidence='...')"),
    "ranking_strategy": _h("basis.ranking_strategy", "'shared_design' or 'reference_reconstruction' ('per_catalyst' is not allowed)",
                           "{'ranking_strategy': 'shared_design'}"),
    "module_coverage": _h("out['physics']['units'][i]['computed_by']",
                          "every unit with nonzero purchased energy, cooling or capital names a registered verified module "
                          "('<module_id>@<version>' from list_modules) or 'experimental:<name>' validated with validate_module",
                          "{'name': 'C1', 'type': 'compressor', 'computed_by': 'unitops.compressor@UO-2.0', ...}"),
    "interfaces": _h("reactor_to_process: physics.reactor inlet_kmol_per_t / outlet_kmol_per_t; process_to_tea: basis.battery_limit, "
                     "basis.utilities.primary_efficiency, balances capacity/hours, physics.boundary.product; mkm_to_reactor / dft_to_mkm: atomic.ATOMIC",
                     "inlet/outlet {formula: kmol/t >= 0}, element-balanced, outlet change = sum of declared reactions (nu + side_reactions) "
                     "x extents, per_pass_conversion = key consumed / key in; primary_efficiency in (0, 1]; product {P_bar within 2 % of basis, "
                     "mol_frac >= basis purity}; capex_basis.cost_year; tof_unit in 's^-1', '1/s', 'site^-1 s^-1'; energy_reference_state text",
                     "'inlet_kmol_per_t': {'A2': 30, 'B2': 90}, 'outlet_kmol_per_t': {'A2': 20, 'B2': 60, 'AB3': 20}; "
                     "atomic.ATOMIC['tof_unit'] = 's^-1'"),
    "atomic": _h("atomic.py ATOMIC contract", "see the check_atomic message: descriptor provenance, stronger_binding, volcano endpoint "
                 "reason, signed net TOF consistent with the gas-phase reaction Gibbs energy",
                 "ATOMIC = {'descriptor': ..., 'tof_unit': 's^-1', 'energy_reference_state': '...', 'temperature_range_K': [500, 800], ...}"),
    "workflow": _h("plan_workflow / revise_workflow nodes", "each node: node_id, node_type, stage, depends_on (list), inputs (mapping), "
                   "outputs (mapping), validation_policy, status (skip_reason >= 30 characters when skipped); computational nodes "
                   "module_id + module_version (list_modules) or experimental; mandatory node types cannot be removed or skipped",
                   "{'node_id': 'flowsheet', 'node_type': 'flowsheet', 'stage': 'reactor_flowsheet', 'depends_on': ['basis'], "
                   "'inputs': {'basis': 'basis.json'}, 'outputs': {'flowsheet': 'flowsheet.json'}, 'validation_policy': "
                   "'submit_flowsheet passes', 'status': 'planned'}"),
}
CHECK_HINTS["mkm_to_reactor"] = dict(CHECK_HINTS["interfaces"], legal="atomic.ATOMIC['tof_unit'] must be one of 's^-1', '1/s', "
                                     "'site^-1 s^-1'; temperature_range_K [low, high] with 0 < low <= high; the reactor T_K inside it")


def hint_key(check: str, message: str) -> str:
    """The CHECK_HINTS key for one failure message of one check category."""
    msg = message if isinstance(message, str) else str(message)
    if check == "physics":
        for key in ("physics contract", "element_balance reaction", "element_balance boundary_mass", "reaction_heat heat_supply",
                    "flowsheet_consistency", "boundary_feed_state", "exothermic_preheat", "capital_plausibility", "zero_duty",
                    "ledger boundary_role", "equilibrium", "accounting"):
            if key in msg:
                return key
        if "compression/separation" in msg or "compressor_upper" in msg:
            return "compression/separation"
        if re.search(r"ledger unit .* cooling|cooling_utility", msg):
            return "cooling"
        if re.search(r"ledger unit .* separation|separation_pressure", msg):
            return "separation"
        if "capital_basis" in msg or "capital_double_count" in msg or "capital_scaling" in msg:
            return "capital_basis"
        if msg.startswith("design") or "design " in msg[:20]:
            return "design"
        return "physics contract"
    if check == "interfaces" and ("mkm_to_reactor" in msg or "TOF" in msg):
        return "mkm_to_reactor"
    return check if check in CHECK_HINTS else ""


def hint_for(check: str, message: str) -> dict:
    return CHECK_HINTS.get(hint_key(check, message), {})


# ------------------------------------------------------------------ 3. compare with the previous check
def signature(check: str, message: str) -> str:
    """Stable identity of a failure across checks: numbers and record tags removed."""
    msg = message if isinstance(message, str) else str(message)
    msg = re.sub(r"^[\w.\-]+#\d+: ", "", msg)
    msg = re.sub(r"[-+]?\d+(\.\d+)?(e[-+]?\d+)?", "#", msg)
    return f"{check}|{msg[:200]}"


SNIPPETS = {   # check key -> (harness file, anchor text) of the code that decides it
    "element_balance reaction": ("physics_gate.py", "def stoichiometry():"),
    "element_balance boundary_mass": ("physics_gate.py", "def boundary_balance():"),
    "equilibrium": ("physics_gate.py", "def equilibrium():"),
    "reaction_heat heat_supply": ("physics_gate.py", "def heat():"),
    "compression/separation": ("physics_gate.py", "def unit_check(u):"),
    "accounting": ("physics_gate.py", "def accounting():"),
    "flowsheet_consistency": ("physics_gate.py", "def consistency():"),
    "boundary_feed_state": ("physics_gate.py", "def boundary_states():"),
    "exothermic_preheat": ("physics_gate.py", "def preheat():"),
    "capital_plausibility": ("physics_gate.py", "def capital():"),
    "zero_duty": ("physics_gate.py", "def zero_duty():"),
    "ledger boundary_role": ("physics_gate.py", "def roles():"),
    "cooling": ("physics_gate.py", "def cooling(u):"),
    "separation": ("physics_gate.py", "def separation(u):"),
    "capital_basis": ("physics_gate.py", "def ledger_checks("),
    "design": ("physics_gate.py", "def design_checks("),
    "flowsheet": ("physics_gate.py", "def check_flowsheet("),
    "basis": ("basis_gate.py", "def check_basis("),
    "interfaces": ("interfaces.py", "def reactor_process("),
    "mkm_to_reactor": ("interfaces.py", "def mkm_reactor("),
    "module_coverage": ("registry.py", "def coverage("),
    "workflow": ("workflow.py", "def validate("),
}
SAMPLES = {   # check key -> sample text when the check is a file format rather than code
    "sources": CHECK_HINTS["sources"]["example"],
    "decisions": '{"topic": "reactor", "choice": "...", "alternatives": ["..."], "reason": "...", "evidence": "..."}',
}


def snippet(key: str, lines: int = 30) -> str:
    if key in SAMPLES:
        return "sample:\n" + SAMPLES[key]
    if key not in SNIPPETS:
        return ""
    name, anchor = SNIPPETS[key]
    try:
        src = (HERE / name).read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    i = next((n for n, l in enumerate(src) if anchor in l), None)
    if i is None:
        return ""
    return f"{name}:{i + 1}-{min(len(src), i + lines)}\n" + "\n".join(src[i:i + lines])


def review(ws: Path, tool: str, failures: dict) -> dict:
    """Annotate one check result against the previous result of the same tool.
    failures: check -> list of messages or of {'message': ...} dicts. Returns
    {'items': {check: [{message, status, help: <key>, ...}]}, 'help': {key: hint}, 'fixed': [...], 'source': {key: text}}
    and stores the history. Compact by design: tool outputs are cut at 7000 characters, so each hint appears once and at
    most one source excerpt (the longest-failing item) is attached."""
    path = ws / "check_history.json"
    try:
        hist = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        hist = {}
    prev = hist.get(tool, {})          # signature -> consecutive count
    now, items, helps, worst = {}, {}, {}, (0, "")
    for check, msgs in (failures or {}).items():
        for m in msgs or []:
            entry = dict(m) if isinstance(m, dict) else dict(message=m)
            msg = str(entry.get("message", ""))
            entry["message"] = msg[:240]
            entry.pop("hint", None) if entry.get("hint") == "inspect the named check, its required fields and source evidence" else None
            if msg.startswith("... ") and msg.endswith(" more"):
                items.setdefault(check, []).append(entry)
                continue
            sig = signature(check, msg)
            n = prev.get(sig, 0) + 1
            now[sig] = n
            key = hint_key(check, msg)
            if CHECK_HINTS.get(key):
                entry["help"] = key
                helps[key] = CHECK_HINTS[key]
            km = re.search(r"data: '([A-Za-z_][A-Za-z0-9_]*)'", msg)
            if km and km.group(1) in FIELD_OWNERS:          # a contract failed on a missing key: say who needs and makes it
                path_, who, src = FIELD_OWNERS[km.group(1)]
                entry["missing_key"] = f"{km.group(1)}: expected {path_}; produced by {src}"
            entry["status"] = "new" if n == 1 else f"still failing ({n} checks in a row)"
            entry["_n"] = n
            if n >= PERSIST_SNIPPET_AT and key and n > worst[0] and (key in SNIPPETS or key in SAMPLES):
                worst = (n, key)
            items.setdefault(check, []).append(entry)
    # merge entries of one check that differ only in their leading name ("<parameter or unit>: same rule")
    for check, entries in items.items():
        merged, order = {}, []
        for e in entries:
            msg = e.get("message", "")
            head, sep, rest = msg.partition(": ")
            k = (rest if sep and len(head) <= 80 and rest else msg, e.get("help"))
            if k not in merged:
                merged[k] = dict(e, message=k[0], where=[head] if sep and rest else [])
                order.append(k)
            else:
                m = merged[k]
                m["where"].append(head)
                m["count"] = m.get("count", 1) + e.get("count", 1)
                if e.get("_n", 1) > m.get("_n", 1):
                    m["_n"], m["status"] = e["_n"], e["status"]
        out_entries = []
        for k in order:
            m = merged[k]
            if len(m["where"]) <= 1:
                if m["where"]:
                    m["message"] = m["where"][0] + ": " + m["message"]
                m.pop("where")
            out_entries.append(m)
        items[check] = out_entries
    # a hint is repeated for new items and from the PERSIST_SNIPPET_AT-th failure on; at the 2nd it was shown last time
    shown = {e.get("help") for es in items.values() for e in es if e.get("_n", 1) == 1 or e.get("_n", 1) >= PERSIST_SNIPPET_AT}
    helps = {k: v for k, v in helps.items() if k in shown}
    for es in items.values():
        for e in es:
            e.pop("_n", None)
    fixed = [s.split("|", 1)[1] for s in prev if s not in now]
    hist[tool] = now
    path.write_text(json.dumps(hist, indent=1), encoding="utf-8")
    out = dict(items=items, help=helps, fixed=fixed[:10])
    if worst[1]:
        out["source"] = {worst[1]: snippet(worst[1], lines=25)}
    return out


# ------------------------------------------------------------------ 4. common problems from the development set
def common_problems() -> str:
    try:
        d = json.loads((HERE / "dev_common_problems.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    lines = [f"Common problems in earlier development builds ({d.get('runs', '?')} builds) and how to avoid them:"]
    for i, p in enumerate(d.get("problems", []), 1):
        lines.append(f"{i}. {p['problem']} -> {p['fix']}")
    return "\n".join(lines)
