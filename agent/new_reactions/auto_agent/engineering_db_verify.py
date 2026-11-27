"""Offline: verify engineering-database candidates against their cited sources and write the next engineering_db.json.

Usage (outside any build):  python engineering_db_verify.py [--reactions ch4,pdh] [--seed seed.json] [--version ed-2]

1 candidates: harvested rows (D:/agent_runs/_engineering_db/candidates.json) from builds of the allowed reactions only
  (development reactions by default; blind-test builds are never a source) plus an optional curated seed file
  (e.g. the generic inputs of the published analyses, verified there).
2 canonical name: CANON maps a harvested parameter name to one canonical parameter, category and conditions; a name it
  does not map stays a candidate (needs curation).
3 source check (deterministic): the cited page or PDF is downloaded (cached under _engineering_db/sources/), turned into
  text, and the value must appear as printed (0.75 / 75 % / 75%) within 400 characters of a word of the parameter
  (e.g. 'isentropic', 'hours', 'exponent'). Pages that cannot be fetched stay candidates.
4 prices that the fixed price table already sets (prices.json) are not added: lookup_price is the one source for them.
"""
import argparse
import hashlib
import io
import json
import re
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import engineering_db as edb  # noqa: E402

SRC_DIR = edb.CANDIDATES.parent / "sources"

# raw name pattern -> canonical parameter, category, unit check, conditions, words that must be near the value
CANON = [
    (r"compressor.*(isentropic|eta_is)|isentropic_eff", "compressor.isentropic_efficiency", "equipment", "",
     "multistage centrifugal or reciprocating process gas compressor, per stage", ("isentropic", "compressor")),
    (r"compressor.*mechanical|mechanical_eff", "compressor.mechanical_efficiency", "equipment", "",
     "compressor drive train (shaft to gas)", ("mechanical",)),
    (r"max_stage_ratio|stage_pressure_ratio", "compressor.max_stage_pressure_ratio", "equipment", "",
     "per stage, with intercooling", ("ratio",)),
    (r"pump.*eta|pump.*eff", "pump.efficiency", "equipment", "", "centrifugal process or cooling-water pump", ("pump",)),
    (r"furnace_eff|fired_heater|heater_eff", "fired_heater.efficiency", "equipment", "", "fired process heater, LHV basis",
     ("efficien",)),
    (r"operating_hours|hours_per_y", "plant.operating_hours_per_year", "operation", "h/y",
     "continuous chemical plant, annual on-stream time", ("hour", "h/y", "h/a", "h y", "hours")),
    (r"scale_exponent|scaling_exponent", "capital.scale_exponent", "capital_basis", "",
     "capacity exponent of equipment or plant cost (six-tenths rule)", ("exponent", "six-tenths", "sixth-tenths")),
    # CEPCI is year-specific: added per year from the index table (seed), not from harvested names without a year
    (r"cooling_water_supply", "utilities.cooling_water_supply_temperature", "heat_transfer", "K",
     "cooling-water supply temperature", ("cooling water", "supply", "inlet")),
    (r"cooling_water_return", "utilities.cooling_water_return_temperature", "heat_transfer", "K",
     "cooling-water return temperature", ("cooling water", "return", "outlet")),
    (r"approach", "heat_exchanger.minimum_approach_temperature", "heat_transfer", "K",
     "minimum temperature approach of a heat exchanger", ("approach",)),
    (r"knockout_t", "separation.knockout_drum_temperature", "separation", "K",
     "water knockout after cooling with cooling water", ("knock", "condens", "flash", "separator")),
    (r"knockout_pressure_retention|pressure_drop", "heat_exchanger.pressure_retention_fraction", "heat_transfer", "",
     "outlet/inlet pressure across a heat exchanger or knockout", ("pressure",)),
]
PRICE_TABLE_WORDS = re.compile(r"electricity|natural_gas|hydrogen_price|carbon_dioxide_price|capital_recovery|fixed_om",
                               re.I)


def canonical(name):
    for pat, canon, cat, unit, cond, words in CANON:
        if re.search(pat, name, re.I):
            return dict(parameter=canon, category=cat, unit_hint=unit, applicability=cond, words=words)
    return None


def fetch_text(url):
    """Text of a cited page or PDF, cached; None when it cannot be fetched."""
    import requests
    SRC_DIR.mkdir(parents=True, exist_ok=True)
    f = SRC_DIR / (hashlib.sha256(url.encode()).hexdigest()[:20] + ".txt")
    if f.exists():
        return f.read_text(encoding="utf-8")
    try:
        r = requests.get(url, timeout=60, headers={"User-Agent": "Mozilla/5.0 (research data check)"})
        r.raise_for_status()
    except Exception:  # noqa: BLE001
        return None
    data = r.content
    if data[:4] == b"%PDF" or "pdf" in r.headers.get("content-type", ""):
        try:
            import pdfplumber
            with pdfplumber.open(io.BytesIO(data)) as pdf:
                text = "\n".join((p.extract_text() or "") for p in pdf.pages[:400])
        except Exception:  # noqa: BLE001
            return None
    else:
        text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", r.text, flags=re.S | re.I)
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"&nbsp;|&#160;", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    f.write_text(text, encoding="utf-8")
    return text


