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
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

A21 = "A21"
SCREEN_MODEL = "gpt-5.6-luna"        # L1: same light model as the critic
_LOCK = threading.Lock()


def a21_on(h):
    """The one A21 switch (build_mode.a21_on, runner and full_mode all use it): a V3.6+ hybrid build stamped A21 or
    later. A workspace with an older build version stamped A21 gets none of A21, not a part of it."""
    import registry
    return registry.enabled(h) and getattr(h, "amendment", "") >= A21


def _json(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _atomic_write(p, text):
    """Write through a temporary file. On Windows os.replace fails while another process has the target open (two runs
    share the caches), so it is retried for up to 5 s; a cache write that still fails is skipped, not raised."""
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + f".{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    for _ in range(50):
        try:
            os.replace(tmp, p)
            return True
        except PermissionError:
            time.sleep(0.1)
    tmp.unlink(missing_ok=True)
    return False


class _FileLock:
    """Lock across processes (two runs share the knowledge cache and the venue statistics): an exclusive lock file,
    taken over when older than 60 s (a run that died holding it)."""
    def __init__(self, target):
        self.path = Path(str(target) + ".lock")

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                self.held = True
                return self
            except FileExistsError:
                try:
                    if time.time() - self.path.stat().st_mtime > 60:
                        self.path.unlink(missing_ok=True)
                        continue
                except OSError:
                    pass
                if time.time() - t0 > 20:
                    self.held = False          # proceed without the lock rather than stall the run
                    return self
                time.sleep(0.05)

    def __exit__(self, *a):
        if getattr(self, "held", False):
            try:
                self.path.unlink(missing_ok=True)
            except OSError:
                pass


def _update_json(p, entries):
    """Merge entries into a shared JSON file under the cross-process lock."""
    with _LOCK, _FileLock(p):
        cur = _json(p, {}) or {}
        cur.update(entries)
        return _atomic_write(p, json.dumps(cur, indent=1, ensure_ascii=False))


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
    """OpenAlex 2-year mean citedness of a journal found by name (cached across runs); None if unknown. Superseded for
    paper weights by journal_stats (by DOI), because a search hit's venue name can be a repository; kept for callers that
    only have a name."""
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
        data = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "catalysis-research-agent"}),
                                                timeout=30))
        hits = data.get("results") or []
        best = next((s for s in hits if (s.get("display_name") or "").strip().lower() == key), hits[0] if hits else None)
        if best:
            val = (best.get("summary_stats") or {}).get("2yr_mean_citedness")
            sid = best.get("id")
    except Exception:  # noqa: BLE001
        return None                                   # not cached: retried next time
    _update_json(f, {key: dict(citedness=val, source=sid, venue=venue, time=datetime.now().isoformat(timespec="seconds"))})
    return val


OA = "https://api.openalex.org"
NO_JOURNAL_SCORE = 0.25      # only repository / preprint copies known: below an unknown journal (0.5)


def _oa_get(path, timeout=30):
    key = os.environ.get("OPENALEX_API_KEY")
    url = OA + path + (("&" if "?" in path else "?") + "api_key=" + urllib.parse.quote(key) if key else "")
    return json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "catalysis-research-agent"}),
                                            timeout=timeout))


def _journal_of(work):
    """The journal a work was published in: its primary location if that is a journal, else the first journal among its
    locations; None when only repositories or preprint servers hold it."""
    for loc in [work.get("primary_location") or {}] + list(work.get("locations") or []):
        s = (loc or {}).get("source") or {}
        if s.get("type") == "journal" and s.get("id"):
            return s
    return None


