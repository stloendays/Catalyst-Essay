"""A19 capability and integration additions for the blind round (user 2026-11-26).

1 Number consistency: every number the agent writes into a report field must be found in the workspace result files
  (directly, as a percentage, K/degC, or a 10^3k unit prefix); unmatched numbers are listed in the report and are a
  finish error.
2 Module integration: a unit that declares computed_by unitops.<f> or experimental:<name> must actually call that
  function/module while reference() runs (traced), otherwise check_model fails.
3 Literature corrections: the agent may correct an extracted value that is wrong in the paper or in the extraction
  (unit error, internal inconsistency, transcription error, physically impossible). The correction needs the kind, the
  location of the evidence and a reason; it passes a range check, is applied in records.csv (column 'corrected'), sent
  to the reviewer with the critique payload and listed in the report. At most max(5, 20 % of records) corrections.
4 Examples: show_example(topic) returns a short generic worked example (reaction A -> B + C) to imitate.
5 Empirical correlations for missing constants: correlations.py (list_correlations, estimate_constant).
"""
import json
import math
import re
import sys
from pathlib import Path

CORRECTIONS_FILE = "corrections.json"
CORRECTION_KINDS = ("unit_error", "internal_inconsistency", "transcription_error", "physically_impossible")
CORRECTABLE = ("temperature", "pressure", "key_conversion", "product_selectivity", "product_yield", "product_rate",
               "space_velocity", "catalyst_mass", "total_flow", "key_reactant_fraction", "cofeed_ratio",
               "stability_initial_conversion", "stability_final_conversion", "stability_duration")
FRACTIONS = ("key_conversion", "product_selectivity", "product_yield", "stability_initial_conversion",
             "stability_final_conversion", "key_reactant_fraction")
RESULT_FILES = ("analysis.json", "sensitivity.json", "model_check.json", "three_optima.json", "atomic_check.json",
                "records.csv", "sources.csv", "basis.json", "flowsheet.json", "estimates.json", CORRECTIONS_FILE,
                "design_opt.json", "interface_check.json", "module_coverage.json", "idaes_check.json",
                "evidence_debt.json", "critique.json", "selectivity_basis.json", "costs.csv", "energy_ledger.csv",
                "capex_ledger.csv", "review_checks.json")


