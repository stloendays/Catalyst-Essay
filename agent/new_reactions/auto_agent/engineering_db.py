"""A21 (user 2026-11-27): a verified database of generic engineering and economic parameters for the agent.

Why: 22 builds made 320 web searches (7.2 M search-input tokens), many for the same generic numbers, and different builds
took different values for them (industrial electricity 0.080 / 0.0938 / 0.0964 USD/kWh, Henry Hub gas 3.5 / 3.8 / 5.0
USD/MMBtu, compressor isentropic efficiency 0.75 / 0.80), several from lecture notes or file-sharing copies.

What it holds: only parameters that are not specific to one reaction or catalyst (utility prices, capital estimation
basis, finance, operating basis, equipment efficiencies, heat-transfer and utility temperatures, separation energy
conventions). No reaction data, catalyst data, kinetics or results; no content of blind-test reactions.

Two stores:
- engineering_db.json (this directory): the verified entries, versioned and frozen with the code (DB_VERSION, sha256
  in the preregistration). Only these are returned to the agent.
- D:/agent_runs/_engineering_db/candidates.json: generic published parameters harvested from builds whose check_model
  passed. Never shown to the agent; engineering_db_verify.py checks each against its cited source text and a verified
  one joins the next frozen version.

query_knowledge(query, parameters): deterministic keyword match (L0, no model). Every returned entry is logged in the
run's estimates.json (kind database, method database:engineering/<parameter>) and carries a sources_row the source check
accepts. Entries whose source names a held-out work are dropped for the run (holdout_hit of the runner).
"""
import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
DB_FILE = HERE / "engineering_db.json"
CANDIDATES = Path(os.environ.get("ENGINEERING_DB_DIR", r"D:\agent_runs\_engineering_db")) / "candidates.json"
MAX_RESULTS = 12
CATEGORIES = ("utilities_prices", "capital_basis", "finance", "operation", "equipment", "heat_transfer", "separation",
              "catalyst_cost")

# parameter names that are generic (harvest) and names that are reaction- or plant-specific (never harvested)
GENERIC = re.compile(r"(compressor|pump|turbine|furnace|fired_heater|heater_eff|cooling_water|refrigerat|intercool|"
                     r"approach|ambient|operating_hours|hours_per|scale_exponent|scaling_exponent|lang|installation|"
                     r"cepci|capital_recovery|discount|plant_life|economic_life|fixed_om|om_fraction|maintenance|"
                     r"electricity|natural_gas|steam_price|cooling_water_price|psa_|membrane_|distillation|knockout|"
                     r"pressure_drop|heat_exchanger_u|overall_heat|mechanical_eff|motor_eff|cost_year)", re.I)
SPECIFIC = re.compile(r"(kinetic|selectiv|conversion|catalyst\.(?!support)|reactor\.|reference_plant|capacity|share\.|"
                      r"capex\.share|feed\.|feeds\.|product\.|specific_usd_per|source_feed|_gj_per_t|area_m2|_per_h\b)", re.I)


