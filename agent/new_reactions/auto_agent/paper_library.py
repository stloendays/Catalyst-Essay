"""Shared paper library (A15, user 2026-11-18): PDFs and their Docling parses kept once for every run.

download_papers first looks a DOI up here and copies the PDF into the run instead of downloading it again; every PDF a
run downloads and passes the title check is added. ocr_papers likewise copies a cached parse when the same PDF bytes were
already parsed by the same OCR script and settings, and adds every new parse.

Layout under D:\\agent_runs\\_paper_library (override with PAPER_LIBRARY):
  pdf/<slug>.pdf            slug = the run's own PDF file name for the DOI (non-alphanumerics -> '_', first 60 chars)
  ocr/<key>/<files>         key = sha256(PDF bytes) + sha256(OCR script) + image scale; files are <stem>.md,
                            <stem>_figs.json and <stem>_figs/ written with the neutral stem 'paper'
  index.jsonl               one line per addition: slug, doi, sha256, route, run, time (provenance only)

Held-out DOIs never reach the library lookup: build-mode download_papers drops them before downloading. Writes are
atomic (temporary file, then rename), so several runs can share the library.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import shutil
import threading
import uuid
from datetime import datetime
from pathlib import Path

ROOT = Path(os.environ.get("PAPER_LIBRARY", r"D:\agent_runs\_paper_library"))
_LOCK = threading.Lock()


def slug(doi):
    return re.sub(r"[^A-Za-z0-9]+", "_", doi)[:60]


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _atomic_copy(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + f".{uuid.uuid4().hex}.tmp")
    shutil.copyfile(src, tmp)
    os.replace(tmp, dst)


def _log(entry, root=None):
    root = Path(root or ROOT)
    root.mkdir(parents=True, exist_ok=True)
    with _LOCK, open(root / "index.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(dict(entry, time=datetime.now().isoformat(timespec="seconds")), ensure_ascii=False) + "\n")


def get_pdf(doi, dst, root=None):
    """Copy the library PDF for this DOI to dst; True on a hit."""
    src = Path(root or ROOT) / "pdf" / (slug(doi) + ".pdf")
    if not _is_pdf(src):
        return False
    _atomic_copy(src, Path(dst))
    return True


def add_pdf(doi, path, route, run="", root=None):
    """Add a checked PDF (first copy wins; an existing entry is kept)."""
    path = Path(path)
    dst = Path(root or ROOT) / "pdf" / (slug(doi) + ".pdf")
    if dst.exists() or not path.exists():
        return False
    _atomic_copy(path, dst)
    _log(dict(kind="pdf", slug=slug(doi), doi=doi, sha256=_sha(path), route=route, run=run), root)
    return True


# ------------------------------------------------------------------ A20: local copies, user downloads
# Publishers that answer automated downloads with a bot check (user 2026-11-26: "Elsevier 论文下载不了的，可以由我来下载，
# 在开始之前，但是如果是之前下载过的，就直接本地打开就行"). Their DOIs are not fetched by the harness: a copy already on this
# machine is used; otherwise the DOI goes to wanted.csv for the user, who saves the PDFs into inbox/.
USER_DOWNLOAD_PREFIXES = {"10.1016/": "Elsevier", "10.3390/": "MDPI"}
RUNS = Path(os.environ.get("AGENT_RUNS", r"D:\agent_runs"))


def user_download_publisher(doi):
    d = doi.lower()
    return next((v for k, v in USER_DOWNLOAD_PREFIXES.items() if d.startswith(k)), None)


def _is_pdf(p):
    try:
        with open(p, "rb") as f:
            return f.read(4) == b"%PDF" and Path(p).stat().st_size >= 1000
    except OSError:
        return False


def has_pdf(doi, root=None):
    return _is_pdf(Path(root or ROOT) / "pdf" / (slug(doi) + ".pdf"))


def catalog(root=None):
    """Bibliographic metadata for manually verified PDF batches. Check the file when serving a hit."""
    directory = Path(os.environ.get("PAPER_CATALOG_DIR") or (Path(root or ROOT) / "catalog"))
    for path in sorted(directory.glob("*.csv")):
        with path.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                doi = (row.get("doi") or "").strip().lower()
                title = (row.get("title") or "").strip()
                year = (row.get("year") or "").strip()
                if doi.startswith("10.") and "/" in doi and title and year.isdecimal():
                    yield dict(doi=doi, title=title, year=int(year), venue=row.get("venue") or "",
                               cites=None, has_pdf=True, abstract="")


def _pdf_text(p, pages=2):
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(str(p))
    try:
        return " ".join(pdf[i].get_textpage().get_text_range() for i in range(min(pages, len(pdf)))).lower()
    finally:
        pdf.close()


# The user's manual-download folder of nus-fetch (menu option 7 'assist' reads its manifest.csv rows with status
# 'manual' and files each downloaded PDF there with status 'ok').
USER_FETCH_DIR = Path(os.environ.get("USER_FETCH_DIR", r"D:\论文-AI4S\literature\pdf"))
FETCH_FIELDS = ["time", "doi", "status", "route", "file", "pages", "doi_in_pdf", "title_overlap", "sha256",
                "landing_url", "title", "note"]


def _fetch_rows(d=None):
    import csv
    m = Path(d or USER_FETCH_DIR) / "manifest.csv"
    if not m.exists():
        return []
    with open(m, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _fetch_queue(doi, title, note, d=None):
    """Add a 'manual' row to the user's nus-fetch manifest unless the DOI is already listed there."""
    import csv
    d = Path(d or USER_FETCH_DIR)
    if any(r.get("doi", "").lower() == doi.lower() for r in _fetch_rows(d)):
        return
    d.mkdir(parents=True, exist_ok=True)
    m = d / "manifest.csv"
    new = not m.exists()
    with _LOCK, open(m, "a", encoding="utf-8-sig" if new else "utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FETCH_FIELDS, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerow(dict(time=datetime.now().isoformat(timespec="seconds"), doi=doi, status="manual", title=title,
                        note=note))