def _json(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


# ------------------------------------------------------------------ 1 number consistency
_NUM = re.compile(r"(?<![A-Za-z0-9_./-])[-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![A-Za-z0-9_./-])[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")


def text_numbers(text):
    """(string, value, suffix) a reader would check: skips DOIs, formulas, ids, years and plain integers below 100."""
    t = re.sub(r"10\.\d{4,9}/\S+", " ", text)                       # DOIs
    t = re.sub(r"[rR]\d+:\S+", " ", t)                            # critique ids
    out = []
    for m in _NUM.finditer(t):
        s = m.group(0)
        end = m.end()
        nxt = t[end:end + 3]
        if nxt[:1] == "_" or (nxt[:1].isalpha() and not re.match(r"[a-zA-Z%]", nxt[:1])):
            continue
        if re.match(r"[A-Z][a-z]?\d", t[max(0, m.start() - 2):m.start()] + s):    # inside a formula
            continue
        v = float(s.replace(",", ""))
        if "." not in s and "e" not in s.lower() and abs(v) < 100:
            continue
        if "." not in s and 1900 <= v <= 2100:
            continue
        out.append((s, v, t[end:end + 4].strip()))
    return out


def file_numbers(ws):
    pool = []
    for name in RESULT_FILES:
        p = Path(ws) / name
        if p.exists():
            for m in re.finditer(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", p.read_text(encoding="utf-8", errors="replace")):
                try:
                    pool.append(float(m.group(0)))
                except ValueError:
                    pass
    for name in ("analysis.json", "model_check.json"):          # shares of the reference cost the report prints
        ref = (_json(Path(ws) / name, {}) or {}).get("reference") or {}
        cost, parts = ref.get("cost"), ref.get("parts") or {}
        if isinstance(cost, (int, float)) and cost:
            pool += [v / cost for v in parts.values() if isinstance(v, (int, float))]
    import a33
    pool += a33.harness_report_numbers(ws)      # A33: derived values the harness prints in report.md
    return sorted(set(pool))


def _decimals(s):
    m = s.lower().split("e")
    d = len(m[0].split(".")[1]) if "." in m[0] else 0
    return d - (int(m[1]) if len(m) > 1 else 0)


def _matches(s, x, suffix, pool):
    """x equals a file value rounded to the printed precision, after a conversion the suffix allows."""
    half = 0.5 * 10 ** -_decimals(s) * (1 + 1e-9)
    conv = [lambda v: v, lambda v: v / 1e3, lambda v: v * 1e3, lambda v: v / 1e6, lambda v: v * 1e6, lambda v: v / 1e9]
    if suffix.startswith("%"):
        conv.append(lambda v: 100 * v)
    if suffix.startswith(("°C", "degC", "C ", "C,", "C.")) or suffix == "C":
        conv.append(lambda v: v - 273.15)
    if suffix.startswith("K"):
        conv.append(lambda v: v + 273.15)
    ax = abs(x)
    for f in conv:
        # search the pool for a value whose converted magnitude lies within half a unit of x
        for v in pool:
            c = abs(f(v))
            if abs(ax - c) <= half:
                return True
    return False


def unmatched_numbers(ws, text):
    pool = file_numbers(ws)
    return [s for s, x, suf in text_numbers(text) if not _matches(s, x, suf, pool)]


# ------------------------------------------------------------------ 2 module integration (traced calls)
def traced_reference(m, ws):
    """Run m.reference() and record (file basename, function name) of every Python call made in the workspace files
    (model.py, unitops*.py, modules/*.py) and the harness unit-operation library."""
    called = set()
    root = str(Path(ws).resolve()).lower()

    def prof(frame, event, arg):
        if event == "call":
            fn = frame.f_code.co_filename
            base = Path(fn).name
            if fn.lower().startswith(root) or base.startswith("unitops"):
                rel = "modules/" + base if Path(fn).parent.name == "modules" else base
                called.add((rel, frame.f_code.co_name))
    old = sys.getprofile()
    sys.setprofile(prof)
    try:
        ref = m.reference()
    finally:
        sys.setprofile(old)
    return ref, called


def integration_failures(out, called):
    """Declared computed_by ids that reference() never called."""
    files = {f for f, _ in called}
    funcs = {fn for f, fn in called if f.startswith("unitops")}
    bad = []
    for u in out.get("physics", {}).get("units", []):
        for mid in u.get("computed_by") or []:
            if not isinstance(mid, str):
                continue
            if mid.startswith("experimental:"):
                if "modules/" + mid.split(":", 1)[1] + ".py" not in files:
                    bad.append(f"{u.get('name')}: declares {mid} but reference() never calls modules/{mid.split(':', 1)[1]}.py")
            elif mid.startswith("unitops.") and mid.split(".", 1)[1] not in funcs:
                bad.append(f"{u.get('name')}: declares {mid} but reference() never calls it; call the function or "
                           "remove it from computed_by")
    return sorted(set(bad))


# ------------------------------------------------------------------ 3 literature corrections
def _extracted(ws, paper):
    p = Path(ws) / "extracted" / f"{paper}.json"
    return _json(p, {}) if p.exists() else None


def correct_record(h, paper, idx, field, value, unit, kind, location, reason):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import normalize as nz
    d = _extracted(h.ws, paper)
    if d is None:
        return f"refused: no extracted/{paper}.json"
    recs = d.get("records", [])
    if not isinstance(idx, int) or not 0 <= idx < len(recs):
        return f"refused: idx must be 0..{len(recs) - 1}"
    import a32
    if a32.on(h):
        field = a32.RECORD_ALIASES.get(field, field)   # A32: record field names (X, P_bar, T_K, S, y_key)
    if field not in CORRECTABLE:
        return f"refused: field must be one of {list(CORRECTABLE)}"
    if kind not in CORRECTION_KINDS:
        return f"refused: kind must be one of {list(CORRECTION_KINDS)}"
    if len((location or "").strip()) < 3 or len((reason or "").strip()) < 40:
        return "refused: location (table/figure/page of the evidence) and reason (>= 40 characters) are required"
    try:
        value = float(value)
    except (TypeError, ValueError):
        return "refused: value must be a number"
    if not math.isfinite(value) or value <= 0 and field not in ("temperature",):
        return "refused: value must be finite and positive"
    old = recs[idx].get(field) or {}
    new = dict(old, value=value, unit=unit if unit else old.get("unit"), qualifier="=")
    if field in FRACTIONS:
        f = nz.frac(new)
        if f is None or not 0 < f <= 1:
            return f"refused: {field} = {value} {new.get('unit') or ''} is not a fraction in (0, 1]"
    if field == "temperature":
        t = nz.temp_K(new)
        if not t or not 150 < t < 2500:
            return f"refused: temperature {value} {new.get('unit')} is outside 150-2500 K"
    p = Path(h.ws) / CORRECTIONS_FILE
    doc = _json(p, {"corrections": []})
    items = [c for c in doc["corrections"] if not (c["paper"] == paper and c["idx"] == idx and c["field"] == field)]
    n_rec = sum(len((_json(f, {}) or {}).get("records", [])) for f in (Path(h.ws) / "extracted").glob("*.json"))
    cap = max(5, int(0.2 * n_rec))
    if len(items) >= cap:
        return f"refused: at most {cap} corrections (20 % of {n_rec} records)"
    items.append(dict(paper=paper, idx=idx, field=field, original=old, corrected=new, kind=kind,
                      location=location.strip(), reason=reason.strip()))
    doc["corrections"] = items
    p.write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")
    return json.dumps(dict(accepted=True, n=len(items), cap=cap, note="call check_records again; the reviewer sees "
                           "corrections.json with the next critique"), ensure_ascii=False)


def corrections_map(ws):
    doc = _json(Path(ws) / CORRECTIONS_FILE, {}) or {}
    out = {}
    for c in doc.get("corrections", []):
        out.setdefault((c["paper"], c["idx"]), []).append(c)
    return out


# ------------------------------------------------------------------ 4 examples
EXAMPLES = {
    "module": '''Experimental module for a unit no registered module covers (modules/pellet_effectiveness.py):
META = {"inputs": {"phi": "1"}, "outputs": {"eta": "1"}, "units": {"phi": "1", "eta": "1"},
        "assumptions": "isothermal first-order reaction in a spherical pellet",
        "applicability": "0 < phi < 100; first-order or pseudo-first-order kinetics"}
import math
def compute(phi):
    phi = float(phi)
    return {"eta": 1.0 if phi < 1e-6 else 3 / phi ** 2 * (phi / math.tanh(phi) - 1)}
def tests():
    assert abs(compute(1e-8)["eta"] - 1) < 1e-9            # limit: no diffusion resistance
    assert abs(compute(10.0)["eta"] - 0.27) < 0.001          # reference: 3/phi^2 (phi coth phi - 1) = 0.270
    assert compute(2.0)["eta"] > compute(5.0)["eta"]          # monotonic
    return [{"kind": "limit", "inputs": {"phi": 1e-8}}, {"kind": "reference", "inputs": {"phi": 10.0}},
            {"kind": "conservation", "inputs": {"phi": 2.0}}]
Then validate_module("pellet_effectiveness"). In model.py: from modules.pellet_effectiveness import compute as eta_of;
call it inside plant_cost()/reference() at call time, and list "experimental:pellet_effectiveness" in the reactor
unit's computed_by. check_model fails when a declared module is never called.''',
    "estimate": '''A constant the papers do not report: the enthalpy of vaporisation of species B at its boiling point.
estimate_constant(method="riedel_dHvap_Tb", inputs={"Tb_K": 350.0, "Tc_K": 560.0, "Pc_bar": 49.0})
-> value 3.09e4 J/mol, low 2.94e4, high 3.25e4, id "1a2b3c4d5e"
sources.csv row (kJ/mol is allowed, a 10^k factor):
latent.B.dHvap_kJ_mol,30.9,kJ/mol,assumption,correlation:riedel_dHvap_Tb,estimates.json#1a2b3c4d5e,29.4,32.5,Riedel
The band enters run_sensitivity. Use a correlation only after a search found no measured or published value; Tc/Pc
themselves should come from a data source (published), not from memory.''',
    "correction": '''A paper prints conversion 85 % and selectivity 90 % for a record but yield 7.65 %, while Table 2 of the same
paper gives yield 76.5 % (X x S = 0.765): the 7.65 is a transcription or typesetting error.
correct_record(paper="10_1000_x_2020_1", idx=3, field="product_yield", value=76.5, unit="%",
               kind="internal_inconsistency", location="Table 2 row 3 and text p.4",
               reason="Printed yield 7.65 % contradicts X = 85 % and S = 90 % in the same row (X*S = 76.5 %) and Table 2.")
Not a correction: a value that only disagrees with your model or with other papers. Keep it and explain it.''',
    "critique_answer": '''Good 'fixed': "Added the recycle compressor duty (unitops.compressor, 0.21 GJ/t); check_model passed;
reference cost 812 -> 826 USD/t." (names the change and the new numbers)
Good 'rejected': "The catalyst inventory is 41 t for 100 kt/y, i.e. 0.31 kg_B/kg_cat/h, inside the 0.1-2 range of the
usable records (records.csv median 0.6); the reviewer read kg as t." (checks the order of magnitude against the files)
Bad 'rejected': "Consistent with the model's productivity floor." (restates the model's own assumption; the reviewer
will reopen it)''',
    "report_field": '''answer: "The plant cost of B is set by the feed (64 % of 690 USD/t) and the separation train; the catalyst share
is 1 %. The literature catalyst a plant would choose is cat-7 (paper 10_1000_x_2021_2, 652 USD/t at 860 K), while the
paper ranking by conversion picks cat-2; the rankings disagree for 19 of 87 records (Spearman 0.95)."
Every number must appear in the result files (analysis.json, sensitivity.json, model_check.json, ...); numbers that
cannot be found are listed in the report and block finish.''',
    "property": '''Constants of a species first come from the open database, then the literature, then a correlation:
lookup_property(species="B", properties=["Tc_K", "Pc_bar", "omega", "Tb_K", "Hf_gas_J_mol"])
-> values with ids; sources.csv row:
thermo.B.Tc_K,562.05,K,published,https://github.com/CalebBell/chemicals#database:chemicals/Tc_K,estimates.json#9f8e7d6c5b,,,
lookup_property(species="B", properties=["Cp_gas_J_mol_K", "Psat_bar"], T_K=700) for temperature-dependent values.
A missing value is listed under 'missing'; then search, then estimate_constant (e.g. lee_kesler_omega from Tb, Tc, Pc).''',
    "selectivity": '''Only when the screened chemistry has a single product set (for example A -> B + C with no side reaction
reported in any screened paper under these conditions):
declare_selectivity(reason="All screened papers report B and C as the only products under non-oxidising conditions; no
by-product is detected by GC in any table.")''',
}


def show_example(topic):
    if topic not in EXAMPLES:
        return f"topics: {list(EXAMPLES)}"
    return EXAMPLES[topic]
