"""Amendment A21 (user 2026-11-26): deterministic first, fewer LLM tokens, weighted literature. On for builds stamped
amendment >= "A21" (keeps A16-A20). Generic: no reaction, catalyst or plant names.

1 Source weights (computed by the harness, not by the agent): every candidate paper gets a weight in [0.2, 1] from its
  venue (OpenAlex 2-year mean citedness of the journal), its citations per year, its year and whether it is a classic
  (>= 300 citations, or >= 25 citations per year over >= 8 years). The weights order screening and downloads, appear in
  check_records, the critic payload and run_analysis (weighted catalyst costs when papers disagree), and are kept in
  paper_weights.json.
2 Deterministic first (three levels): L0 code for units, balances, formats, ranges, prices, properties, interfaces and
  optimisation; L1 a light model (CRITIC_MODEL) for paper screening; L2 the builder model for mechanism, model choice and
  conflicts. Only meaningful events call the LLM again:
  - a check_model that passes on new inputs runs run_analysis, run_sensitivity, assess_assumptions (and the atomic
    checks) in the same tool call, so no extra turns are spent on fixed follow-up steps;
  - the input fingerprint ignores formatting (JSON key order and whitespace, CSV line endings, trailing spaces), so a
    file rewritten without a content change keeps every check current; check_model on unchanged inputs returns the
    stored result without recomputing.
3 Scientific knowledge cache (D:/agent_runs/_knowledge_cache/cache.json): property lookups are keyed by
  hash(species CAS, property, T, P, method, database version). Exact match returns the stored value; a temperature
  inside a bracket of stored points (<= 25 K each side) is interpolated and marked; outside the stored range the
  database is queried (never a silent extrapolation); a different database version makes the entry stale (recomputed).
  Correlation estimates are cached exactly (method, inputs, correlation-file version).
4 Compact tool outputs: analysis, sensitivity, assumption, atomic, download, OCR, extraction, records and run_python
  outputs are returned as status, key numbers, warnings and next_action; the full output is saved under tool_outputs/
  and returned in full (verbose) whenever the tool reports an error or a failed check.
"""
import hashlib
import json
import math
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

A21 = "A21"
SCREEN_MODEL = "gpt-5.6-luna"        # L1: same light model as the critic
_LOCK = threading.Lock()


def a21_on(h):
    return getattr(h, "amendment", "") >= A21


def _json(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _atomic_write(p, text):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + f".{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)


# ------------------------------------------------------------------ 1 source weights
LIB = Path(os.environ.get("PAPER_LIBRARY", r"D:\agent_runs\_paper_library"))
VENUE_FILE = "venue_stats.json"
WEIGHTS_FILE = "paper_weights.json"
W_VENUE, W_CITES, W_RECENT = 0.45, 0.35, 0.20
CLASSIC_CITES, CLASSIC_CPY, CLASSIC_AGE = 300, 25, 8
WEIGHT_FLOOR = 0.2


def _slug(doi):
    return re.sub(r"[^A-Za-z0-9]+", "_", doi)[:60]


def venue_citedness(venue, root=None, fetch=True):
    """OpenAlex 2-year mean citedness of a journal (cached across runs); None if unknown."""
    if not venue:
        return None
    f = Path(root or LIB) / VENUE_FILE
    with _LOCK:
        cache = _json(f, {}) or {}
    key = venue.strip().lower()
    if key in cache:
        return cache[key].get("citedness")
    if not fetch:
        return None
    val, sid = None, None
    try:
        url = ("https://api.openalex.org/sources?search=" + urllib.parse.quote(venue) +
               "&per-page=5&select=id,display_name,type,summary_stats")
        data = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "catalyst-essay-agent"}),
                                                timeout=30))
        hits = data.get("results") or []
        best = next((s for s in hits if (s.get("display_name") or "").strip().lower() == key), hits[0] if hits else None)
        if best:
            val = (best.get("summary_stats") or {}).get("2yr_mean_citedness")
            sid = best.get("id")
    except Exception:  # noqa: BLE001
        return None                                   # not cached: retried next time
    with _LOCK:
        cache = _json(f, {}) or {}
        cache[key] = dict(citedness=val, source=sid, venue=venue, time=datetime.now().isoformat(timespec="seconds"))
        _atomic_write(f, json.dumps(cache, indent=1, ensure_ascii=False))
    return val