def journal_stats(dois, root=None, fetch=True):
    """doi -> dict(kind, journal, source, citedness), cached across runs in venue_stats.json ("doi:" and "id:" keys).
    kind: journal (2-year mean citedness of the journal by OpenAlex source id), no_journal (only repository or preprint
    copies), unknown (not in OpenAlex). Resolved from the DOI, not from the venue name of the search hit: A21 development
    builds took the venue from the open-access copy and scored HAL, OSTI, university repositories and ChemRxiv as journals
    (17 of 61 cached venues; a 2016 paper with 199 citations got weight 0.357). A lookup that fails is not cached and is
    retried on the next call."""
    f = Path(root or LIB) / VENUE_FILE
    with _LOCK:
        cache = _json(f, {}) or {}
    dois = [d.lower() for d in dict.fromkeys(d for d in dois if d)]
    todo = [d for d in dois if "doi:" + d not in cache]
    new = {}
    if fetch and todo:
        now = datetime.now().isoformat(timespec="seconds")

        def record(batch, works):
            got = {}
            for w in works:
                d = (w.get("doi") or "").replace("https://doi.org/", "").lower()
                got[d] = got.get(d) or _journal_of(w)      # a DOI listed twice: a journal copy wins
            for d in batch:
                s = got.get(d, "missing")
                new["doi:" + d] = (dict(kind="unknown", time=now) if s == "missing" else
                                   dict(kind="no_journal", time=now) if s is None else
                                   dict(kind="journal", source=s["id"].rsplit("/", 1)[-1], journal=s.get("display_name"),
                                        time=now))
        # ',' and '|' separate filters and alternatives even when URL-encoded: such DOIs are looked up one by one
        plain = [d for d in todo if not re.search(r"[,|]", d)]
        odd = [d for d in todo if d not in plain]
        for i in range(0, len(plain), 40):
            batch = plain[i:i + 40]
            try:                                   # one failing batch does not stop the others
                data = _oa_get("/works?filter=doi:" + "|".join(urllib.parse.quote(d, safe="/") for d in batch)
                               + "&select=doi,primary_location,locations&per-page=50")
                record(batch, data.get("results") or [])
            except urllib.error.HTTPError as e:
                if e.code == 400:                  # a DOI the filter cannot take: one by one
                    odd += batch
            except Exception:  # noqa: BLE001     network failure: retried on the next call
                pass
        for d in odd:
            try:
                w = _oa_get("/works/doi:" + urllib.parse.quote(d, safe="") + "?select=doi,primary_location,locations")
                record([d], [w])
            except urllib.error.HTTPError as e:
                if e.code in (400, 404):
                    new["doi:" + d] = dict(kind="unknown", time=now)
            except Exception:  # noqa: BLE001
                pass
    if fetch:
        # journal statistics by source id, also for journals of cached DOIs whose statistics are still missing
        known = {**cache, **new}
        sids = sorted({known["doi:" + d].get("source") for d in dois if (known.get("doi:" + d) or {}).get("kind") == "journal"}
                      - {k[3:] for k in known if k.startswith("id:")} - {None})
        for j in range(0, len(sids), 40):
            try:
                sd = _oa_get("/sources?filter=openalex:" + "|".join(sids[j:j + 40])
                             + "&select=id,display_name,summary_stats&per-page=50")
                for s in sd.get("results") or []:
                    new["id:" + s["id"].rsplit("/", 1)[-1]] = dict(
                        journal=s.get("display_name"), citedness=(s.get("summary_stats") or {}).get("2yr_mean_citedness"))
            except Exception:  # noqa: BLE001
                pass
    if new:
        _update_json(f, new)
        cache = {**cache, **new}
    out = {}
    for d in dois:
        e = cache.get("doi:" + d)
        if not e:
            out[d] = dict(kind="pending", journal=None, source=None, citedness=None)
            continue
        s = cache.get("id:" + str(e.get("source")), {}) if e.get("kind") == "journal" else {}
        out[d] = dict(kind=e["kind"], journal=e.get("journal") or s.get("journal"), source=e.get("source"),
                      citedness=s.get("citedness"))
    return out


def weight(cites, year, citedness, now_year=None, kind="journal"):
    now_year = now_year or datetime.now().year
    cites = int(float(cites or 0))
    age = max(1, now_year - int(float(year)) + 1) if str(year or "").strip() not in ("", "None") else 10
    cpy = cites / age
    s_venue = (NO_JOURNAL_SCORE if kind == "no_journal" else 0.5 if citedness is None
               else min(1.0, math.log1p(max(citedness, 0)) / math.log1p(20)))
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
    # new papers, and papers whose journal was not resolved yet (pending) or that predate the DOI-based venue
    need = [r for r in rows if (r.get("doi") or "").lower()
            and (out.get((r.get("doi") or "").lower()) or {}).get("venue_kind") in (None, "pending")]
    stats = journal_stats([(r.get("doi") or "").lower() for r in need], fetch=fetch) if need else {}
    for r in need:
        doi = (r.get("doi") or "").lower()
        st = stats.get(doi) or dict(kind="pending", journal=None, citedness=None)
        c = st["citedness"]
        out[doi] = dict(weight(r.get("cites"), r.get("year"), c, kind=st["kind"]), doi=doi, paper=_slug(doi),
                        venue=st.get("journal") or r.get("venue"), venue_kind=st["kind"], venue_citedness=c,
                        cites=int(float(r.get("cites") or 0)), year=r.get("year"))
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
    """Per catalyst: each paper contributes its best (lowest-cost) record once, with the paper's weight; the weighted
    median over papers, the number of papers and records, and the unweighted minimum. Counting every record with its
    paper's weight (first A21 version) let a paper with many records at different conditions outvote the others."""
    by = {}
    for r in rows:
        k = by.setdefault(r["catkey"], {})
        c = float(r["cost"])
        best = k.get(r["paper"])
        k[r["paper"]] = dict(cost=min(c, best["cost"]) if best else c, n=(best["n"] if best else 0) + 1,
                             catalyst=r["catalyst"] if not best or c < best["cost"] else best["catalyst"])
    out = []
    for papers in by.values():
        v = sorted((x["cost"], weights.get(p, 0.5), p, x["catalyst"]) for p, x in papers.items())
        tot = sum(w for _, w, _, _ in v)
        acc, med = 0.0, v[-1][0]
        for c, w, _, _ in v:
            acc += w
            if acc >= tot / 2:
                med = c
                break
        out.append(dict(catalyst=v[0][3], papers=len(v), records=sum(x["n"] for x in papers.values()),
                        weighted_median_cost=round(med, 2), min_cost=round(v[0][0], 2),
                        max_paper_weight=round(max(w for _, w, _, _ in v), 3)))
    out.sort(key=lambda x: x["weighted_median_cost"])
    return out


