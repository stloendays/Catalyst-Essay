"""The analysis chain as reusable functions for any reaction configured for plant_framework.py.

Stages (all deterministic except extract(), which reads each paper with one LLM call):
  extract     standard record schema for <key reactant> -> <product>, Docling text + performance figures
  normalise   units, composition by element, productivity (printed rate or feed flow x X x S, flagged),
              first-order deactivation, physical gates (rate > 50 kg/kg/h = unit error; X, S in (0, 1])
  verify      every value marked printed must appear as a number in the paper (Docling text or PDF text layer)
  analyse     plant cost of every usable record; within-paper ranking (productivity, conversion, selectivity
              leader vs cheapest); one-at-a-time attribution to the reference; elasticities; selectivity needed to
              reach the reference cost; one-at-a-time sensitivity over the config's 'uncertain' list
Used by the autonomous agent (auto_agent/runner.py) as tools and by the hand-built run for the model comparison.
"""
from __future__ import annotations

import base64
import concurrent.futures as cf
import copy
import csv
import json
import math
import re
import statistics as st
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from scipy.optimize import brentq

import nce_metrics as nm
import normalize as nz
import plant_framework as fw

NUM = {"type": "object", "additionalProperties": False, "required": ["value", "unit", "qualifier"],
       "properties": {"value": {"type": ["number", "null"]}, "unit": {"type": ["string", "null"]},
                      "qualifier": {"type": "string", "enum": ["=", "~", "<", ">", "missing"]}}}
RATE_BASIS = {"type": "string", "enum": ["per_g_catalyst", "per_g_metal", "per_site", "per_volume", "unknown"]}
FIELDS = {
    "entry_label": {"type": "string"}, "catalyst_name": {"type": "string"},
    "components": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                   "required": ["component", "role", "loading_wt_pct"],
                   "properties": {"component": {"type": "string"},
                                  "role": {"type": "string", "enum": ["active_metal", "active_oxide", "promoter", "support"]},
                                  "loading_wt_pct": {"type": ["number", "null"]}}}},
    "temperature": NUM, "pressure": NUM, "feed_composition": {"type": ["string", "null"]},
    "key_reactant_fraction": NUM, "cofeed_ratio": NUM,
    "space_velocity": NUM,
    "space_velocity_basis": {"type": "string", "enum": ["per_mass_catalyst", "per_volume_catalyst", "per_mass_metal", "unknown"]},
    "catalyst_mass": NUM, "total_flow": NUM, "time_on_stream": NUM,
    "key_conversion": NUM, "product_selectivity": NUM, "product_yield": NUM, "product_rate": NUM,
    "product_rate_basis": RATE_BASIS,
    "stability_initial_conversion": NUM, "stability_final_conversion": NUM, "stability_duration": NUM,
    "data_source_type": {"type": "string", "enum": ["table", "text", "figure"]},
    "location": {"type": "string"}, "page": {"type": ["integer", "null"]},
}
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["records", "notes"],
          "properties": {"records": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                               "required": list(FIELDS), "properties": FIELDS}},
                         "notes": {"type": "string"}}}
# A36.2 multi-product and deactivation fields (extract(..., multiproduct=True)); the A36 and earlier schema is unchanged.
BYPRODUCT = {"type": "object", "additionalProperties": False, "required": ["species", "selectivity"],
             "properties": {"species": {"type": "string"}, "selectivity": NUM}}
FIELDS_MP = dict(FIELDS, byproduct_selectivities={"type": "array", "items": BYPRODUCT},
                 selectivity_basis={"type": "string", "enum": ["carbon", "molar", "mass", "unknown"]},
                 deactivation_constant=NUM, deactivation_order={"type": ["number", "null"]})
SCHEMA_MP = {"type": "object", "additionalProperties": False, "required": ["records", "notes"],
             "properties": {"records": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                                  "required": list(FIELDS_MP), "properties": FIELDS_MP}},
                            "notes": {"type": "string"}}}
PERF = ("conversion", "selectivity", "yield", "rate", "activity", "stability", "time on stream", "performance",
        "productivity", "space-time", "tof")

