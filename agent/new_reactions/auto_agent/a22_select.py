"""A22 shared literature pool (user 2026-11-27: replicate builds of one reaction found different papers; "想办法讲清楚，
说明价值，并尽可能减少"). Generic: no reaction, catalyst or plant names.

Why: three ammonia-decomposition builds shared only 44-63 catalysts pairwise. The plant-level result barely moved with the
records (cross-evaluation), but the leading group depends on which catalysts a build happens to compare.

What: every build of the same reaction key reads and extends one pool (PAPER_LIBRARY/pools/<key>.json):
- candidates: each search adds its results; at the first search of a build the pool's candidates are merged into its
  candidates.csv (marked reason 'pool'), so later builds start from everything earlier builds found;
- screening: a paper screened once keeps its include/exclude decision for every later build (no second LLM call; one
  decision per paper across builds).
The extraction cache of A21 already gives one extraction per paper. Holdout: pooled rows are checked again with the
build's holdout guard before they enter a workspace. Independence: replicates share literature, not models or analyses;
the preregistration states it.
"""
import csv
import json
import os
import sys
from pathlib import Path

POOL_DIR = Path(os.environ.get("PAPER_POOL_DIR") or
                (Path(os.environ.get("PAPER_LIBRARY", r"D:\agent_runs\_paper_library")) / "pools"))
FIELDS = ["doi", "year", "title", "venue", "cites", "has_pdf", "abstract", "screened", "include", "confidence", "reason"]


def _path(key):
    return POOL_DIR / f"{key}.json"


def _load(key):
    try:
        return json.loads(_path(key).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"candidates": {}, "screen": {}}


def _save(key, pool):
    import a21
    POOL_DIR.mkdir(parents=True, exist_ok=True)
    with a21._FileLock(_path(key).with_suffix(".lock")):
        cur = _load(key)
        cur["candidates"].update(pool.get("candidates", {}))
        cur["screen"].update(pool.get("screen", {}))
        a21._atomic_write(_path(key), json.dumps(cur, ensure_ascii=False, indent=0))


def _holdout_ok(h, row):
    hit_fn = getattr(sys.modules.get(type(h).__module__), "holdout_hit", None)
    if not hit_fn or not getattr(h, "holdout", None):
        return True
    return not hit_fn(h.holdout, json.dumps({k: row.get(k) for k in ("doi", "title", "venue", "abstract")}))


def after_search(h, out_rows):
    """Add a search's results to the pool; at the first search of the build, merge the pool into candidates.csv.
    Returns the number of pooled candidates added to this workspace."""
    key = getattr(h, "build", None)
    if not key:
        return 0
    _save(key, {"candidates": {r["doi"].lower(): {k: r.get(k) for k in FIELDS[:7]} for r in out_rows
                                if r.get("doi") and _holdout_ok(h, r)}})       # a held-out source never enters the pool
    if getattr(h, "_pool_merged", False):
        return 0
    h._pool_merged = True
    pool = _load(key)
    p = h.ws / "candidates.csv"
    rows = []
    if p.exists():
        with p.open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
    have = {r["doi"].lower() for r in rows} | {r["doi"].lower() for r in out_rows if r.get("doi")}   # this search: caller
    add = [dict(r, screened="", include="", confidence="", reason="pool") for d, r in pool["candidates"].items()
           if d not in have and _holdout_ok(h, r)]
    with open(p, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, FIELDS)
        if f.tell() == 0:
            w.writeheader()
        for r in add:
            w.writerow({k: r.get(k, "") for k in FIELDS})
    return len(add)


def screened_before(h, rows):
    """{doi: decision} for rows the pool has screened already."""
    key = getattr(h, "build", None)
    if not key:
        return {}
    scr = _load(key).get("screen", {})
    return {r["doi"]: scr[r["doi"].lower()] for r in rows if r["doi"].lower() in scr}


def record_screening(h, decisions):
    key = getattr(h, "build", None)
    if key and decisions:
        _save(key, {"screen": {d.lower(): {k: v.get(k) for k in ("include", "confidence", "reason")}
                               for d, v in decisions.items()}})


def overlap(runs):
    """Paper and catalyst overlap between finished builds (for replicate_compare)."""
    papers, cats = {}, {}
    for r in runs:
        rows = list(csv.DictReader(open(Path(r) / "records.csv", encoding="utf-8"))) if (Path(r) / "records.csv").exists() else []
        use = [x for x in rows if x.get("usable") == "True"]
        papers[Path(r).name] = {x["paper"] for x in use}
        cats[Path(r).name] = {(x["paper"], "".join(ch for ch in x["catalyst"].lower() if ch.isalnum())) for x in use}
    names = list(papers)
    out = {}
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = names[i], names[j]
            jp = len(papers[a] & papers[b]) / max(1, len(papers[a] | papers[b]))
            jc = len(cats[a] & cats[b]) / max(1, len(cats[a] | cats[b]))
            out[f"{a} vs {b}"] = dict(papers=[len(papers[a]), len(papers[b])], common_papers=len(papers[a] & papers[b]),
                                      paper_jaccard=round(jp, 3), common_catalysts=len(cats[a] & cats[b]),
                                      catalyst_jaccard=round(jc, 3))
    return out