def _json(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def load(path=DB_FILE):
    d = _json(path, {}) or {}
    return d.get("version", "none"), [e for e in d.get("entries", []) if e.get("status") == "verified"]


def db_sha256(path=DB_FILE):
    p = Path(path)
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None


def _tokens(s):
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", str(s or ""))
    return {t for t in re.split(r"[^a-z0-9]+", s.lower()) if len(t) > 1 and t not in STOP}


STOP = {"the", "of", "and", "for", "in", "a", "to", "per", "value", "typical", "industrial", "plant", "usd", "kg", "t"}


def search(entries, query, parameters=(), limit=MAX_RESULTS):
    """Entries ranked by token overlap with the query and parameter names (exact parameter or alias first)."""
    want = {str(p).lower().strip() for p in parameters or [] if str(p).strip()}
    q = _tokens(query) | {t for p in want for t in _tokens(p)}
    scored = []
    for e in entries:
        names = {e["parameter"].lower()} | {a.lower() for a in e.get("aliases", [])}
        exact = bool(want & names) or any(w.split(".")[-1] == n.split(".")[-1] for w in want for n in names)
        toks = _tokens(" ".join([e["parameter"], " ".join(e.get("aliases", [])), e.get("category", ""),
                                 e.get("applicability", ""), e.get("unit", "")]))
        s = len(q & toks) / max(1, len(q)) + (2.0 if exact else 0.0)
        if s >= 0.5:
            scored.append((s, e))
    scored.sort(key=lambda x: -x[0])
    return [e for _, e in scored[:limit]]


def _log(ws, e, version):
    from correlations import ESTIMATES_FILE
    p = Path(ws) / ESTIMATES_FILE
    log = _json(p, {}) or {}
    method = f"database:engineering/{e['parameter']}"
    inputs = dict(entry=e["id"], db_version=version)
    eid = hashlib.sha256(json.dumps([method, inputs], sort_keys=True).encode()).hexdigest()[:10]
    log[eid] = dict(id=eid, method=method, kind="database", inputs=inputs, outputs={e["parameter"]: e["value"]},
                    value=e["value"], low=e.get("low", e["value"]), high=e.get("high", e["value"]), unit=e["unit"],
                    source=f"{e['source']} ({e.get('location', '')}); engineering database {version}",
                    applicability=e.get("applicability", ""), warnings=[])
    p.write_text(json.dumps(log, indent=1), encoding="utf-8")
    return eid


def query(h, query_text, parameters):
    version, entries = load()
    hit_fn = getattr(__import__("sys").modules.get(type(h).__module__), "holdout_hit", None)
    holdout = getattr(h, "holdout", None)
    rows, withheld = [], 0
    for e in search(entries, query_text, parameters):
        if hit_fn and holdout and hit_fn(holdout, json.dumps(e, ensure_ascii=False)):
            withheld += 1
            continue
        eid = _log(h.ws, e, version)
        rows.append(dict(parameter=e["parameter"], value=e["value"], low=e.get("low"), high=e.get("high"), unit=e["unit"],
                         applicability=e.get("applicability"), source=e["source"], location=e.get("location"),
                         estimate_id=eid,
                         sources_row=dict(type="published", source=f"{e['source']}#database:engineering/{e['parameter']}",
                                          location=f"estimates.json#{eid}", value=e["value"], unit=e["unit"])))
    if hasattr(h, "log"):
        h.log({"query_knowledge": dict(query=str(query_text)[:200], parameters=list(parameters or [])[:12],
                                       found=len(rows), withheld=withheld, db_version=version)})
    out = dict(results=rows, db_version=version,
               note=("verified generic engineering data; cite an entry with its sources_row (value exactly as given). "
                     "Use web_search only for what is not here or does not fit your conditions."))
    if not rows:
        import a274
        out["note"] = (a274.knowledge_note(h) if a274.on(h) else
                       "no verified entry; search the literature or the web")
    if re.search(r"price|cost of|tariff", f"{query_text} {' '.join(map(str, parameters or []))}", re.I):
        out["price_table"] = ("utility, feed, metal and finance prices (electricity, natural gas, hydrogen, CO2, capital "
                              "recovery factor, fixed O&M, metals) come from the fixed price table: use lookup_price")
    return out


TOOL = {"type": "function", "name": "query_knowledge", "strict": True,
        "description": "Verified database of GENERIC engineering and economic parameters (utility prices, capital cost "
                       "basis and scaling, finance, operating hours, compressor/pump/heater efficiencies, approach and "
                       "utility temperatures, separation energy conventions), each with value, range, conditions and "
                       "source. Query it before a web search for such a number; cite the returned sources_row. Not for "
                       "reaction, catalyst or kinetic data.",
        "parameters": {"type": "object", "additionalProperties": False, "required": ["query", "parameters"],
                       "properties": {"query": {"type": "string"},
                                      "parameters": {"type": "array", "items": {"type": "string"}}}}}

PROMPT = """
A21 engineering database: before a web search for a generic engineering or economic number (utility or energy prices,
cost index and scaling, finance, operating hours, equipment efficiencies, approach and utility temperatures, separation
energy), call query_knowledge and cite the returned sources_row; search only for what it does not hold."""


# ------------------------------------------------------------------ harvesting candidates (never shown to the agent)
def harvest(ws, run_name, reaction=""):
    """Generic published rows of sources.csv of a build whose check_model passed -> candidates.json (cross-run)."""
    import csv
    import a21
    p = Path(ws) / "sources.csv"
    if not p.exists():
        return 0
    new = {}
    for r in csv.DictReader(open(p, encoding="utf-8")):
        name = (r.get("parameter") or "").strip()
        src = (r.get("source") or "").strip()
        if (r.get("type") or "").strip() != "published" or not src.startswith("http") or not GENERIC.search(name) \
                or SPECIFIC.search(name):
            continue
        try:
            v = float(r.get("value"))
        except (TypeError, ValueError):
            continue
        key = hashlib.sha256(json.dumps([name.lower(), v, r.get("unit"), src]).encode()).hexdigest()[:16]
        new[key] = dict(parameter=name, value=v, unit=(r.get("unit") or "").strip(), source=src,
                        location=(r.get("location") or "").strip(), note=(r.get("note") or "").strip()[:300],
                        runs=[run_name], reaction=reaction[:80], time=datetime.now().isoformat(timespec="seconds"))
    if not new:
        return 0
    cur = _json(CANDIDATES, {}) or {}
    for k, v in new.items():
        if k in cur:
            cur[k]["runs"] = sorted(set(cur[k].get("runs", [])) | set(v["runs"]))
            v = cur[k]
        new[k] = v
    a21._update_json(CANDIDATES, new)
    return len(new)