EXTRACT_PROMPT = """You extract experimental catalyst-performance data for {reaction} from one research paper, for a plant cost model.
The paper is a Docling parse (reading-order text with '=== PAGE n ===' markers, tables as Markdown under '[TABLE k]'), followed by images of its performance figures.
Key reactant: {key}. Product: {product}. Co-feed whose ratio to the key reactant matters: {cofeed}.
{scope}
One record per catalyst x reaction-condition entry measured in THIS paper (each catalyst at each temperature / pressure / feed / space velocity / time-on-stream point).
- key_conversion = conversion of {key}; product_selectivity = selectivity to {product}; product_rate = formation rate of {product} (or STY / productivity) exactly as printed, with unit and basis.
- key_reactant_fraction = mole/volume fraction of {key} in the feed when stated or computable from stated flows; cofeed_ratio = moles of {cofeed} per mole of {key} in the feed.
- Copy numbers exactly as printed in the paper's own unit (apply power-of-ten multipliers from headers/axis labels); null + qualifier 'missing' when absent; '=' printed, '~' read from a plot, '<'/'>' bounds. A condition stated once for a table/figure/series applies to all its entries (say where in location).
- Stability tests: one record per run with initial and final conversion and duration; main fields carry the initial values.
- components: active metals/oxides, promoters, support, with wt% only when stated in wt%.
- Never compute or guess; a wrong number is worse than a null."""


EXTRACT_PROMPT_MP = EXTRACT_PROMPT + """
- byproduct_selectivities: every other product with its printed selectivity, one entry per species. species as a
  formula: CO, CO2, CH4, C2H4, C2H6, C3H6, C3H8, H2; oxygenates as structural formulas CH3CHO (acetaldehyde), HCHO
  (formaldehyde), CH3COOH (acetic acid), CH2CHCHO (acrolein), CH2CHCOOH (acrylic acid), CH3COCH2OH (hydroxyacetone),
  CH3COCH3 (acetone), CH2CHCH2OH (allyl alcohol), CH3CH2CHO (propanal); 'coke' for carbon deposits or the missing
  carbon the paper attributes to coke; 'other' when unidentified. selectivity_basis: carbon, molar or mass as the paper
  defines it, 'unknown' if not stated.
- deactivation_constant: a deactivation rate constant printed by the paper (with its unit, e.g. min^-1 or h^-1) and
  deactivation_order its order; null when the paper gives none (do not derive one from conversion decay)."""


def profile(multiproduct=False):
    """(prompt template, schema) of the extraction; A36.2 adds by-products and printed deactivation constants."""
    return (EXTRACT_PROMPT_MP, SCHEMA_MP) if multiproduct else (EXTRACT_PROMPT, SCHEMA)


SPECIES_ALIASES = {"acetaldehyde": "CH3CHO", "formaldehyde": "HCHO", "acetic acid": "CH3COOH", "acrolein": "CH2CHCHO",
                   "acrylic acid": "CH2CHCOOH", "hydroxyacetone": "CH3COCH2OH", "acetol": "CH3COCH2OH",
                   "acetone": "CH3COCH3", "allyl alcohol": "CH2CHCH2OH", "propanal": "CH3CH2CHO",
                   "propionaldehyde": "CH3CH2CHO", "C3H4O": "CH2CHCHO", "C2H4O2": "CH3COOH", "C3H4O2": "CH2CHCOOH",
                   "C3H6O2": "CH3COCH2OH", "carbon": "coke", "coke": "coke", "other": "other", "others": "other"}


def byproducts(x):
    """{species: selectivity fraction} from an A36.2 extracted record (empty when absent)."""
    out = {}
    for b in x.get("byproduct_selectivities") or []:
        v = nz.frac(b.get("selectivity") or {})
        if v is None:
            continue
        name = (b.get("species") or "").strip()
        key = SPECIES_ALIASES.get(name, SPECIES_ALIASES.get(name.lower(), name))
        out[key] = round(out.get(key, 0.0) + v, 6)
    return out