# ------------------------------------------------------------------ 2a literature stages follow the tool (no LLM turn)
LIT_STAGE = {"search_papers": "search", "screen_papers": "screening", "download_papers": "download_ocr",
             "ocr_papers": "download_ocr", "extract_papers": "extraction", "extract_records": "extraction",
             "check_records": "extraction"}


def auto_stage(h, tool):
    """Inside the literature stages the stage is set from the tool called, so the agent spends no turn on set_stage:
    set_stage took a turn of its own 13 times in 45 turns in ch4_a21_d1 and 8 in 36 in pdh_a21_d1, almost all of them
    between search, screening, download_ocr and extraction, whose tools are allowed in all four. Moving out of the
    literature stages (or back into them from a later stage) stays an explicit set_stage, because those changes reset the
    context and change the allowed tools. Returns the new stage or None."""
    target = LIT_STAGE.get(tool)
    lit = set(LIT_STAGE.values())
    if not target or getattr(h, "stage", None) not in lit or h.stage == target:
        return None
    if getattr(h, "feedback_entered", False):
        return None        # after the feedback stage every stage change resets the context: keep it explicit
    h.b_set_stage(target, f"auto: {tool} (A21, literature stage set by the harness)")
    return target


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
    _update_json(CACHE_DIR / "cache.json", entries)


def _log_estimate(ws, rec):
    """Write one record into this run's estimates.json, so a sources.csv row citing estimates.json#<id> is checked against
    it. A cache hit must be logged like a fresh computation: the first A21 version returned cached values without logging
    them, so the source check would have refused the row the tool told the agent to write."""
    from correlations import ESTIMATES_FILE
    p = Path(ws) / ESTIMATES_FILE
    log = _json(p, {}) or {}
    log[rec["id"]] = rec
    _atomic_write(p, json.dumps(log, indent=1))


def _db_entry(ws, species, cas, prop, v, T_K, version, applicability="tabulated pure-component value"):
    """The estimates.json record and tool value of a database property, exactly as correlations.lookup builds them."""
    from correlations import DB_URL, ESTIMATES_FILE
    inputs = {"species": str(species), "CAS": cas, **({"T_K": float(T_K)} if T_K and prop in T_DEPENDENT else {})}
    eid = hashlib.sha256(json.dumps(["database", prop, inputs], sort_keys=True).encode()).hexdigest()[:10]
    rec = dict(id=eid, method=f"database:chemicals/{prop}", kind="database", inputs=inputs, outputs={prop: v}, value=v,
               low=v, high=v, unit=prop.split("_", 1)[1] if "_" in prop else "1",
               source=f"{version.replace('; ', ' / ')} (github.com/CalebBell), default data source",
               applicability=applicability, warnings=[])
    _log_estimate(ws, rec)
    return dict(value=v, id=eid, sources_row=dict(type="published", source=f"{DB_URL}database:chemicals/{prop}",
                                                   location=f"{ESTIMATES_FILE}#{eid}", value=v))