def value_forms(v, unit):
    forms = {f"{v:g}", f"{v:.2f}".rstrip("0").rstrip("."), f"{v:,.0f}" if v >= 1000 else f"{v:g}"}
    if 0 < v < 1:
        forms |= {f"{100 * v:g}%", f"{100 * v:g} %", f"{100 * v:g}"}
        s = f"{v:g}"
        if s.startswith("0."):
            forms.add(s[1:])
    if unit.strip() == "K" and v > 200:
        c = v - 273.15
        forms |= {f"{c:g} °C", f"{c:g}°C", f"{c:g} C", f"{c:.0f} °C", f"{c:.0f}°C", f"{c:.0f}"}
    return {x for x in forms if x}


def check(text, v, unit, words):
    """(found, snippet): a printed form of the value within 400 characters of a parameter word."""
    low = text.lower()
    for form in sorted(value_forms(v, unit), key=len, reverse=True):
        for m in re.finditer(r"(?<![\d.,])" + re.escape(form.lower()) + r"(?![\d])", low):
            win = low[max(0, m.start() - 400): m.end() + 400]
            if any(w in win for w in words):
                s = text[max(0, m.start() - 160): m.end() + 160].replace("\n", " ")
                return True, s
    return False, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reactions", default="ch4,pdh", help="build-name prefixes whose candidates may be used")
    ap.add_argument("--seed", default=None, help="curated seed entries (JSON list) to add, already verified")
    ap.add_argument("--version", default=f"ed-{date.today():%Y%m%d}")
    ap.add_argument("--out", default=str(edb.DB_FILE))
    ap.add_argument("--report", default=None)
    a = ap.parse_args()
    allowed = tuple(x.strip() + "_" for x in a.reactions.split(",") if x.strip())
    cands = edb._json(edb.CANDIDATES, {}) or {}
    old = edb._json(a.out, {}) or {}
    entries = {e["id"]: e for e in old.get("entries", [])}
    report = []
    for k, c in sorted(cands.items()):
        runs = [r for r in c.get("runs", []) if r.startswith(allowed)]
        if not runs:
            report.append((c["parameter"], c["value"], "skipped: not from an allowed reaction"))
            continue
        if PRICE_TABLE_WORDS.search(c["parameter"]):
            report.append((c["parameter"], c["value"], "skipped: set by the fixed price table (lookup_price)"))
            continue
        cn = canonical(c["parameter"])
        if not cn:
            report.append((c["parameter"], c["value"], "candidate: no canonical name (curate CANON)"))
            continue
        text = fetch_text(c["source"])
        if text is None:
            report.append((c["parameter"], c["value"], f"candidate: source not fetchable {c['source'][:70]}"))
            continue
        ok, snip = check(text, c["value"], c["unit"] or cn["unit_hint"], cn["words"])
        if not ok:
            report.append((c["parameter"], c["value"], f"candidate: value not found near {cn['words']} in source"))
            continue
        eid = hashlib.sha256(json.dumps([cn["parameter"], c["value"], c["source"]]).encode()).hexdigest()[:12]
        entries[eid] = dict(id=eid, parameter=cn["parameter"], aliases=[c["parameter"]], category=cn["category"],
                            value=c["value"], low=c["value"], high=c["value"], unit=c["unit"] or cn["unit_hint"],
                            applicability=cn["applicability"], source=c["source"], location=c.get("location", "")[:200],
                            evidence=snip[:330], status="verified", verification="value found in the cited source text",
                            origin=sorted(set(runs)), verified_on=str(date.today()))
        report.append((c["parameter"], c["value"], "verified"))
    if a.seed:
        for e in json.loads(Path(a.seed).read_text(encoding="utf-8")):
            e.setdefault("id", hashlib.sha256(json.dumps([e["parameter"], e["value"], e["source"]]).encode()).hexdigest()[:12])
            e.setdefault("status", "verified")
            entries[e["id"]] = e
            report.append((e["parameter"], e["value"], f"seed: {e.get('verification', '')[:60]}"))
    # one entry per (parameter, value, unit): the curated seed (or the first source) is primary, the others are listed
    merged = {}
    for e in sorted(entries.values(), key=lambda e: (e.get("verification", "").startswith("value found"), e["id"])):
        k = (e["parameter"], float(e["value"]), e["unit"])
        if k in merged:
            m = merged[k]
            m.setdefault("also_sources", [])
            if e["source"] not in m["also_sources"] and e["source"] != m["source"]:
                m["also_sources"].append(e["source"])
            m["aliases"] = sorted(set(m.get("aliases", [])) | set(e.get("aliases", [])))
            m["origin"] = sorted(set(m.get("origin", [])) | set(e.get("origin", [])))
        else:
            merged[k] = dict(e)
    entries = {e["id"]: e for e in merged.values()}
    doc = dict(version=a.version, created=str(date.today()),
               note="generic engineering and economic parameters, verified against their sources; see engineering_db.py",
               entries=sorted(entries.values(), key=lambda e: (e["category"], e["parameter"], str(e["value"]))))
    Path(a.out).write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")
    lines = [f"{p} = {v}: {s}" for p, v, s in report]
    if a.report:
        Path(a.report).write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    print(f"{sum(1 for e in doc['entries'] if e['status'] == 'verified')} verified entries -> {a.out} ({a.version})")


if __name__ == "__main__":
    main()