def printed_deactivation(x):
    """(kd per h, order) from a printed deactivation constant, or (None, None)."""
    kd = nz.num(x.get("deactivation_constant") or {})
    unit = ((x.get("deactivation_constant") or {}).get("unit") or "").lower().replace(" ", "")
    if not kd or kd <= 0:
        return None, None
    per = 60.0 if "min" in unit else 3600.0 if re.search(r"(^|[^a-z])s(-1|\^-1|⁻¹)|sec", unit) else 1.0
    order = x.get("deactivation_order")
    return kd * per, (float(order) if isinstance(order, (int, float)) and order > 0 else 1.0)


def t10_from_kd(kd_h, order):
    """Hours to lose 10 % activity under Levenspiel decay a = exp(-kd t) (order 1) or [1+(d-1)kd t]^(-1/(d-1))."""
    if abs(order - 1.0) < 1e-9:
        return -math.log(0.9) / kd_h
    return (0.9 ** (-(order - 1.0)) - 1.0) / ((order - 1.0) * kd_h)


def slug(s):
    return re.sub(r"[^A-Za-z0-9]+", "_", s)[:60]


# ------------------------------------------------------------------ extraction
def extract(ws, client_factory, model, reaction, key, product, cofeed, scope, stems=None, workers=6,
            usage_csv=None, effort="medium", text_fn=None, multiproduct=False):
    """Extract every ocr/<stem>.md of the workspace not yet in extracted/ (or the given stems), in parallel. text_fn, when
    given, maps the parse text to the text sent (A21: md_trim drops the reference list and back matter)."""
    ocr = Path(ws) / "ocr"
    out = Path(ws) / "extracted"
    out.mkdir(exist_ok=True)
    mds = [p for p in sorted(ocr.glob("*.md")) if (stems is None or p.stem in stems) and not (out / f"{p.stem}.json").exists()]
    template, schema = profile(multiproduct)
    system = template.format(reaction=reaction, key=key, product=product, cofeed=cofeed or "none", scope=scope)

    def one(md):
        figs = json.loads((md.parent / (md.stem + "_figs.json")).read_text(encoding="utf-8"))
        chosen = [f for f in figs if f["caption"] and any(w in f["caption"].lower() for w in PERF)][:8]
        text = md.read_text(encoding="utf-8")
        content = [{"type": "input_text", "text": text_fn(text) if text_fn else text}]
        for f in chosen:
            p = md.parent / (md.stem + "_figs") / f["file"]
            if p.exists():
                content.append({"type": "input_text", "text": f"[Image: page {f['page']}] {f['caption'][:500]}"})
                content.append({"type": "input_image", "detail": "high",
                                "image_url": "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode()})
        client = client_factory()
        t0 = time.time()
        for attempt in range(3):
            try:
                pieces, final = [], None
                for ev in client.responses.create(model=model, instructions=system, input=[{"role": "user", "content": content}],
                                                  text={"format": {"type": "json_schema", "name": "records", "strict": True, "schema": schema}},
                                                  reasoning={"effort": effort}, store=False, stream=True):
                    if ev.type == "response.output_text.delta":
                        pieces.append(ev.delta)
                    elif ev.type in ("response.completed", "response.incomplete"):
                        final = ev.response
                if final is None:
                    raise RuntimeError("no final response")
                data = json.loads("".join(pieces))
                break
            except Exception as e:  # noqa: BLE001
                err = f"{type(e).__name__}: {str(e)[:200]}"
                time.sleep(10 * (attempt + 1))
        else:
            return dict(paper=md.stem, error=err)
        u = final.usage
        data["_meta"] = dict(model=model, images=len(chosen), tokens_in=u.input_tokens, tokens_out=u.output_tokens,
                             seconds=round(time.time() - t0, 1))
        (out / f"{md.stem}.json").write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        row = dict(timestamp=datetime.now().isoformat(timespec="seconds"), paper=md.stem, model=model, images=len(chosen),
                   prompt_tokens=u.input_tokens, completion_tokens=u.output_tokens, n_records=len(data["records"]),
                   seconds=round(time.time() - t0, 1))
        if usage_csv:
            new = not Path(usage_csv).exists()
            with open(usage_csv, "a", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, list(row))
                if new:
                    w.writeheader()
                w.writerow(row)
        return row

    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(one, mds))


# ------------------------------------------------------------------ normalisation
def comparison_age_hours(value):
    """Numeric age for comparing measurements of the same catalyst state."""
    amount = nz.num(value)
    if amount is None or amount < 0 or value.get("qualifier") in ("<", ">"):
        return None
    unit = (value.get("unit") or "").strip().lower()
    if amount == 0 or unit in ("h", "hr", "hrs", "hour", "hours"):
        return amount
    if unit in ("s", "sec", "secs", "second", "seconds"):
        return amount / 3600
    if unit.startswith(("min", "day")) or unit == "d":
        return nz.hours(value)
    if unit in ("wk", "week", "weeks"):
        return amount * 168
    return None


def comparison_mass_contact(mass, flow):
    """Catalyst mass / total volumetric feed, retaining the reported gas volume reference."""
    if not mass or not flow or any(d.get("qualifier") in ("<", ">") for d in (mass, flow)):
        return None, None
    grams = {"mg": .001, "g": 1., "kg": 1000.}.get((mass.get("unit") or "").strip().lower())
    m, q = nz.num(mass), nz.num(flow)
    if grams is None or m is None or q is None or not (0 < m < math.inf and 0 < q < math.inf):
        return None, None
    unit = (flow.get("unit") or "").lower().replace("−", "-").replace("⁻¹", "-1").replace("³", "3")
    unit = re.sub(r"[\s·^()]", "", unit)
    if unit == "sccm":
        return m * grams / q, "standard"
    basis = "reported"
    for tag, label in (("stp", "STP"), ("ntp", "NTP")):
        if tag in unit:
            basis, unit = label, unit.replace(tag, "")
    if unit.startswith(("nml", "nl")):
        basis, unit = "normal", unit[1:]
    match = re.fullmatch(r"(ml|l|cm3|cc)(?:/(min|h|s)|(min|h|s)-1)", unit)
    if not match:
        return None, None
    volume, slash_time, inverse_time = match.groups()
    ml_min = q * (1000 if volume == "l" else 1) * {"min": 1, "s": 60, "h": 1/60}[slash_time or inverse_time]
    return m * grams / ml_min, basis


def total_pressure_evidence(path, key):
    """Index explicit feed fraction and total pressure stated together in a source sentence."""
    if not path.is_file() or not key:
        return {}
    text = path.read_text(encoding="utf-8").translate(str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789"))
    pattern = (r"(?<![\d.])(?P<pct>\d+(?:\.\d+)?)\s*(?:(?:vol|mol)\.?\s*)?%\s*" + re.escape(key)
               + r"\b[^.!?\n]{0,160}?\btotal pressure\s+(?:(?:was|is|of|maintained|held|kept|fixed|at|set|constant|the)\s+){0,6}"
                 r"(?:(?:atmospheric|ambient) pressure|(?P<p>\d+(?:\.\d+)?)\s*(?P<unit>MPa|kPa|bar|atm|Pa)\b)")
    results = {}
    for match in re.finditer(pattern, text, re.IGNORECASE):
        fraction = float(match["pct"]) / 100
        total = nz.pres_bar(dict(value=float(match["p"]), unit=match["unit"])) if match["p"] else 1.01325
        if 0 < fraction < 1 and total > 0:
            results.setdefault(round(fraction, 8), {})[total] = match.group()
    return {y: next(iter(items.items())) for y, items in results.items() if len(items) == 1}


def resolve_lab_pressure(printed_bar, y_key, evidence):
    known = evidence.get(round(y_key, 8)) if y_key is not None else None
    if known and printed_bar and not math.isclose(printed_bar, known[0], rel_tol=.02):
        if math.isclose(printed_bar, y_key * known[0], rel_tol=.02):
            return known
    return printed_bar, None


def normalise(ws, cfg):
    key, product = cfg["stoich"]["key"], cfg["stoich"]["product"]
    nz.MW.update({s: v["MW"] for s, v in cfg["species"].items()})
    cofeed = next(iter(cfg["lab_feed"]["default_ratio"]), None)
    rows, gates = [], defaultdict(int)
    fixes = cfg.get("corrections")                     # A19: literature corrections {(paper, idx): [correction]}
    for f in sorted((Path(ws) / "extracted").glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        evidence = total_pressure_evidence(Path(ws) / "ocr" / (f.stem + ".md"), key) if cfg.get("refine_conditions") else {}
        for i, x in enumerate(d.get("records", [])):
            done = []
            if fixes and (f.stem, i) in fixes:
                x = copy.deepcopy(x)
                for c in fixes[(f.stem, i)]:
                    x[c["field"]] = c["corrected"]
                    done.append(c["field"])
            els = nz.elements(x["components"])
            act = [e for e in els if e[2] in ("active_metal", "active_oxide")]
            metal_wt = sum(e[1] for e in act if e[1]) if act else None
            T = nz.temp_K(x["temperature"])
            reported_pressure = nz.pres_bar(x["pressure"])
            P = reported_pressure or 1.01325
            X, S, Y = nz.frac(x["key_conversion"]), nz.frac(x["product_selectivity"]), nz.frac(x["product_yield"])
            if X is None and Y is not None and S:
                X = Y / S
            if S is None and Y is not None and X:
                S = Y / X
            s_src = "printed" if S is not None else None
            if S is None and cfg["stoich"].get("S_default") is not None:
                S, s_src = cfg["stoich"]["S_default"], "stoichiometry"   # A19: declared single product set
            y = nz.frac(x["key_reactant_fraction"]) if nz.num(x["key_reactant_fraction"]) else nz.feed_fraction(x["feed_composition"], key)
            ff = nz.feed_flows(x["feed_composition"])
            if not y and ff.get(key) and len(ff) > 1:
                y = ff[key] / sum(ff.values())
            pressure_note = None
            if evidence and "pressure" not in done:
                confirmed, pressure_note = resolve_lab_pressure(reported_pressure, y, evidence)
                if pressure_note:
                    P = confirmed
            ratio = nz.num(x["cofeed_ratio"])
            y_co = (ratio * y) if (ratio is not None and y) else (nz.feed_fraction(x["feed_composition"], cofeed) if cofeed else None)
            r = nz.rate_kg_per_kg_h(x["product_rate"], x["product_rate_basis"], product, metal_wt) or None
            r_src = "printed" if r else None
            if r and r > nz.R_MAX_PRINTED:
                gates["printed rate > 50 kg/kg/h (unit error)"] += 1
                r, r_src = None, None
            if r is None and X and S and y:
                m, fl = nz.mass_g(x["catalyst_mass"]), nz.flow_ml_min(x["total_flow"])
                if not fl and len(ff) > 1:
                    fl = sum(ff.values())
                sv, svu = nz.num(x["space_velocity"]), nz.sv_unit(x["space_velocity"])
                mol = None
                if fl and m:
                    mol, r_src = fl * y * 60 / 22414 / m, "derived"
                elif sv and ("ml" in svu or "l" in svu) and x["space_velocity_basis"] == "per_mass_catalyst":
                    mol, r_src = sv * (1000 if "ml" not in svu else 1) * y / 22414, "derived"
                elif sv and x["space_velocity_basis"] == "per_mass_catalyst" and "h" in svu and "l" not in svu:
                    mol, r_src = sv / nz.MW[key], "derived"          # WHSV on the key-reactant mass
                elif sv and x["space_velocity_basis"] == "per_volume_catalyst" and "h" in svu and "g" not in svu:
                    mol, r_src = sv * y / 22.414 / nz.RHO_BED_KG_L / 1000, "derived_rho"
                if mol:
                    r = mol * X * S * cfg["stoich"].get("product_per_key", 1.0) * nz.MW[product]
                    if r > nz.R_MAX_PRINTED:        # the same unit-error gate as for printed rates
                        gates["derived rate > 50 kg/kg/h (unit error)"] += 1
                        r, r_src = None, None
            X0, Xf, td = nz.frac(x["stability_initial_conversion"]), nz.frac(x["stability_final_conversion"]), nz.hours(x["stability_duration"])
            kd = tcyc = None
            if X0 and Xf and td and 0 < Xf < 1 and 0 < X0 < 1:
                kd = max((math.log((1 - Xf) / Xf) - math.log((1 - X0) / X0)) / td, 1e-6)
                tcyc = (math.log((1 - 0.9 * X0) / (0.9 * X0)) - math.log((1 - X0) / X0)) / kd
            if cfg.get("multiproduct"):                 # A36.2: a printed deactivation constant takes precedence
                kd_p, order_p = printed_deactivation(x)
                if kd_p:
                    kd, tcyc = kd_p, t10_from_kd(kd_p, order_p)
            ok = bool(T and X and S and r and 0 < X <= 1 and 0 < S <= 1)
            if X and X > 1:
                gates["conversion > 1"] += 1
            if S and S > 1:
                gates["selectivity > 1"] += 1
            rows.append(dict(paper=f.stem, idx=i, catalyst=x["catalyst_name"], elements=json.dumps([[e[0], e[1]] for e in els]),
                             T_K=T, P_bar=P, y_key=y, y_h2=y_co, X=X, S=S, r=r, r_src=r_src, t_cycle_h=tcyc, kd_h=kd,
                             X0=X0, Xf=Xf, stab_h=td, source=x["data_source_type"], location=x["location"], page=x.get("page"),
                             sv=f"{nz.num(x['space_velocity'])} {x['space_velocity'].get('unit') or ''}".strip(), usable=ok,
                             **({"S_src": s_src} if cfg["stoich"].get("S_default") is not None else {}),
                             **({"corrected": ";".join(done)} if fixes is not None else {})))
            if cfg.get("multiproduct"):
                kd_p, order_p = printed_deactivation(x)
                rows[-1].update(S_by=json.dumps(byproducts(x)), selectivity_basis=x.get("selectivity_basis") or "unknown",
                                kd_order=order_p if kd_p else None, kd_printed=bool(kd_p))
            if cfg.get("comparison_context"):
                rows[-1].update(lab_pressure_reported=bool(reported_pressure and reported_pressure > 0),
                                sv_basis=x.get("space_velocity_basis"), time_on_stream_h=comparison_age_hours(x.get("time_on_stream")))
            if cfg.get("refine_conditions"):
                contact, volume_basis = comparison_mass_contact(x.get("catalyst_mass"), x.get("total_flow"))
                rows[-1].update(mass_contact_g_min_ml=contact, flow_volume_basis=volume_basis,
                                extracted_pressure_bar=reported_pressure, total_pressure_evidence=pressure_note)
    with open(Path(ws) / "records.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return rows, dict(gates)


def verify(ws):
    import pypdfium2 as pdfium
    fields = ("temperature", "key_conversion", "product_selectivity", "product_yield", "product_rate", "space_velocity",
              "stability_initial_conversion", "stability_final_conversion")
    printed = found = plot = 0
    for f in sorted((Path(ws) / "extracted").glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        md = (Path(ws) / "ocr" / f"{f.stem}.md").read_text(encoding="utf-8")
        pdfp = next((p for p in (Path(ws) / "pdf").glob("*.pdf") if p.stem[:60] == f.stem), None)
        raw = ""
        if pdfp:
            doc = pdfium.PdfDocument(str(pdfp))
            raw = " ".join(doc[i].get_textpage().get_text_range() for i in range(len(doc)))
            doc.close()
        pool = {float(m) for m in re.findall(r"\d+(?:\.\d+)?", (md + " " + raw).replace(",", ""))}
        for r in d.get("records", []):
            for k in fields:
                v = r[k]
                if v["value"] is None:
                    continue
                if v["qualifier"] == "~":
                    plot += 1
                    continue
                if v["qualifier"] == "missing":
                    continue
                x = abs(float(v["value"]))
                cands = {x, round(x * 100, 6), round(x / 100, 6), round(x * 1e3, 6), round(x / 1e3, 6), round(x - 273.15, 2), round(x + 273.15, 2)}
                if x:
                    e = int(f"{x:e}".split("e")[1])
                    cands |= {round(x / 10 ** e, 6), round(x / 10 ** (e - 2), 6)}
                printed += 1
                found += any(abs(c - p) <= 1e-6 * max(1, p) for c in cands for p in pool)
    return dict(printed=printed, found=found, plot_readings=plot, traceable=round(found / max(printed, 1), 3))


# ------------------------------------------------------------------ analysis
def _recs(rows):
    out = []
    for r in rows:
        if not r["usable"]:
            continue
        comps = [dict(element=e, wt_pct=w) for e, w in json.loads(r["elements"])]
        out.append(dict(r, rec=dict(T_K=r["T_K"], X=r["X"], S=r["S"], r=r["r"], components=comps, t_cycle_h=r["t_cycle_h"],
                                    P_bar=r["P_bar"], y_key=r["y_key"], y_h2=r["y_h2"])))
    return out


def analyse(ws, cfg, rows, tag="main"):
    recs = _recs(rows)
    ref = fw.reference_record(cfg)
    c_ref, d_ref = fw.cost(cfg, ref, detail=True)
    for r in recs:
        r["rec"]["xeq_lab"] = fw.lab_xeq(cfg, r["rec"])
        r["cost"], d = fw.cost(cfg, r["rec"], detail=True)
        r["Xp"] = d["Xp"]
    # NCE metrics (nce_metrics.py, calibrated on the NCE methanol and NH3 tables): comparison group = paper, pressure,
    # feed ratio and space velocity; lab metric = productivity (as STY / rate in NCE), conversion, selectivity
    import pandas as pd
    df = pd.DataFrame([dict(paper=r["paper"], catalyst=re.sub(r"\s+", "", str(r["catalyst"]).lower()),
                            group=f"{r['paper']} | {round(r['P_bar'], 1)} bar | y {round(r['y_key'] or 0, 3)} | co {round(r['y_h2'] or 0, 3)} | sv {r.get('sv', '')}",
                            productivity=r["r"], conversion=r["X"], selectivity=r["S"], cost=r["cost"]) for r in recs])
    rank = {m: nm.metrics(df, lab=m) for m in ("productivity", "conversion", "selectivity")}
    # attribution and elasticities
    props = {"selectivity": ("S",), "activity": ("X", "r", "xeq_lab"), "temperature": ("T_K",), "metal": ("components",),
             "stability": ("t_cycle_h",)}
    tot = defaultdict(float)
    for r in recs:
        for name, ks in props.items():
            x = copy.deepcopy(ref)
            for k in ks:
                if k == "t_cycle_h" and r["rec"].get(k) is None:
                    continue
                x[k] = r["rec"][k]
            tot[name] += abs(fw.cost(cfg, x) - c_ref)
    T = sum(tot.values()) or 1
    attribution = {k: round(v / T, 3) for k, v in tot.items()}
    el = {"+1 pt selectivity": fw.cost(cfg, dict(ref, S=min(ref["S"] + 0.01, 1.0))) - c_ref,
          "activity x2": fw.cost(cfg, dict(ref, r=ref["r"] * 2)) - c_ref}
    if cfg["regeneration"]["enabled"] and ref.get("t_cycle_h"):
        el["stability x10"] = fw.cost(cfg, dict(ref, t_cycle_h=ref["t_cycle_h"] * 10)) - c_ref
    key = cfg["stoich"]["key"]
    cfg2 = copy.deepcopy(cfg)
    cfg2["species"][key]["price_usd_t"] *= 0.99
    fw.init_reference(cfg2)
    el[f"{key} price -1 %"] = fw.cost(cfg2, ref) - c_ref
    expensive = max((s for s, v in cfg["species"].items() if v.get("price_usd_t")), key=lambda s: cfg["species"][s]["price_usd_t"])
    if expensive != key:
        cfg3 = copy.deepcopy(cfg)
        cfg3["species"][expensive]["price_usd_t"] *= 0.99
        fw.init_reference(cfg3)
        el[f"{expensive} price -1 %"] = fw.cost(cfg3, ref) - c_ref
    # backward: selectivity needed to reach the reference cost
    need = []
    for r in recs:
        f = lambda S: fw.cost(cfg, dict(r["rec"], S=S)) - c_ref  # noqa: E731
        try:
            need.append(brentq(f, 0.3, 1.0) if f(1.0) < 0 < f(0.3) else None)
        except ValueError:
            need.append(None)
    costs = sorted(r["cost"] for r in recs)
    best = min(recs, key=lambda r: r["cost"])
    summary = dict(
        parameter_set=cfg.get("parameter_set"), n_usable=len(recs), n_records=len(rows), n_papers=len({r["paper"] for r in recs}),
        reference=dict(name=cfg["reference"]["name"], cost=round(c_ref, 2), parts={k: round(v, 2) for k, v in d_ref["parts"].items()},
                       largest=max(d_ref["parts"], key=d_ref["parts"].get)),
        cheapest=dict(paper=best["paper"], catalyst=best["catalyst"], T_C=round(best["T_K"] - 273.15), cost=round(best["cost"], 2)),
        cost_quantiles=dict(min=round(costs[0], 1), median=round(st.median(costs), 1), max=round(costs[-1], 1)),
        below_reference=int(sum(c < c_ref for c in costs)), ranking=rank, attribution_share=attribution,
        cost_change_at_reference={k: round(v, 3) for k, v in el.items()},
        selectivity_needed_reachable=sum(1 for s in need if s), records_X_below_half_Xp=sum(1 for r in recs if r["X"] < 0.5 * r["Xp"]))
    with open(Path(ws) / f"costs_{tag}.csv", "w", newline="", encoding="utf-8") as fh:
        keys = [k for k in recs[0] if k != "rec"]
        w = csv.DictWriter(fh, keys)
        w.writeheader()
        w.writerows({k: r[k] for k in keys} for r in recs)
    (Path(ws) / f"summary_{tag}.json").write_text(json.dumps(summary, indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o)), encoding="utf-8")
    return summary


def sensitivity(ws, cfg, rows):
    """One-at-a-time over cfg['uncertain'] = [{path: 'species.C3H8.price_usd_t', low, high, source}]."""
    out = []
    for u in cfg.get("uncertain", []):
        for side in ("low", "high"):
            c2 = copy.deepcopy(cfg)
            d = c2
            ks = u["path"].split(".")
            for k in ks[:-1]:
                d = d[k]
            d[ks[-1]] = u[side]
            fw.init_reference(c2)
            s = analyse(ws, c2, rows, tag="sens")
            out.append(dict(param=u["path"], side=side, value=u[side], ref_cost=s["reference"]["cost"],
                            largest=s["reference"]["largest"],
                            largest_share=round(s["reference"]["parts"][s["reference"]["largest"]] / s["reference"]["cost"], 3),
                            productivity_leader_differs=s["ranking"]["productivity"]["point_level"].get("changed", 0),
                            cheapest=s["cheapest"]["catalyst"], below_reference=s["below_reference"]))
    for p in ("costs_sens.csv", "summary_sens.json"):
        (Path(ws) / p).unlink(missing_ok=True)
    if out:
        with open(Path(ws) / "sensitivity.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, list(out[0]))
            w.writeheader()
            w.writerows(out)
    return out


def check_config(cfg):
    """Schema and sanity checks of a reaction config; returns (problems, reference summary)."""
    need = ["species", "stoich", "thermo", "plant", "lab_feed", "switches", "energy", "capex", "catalyst", "regeneration",
            "reference", "finance", "prices", "metal_usd_per_kg", "sources"]
    probs = [f"missing '{k}'" for k in need if k not in cfg]
    if probs:
        return probs, None
    nu = cfg["stoich"]["nu"]
    for s in nu:
        if s not in cfg["species"]:
            probs.append(f"species '{s}' not in species")
    for s, v in nu.items():
        if v < 0 and not cfg["species"].get(s, {}).get("price_usd_t") and cfg["species"].get(s, {}).get("price_usd_t") != 0:
            probs.append(f"reactant '{s}' has no price_usd_t")
    sh = cfg["capex"]
    if abs(sh["fixed_share"] + sh["throughput_share"] + sh["reactor_share"] - 1) > 1e-6:
        probs.append("capex shares must sum to 1")
    try:
        fw.init_reference(cfg)
        c, d = fw.cost(cfg, fw.reference_record(cfg), detail=True)
        ref = dict(cost=round(c, 2), parts={k: round(v, 2) for k, v in d["parts"].items()}, Xp=round(d["Xp"], 3),
                   Xeq_plant=round(d["Xeq"], 3))
    except Exception as e:  # noqa: BLE001
        return probs + [f"reference cost failed: {type(e).__name__}: {e}"], None
    return probs, ref