def find_local(doi, title="", root=None):
    """A PDF of this DOI already on the machine: earlier run folders (<runs>/*/pdf/<slug>.pdf) or the user's inbox
    (<library>/inbox/*.pdf, matched by the DOI or the title words on the first two pages). The hit joins the library."""
    root = Path(root or ROOT)
    name = slug(doi) + ".pdf"
    for p in sorted(RUNS.glob(f"*/pdf/{name}")):
        if _is_pdf(p):
            add_pdf(doi, p, "local run copy", p.parent.parent.name, root)
            return p
    for r in reversed(_fetch_rows()):          # filed by nus-fetch (option 7) in the user's download folder
        if r.get("doi", "").lower() == doi.lower() and r.get("status") == "ok" and r.get("file"):
            p = USER_FETCH_DIR / r["file"]
            if _is_pdf(p):
                add_pdf(doi, p, "user download (nus-fetch)", "", root)
                return p
    words = re.findall(r"[a-z]{5,}", (title or "").lower())[:6]
    for p in sorted((root / "inbox").glob("*.pdf")):
        if not _is_pdf(p):
            continue
        try:
            txt = _pdf_text(p)
        except Exception:  # noqa: BLE001
            continue
        if doi.lower() in txt or (words and sum(w in txt for w in words) >= max(3, len(words) - 1)):
            add_pdf(doi, p, "user download (inbox)", "", root)
            return p
    return None


def want(doi, title, run, publisher, root=None):
    """Record a DOI the user should download (one row per DOI; later runs add their name)."""
    import csv
    root = Path(root or ROOT)
    root.mkdir(parents=True, exist_ok=True)
    f = root / "wanted.csv"
    with _LOCK:
        rows = list(csv.DictReader(open(f, encoding="utf-8-sig"))) if f.exists() else []
        hit = next((r for r in rows if r["doi"].lower() == doi.lower()), None)
        if hit:
            if run and run not in hit["runs"].split(";"):
                hit["runs"] = ";".join(x for x in (hit["runs"], run) if x)
        else:
            rows.append(dict(doi=doi, publisher=publisher, title=(title or "")[:200], runs=run,
                             first_wanted=datetime.now().isoformat(timespec="seconds"),
                             link=f"https://doi.org/{doi}"))
        with open(f, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=["doi", "publisher", "title", "runs", "first_wanted", "link"])
            w.writeheader()
            w.writerows(rows)
    try:                                       # the user downloads them with nus-fetch option 7
        _fetch_queue(doi, title, f"AI4S 待手动下载（{publisher}，运行 {run}）")
    except OSError:
        pass


