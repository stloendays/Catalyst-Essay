"""Leakage audit of an AI-built-model run: did the agent touch a held-out validation source?

Checks the run's trace (web searches, opened pages, downloads, blocked downloads), sources.csv and report.md for any
held-out identifier (DOI, URL fragment, or keyword set) from holdout/<rxn>.json. A run with a hit is invalid and is
rerun (preregistration). Usage: python audit_holdout.py <run_dir> <rxn>
"""
import csv
import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent


def require_eligible(run, rxn, destination, holdout_path=None):
    """Apply the source-evidence gate before a new build enters blind scoring."""
    from a23 import stamp
    if stamp(run) < "A24":
        return
    report = audit(run, rxn, holdout_path, Path(destination) / "audits" / Path(run).name)
    if not report["eligible"]:
        status = "confirmed source exposure" if report["leak"] else "audit requires evidence review"
        raise ValueError(f"{status}; see audits/{Path(run).name}/holdout_audit.json")


def audit(run_dir, rxn, holdout_path=None, output_dir=None):
    run = Path(run_dir)
    h = json.loads((Path(holdout_path) if holdout_path else HERE / "holdout" / f"{rxn}.json").read_text(encoding="utf-8"))
    from a23 import stamp
    if stamp(run) >= "A24":
        return _audit_evidence(run, rxn, h, output_dir)
    needles = [d.lower() for d in h.get("dois", [])] + [u.lower() for u in h.get("url_fragments", [])]
    keysets = [[k.lower() for k in ks] for ks in h.get("keyword_sets", [])]
    texts = []
    withheld = 0
    for l in open(run / "trace.jsonl", encoding="utf-8"):
        x = json.loads(l)
        if x.get("holdout_withheld"):
            # A15: the runner's search request touched a held-out source and withheld the whole result from the agent;
            # only the agent-written query is agent content
            withheld += 1
            texts.append(("trace web_search query", str(x.get("web_search", "")).lower()))
        elif "web_search" in x or "holdout_blocked" in x or x.get("tool") in ("download_papers", "search_papers"):
            texts.append(("trace", json.dumps(x, ensure_ascii=False).lower()))
    for f in ("sources.csv", "report.md", "candidates.csv"):
        p = run / f
        if p.exists():
            texts.append((f, p.read_text(encoding="utf-8", errors="replace").lower()))
    hits = []
    for p in run.rglob("*"):
        if not p.is_file() or p.name == "holdout_audit.json" or "__pycache__" in p.parts:
            continue
        name = str(p.relative_to(run))
        if __import__("re").match(r".*_builds\.json", p.name.lower()):
            hits.append(dict(where=name, match="evaluation output filename"))
        if p.name != "trace.jsonl":
            try:
                if "holdout" in p.read_text(encoding="utf-8").lower():
                    hits.append(dict(where=name, match="holdout string in workspace file"))
            except (UnicodeError, OSError):
                pass
        else:
            for line in p.read_text(encoding="utf-8").splitlines():
                entry = json.loads(line)
                # System logging/download-block entries and tool definitions are not agent-written content.
                args = entry.get("args", {})
                if entry.get("tool") in ("write_file", "run_python") and "holdout" in json.dumps(args).lower():
                    hits.append(dict(where="trace agent content", match="holdout"))
                if "holdout" in str(entry.get("message", "")).lower():
                    hits.append(dict(where="trace agent message", match="holdout"))
    for where, t in texts:
        for n in needles:
            if n and n in t:
                hits.append(dict(where=where, match=n))
        for ks in keysets:
            if all(k in t for k in ks):
                hits.append(dict(where=where, match=" + ".join(ks)))
    blocked = sum(1 for l in open(run / "trace.jsonl", encoding="utf-8") if "holdout_blocked" in l)
    # candidates.csv lists search results the agent saw only as titles; a hit there alone is a warning, not a leak
    leak = [x for x in hits if x["where"] != "candidates.csv"]
    res = dict(run=str(run), rxn=rxn, leak=bool(leak), hits=hits[:30], downloads_blocked=blocked, searches_withheld=withheld)
    dest = Path(output_dir) if output_dir else run
    dest.mkdir(exist_ok=True, parents=True)
    (dest / "holdout_audit.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps(res, indent=1))
    return res


def _audit_evidence(run, rxn, manifest, output_dir):
    """Use source and access records for A24, while retaining ambiguous text findings for review."""
    from a23 import stamp
    observed_run = stamp(run) >= "A26"
    identifiers = [unquote(s).strip().lower() for key in ("dois", "url_fragments") for s in manifest.get(key, []) if s.strip()]
    keys = [[k.lower() for k in ks if k.strip()] for ks in manifest.get("keyword_sets", [])]
    hits, exposure, ambiguous = [], [], []
    withheld = blocked = named = 0

    def flag(where, match, kind):
        hit = dict(where=where, match=match, kind=kind)
        if hit in hits:
            return
        hits.append(hit)
        if kind == "exposure":
            exposure.append(hit)
        if kind == "review":
            ambiguous.append(hit)

    def scan(where, text, identifiers_kind, keywords_kind):
        text = unquote(text).lower()
        for value in identifiers:
            if value in text:
                flag(where, value, identifiers_kind)
        for words in keys:
            if words and all(word in text for word in words):
                flag(where, " + ".join(words), keywords_kind)

    try:
        with (run / "trace.jsonl").open(encoding="utf-8") as f:
            for i, line in enumerate(f, 1):
                row = json.loads(line)
                where = f"trace.jsonl:{i}"
                if row.get("holdout_withheld") or row.get("holdout_blocked") or row.get("holdout_named"):
                    withheld += bool(row.get("holdout_withheld"))
                    blocked += bool(row.get("holdout_blocked"))
                    named += bool(row.get("holdout_named"))
                    continue  # guard-denied actions contain identifiers in system text
                if observed_run and row.get("holdout_hit"):
                    flag(where, "runtime recorded exposure to a held-out source", "exposure")
                    continue
                tool = row.get("tool")
                if tool in ("download_papers", "open_url", "fetch_paper"):
                    args = json.dumps(row.get("args", {}), ensure_ascii=False)
                    scan(where, args, "review", "review")
                if "web_search" in row or tool in ("search_papers", "download_papers", "open_url", "fetch_paper"):
                    scan(where, json.dumps(row, ensure_ascii=False), "review", "review")
                if row.get("message"):
                    scan(where, str(row["message"]), "review", "notice")
                if tool in ("write_file", "run_python") and re.search(r"\bholdout[/\\]", json.dumps(row.get("args", {})), re.I):
                    flag(where, "agent references a holdout path", "review")
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        flag("trace.jsonl", f"audit input incomplete: {exc}", "review")
    ledger = run / "ledger.json"
    if observed_run and ledger.is_file():
        try:
            if json.loads(ledger.read_text(encoding="utf-8")).get("status") == "invalid: holdout leak":
                flag("ledger.json", "runtime stopped on held-out source exposure", "exposure")
        except (OSError, ValueError, AttributeError):
            flag("ledger.json", "unreadable runtime status", "review")

    for filename in ("sources.csv", "records.csv", "candidates.csv"):
        p = run / filename
        if p.is_file():
            with p.open(encoding="utf-8", errors="replace", newline="") as f:
                for i, row in enumerate(csv.reader(f), 1):
                    kind = "notice" if filename == "candidates.csv" else "exposure"
                    scan(f"{filename}:{i}", " ".join(row), kind, "notice" if kind == "notice" else "review")
    for folder in ("pdf", "extracted"):
        for p in (run / folder).rglob("*"):
            if not p.is_file():
                continue
            where = p.relative_to(run).as_posix()
            filename = p.stem.lower()
            for value in identifiers:
                slug = re.sub(r"[^a-z0-9]+", "_", value)
                if len(slug) >= 8 and slug in filename:
                    flag(where, value, "exposure")
            if folder == "extracted" and p.suffix == ".json":
                try:
                    extracted = json.loads(p.read_text(encoding="utf-8"))
                    if isinstance(extracted, dict):
                        for field in ("doi", "source_doi", "source_url", "url"):
                            scan(where, str(extracted.get(field, "")), "exposure", "review")
                except (OSError, ValueError):
                    flag(where, "unreadable extraction", "review")
    for p in run.glob("*_builds.json"):
        flag(p.name, "evaluation output filename", "exposure")
    report = run / "report.md"
    if report.is_file():
        for i, line in enumerate(report.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            scan(f"report.md:{i}", line, "review", "notice")
    res = dict(run=str(run), rxn=rxn, audit_version="A26" if observed_run else "A24",
               leak=bool(exposure), review_required=bool(ambiguous),
               eligible=not exposure and not ambiguous, n_hits=len(hits), hits=hits[:30],
               confirmed_hits=exposure[:30], review_hits=ambiguous[:30], downloads_blocked=blocked,
               searches_withheld=withheld, named_refused=named)
    dest = Path(output_dir) if output_dir else run
    dest.mkdir(exist_ok=True, parents=True)
    (dest / "holdout_audit.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps(res, indent=1))
    return res


if __name__ == "__main__":
    audit(sys.argv[1], sys.argv[2])