def weight(cites, year, citedness, now_year=None):
    now_year = now_year or datetime.now().year
    cites = int(cites or 0)
    age = max(1, now_year - int(year) + 1) if year else 10
    cpy = cites / age
    s_venue = 0.5 if citedness is None else min(1.0, math.log1p(max(citedness, 0)) / math.log1p(20))
    s_cites = min(1.0, math.log1p(cpy) / math.log1p(50))
    s_recent = 1.0 if age <= 5 else 0.7 if age <= 10 else 0.4
    classic = cites >= CLASSIC_CITES or (age >= CLASSIC_AGE and cpy >= CLASSIC_CPY)
    w = W_VENUE * s_venue + W_CITES * s_cites + W_RECENT * s_recent
    if classic:
        w = max(w, 0.85)
    return dict(weight=round(max(WEIGHT_FLOOR, min(1.0, w)), 3), venue_score=round(s_venue, 3),
                citation_score=round(s_cites, 3), recency_score=s_recent, citations_per_year=round(cpy, 2),
                classic=classic)


def paper_weights(ws, rows=None, fetch=True):
    """Weights of the candidate papers (candidates.csv), written to paper_weights.json; keyed by DOI and paper stem."""
    import csv
    ws = Path(ws)
    if rows is None:
        p = ws / "candidates.csv"
        rows = list(csv.DictReader(open(p, encoding="utf-8"))) if p.exists() else []
    old = _json(ws / WEIGHTS_FILE, {}) or {}
    out = dict(old)
    for r in rows:
        doi = (r.get("doi") or "").lower()
        if not doi or doi in out:
            continue
        c = venue_citedness(r.get("venue"), fetch=fetch)
        out[doi] = dict(weight(r.get("cites"), r.get("year"), c), doi=doi, paper=_slug(doi), venue=r.get("venue"),
                        venue_citedness=c, cites=int(r.get("cites") or 0), year=r.get("year"))
    if out != old:
        _atomic_write(ws / WEIGHTS_FILE, json.dumps(out, indent=1, ensure_ascii=False))
    return out


class _NoCase(dict):
    """Paper stems come from the DOI as the agent typed it; look them up without case."""
    def get(self, k, default=None):
        return super().get(str(k).lower(), default)

    def __getitem__(self, k):
        return super().__getitem__(str(k).lower())


def weight_by_paper(ws):
    return _NoCase({v["paper"].lower(): v["weight"] for v in (_json(Path(ws) / WEIGHTS_FILE, {}) or {}).values()})


def weighted_catalysts(rows, weights):
    """Per catalyst: weighted median of record costs over papers (paper weight), papers and the unweighted minimum."""
    by = {}
    for r in rows:
        by.setdefault(r["catkey"], []).append((float(r["cost"]), weights.get(r["paper"], 0.5), r["paper"], r["catalyst"]))
    out = []
    for k, v in by.items():
        v.sort()
        tot = sum(w for _, w, _, _ in v)
        acc, med = 0.0, v[-1][0]
        for c, w, _, _ in v:
            acc += w
            if acc >= tot / 2:
                med = c
                break
        out.append(dict(catalyst=v[0][3], papers=len({p for _, _, p, _ in v}), records=len(v),
                        weighted_median_cost=round(med, 2), min_cost=round(v[0][0], 2),
                        max_paper_weight=round(max(w for _, w, _, _ in v), 3)))
    out.sort(key=lambda x: x["weighted_median_cost"])
    return out