def ocr_key(pdf, script, scale):
    return f"{_sha(pdf)[:24]}_{_sha(script)[:12]}_{scale}"


def _ocr_files(ocr_dir, stem):
    d = Path(ocr_dir)
    return d / f"{stem}.md", d / f"{stem}_figs.json", d / f"{stem}_figs"


def get_ocr(pdf, ocr_dir, script, scale, root=None):
    """Copy a cached parse of these PDF bytes into ocr_dir under the run's stem; True on a hit."""
    key = Path(root or ROOT) / "ocr" / ocr_key(pdf, script, scale)
    md, figs_json, figs = _ocr_files(key, "paper")
    if not (md.exists() and figs_json.exists()):
        return False
    stem = Path(pdf).stem[:60]
    t_md, t_json, t_figs = _ocr_files(ocr_dir, stem)
    if figs.exists():
        shutil.copytree(figs, t_figs, dirs_exist_ok=True)
    else:
        t_figs.mkdir(parents=True, exist_ok=True)
    _atomic_copy(figs_json, t_json)
    _atomic_copy(md, t_md)          # the .md last: ocr_docling.py treats an existing .md as parsed
    return True


def add_ocr(pdf, ocr_dir, script, scale, run="", root=None):
    """Store the run's parse of this PDF (md, figure captions, figure crops) if not cached yet."""
    stem = Path(pdf).stem[:60]
    md, figs_json, figs = _ocr_files(ocr_dir, stem)
    if not (md.exists() and figs_json.exists()):
        return False
    key = Path(root or ROOT) / "ocr" / ocr_key(pdf, script, scale)
    l_md, l_json, l_figs = _ocr_files(key, "paper")
    if l_md.exists():
        return False
    if figs.exists():
        shutil.copytree(figs, l_figs, dirs_exist_ok=True)
    _atomic_copy(figs_json, l_json)
    _atomic_copy(md, l_md)
    _log(dict(kind="ocr", key=key.name, slug=stem, run=run), root)
    return True


def script_changed_at(script):
    """Time of the last git commit that changed the OCR script (a checkout resets the file time); file time otherwise."""
    import subprocess
    try:
        out = subprocess.run(["git", "log", "-1", "--format=%ct", "--", Path(script).name], cwd=Path(script).parent,
                             capture_output=True, text=True, timeout=30).stdout.strip()
        if out:
            return float(out)
    except (OSError, subprocess.SubprocessError):
        pass
    return Path(script).stat().st_mtime


def seed(runs_root=r"D:\agent_runs", script=None, scale="4.0", root=None):
    """Fill the library from earlier runs' pdf/ and ocr/ folders (PDF file names are already DOI slugs). Skips files that
    are not PDFs; the first copy of each slug wins. OCR outputs are added only when the run's .md was written after the
    last change of the OCR script, so every cached parse came from the current script."""
    root = Path(root or ROOT)
    n_pdf = n_ocr = 0
    script_mtime = script_changed_at(script) if script else None
    for pdf in sorted(Path(runs_root).glob("*/pdf/*.pdf")):
        if root in pdf.parents:
            continue
        try:
            with open(pdf, "rb") as f:
                if f.read(4) != b"%PDF":
                    continue
        except OSError:
            continue
        dst = root / "pdf" / (pdf.stem[:60] + ".pdf")
        if not dst.exists():
            _atomic_copy(pdf, dst)
            _log(dict(kind="pdf", slug=pdf.stem[:60], doi=None, sha256=_sha(pdf), route="seed", run=pdf.parent.parent.name), root)
            n_pdf += 1
        if script:
            md = pdf.parent.parent / "ocr" / (pdf.stem[:60] + ".md")
            if md.exists() and md.stat().st_mtime > script_mtime:
                n_ocr += add_ocr(pdf, md.parent, script, scale, run=pdf.parent.parent.name, root=root)
    return dict(pdf_added=n_pdf, ocr_added=n_ocr, library=str(root))


if __name__ == "__main__":
    import sys
    here = Path(__file__).resolve().parent
    print(json.dumps(seed(sys.argv[1] if len(sys.argv) > 1 else r"D:\agent_runs", script=here.parent / "ocr_docling.py")))