def cached_lookup(ws, species, properties, T_K, compute):
    """compute(species, properties, T_K) -> dict as correlations.lookup. Returns the same dict (each value with its
    estimates.json id and sources_row) plus 'cache' statuses:
    exact          stored value for the same species, property, T and database version (logged in this run);
    computed       read from the database (it is local, so a value it can give is always read, never interpolated);
    interpolated   the database gives no value at this T but stored values lie within 25 K on both sides (Cp: linear,
                   Psat: ln P linear in 1/T); marked in the record's applicability;
    stale          the stored value is from another database version: recomputed.
    Outside the stored range the database is read; there is no silent extrapolation."""
    from chemicals import identifiers
    version = _db_version()
    try:
        cas = identifiers.CAS_from_any(str(species))
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"species not found in the database: {species} ({e})") from e
    props = list(properties or [])
    cache = _load_cache()
    values, status, todo = {}, {}, []
    for prop in props:
        t = T_K if prop in T_DEPENDENT else None
        e = cache.get(cache_key(cas, prop, t, None, "chemicals.lookup", version))
        if e and e.get("version") == version and isinstance(e.get("value"), (int, float)):
            values[prop], status[prop] = _db_entry(ws, species, cas, prop, e["value"], t, version), "exact"
            continue
        stale = any(x.get("cas") == cas and x.get("property") == prop and x.get("version") != version
                    and x.get("T_K") == (None if t is None else round(float(t), 2)) for x in cache.values())
        todo.append(prop)
        status[prop] = "stale (database version changed), recomputed" if stale else "computed"
    res = dict(compute(species, todo, T_K)) if todo else {"species": species, "CAS": cas, "values": {}, "missing": []}
    vals = res.get("values") if isinstance(res.get("values"), dict) else {}
    new, missing = {}, list(res.get("missing") or [])
    for prop in todo:
        v = vals.get(prop)
        v = v.get("value") if isinstance(v, dict) else v
        t = T_K if prop in T_DEPENDENT else None
        if isinstance(v, (int, float)) and math.isfinite(v):
            new[cache_key(cas, prop, t, None, "chemicals.lookup", version)] = dict(
                cas=cas, species=str(species), property=prop, T_K=None if t is None else round(float(t), 2),
                P_bar=None, method="chemicals.lookup", version=version, value=v,
                time=datetime.now().isoformat(timespec="seconds"), run=Path(ws).name)
            continue
        if t is None:
            continue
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
            vals[prop] = _db_entry(ws, species, cas, prop, val, t, version,
                                   applicability=f"interpolated between database values at {t1} K and {t2} K "
                                                 f"(the database gives no value at {t} K)")
            status[prop] = f"interpolated between {t1} K and {t2} K"
            missing = [m for m in missing if m != prop]
    if new:
        _store(new)
    res["values"] = {**vals, **values}
    res["missing"] = missing
    res["cache"] = status
    res["database_version"] = version
    return res


def cached_estimate(ws, method, inputs, compute, version):
    """Exact cache of a correlation estimate (method, inputs, correlation-file version). A hit is logged in this run's
    estimates.json under the same id as a fresh estimate."""
    k = hashlib.sha256(json.dumps(["estimate", method, inputs, version], sort_keys=True).encode()).hexdigest()[:24]
    e = _load_cache().get(k)
    if e:
        out = dict(e["value"])
        _log_estimate(ws, {x: y for x, y in out.items() if x not in ("sources_row", "cache")})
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


EXPECTED_ERRORS = ("infeasible_bounds",)     # per-item errors that are results (sensitivity bounds the model rejects)


def _failed(obj, depth=6, nested=True):
    """A failed check or an error in the output, so it is returned in full. nested=True also looks inside nested gate
    results (outputs without a tool-specific summary); entries under EXPECTED_ERRORS are results, not failures."""
    if depth < 0:
        return False
    if isinstance(obj, dict):
        if obj.get("error") or obj.get("passed") is False or obj.get("returncode") not in (None, 0):
            return True
        for k in ("failures", "failing", "errors"):
            if isinstance(obj.get(k), (dict, list)) and obj[k]:
                return True
        return nested and any(_failed(v, depth - 1) for k, v in obj.items()
                              if isinstance(v, (dict, list)) and k not in EXPECTED_ERRORS)
    if isinstance(obj, list):
        return nested and any(_failed(v, depth - 1) for v in obj[:200] if isinstance(v, (dict, list)))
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
    k = 2
    while path.exists():                             # several calls of one tool in one turn: one file each
        path = d / f"{turn:03d}_{tool}_{k}.txt"
        k += 1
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
        if len(lines) > 38:
            keep = lines[:8] + [f"... {len(lines) - 38} lines in {rel} ..."] + lines[-30:]
        else:                                        # few long lines: shorten each line, keep every line once
            keep = [x if len(x) <= 300 else x[:300] + f" ... ({len(x)} characters, full text in {rel})" for x in lines]
        return "\n".join(keep)
    s = _summary(tool, obj)
    if _failed(obj, nested=s is None):         # a tool summary keeps every item; otherwise look inside too
        return out_s
    extra = {"next_action": next_action} if next_action else {}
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
higher-weight paper or state why not. Inside the literature stages (search, screening, download_ocr, extraction) the
harness sets the stage from the tool you call: call set_stage only to leave them. extract_papers finishes the OCR of the
downloaded PDFs first, so ocr_papers is not needed. A check_model that passes on new inputs also runs run_analysis, run_sensitivity
and assess_assumptions (and the atomic checks) in the same call: do not call them again unless an input changed.
Reformatting a file without changing its content does not invalidate checks. lookup_property and estimate_constant use a
verified cache (exact / interpolated / computed; never a silent extrapolation). Long tool outputs come back compact
(status, key numbers, next_action) with the full text in tool_outputs/ (read_file it only when you need a detail);
errors and failed checks come back in full."""