# ------------------------------------------------------------------ 2 semantic fingerprint
def canonical_bytes(name, data):
    """Content bytes that ignore formatting: JSON key order and whitespace, CSV/py line endings and trailing spaces."""
    try:
        if name.endswith(".json"):
            return json.dumps(json.loads(data.decode("utf-8")), sort_keys=True, separators=(",", ":"),
                              ensure_ascii=False).encode("utf-8")
        if name.endswith(".jsonl"):
            lines = [json.dumps(json.loads(x), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
                     for x in data.decode("utf-8").splitlines() if x.strip()]
            return "\n".join(lines).encode("utf-8")
        if name.endswith((".csv", ".py")):
            lines = [x.rstrip() for x in data.decode("utf-8").replace("\r\n", "\n").split("\n")]
            while lines and not lines[-1]:
                lines.pop()
            return "\n".join(lines).encode("utf-8")
    except (ValueError, UnicodeDecodeError):
        pass
    return data


# ------------------------------------------------------------------ 3 scientific knowledge cache
CACHE_DIR = Path(os.environ.get("KNOWLEDGE_CACHE", r"D:\agent_runs\_knowledge_cache"))
INTERP_K = 25.0
T_DEPENDENT = ("Cp_gas_J_mol_K", "Psat_bar")


def _db_version():
    try:
        import chemicals
        import thermo
        return f"chemicals {chemicals.__version__}; thermo {thermo.__version__}"
    except Exception:  # noqa: BLE001
        return "unknown"


def cache_key(species_id, prop, T_K=None, P_bar=None, method="chemicals.lookup", version=None):
    t = None if T_K is None else round(float(T_K), 2)
    p = None if P_bar is None else round(float(P_bar), 4)
    raw = json.dumps([species_id, prop, t, p, method, version or _db_version()])
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def _load_cache():
    with _LOCK:
        return _json(CACHE_DIR / "cache.json", {}) or {}


def _store(entries):
    with _LOCK:
        cur = _json(CACHE_DIR / "cache.json", {}) or {}
        cur.update(entries)
        _atomic_write(CACHE_DIR / "cache.json", json.dumps(cur, indent=0, ensure_ascii=False))


def cached_lookup(ws, species, properties, T_K, compute):
    """compute(species, properties, T_K) -> dict as correlations.lookup. Returns the same dict with 'cache' statuses."""
    from chemicals import identifiers
    version = _db_version()
    cas = identifiers.CAS_from_any(str(species))
    props = list(properties or [])
    cache = _load_cache()
    got, status, todo = {}, {}, []
    for prop in props:
        t = T_K if prop in T_DEPENDENT else None
        k = cache_key(cas, prop, t, None, "chemicals.lookup", version)
        e = cache.get(k)
        if e and e.get("version") == version:
            got[prop], status[prop] = e["value"], "exact"
            continue
        stale = [x for x in cache.values() if x.get("cas") == cas and x.get("property") == prop and x.get("T_K") == (
            None if t is None else round(float(t), 2)) and x.get("version") != version]
        if t is not None and not stale:
            pts = sorted((x["T_K"], x["value"]) for x in cache.values()
                         if x.get("cas") == cas and x.get("property") == prop and x.get("version") == version
                         and isinstance(x.get("value"), (int, float)) and x.get("T_K") is not None)
            lo = [p for p in pts if p[0] < t and t - p[0] <= INTERP_K]
            hi = [p for p in pts if p[0] > t and p[0] - t <= INTERP_K]
            if lo and hi:
                (t1, v1), (t2, v2) = lo[-1], hi[0]
                if prop == "Psat_bar" and v1 > 0 and v2 > 0:      # ln P is near-linear in 1/T
                    a = (math.log(v2) - math.log(v1)) / (1 / t2 - 1 / t1)
                    val = math.exp(math.log(v1) + a * (1 / t - 1 / t1))
                else:
                    val = v1 + (v2 - v1) * (t - t1) / (t2 - t1)
                got[prop], status[prop] = val, f"interpolated between {t1} K and {t2} K"
                continue
        todo.append(prop)
        status[prop] = "stale (database version changed), recomputed" if stale else (
            "computed (outside the stored range)" if t is not None else "computed")
    res = compute(species, todo, T_K) if todo else {"species": species, "CAS": cas, "values": {}}
    vals = res.get("values") if isinstance(res.get("values"), dict) else {}
    new = {}
    for prop in todo:
        v = vals.get(prop)
        v = v.get("value") if isinstance(v, dict) else v
        if isinstance(v, (int, float)) and math.isfinite(v):
            t = T_K if prop in T_DEPENDENT else None
            new[cache_key(cas, prop, t, None, "chemicals.lookup", version)] = dict(
                cas=cas, species=str(species), property=prop, T_K=None if t is None else round(float(t), 2),
                P_bar=None, method="chemicals.lookup", version=version, value=v,
                time=datetime.now().isoformat(timespec="seconds"), run=Path(ws).name)
    if new:
        _store(new)
    res = dict(res)
    res.setdefault("values", {})
    for prop in props:
        if prop not in todo:
            res["values"][prop] = got[prop]
    res["cache"] = status
    res["database_version"] = version
    return res


def cached_estimate(ws, method, inputs, compute, version):
    k = hashlib.sha256(json.dumps(["estimate", method, inputs, version], sort_keys=True).encode()).hexdigest()[:24]
    e = _load_cache().get(k)
    if e:
        out = dict(e["value"])
        out["cache"] = "exact"
        return out
    out = compute(ws, method, inputs)
    if isinstance(out, dict) and not out.get("error"):
        _store({k: dict(kind="estimate", method=method, inputs=inputs, version=version, value=out,
                        time=datetime.now().isoformat(timespec="seconds"), run=Path(ws).name)})
    return out


# ------------------------------------------------------------------ 4 compact outputs
# Tools whose lists the agent acts on item by item (download, extraction, records) are not compacted.
COMPACT_TOOLS = {"run_analysis", "run_sensitivity", "assess_assumptions", "check_atomic", "run_three_optima",
                 "ocr_papers", "run_python"}
COMPACT_LIMIT = 2500


def _r(x):
    return float(f"{x:.4g}") if isinstance(x, float) else x


def _summary(tool, obj):
    """Tool-specific summary keeping every item the agent must act on."""
    if tool == "run_sensitivity" and isinstance(obj, dict) and "parameters" in obj:
        ps = sorted(obj["parameters"], key=lambda p: -(p.get("cost_swing_pct") or 0))
        return dict(reference_cost=_r(obj.get("reference_cost")), reference_energy_GJ_per_t=_r(obj.get("reference_energy_GJ_per_t")),
                    base_cheapest=obj.get("base_cheapest"), conclusion_robust=obj.get("conclusion_robust"),
                    infeasible_bounds=obj.get("infeasible_bounds"), n_parameters=len(ps),
                    cheapest_changes=[p["parameter"] for p in ps if p.get("cheapest_changes")],
                    largest_swings=[dict(parameter=p["parameter"], cost_swing_pct=_r(p.get("cost_swing_pct")),
                                         min_spearman=_r(p.get("min_spearman"))) for p in ps[:8]])
    if tool == "assess_assumptions" and isinstance(obj, dict) and "items" in obj:
        return dict(reference=obj.get("reference"), n_probes=len(obj.get("probes", [])),
                    debt_items=[dict(item=x.get("item"), status=x.get("status"), cost_swing_pct=_r(x.get("cost_swing_pct")),
                                     energy_swing_pct=_r(x.get("energy_swing_pct"))) for x in obj["items"]])
    return None


def _failed(obj):
    if isinstance(obj, dict):
        if obj.get("error") or obj.get("passed") is False or obj.get("returncode") not in (None, 0):
            return True
        if isinstance(obj.get("failures"), (dict, list)) and obj["failures"]:
            return True
    return False


def _shrink(x, depth, nlist):
    if isinstance(x, dict):
        if depth <= 0:
            return f"{{{len(x)} keys}}"
        return {k: _shrink(v, depth - 1, nlist) for k, v in x.items()}
    if isinstance(x, list):
        if depth <= 0:
            return f"[{len(x)} items]"
        head = [_shrink(v, depth - 1, nlist) for v in x[:nlist]]
        return head + ([f"... {len(x) - nlist} more"] if len(x) > nlist else [])
    if isinstance(x, str) and len(x) > 240:
        return x[:240] + "..."
    if isinstance(x, float):
        return float(f"{x:.5g}")
    return x


def compact(h, tool, out_s, turn, next_action=None):
    """Compact form of a tool output; the full output is saved under tool_outputs/. Errors stay verbose."""
    if tool not in COMPACT_TOOLS or not out_s or out_s.startswith(("ERROR", "refused")) or len(out_s) <= COMPACT_LIMIT:
        return out_s
    d = h.ws / "tool_outputs"
    d.mkdir(exist_ok=True)
    path = d / f"{turn:03d}_{tool}.txt"
    path.write_text(out_s, encoding="utf-8")
    rel = f"tool_outputs/{path.name}"
    try:
        obj = json.loads(out_s)
    except ValueError:
        obj = None
    if obj is None:                                  # text output (run_python): head and tail lines
        lines = out_s.splitlines()
        if len(out_s) <= COMPACT_LIMIT:
            return out_s
        if re.search(r"Traceback|Error|exit code [1-9]|returncode[\"': ]+[1-9]", out_s):
            return out_s                             # verbose on errors
        keep = lines[:8] + [f"... {len(lines) - 38} lines in {rel} ..."] + lines[-30:]
        return "\n".join(keep)
    if _failed(obj):
        return out_s
    extra = {"next_action": next_action} if next_action else {}
    s = _summary(tool, obj)
    if s is not None:
        return json.dumps(dict(status="ok", result=s, full_output=rel, **extra), default=str, ensure_ascii=False)
    for depth, nlist in ((4, 8), (3, 5), (2, 3), (1, 1)):
        small = _shrink(obj, depth, nlist)
        text = json.dumps(dict(status="ok", result=small, full_output=rel, **extra), default=str, ensure_ascii=False)
        if len(text) <= COMPACT_LIMIT:
            return text
    return json.dumps(dict(status="ok", result=f"{type(obj).__name__} output", full_output=rel, **extra),
                      ensure_ascii=False)


PROMPT = """

A21 (deterministic first): weights of the papers (paper_weights.json; venue, citations per year, year, classic) are
computed by the harness. Download and extract high-weight papers first; when papers disagree on a value, use the
higher-weight paper or state why not. A check_model that passes on new inputs also runs run_analysis, run_sensitivity
and assess_assumptions (and the atomic checks) in the same call: do not call them again unless an input changed.
Reformatting a file without changing its content does not invalidate checks. lookup_property and estimate_constant use a
verified cache (exact / interpolated / computed; never a silent extrapolation). Long tool outputs come back compact
(status, key numbers, next_action) with the full text in tool_outputs/ (read_file it only when you need a detail);
errors and failed checks come back in full."""
