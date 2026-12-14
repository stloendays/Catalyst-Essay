"""Autonomous agent that runs the whole analysis chain for one reaction, through the local API-YES gateway.

The agent gets the reaction name, the method (the chain used for NH3 and methanol in this repository, described in
words) and tools. It chooses the papers, downloads them, runs Docling, designs its own extraction schema, writes its
own normalisation, plant model and analysis code, sources plant parameters on the web, and writes the report.
Nothing from the hand-orchestrated run in ../ (code, parameters, results) is visible to it.

Usage: python runner.py <run_name> "<reaction description>" [--model gpt-5.6-sol] [--max-turns 90]
Workspace: runs/<run_name>/ ; trace: runs/<run_name>/trace.jsonl ; ledger: runs/<run_name>/ledger.json
"""
from __future__ import annotations

import argparse
import lean_chem
import design_opt
import registry
import literature_search
import base64
import hashlib
import csv
import json
import os
import re
import subprocess
import threading
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[0] / ".." / "extraction"))
sys.path.insert(0, str(HERE.parents[1] / "extraction"))
import llm_route  # noqa: E402

PY = r"C:\Users\ASUS\.local\bin\cfpy"
DOCLING_PY = os.environ.get("DOCLING_PY", r"D:\Tools\docling-env\Scripts\python.exe")
NUS_FETCH = os.environ.get("NUS_FETCH", r"D:\Tools\nus-fetch\nus-fetch.cmd")
OCR_SCRIPT = HERE.parent / "ocr_docling.py"
OCR_LOCK = HERE / "ocr.lock"
OCR_SCALE = "4.0"
DOWNLOAD_WORKERS = 6          # A15: parallel open-access downloads (network-bound; pdfium checks are serialised)
PDFIUM_LOCK = threading.Lock()
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36",
      "Accept": "application/pdf,*/*"}
MAX_OUT = 7000

METHOD = """You are a research agent. Run, end to end and on your own, the analysis chain below for the reaction given by the user. Work only through the tools. Decide everything yourself; nobody will answer questions.

Goal: show, from the open literature, where the industrial bottleneck of this reaction lies and whether the way papers rank catalysts agrees with what a plant would choose. Report the time and the cost of your own run at the end (the harness logs tokens and time; read them with read_file('ledger.json')).

The chain (the same thinking as the ammonia and methanol studies of this project):
1. Literature: search for experimental catalyst papers on the reaction (open access preferred), screen titles/abstracts, keep 8-12 papers that report catalyst performance (conversion, selectivity, rate/productivity, stability) under stated conditions. Exclude reviews and purely computational papers. Download them; papers that fail to download are simply dropped.
2. OCR: run ocr_papers (Docling: reading-order text with page markers, tables as Markdown, figure crops).
3. Extraction: design the record fields a plant model needs (catalyst and composition with wt% loadings, T, P, feed composition, space velocity or flow and catalyst mass, conversion, selectivity, formation rate with unit and basis, stability: initial/final conversion and duration). Call extract_records per paper. Printed numbers are copied as printed; plot readings are marked approximate.
4. Normalise to consistent units with your own Python (run_python). Derive productivity (kg product per kg catalyst per h) from the printed rate or from feed flow x conversion x selectivity, and flag derived values. Apply physical plausibility gates (impossible rates, conversions above equilibrium) and self-check: every value marked printed should be found as a number in the paper text (ocr/*.md).
5. Plant model: build a transparent plant cost model in USD per tonne of product for a world-scale plant: raw materials, energy, capital (annualised, scaled with throughput/recycle and reactor size), catalyst (inventory from productivity, metal prices, lifetime, precious-metal recovery), regeneration if relevant, by-product credits. Source every parameter with web_search (official statistics, open techno-economic papers, company filings) and record the source in a sources table; mark unsourced values as assumptions. Let the plant optimise its free operating variable(s) (for example the per-pass conversion up to near equilibrium, trading recycle against catalyst amount). Move activity from lab to plant in a physically consistent way: a lab test at low conversion is limited by contact time, a plant can load more catalyst, so use a kinetic law (for example first-order approach to equilibrium) rather than charging the plant the lab conversion. Selectivity keeps its lab value; flag records measured far below the plant conversion. Compute the industrial reference catalyst/plant from published plant data and check the model against any published plant or TEA cost.
6. Analysis:
   a. Plant cost of every usable record.
   b. Paper ranking vs plant ranking: in each comparison group (same paper, same pressure and feed) compare the leader by each lab metric (productivity, conversion, selectivity) with the cheapest plant option. Count disagreements, split them into "other catalyst" vs "same catalyst at another temperature", and give the regret (extra plant cost of the lab choice).
   c. Bottleneck: cost breakdown of the reference plant; one-at-a-time attribution of each record's cost gap to the reference (selectivity, activity, temperature, stability, metal cost); cost change at the reference for +1 point selectivity, x2 activity, x10 stability, and a small change in the main raw-material price. State which property (or which non-catalyst factor) carries the plant cost.
   d. Backward design: what a literature catalyst would need (selectivity, activity, or price) to reach the industrial reference cost.
   e. One-at-a-time sensitivity of the conclusions to the uncertain parameters.
7. Report: write report.md in the workspace with: papers used and dropped (with reason); extraction counts and self-check result; parameter table with sources; results of 6a-6e with numbers and denominators; the bottleneck conclusion; what the data could not support; time and cost of the run from ledger.json. Save the data and scripts you used. Then call finish.

Rules: never invent numbers or sources; if something cannot be found, say so and use a stated assumption with a range. Keep tool outputs small (print summaries, not whole tables). The workspace is your current directory; scripts you run start there. Budget: about {max_turns} tool turns; plan accordingly and finish with a complete report."""

TOOLS = [
    {"type": "web_search"},
    {"type": "function", "name": "search_papers", "strict": True,
     "description": "Search journal article metadata. Returns DOI, title, year, venue, citations, PDF availability and a short abstract.",
     "parameters": {"type": "object", "additionalProperties": False, "required": ["query", "title_terms", "n", "from_year"],
                    "properties": {"query": {"type": "string"}, "title_terms": {"type": "string", "description": "words that must appear in the title"},
                                   "n": {"type": "integer"}, "from_year": {"type": "integer"}}}},
    {"type": "function", "name": "download_papers", "strict": True,
     "description": "Download the PDFs of these DOIs into pdf/ (open-access locations first, then the NUS library proxy). Returns status per DOI.",
     "parameters": {"type": "object", "additionalProperties": False, "required": ["dois"],
                    "properties": {"dois": {"type": "array", "items": {"type": "string"}}}}},
    {"type": "function", "name": "ocr_papers", "strict": True,
     "description": "Run Docling (GPU) on every PDF in pdf/ not yet parsed: ocr/<stem>.md and figure crops ocr/<stem>_figs/ with captions in ocr/<stem>_figs.json.",
     "parameters": {"type": "object", "additionalProperties": False, "required": [], "properties": {}}},
    {"type": "function", "name": "extract_records", "strict": True,
     "description": "LLM extraction of catalyst-performance records from one paper (its Docling text + up to 12 figure crops chosen by caption keywords). You define the fields; number fields come back as {value, unit, qualifier '='|'~'|'<'|'>'|'missing'}. Output: extracted/<stem>.json.",
     "parameters": {"type": "object", "additionalProperties": False, "required": ["paper_stem", "instructions", "fields", "figure_keywords"],
                    "properties": {"paper_stem": {"type": "string"},
                                   "instructions": {"type": "string", "description": "scope and rules for this reaction"},
                                   "fields": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                              "required": ["name", "kind", "description"],
                                              "properties": {"name": {"type": "string"}, "kind": {"type": "string", "enum": ["number", "string", "integer"]},
                                                             "description": {"type": "string"}}}},
                                   "figure_keywords": {"type": "array", "items": {"type": "string"}}}}},
    {"type": "function", "name": "read_file", "strict": True,
     "description": "Read part of a text file in the workspace (lines start..start+n).",
     "parameters": {"type": "object", "additionalProperties": False, "required": ["path", "start", "n"],
                    "properties": {"path": {"type": "string"}, "start": {"type": "integer"}, "n": {"type": "integer"}}}},
    {"type": "function", "name": "write_file", "strict": True,
     "description": "Write a text file in the workspace.",
     "parameters": {"type": "object", "additionalProperties": False, "required": ["path", "content"],
                    "properties": {"path": {"type": "string"}, "content": {"type": "string"}}}},
    {"type": "function", "name": "run_python", "strict": True,
     "description": "Save the code as scripts/<name>.py in the workspace and run it there (Python 3.12 with numpy, scipy, pandas, matplotlib, pypdfium2). Returns stdout/stderr (truncated).",
     "parameters": {"type": "object", "additionalProperties": False, "required": ["name", "code", "timeout_s"],
                    "properties": {"name": {"type": "string"}, "code": {"type": "string"}, "timeout_s": {"type": "integer"}}}},
    {"type": "function", "name": "finish", "strict": True,
     "description": "End the run after report.md is written.",
     "parameters": {"type": "object", "additionalProperties": False, "required": ["summary"],
                    "properties": {"summary": {"type": "string"}}}},
]


from db_mode import DB_TOOLS, METHOD_DB, DBMixin  # noqa: E402
from full_mode import FULL_TOOLS, METHOD_FULL, FullMixin  # noqa: E402
import strategies as sg  # noqa: E402
from lean_mode import LEAN_TOOLS, METHOD_LEAN, LeanMixin  # noqa: E402
from build_mode import usd_of  # noqa: E402
from build_mode import (AGENT_ROOT, BUILD_TOOLS, METHOD_BUILD, METHOD_BUILD_V33, METHOD_BUILD_V331, STAGES, BuildMixin, ATOMIC_TOOLS,  # noqa: E402
                        ATOMIC_PROMPT, stage_handoff, lean_tools, feedback_on, a18_on, a19_on)
import feedback  # noqa: E402
import a18_state  # noqa: E402
import a19  # noqa: E402
import a25  # noqa: E402
import a274  # noqa: E402
import a32  # noqa: E402
import a34  # noqa: E402
import a35  # noqa: E402
import development_gate  # noqa: E402
NUS_LOCK = HERE / "nus.lock"
NUS_FETCH_TIMEOUT_S = 900


class Run(DBMixin, FullMixin, LeanMixin, BuildMixin):
    def __init__(self, name, reaction, model, max_turns, db_key=None, budget_frac=0.3, full=False, n_target=12,
                 n_max=20, extract_model="gpt-5.6-sol", lean=None, build=None, atomic=False, max_usd=None, reuse_extraction=False):
        if atomic and not build:
            raise ValueError("--atomic requires --build")
        self.reuse_extraction = reuse_extraction
        self.atomic = atomic
        self.max_usd = max_usd if max_usd is not None else (MAX_USD_PER_BUILD if build else None)
        self.build = build
        self.ws = (AGENT_ROOT / name) if build else (HERE / "runs" / name)   # build runs live outside the repository
        if build in development_gate.BLIND:
            from build_mode import FEEDBACK_AMENDMENT
            development_gate.require(AGENT_ROOT, FEEDBACK_AMENDMENT, development_gate.harness_digest())
        for d in ("pdf", "ocr", "extracted", "scripts"):
            (self.ws / d).mkdir(parents=True, exist_ok=True)
        self.reaction, self.model, self.max_turns = reaction, model, max_turns
        self.t0 = time.time()
        self.start_iso = datetime.now().isoformat(timespec="seconds")
        self.tok = {"agent_in": 0, "agent_cached_in": 0, "agent_out": 0, "extract_in": 0, "extract_out": 0, "agent_calls": 0, "extract_calls": 0}
        self.tool_time = {}
        self.db_key = db_key
        if db_key:
            self.setup_db(HERE / "db" / "truth.json", db_key, budget_frac)
        self.full, self.n_target, self.n_max, self.lean = full or bool(lean), n_target, n_max, lean
        if build:
            hp = HERE / "holdout" / f"{build}.json"
            self.setup_build(build, json.loads(hp.read_text(encoding="utf-8")) if hp.exists() else {})
        if self.full or build:
            if not build:
                self.setup_full()
            self.extract_model, self.extract_workers = extract_model, 4
            self.extract_router = llm_route.Router(extract_model)   # API-YES first, then the advisor key

            def probe(client):
                for _ in client.responses.create(model=extract_model, input=[{"role": "user", "content": "Reply with OK."}], store=False, stream=True,
                                                 max_output_tokens=16):
                    pass
                return client._route
            self.extract_route = self.extract_router.call(probe)    # moves on when a route refuses the model
        self.router = llm_route.Router(model)        # API-YES first, then the advisor key (llm_route order)

    # ------------------------------------------------------------ bookkeeping
    def log(self, rec):
        rec["t"] = round(time.time() - self.t0, 1)
        with open(self.ws / "trace.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def usd_now(self):
        """Spend so far at the gpt-5.5 list price (5 USD per M input, 30 per M output; the same basis as the ledger)."""
        return usd_of(self.tok)

    def write_ledger(self, status="running"):
        led = dict(status=status, reaction=self.reaction, model=self.model, route=getattr(getattr(self, "router", None), "client", None) and self.router.client._route,
                   extract_model=getattr(self, "extract_model", None), extract_route=getattr(self, "extract_route", None),
                   start=self.start_iso, now=datetime.now().isoformat(timespec="seconds"),
                   # A16: wall_minutes is working time; waits for usage-limit resets are reported separately
                   wall_minutes=round((time.time() - self.t0 - llm_route.waited_s()) / 60, 1),
                   wait_minutes=round(llm_route.waited_s() / 60, 1), elapsed_minutes=round((time.time() - self.t0) / 60, 1),
                   tokens=self.tok,
                   tokens_total=sum(v for k, v in self.tok.items() if "calls" not in k and "cached" not in k),
                   tool_seconds={k: round(v, 1) for k, v in self.tool_time.items()},
                   reveal_budget=getattr(self, "budget", None), reveal_spent=getattr(self, "spent", None),
                   usd_cap=self.max_usd, usd_list_price=round(usd_of(self.tok), 2),
                   usd_basis=__import__("cost_model").BASIS,
                   usd_equivalent_at_gpt55_list_price=round(__import__("cost_model").usd_flat_gpt55(self.tok), 2))
        if self.build and a18_on(self):          # A18: why the run ended
            led["stop_reason"] = getattr(self, "stop_reason", None)
            led["feedback_usd"] = round(a18_state.feedback_usd(self, usd_of), 2)
        if getattr(self, "holdout_named", None):
            led["named_withheld_sources"] = self.holdout_named   # A21 (A22: key without the word the holdout audit searches for in workspace files): refused calls that named a held-out source
        (self.ws / "ledger.json").write_text(json.dumps(led, indent=1), encoding="utf-8")

    def path(self, p):
        q = (self.ws / p).resolve()
        if not q.is_relative_to(self.ws.resolve()):
            raise ValueError("path outside the workspace")
        return q

    # ------------------------------------------------------------ LLM
    def respond(self, items, instructions, tools, effort="medium", schema=None, model=None):
        kw = dict(model=model or self.model, instructions=instructions, input=items, store=False, stream=True,
                  reasoning={"effort": effort})
        if tools:
            kw["tools"] = tools
            kw["include"] = ["reasoning.encrypted_content"]
        if schema:
            kw["text"] = {"format": {"type": "json_schema", "name": "records", "strict": True, "schema": schema}}
        # A9: a stable cache key per run lets the gateway reuse the cached prefix (probe 2026-11-14 on the personal
        # credential: 0 cached tokens without a key, 12288 of 12525 with one)
        kw["prompt_cache_key"] = f"{self.ws.name}-{'agent' if tools else 'plain'}"
        attempt, outage = 0, llm_route.Outage()
        while attempt < 4:
            try:
                out, text, final = [], [], None
                self.router.before_call()
                client = self.router.client
                for ev in client.responses.create(**kw):
                    if ev.type == "response.output_item.done":
                        out.append(ev.item)
                    elif ev.type == "response.output_text.delta":
                        text.append(ev.delta)
                    elif ev.type in ("response.completed", "response.incomplete", "response.failed"):
                        final = ev.response
                if final is None:
                    raise RuntimeError("stream ended without a final response")
                self.router.account(getattr(final, "usage", None))
                return out, "".join(text), final
            except Exception as e:  # noqa: BLE001
                self.log({"error": f"{type(e).__name__}: {str(e)[:300]}", "attempt": attempt, "route": self.router.client._route})
                if "prompt_cache_key" in str(e) and kw.pop("prompt_cache_key", None):
                    continue
                if llm_route.is_transient(e):     # A35.3: wait out an outage on the same route (waiting time)
                    if outage.wait(e):
                        self.router.try_first()
                        continue
                    raise outage.give_up(e) from e
                if llm_route.is_exhausted(e) and self.router.order:
                    self.router._next(e)
                    continue
                if llm_route.is_exhausted(e) and (self.router.wait_for_first(e) or llm_route.wait_for_reset(e)):
                    continue
                attempt += 1
                time.sleep(10 * attempt)
        raise RuntimeError("LLM call failed 4 times")

    # ------------------------------------------------------------ tools
    def t_search_papers(self, query, title_terms, n, from_year):
        if development_gate.a29_on(self):
            rows, self.paper_search_status = literature_search.discover(
                query, title_terms, n, from_year,
                lambda row, doi: not holdout_hit(getattr(self, "holdout", None),
                                                 json.dumps(dict(row, doi=doi), ensure_ascii=False)))
            self.log({"paper_search": self.paper_search_status, "n": len(rows)})
            return json.dumps(rows, ensure_ascii=False)
        url = ("https://api.openalex.org/works?search=" + urllib.parse.quote(query) + "&filter=title.search:"
               + urllib.parse.quote(title_terms) + f",is_oa:true,type:article,publication_year:{from_year}-2026,has_doi:true"
               + f"&sort=cited_by_count:desc&per-page={min(n, 50)}")
        key = os.environ.get("OPENALEX_API_KEY")
        if key:
            url += "&api_key=" + urllib.parse.quote(key)
        data = None
        for wait in (0, 20, 60, 120):
            time.sleep(wait)
            try:
                data = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "catalysis-research-agent"}), timeout=60))
                break
            except urllib.error.HTTPError as e:
                if e.code != 429:
                    raise
        if data is None:
            return self._search_crossref(query, title_terms, n, from_year)
        import a21
        out = literature_search.openalex_rows(data["results"], primary_venue=a21.a21_on(self))
        return json.dumps(drop_holdout(getattr(self, "holdout", None), out), ensure_ascii=False)

    def _search_crossref(self, query, title_terms, n, from_year):
        """Fallback when OpenAlex is rate-limited: Crossref works search (no key); OA status unknown (has_pdf None)."""
        url = ("https://api.crossref.org/works?query.bibliographic=" + urllib.parse.quote(f"{title_terms} {query}")
               + f"&filter=from-pub-date:{from_year},type:journal-article&rows={min(n, 50)}"
               + "&select=DOI,title,issued,container-title,is-referenced-by-count,abstract")
        data = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "catalysis-research-agent"}), timeout=60))
        out = [r for r in literature_search.crossref_rows(data["message"]["items"])
               if all(t.lower()[:6] in r["title"].lower() for t in title_terms.split())]
        self.log({"search_fallback": "crossref", "n": len(out)})
        return json.dumps(drop_holdout(getattr(self, "holdout", None), out), ensure_ascii=False)

    def _oa_download(self, doi):
        """Open-access download of one DOI with the title check; None when no checked PDF was found."""
        import pypdfium2 as pdfium
        dst = self.ws / "pdf" / (re.sub(r"[^A-Za-z0-9]+", "_", doi)[:60] + ".pdf")
        try:
            w = json.load(urllib.request.urlopen(urllib.request.Request("https://api.openalex.org/works/doi:" + doi,
                          headers={"User-Agent": "catalysis-research-agent"}), timeout=60))
        except Exception:  # noqa: BLE001
            return dict(doi=doi, status="not in OpenAlex")
        urls = list(dict.fromkeys(l.get("pdf_url") for l in [w.get("best_oa_location") or {}] + (w.get("locations") or [])
                                  if l and l.get("pdf_url")))
        from build_mode import a20_on
        if a20_on(self):                       # A20: Europe PMC copy of papers deposited in PMC
            try:
                q = urllib.parse.quote(f'DOI:"{doi}"')
                e = json.load(urllib.request.urlopen(urllib.request.Request(
                    f"https://www.ebi.ac.uk/europepmc/webservices/rest/search?query={q}&format=json&resultType=lite",
                    headers={"User-Agent": "catalysis-research-agent"}), timeout=30))
                for hit in (e.get("resultList") or {}).get("result") or []:
                    if hit.get("pmcid") and (hit.get("doi") or "").lower() == doi.lower():
                        urls.append(f"https://europepmc.org/articles/{hit['pmcid']}?pdf=render")
            except Exception:  # noqa: BLE001
                pass
        title_words = re.findall(r"[a-z]{5,}", (w.get("title") or "").lower())[:6]
        for u in urls:
            try:
                b = urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=60).read()
            except Exception:  # noqa: BLE001
                continue
            if not b.startswith(b"%PDF"):
                continue
            tmp = dst.with_suffix(f".{threading.get_ident()}.part")
            tmp.write_bytes(b)
            try:
                with PDFIUM_LOCK:   # pdfium is not thread-safe
                    pdf = pdfium.PdfDocument(str(tmp))
                    txt = " ".join(pdf[i].get_textpage().get_text_range() for i in range(min(2, len(pdf)))).lower()
                    n = len(pdf)
                    pdf.close()
            except Exception:  # noqa: BLE001
                tmp.unlink(missing_ok=True); continue
            if doi.lower() in txt or sum(x in txt for x in title_words) >= max(3, len(title_words) - 2):
                os.replace(tmp, dst)
                return dict(doi=doi, status="ok", file=dst.name, pages=n, route="open access")
            tmp.unlink(missing_ok=True)
        return None

    def t_download_papers(self, dois):
        """A15: the shared paper library is checked first (no download for a DOI it holds); open-access downloads run in
        parallel threads (ch4_v36_t14 spent 1117 s downloading one DOI after another); new checked PDFs join the library."""
        import paper_library
        from build_mode import a20_on
        a20 = a20_on(self)
        titles = {}
        candidates = self.ws / "candidates.csv"
        if development_gate.a29_on(self) and candidates.is_file():
            with candidates.open(encoding="utf-8", newline="") as f:
                titles = {r["doi"].lower(): r["title"] for r in csv.DictReader(f)}
        res, failed, todo = {}, [], []
        for doi in dois:
            dst = self.ws / "pdf" / (re.sub(r"[^A-Za-z0-9]+", "_", doi)[:60] + ".pdf")
            if dst.exists():
                res[doi] = dict(doi=doi, status="ok", file=dst.name)
            elif paper_library.get_pdf(doi, dst):
                res[doi] = dict(doi=doi, status="ok", file=dst.name, route="paper library")
            elif a20 and (pub := paper_library.user_download_publisher(doi)):
                # A20 (user 2026-11-26): no automated download from publishers with a bot check; a copy already on
                # this machine is used, otherwise the DOI is listed for the user and the agent chooses another paper
                title = titles.get(doi.lower()) or self._title(doi)
                if paper_library.find_local(doi, title) and paper_library.get_pdf(doi, dst):
                    res[doi] = dict(doi=doi, status="ok", file=dst.name, route="local copy")
                else:
                    paper_library.want(doi, title, self.ws.name, pub)
                    res[doi] = dict(doi=doi, status="user_download", publisher=pub,
                                    note=f"{pub} blocks automated downloads; listed for the user (not available in "
                                         "this run): choose another paper")
            elif a20 and paper_library.find_local(doi, titles.get(doi.lower()) or self._title(doi)) and paper_library.get_pdf(doi, dst):
                res[doi] = dict(doi=doi, status="ok", file=dst.name, route="local copy")
            else:
                todo.append(doi)
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=DOWNLOAD_WORKERS) as ex:
            for doi, r in zip(todo, ex.map(self._oa_download, todo)):
                if r and r.get("status") == "ok":
                    res[doi] = r
                    paper_library.add_pdf(doi, self.ws / "pdf" / r["file"], r["route"], self.ws.name)
                elif r:
                    res[doi] = r
                else:
                    failed.append(doi)
        res = [res[d] for d in dois if d in res]
        if failed:
            lst = self.ws / "pdf" / "_nus_todo.txt"
            lst.write_text("\n".join(failed), encoding="utf-8")
            while NUS_LOCK.exists() and time.time() - NUS_LOCK.stat().st_mtime < 1800:
                time.sleep(5)
            NUS_LOCK.write_text(str(os.getpid()))
            try:
                # nh3dec_a19_r1: subprocess.run(capture_output, timeout) ended only the cmd wrapper on Windows; nus-fetch
                # kept the pipes open and the run waited 23 min. The output now goes to a file and the whole process
                # tree is ended at the deadline.
                with open(self.ws / "pdf" / "_nus_fetch.log", "ab") as log:
                    proc = subprocess.Popen(["cmd", "/c", NUS_FETCH, "fetch", "-f", str(lst), "-o", str(self.ws / "pdf"),
                                             "--headless"], stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    try:
                        proc.wait(timeout=NUS_FETCH_TIMEOUT_S)
                    except subprocess.TimeoutExpired:
                        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
                        proc.wait(timeout=60)
            finally:
                NUS_LOCK.unlink(missing_ok=True)
            man = self.ws / "pdf" / "manifest.csv"
            got = {}
            if man.exists():
                for r in csv.DictReader(open(man, encoding="utf-8-sig")):
                    got[r["doi"]] = r
            for doi in failed:
                r = got.get(doi)
                if r and r["status"] in ("ok", "skip") and r.get("file"):
                    src = self.ws / "pdf" / r["file"]
                    dst = self.ws / "pdf" / (re.sub(r"[^A-Za-z0-9]+", "_", doi)[:60] + ".pdf")
                    if src.exists() and src != dst:
                        src.replace(dst)
                    res.append(dict(doi=doi, status="ok", file=dst.name, pages=r.get("pages"), route="NUS proxy"))
                    paper_library.add_pdf(doi, dst, "NUS proxy", self.ws.name)
                else:
                    res.append(dict(doi=doi, status="failed", note=(r or {}).get("note", "")[:80] if r else "no PDF"))
        return json.dumps(res)

    def _title(self, doi):
        try:
            w = json.load(urllib.request.urlopen(urllib.request.Request("https://api.openalex.org/works/doi:" + doi,
                          headers={"User-Agent": "catalysis-research-agent"}), timeout=30))
            return w.get("title") or ""
        except Exception:  # noqa: BLE001
            return ""

    def t_ocr_papers(self):
        """A15: a PDF whose bytes were parsed before by the same OCR script and settings gets the cached parse from the
        paper library; only the rest go to Docling, and every new parse joins the library."""
        import paper_library
        (self.ws / "ocr").mkdir(exist_ok=True)
        cached = [p.name for p in sorted((self.ws / "pdf").glob("*.pdf"))
                  if not (self.ws / "ocr" / (p.stem[:60] + ".md")).exists()
                  and paper_library.get_ocr(p, self.ws / "ocr", OCR_SCRIPT, OCR_SCALE)]
        if not [p for p in (self.ws / "pdf").glob("*.pdf") if not (self.ws / "ocr" / (p.stem[:60] + ".md")).exists()]:
            files = sorted(x.name for x in (self.ws / "ocr").glob("*.md"))
            return json.dumps(dict(returncode=0, parsed_now=[], from_library=cached, md_files=files, stderr_tail=""))
        while OCR_LOCK.exists() and time.time() - OCR_LOCK.stat().st_mtime < 1800:
            time.sleep(5)
        OCR_LOCK.write_text(str(os.getpid()))
        try:
            p = subprocess.run([DOCLING_PY, str(OCR_SCRIPT), "_agent_", OCR_SCALE], cwd=str(self.ws),
                               capture_output=True, text=True, timeout=3000,
                               env=dict(os.environ, DOCLING_SRC=str(self.ws / "pdf"), DOCLING_DST=str(self.ws / "ocr")))
        finally:
            OCR_LOCK.unlink(missing_ok=True)
        import ast
        logs = [ast.literal_eval(l) for l in p.stdout.splitlines() if l.startswith("{")] if p.returncode == 0 else []
        files = sorted(x.name for x in (self.ws / "ocr").glob("*.md"))
        if p.returncode == 0:
            for pdf in (self.ws / "pdf").glob("*.pdf"):
                paper_library.add_ocr(pdf, self.ws / "ocr", OCR_SCRIPT, OCR_SCALE, self.ws.name)
        return json.dumps(dict(returncode=p.returncode, parsed_now=logs, from_library=cached, md_files=files,
                               stderr_tail=p.stderr[-600:] if p.returncode else ""), default=str)

    def t_extract_records(self, paper_stem, instructions, fields, figure_keywords):
        md = self.path(f"ocr/{paper_stem}.md")
        if not md.exists():
            return f"no ocr/{paper_stem}.md; files: " + ", ".join(x.stem for x in (self.ws / 'ocr').glob('*.md'))
        num = {"type": "object", "additionalProperties": False, "required": ["value", "unit", "qualifier"],
               "properties": {"value": {"type": ["number", "null"]}, "unit": {"type": ["string", "null"]},
                              "qualifier": {"type": "string", "enum": ["=", "~", "<", ">", "missing"]}}}
        props = {}
        for f in fields:
            props[f["name"]] = (num if f["kind"] == "number" else
                                {"type": ["integer", "null"], "description": f["description"]} if f["kind"] == "integer" else
                                {"type": ["string", "null"], "description": f["description"]})
        for extra in ("location", "data_source_type"):
            props.setdefault(extra, {"type": ["string", "null"]})
        rec = {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}
        schema = {"type": "object", "additionalProperties": False, "required": ["records", "notes"],
                  "properties": {"records": {"type": "array", "items": rec}, "notes": {"type": "string"}}}
        figs = json.loads((md.parent / (md.stem + "_figs.json")).read_text(encoding="utf-8"))
        kws = [k.lower() for k in figure_keywords] or ["conversion", "selectivity"]
        chosen = [f for f in figs if f["caption"] and any(k in f["caption"].lower() for k in kws)][:12]
        content = [{"type": "input_text", "text": md.read_text(encoding="utf-8")}]
        for f in chosen:
            p = md.parent / (md.stem + "_figs") / f["file"]
            if p.exists():
                content.append({"type": "input_text", "text": f"[Image: picture on page {f['page']}] {f['caption'][:500]}"})
                content.append({"type": "input_image", "detail": "high",
                                "image_url": "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode()})
        field_doc = "\n".join(f"- {f['name']} ({f['kind']}): {f['description']}" for f in fields)
        sysmsg = ("You extract experimental data from one research paper given as a Docling parse (text with '=== PAGE n ===' "
                  "markers, Markdown tables) plus images of selected figures. Copy numbers exactly as printed with their unit; "
                  "qualifier '=' printed, '~' read from a plot, 'missing' when absent (value null). Never compute or guess. "
                  "One record per catalyst x condition measured in this paper. Fields:\n" + field_doc + "\n\n" + instructions)
        t = time.time()
        _, text, final = self.respond([{"role": "user", "content": content}], sysmsg, None, effort="medium", schema=schema)
        import cost_model
        cost_model.add_usage(self.tok, "extract", final.usage)   # A22: cached input recorded
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = {"records": [], "notes": "UNPARSEABLE"}
        data["_meta"] = dict(tokens_in=u.input_tokens, tokens_out=u.output_tokens, seconds=round(time.time() - t, 1),
                             images=len(chosen), model=self.model)
        (self.ws / "extracted" / f"{paper_stem}.json").write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        return json.dumps(dict(file=f"extracted/{paper_stem}.json", n_records=len(data["records"]), images=len(chosen),
                               notes=data.get("notes", "")[:600]))

    def t_read_file(self, path, start, n, force=False):
        if lean_chem.enabled(self):
            return lean_chem.read_file(self, path, start, n, force)
        lines = self.path(path).read_text(encoding="utf-8", errors="replace").splitlines()
        return f"[{len(lines)} lines]\n" + "\n".join(lines[max(0, start):max(0, start) + min(n, 400)])

    def t_write_file(self, path, content):
        p = self.path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return f"wrote {path} ({len(content)} chars)" + self._model_import_check()

    def _model_import_check(self):
        """V3.4: when model.py changed, import it and call reference() in a subprocess (no LLM). ch4_v33_t3 spent
        10 turns on three NameErrors left by text patches that only check_model found."""
        if not (self.build and lean_chem.enabled(self)):
            return ""
        mp = self.ws / "model.py"
        if not mp.exists():
            return ""
        sha = hashlib.sha256(mp.read_bytes()).hexdigest()
        if sha == getattr(self, "_model_sha_checked", None):
            return ""
        self._model_sha_checked = sha
        code = "import model\nr = model.reference()\nprint('model.py import check: reference cost', round(r['cost_usd_per_t'], 2))"
        rc, so, se = run_tree([sys.executable, "-c", code], str(self.ws), 120)
        if rc == 0:
            return "\n" + (so or "").strip()[-200:]
        return "\nmodel.py import check FAILED:\n" + ((se or so or "[timeout]")[-1200:])

    def t_run_python(self, name, code, timeout_s):
        p = self.path(f"scripts/{re.sub(r'[^A-Za-z0-9_]+', '_', name)}.py")
        p.write_text(code, encoding="utf-8")
        # the interpreter itself, not 'bash <cfpy shim>': in a detached or scheduled launch 'bash' resolved to the WSL
        # entry in WindowsApps, which has no distribution installed, and every script failed (nh3dec_a18_r1: 6 of 6)
        rc, so, se = run_tree([sys.executable, str(p)], str(self.ws), min(max(timeout_s, 10), 900),
                              env=dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1"))
        if rc is None:
            return "[timeout]"
        return (so or "") + ("\n[stderr]\n" + se[-3000:] if se else "") + f"\n[exit {rc}]" + self._model_import_check()

    # ------------------------------------------------------------ loop
    def run(self):
        if self.db_key:
            instructions = METHOD_DB.format(max_turns=self.max_turns, n_papers=len({r["paper"] for r in self.db}),
                                            budget=self.budget, n_masked=self.n_masked)
            tools = DB_TOOLS + [t for t in TOOLS if t.get("name") in ("read_file", "write_file", "run_python", "finish")]
        elif self.build:
            instructions = (METHOD_BUILD_V331 if self.build_version >= "V3.3.1" else METHOD_BUILD_V33 if self.build_version >= "V3.3"
                            else METHOD_BUILD).format(reaction=self.reaction, stages=", ".join(STAGES), n_target=self.n_target,
                                               n_max=self.n_max, max_turns=self.max_turns)
            if self.atomic:
                instructions += ATOMIC_PROMPT
                if getattr(self, "atomic_report_only", False):   # A36.1 (user 2026-12-14): reported, not scored
                    instructions += ("\nA36.1: for this reaction the atomic layer is reported, not scored. Build atomic.py "
                                     "and run check_atomic and run_three_optima; if check_atomic still fails after the "
                                     "atomic stage, state the reason in report.md and continue: it does not block finish.")
            keep = ("search_papers", "screen_papers", "download_papers", "ocr_papers", "extract_papers", "read_file", "write_file", "finish")
            tools = BUILD_TOOLS + [t for t in FULL_TOOLS + TOOLS if t.get("name") in keep and t.get("type") == "function"]
            if self.atomic:
                tools += ATOMIC_TOOLS
            tools = list({t.get("name", t["type"]): t for t in tools}.values()) + [t for t in TOOLS if t.get("name") == "run_python"]
            if lean_chem.enabled(self):
                tools = lean_tools(tools)
                instructions += lean_chem.PROMPT
            if design_opt.enabled(self):
                instructions += design_opt.PROMPT
            if registry.enabled(self):
                from build_mode import hybrid_tools
                tools = hybrid_tools(tools)
                instructions += registry.PROMPT
            from build_mode import a17_on, A17_TOOLS
            if a17_on(self):                       # A17: token tools and several calls per reply
                import a17_tools
                tools = tools + A17_TOOLS
                instructions += a17_tools.PROMPT
            if a18_on(self):                       # A18: state file and feedback stop
                instructions += (a18_state.PROMPT.replace(", and write report.md early", "") if a19_on(self)
                                 else a18_state.PROMPT)
            if a19_on(self):                       # A19: review before convergence, report template, close-out
                tools = tools + a19.A19_TOOLS
                instructions += a19.PROMPT
            if a274.on(self):                      # A27.4: block flow diagram, finish reruns deterministic tools
                tools = tools + a274.TOOLS
                instructions += a274.PROMPT
            import a33
            if a33.on(self):                       # A33: internal fuel first, reactant loss, report numbers
                instructions += a33.PROMPT
            if a34.on(self):                       # A34: feed price, record portability, flowsheet in any stage
                instructions += a34.PROMPT
            if a35.on(self):
                instructions += a35.PROMPT
            import a36
            if a36.on(self):                       # A36.1: oxidation reactors (flammability, heat removal, O2)
                instructions += a36.PROMPT
            import a362
            if a362.on(self):                      # A36.2: by-products, deactivation and regeneration
                instructions += a362.PROMPT
            from build_mode import a20_on
            if a20_on(self):                       # A20: fixed review, grading by cost impact
                import a20
                tools = tools + [a20.ESTIMATE_TOOL]
                instructions += a20.PROMPT
            from build_mode import a21_on
            if a21_on(self):                       # A21: deterministic first
                import a21
                import engineering_db              # A21: verified generic engineering data (query_knowledge)
                instructions += a21.PROMPT + engineering_db.PROMPT
                tools = tools + [engineering_db.TOOL]
                if getattr(self, "atomic", False):
                    import dft_db                  # A21: open DFT databases for the atomic layer
                    tools = tools + [dft_db.TOOL]
            import a22
            if a22.a22_on(self):                   # A22: task card, consistency checks, near-tie ranking
                instructions += a22.install(self, self.build)
                import a23
                if a23.a23_on(self):               # A23: harness equipment list and accounting
                    instructions += a23.install(self)
            if a25.enabled(self):
                instructions += ("\nA25: after a chained failure, use its next_action. check_model resumes unfinished steps "
                                 "and reuses current results. Follow next_start for another read_file page. Oversized "
                                 "replies include a path to the complete output.\n")
        elif self.lean:
            self.setup_lean(self.lean)
            instructions = METHOD_LEAN.format(reaction=self.cfg["name"], key=self.cfg["stoich"]["key"], product=self.cfg["stoich"]["product"],
                                              n_target=self.n_target, n_max=self.n_max, max_turns=self.max_turns)
            tools = LEAN_TOOLS
        elif self.full:
            instructions = METHOD_FULL.format(max_turns=self.max_turns, n_target=self.n_target, n_max=self.n_max)
            tools = FULL_TOOLS + [sg.UPDATE_PLAN_TOOL]
        else:
            instructions = METHOD.format(max_turns=self.max_turns)
            tools = TOOLS
        items = [{"role": "user", "content": f"Reaction: {self.reaction}. Start now."}]
        critic_rounds = 0
        if self.full and not self.lean:
            plan = sg.make_plan(self, instructions, tools)
            items = [{"role": "user", "content": f"Reaction: {self.reaction}.\nYour plan (plan.json; mark progress with "
                                                 "update_plan, revise a step if needed):\n"
                                                 + json.dumps(plan, ensure_ascii=False) + "\nStart now."}]
        self.log({"start": self.reaction, "model": self.model})
        summary = None
        budget_stop = budget_warned = a18_stop = False
        fresh = self.build and a25.enabled(self)
        guided = fresh and self.amendment >= development_gate.A276
        last_impact = ""
        masked_items = set()
        for turn in range(self.max_turns):
            self._turn = turn + 1
            if self.build and getattr(self, "closeout_brief", None):     # A19: close-out context
                items = [items[0], {"role": "user", "content": self.closeout_brief}]
                masked_items.clear()
                self.log({"turn": turn, "context_reset": "close-out"})
                self.closeout_brief = None
                self.reset_pending = None
            if self.build and getattr(self, "closeout", None):
                _, notice = a19.closeout_write_only(self)
                if notice:                                                # A19: start of the report-only turns
                    items.append({"role": "user", "content": notice})
                    self.log({"turn": turn, "a19_write_only": notice})
            if self.build and getattr(self, "reset_pending", None):
                items = [items[0], {"role": "user", "content": stage_handoff(self, self.reset_pending)}]
                masked_items.clear()
                self.log({"turn": turn, "context_reset": self.reset_pending})
                self.reset_pending = None
            if self.build:
                compact_history(items, keep_last=KEEP_FULL_TURNS, batch=10 if fresh else MASK_BATCH,
                                compacted=masked_items if fresh else None)
            if guided and self.max_turns - turn in (40, 8):
                remaining = self.max_turns - turn
                items.append({"role": "user", "content": f"{remaining} turns remain. " + completion_guidance(self, finish_errors(self))})
            elif turn == self.max_turns - 8:
                items.append({"role": "user", "content": ("Eight tool turns left: complete current checks, call fill_report "
                                                         "for any empty fields, and finish." if fresh else
                                                         "Eight tool turns left: write report.md now and finish.")})
            if self.max_usd:
                spent = self.usd_now()
                if spent >= self.max_usd:
                    self.log({"turn": turn, "budget_limit_usd": self.max_usd, "spent_usd": round(spent, 2)})
                    budget_stop = True
                    break
                if spent >= BUDGET_WARN * self.max_usd and not budget_warned:
                    budget_warned = True
                    action = "Fill the required report fields and finish" if fresh else "Write report.md now and finish"
                    items.append({"role": "user", "content": f"Budget: {spent:.0f} of {self.max_usd:.0f} USD used. "
                                                             f"{action}; the run stops at the budget."})
            request_tools = tools
            if self.build and lean_chem.enabled(self):
                warning = lean_chem.turn_warning(self)
                if warning:
                    items.append({"role": "user", "content": warning})
                # A15: the full tool list on every turn (stable prefix for the prompt cache); stage limits are enforced
                # on the call below
                request_tools = tools
                self._history = items
            out, text, final = self.respond(items, instructions, request_tools, effort="medium")
            u = final.usage
            self.tok["agent_in"] += u.input_tokens
            self.tok["agent_cached_in"] += getattr(getattr(u, "input_tokens_details", None), "cached_tokens", 0) or 0
            self.tok["agent_out"] += u.output_tokens
            self.tok["agent_calls"] += 1
            calls = []
            for o in out:
                d = o.model_dump(exclude_none=True)
                d.pop("status", None) if o.type == "function_call" else None
                items.append(d)
                if o.type == "function_call":
                    calls.append(o)
                elif o.type == "message":
                    self.log({"turn": turn, "message": text[:1500]})
                    hit = holdout_hit(getattr(self, "holdout", None), text)
                    if self.build and hit and named_only(self):
                        self.holdout_named.append(dict(turn=turn, where="message"))   # nothing was opened: record, go on
                        self.log({"turn": turn, "holdout_named": hit, "where": "message"})
                    elif self.build and hit:
                        self.log({"turn": turn, "holdout_hit": hit, "where": "message"})
                        self.stop_reason = "held-out source reached"
                        self.write_ledger("invalid: holdout leak")
                        print(f"stopped: agent message names a held-out source ({hit})")
                        return
                elif o.type == "web_search_call":
                    self.log({"turn": turn, "web_search": str(getattr(o, "action", ""))[:300]})
                    hit = holdout_hit(getattr(self, "holdout", None), str(getattr(o, "action", "")))
                    if self.build and hit:
                        self.log({"turn": turn, "holdout_hit": hit})
                        self.stop_reason = "held-out source reached"
                        self.write_ledger("invalid: holdout leak")
                        print(f"stopped: web search reached a held-out source ({hit})")
                        return
            refused = {}
            for c in calls:
                hit = holdout_hit(getattr(self, "holdout", None), c.arguments) if self.build else None
                if hit and named_only(self):
                    refused[c.call_id] = hit       # A21: refuse this call unexecuted; the run stays valid
                    self.holdout_named.append(dict(turn=turn, where=f"tool {c.name} arguments"))
                    self.log({"turn": turn, "holdout_named": hit, "where": f"tool {c.name} arguments", "refused": True})
                elif hit:
                    self.log({"turn": turn, "holdout_hit": hit, "where": f"tool {c.name} arguments"})
                    self.stop_reason = "held-out source reached"
                    self.write_ledger("invalid: holdout leak")
                    print(f"stopped: tool call {c.name} carries a held-out source ({hit})")
                    return
            if not calls:
                items.append({"role": "user", "content": "Continue with the tools; call finish when report.md is written."})
                continue
            for c in calls:
                self._call_id = c.call_id
                invalid_args = False
                try:
                    args = json.loads(c.arguments or "{}")
                    if not isinstance(args, dict):
                        raise ValueError("expected an object")
                except (ValueError, TypeError):
                    args, invalid_args = {}, True
                import a21
                if self.build and not invalid_args and c.call_id not in refused and a21.a21_on(self):
                    a21.auto_stage(self, c.name)          # A21: literature stage follows the tool, no set_stage turn
                t, w0 = time.time(), llm_route.waited_s()
                allowed = (lean_chem.stage_allowed(self.stage, hybrid=registry.enabled(self))
                           if self.build and lean_chem.enabled(self) else None)
                if allowed is not None and a21.a21_on(self):
                    # A21: the read-only module catalog goes with plan_workflow, whose errors point to it (A20/A21
                    # development builds called list_modules or describe_module in literature and parameter stages 12
                    # times and were refused each time)
                    allowed = set(allowed) | {"list_modules", "describe_module", "query_knowledge"}
                if allowed is not None and a274.on(self):
                    allowed = set(allowed) | a274.ALWAYS              # A27.4: draw_bfd in every stage
                if allowed is not None and a32.on(self):
                    allowed = set(allowed) | {"query_knowledge"}      # A32: read-only knowledge base in every stage
                if allowed is not None and a34.on(self):               # A34: back to the flowsheet from any model stage
                    if self.stage in a34.FLOWSHEET_STAGES:
                        allowed = set(allowed) | {"submit_flowsheet"}
                    if self.stage == "extraction":
                        allowed = set(allowed) | {"run_python"}
                if allowed is not None and a35.on(self):
                    allowed = set(allowed) | a35.stage_additions(self.stage)
                if allowed is not None and getattr(self, "closeout", None):
                    allowed = set(allowed) | a19.CLOSEOUT_TOOLS          # A19: close-out tools in any stage
                    if guided:
                        allowed |= {"request_critique", "idaes_check"}
                if self.build and getattr(self, "closeout", None):
                    write_only, _ = a19.closeout_write_only(self)
                    if write_only:
                        allowed = write_only                              # A19: last close-out turns for the report
                if c.call_id in refused:
                    out_s = (f"REFUSED (not executed): the arguments of {c.name} name a source that is withheld from "
                             "this build for the evaluation. It may not be searched, opened, downloaded or cited, and its "
                             "numbers may not be used from memory. Continue with other sources.")
                elif invalid_args:
                    out_s = f"ERROR {c.name}: send arguments as a JSON object matching the tool schema."
                elif allowed is not None and c.name not in allowed:
                    out_s = (f"ERROR {c.name} is not available in stage {self.stage}. Available now: {sorted(allowed)}. "
                             f"Call set_stage first if the work belongs to another stage.")
                    if self.build and a274.on(self):
                        out_s += a274.refusal_hint(self, c.name)
                elif (self.build and not fresh and c.name in __import__("a22_impact").LIT_TOOLS and __import__("a22").a22_on(self)
                      and __import__("a22_impact").literature_saturated(self.ws)):
                    out_s = __import__("a22_impact").literature_saturated(self.ws)     # A22: literature depth by impact
                elif c.name == "finish" and self.build and (blockers := a274_finish_errors(self)):
                    out_s = "NOT FINISHED: " + json.dumps(blockers)
                    if guided:
                        out_s = completion_guidance(self, blockers)
                elif c.name == "finish" and self.full and not self.lean and not self.build and critic_rounds < 2:
                    critic_rounds += 1
                    res = sg.critique(self, critic_rounds)
                    major = [i for i in res["issues"] if i["severity"] == "major"]
                    if res["verdict"] == "pass" or not major:
                        summary = args.get("summary", "")
                        out_s = "ok (critic passed)"
                    else:
                        out_s = ("NOT FINISHED: an independent reviewer found major issues; fix report.md (and rerun tools if "
                                 "needed), then call finish again:\n" + json.dumps(major, ensure_ascii=False))
                elif c.name == "finish":
                    summary = args.get("summary", "")
                    out_s = "ok"
                elif c.name == "update_plan":
                    out_s = sg.update_plan(self, **args)
                else:
                    # A21: check_model may chain up to five timed steps, each with its own deadline inside
                    chain_x = 6 if (c.name == "check_model" and self.build and a21.a21_on(self)) else 1
                    try:
                        prefix = ("b_" if self.build and hasattr(self, "b_" + c.name) else
                                  "l_" if self.lean and hasattr(self, "l_" + c.name) else
                                  "f_" if self.full and hasattr(self, "f_" + c.name) else "t_")
                        sealed = seal_snapshot(self.ws, extra=("costs.csv",) if fresh else ()) if (
                            self.build and c.name in AGENT_WRITERS) else None
                        try:
                            out_s = run_with_deadline(lambda: getattr(self, prefix + c.name)(**args),
                                                      TOOL_TIMEOUT_S * chain_x if (self.build and c.name in TIMED_TOOLS) else None)
                        finally:
                            restored = seal_restore(self.ws, sealed) if sealed is not None else ''
                        out_s += restored
                    except ToolTimeout:
                        if c.name == "run_three_optima" and self.build and self.amendment >= "A27.6":
                            self._three_optima_timed_out = self._fingerprint()
                        out_s = (f"ERROR timeout: {c.name} exceeded {TOOL_TIMEOUT_S * chain_x} s while executing your model.py/atomic.py; "
                                 "make them faster (vectorise, cache solutions, fewer grid points or solver iterations) and call it again")
                    except Exception as e:  # noqa: BLE001
                        out_s = f"ERROR {type(e).__name__}: {str(e)[:500]}"
                        if self.build and feedback_on(self):
                            # A16: file, line, last frames, producer of a missing file/key, the tool's fixed hint
                            out_s += feedback.explain_exception(e, self.ws)
                            key = TOOL_HINTS.get(c.name)
                            if key:
                                out_s += chr(10) + "required format: " + json.dumps(feedback.CHECK_HINTS[key], ensure_ascii=False)
                if self.build and a21.a21_on(self):              # A21: compact output, full text in tool_outputs/
                    out_s = a21.compact(self, c.name, out_s, turn)
                dt = time.time() - t - (llm_route.waited_s() - w0)       # A16: without quota waits
                self.tool_time[c.name] = self.tool_time.get(c.name, 0) + dt
                if len(out_s) > MAX_OUT:
                    out_s = (a25.bounded_output(self.ws, c.name, turn, out_s, MAX_OUT) if fresh else
                             out_s[:MAX_OUT] + f"\n...[truncated {len(out_s) - MAX_OUT} chars]")
                items.append({"type": "function_call_output", "call_id": c.call_id, "output": out_s})
                short = {k: (v if len(str(v)) < 200 else str(v)[:200] + "...") for k, v in args.items()}
                self.log({"turn": turn, "tool": c.name, "args": short, "seconds": round(dt, 1), "output": out_s[:800]})
                if self.build and a18_on(self):
                    a18_state.after_tool(self, c.name)   # A18: run_state.json and feedback iterations
                if fresh and c.name == "finish" and summary is not None:
                    break
            if self.build and calls and __import__("a22").a22_on(self):     # A22: the impact map after every turn
                line = __import__("a22_impact").summary(self.ws)
                if fresh and line and line != last_impact:
                    items.append({"role": "user", "content": line})
                    last_impact = line
                elif not fresh and line and items and items[-1].get("type") == "function_call_output":
                    items[-1]["output"] = items[-1]["output"] + "\n" + line
            brief = getattr(self, "pending_brief", None)
            if brief:                              # A16/A17: common problems + library card, outside the tool-output cut
                items.append({"role": "user", "content": brief})
                self.pending_brief = None
            self.write_ledger()
            if summary is not None:
                if self.build and a19_on(self):
                    self.log({"turn": turn, "a19_close": a19.final_close(self)})
                break
            if self.build and a19_on(self) and getattr(self, "closeout", None):
                over = a19.closeout_over(self)
                if over:                           # A19: close-out limit reached; the run ends as it stands
                    self.log({"turn": turn, "a19_closeout_end": over, "a19_close": a19.final_close(self)})
                    a18_stop = True
                    break
            elif self.build and a19_on(self):
                reason = a18_state.stop_reason(self, usd_of)
                if not reason and a274.closeout_due(self, a19.CLOSEOUT_TURNS):
                    self._budget_closeout_tried = True     # A27.4: close-out from the turn budget
                    started = a19.start_closeout(self, f"{a274.turns_left(self)} of {self.max_turns} turns left",
                                                 budget=True)
                    self.log({"turn": turn, "a274_budget_closeout": started})
                    if not started["closeout"]:
                        items.append({"role": "user", "content": "All finish checks pass. Call finish."})
                    continue
                if reason:                         # A19: feedback stop, then a bounded close-out when review/report are open
                    self.stop_reason = reason
                    self.log({"turn": turn, "a18_stop": reason})
                    started = a19.start_closeout(self, reason)
                    self.log({"turn": turn, "a19_closeout": started})
                    if not started["closeout"]:
                        a18_stop = True
                        break
            elif self.build and a18_on(self):
                reason = a18_state.stop_reason(self, usd_of)
                if reason:                         # A18: feedback stop, then the deterministic tools, no model call
                    self.stop_reason = reason
                    self.log({"turn": turn, "a18_stop": reason})
                    self.log({"turn": turn, "a18_close": a18_state.close(self)})
                    a18_stop = True
                    break
        if self.build:
            self.finish_build()
        if not getattr(self, "stop_reason", None):
            self.stop_reason = ("agent called finish" if summary is not None else "budget limit" if budget_stop else "turn limit")
        status = "finished" if (summary is not None or a18_stop) else "budget limit" if budget_stop else "turn limit"
        if fresh and (a18_stop or (guided and summary is not None)) and (a19.finish_blockers(self) or a19.empty_fields(self.ws)):
            status = "close-out incomplete"
        self.write_ledger(status)
        if self.lean and getattr(self, "analysis", None):
            self.write_report(decision=summary or "")
        self.log({"end": summary})
        print(json.dumps(json.loads((self.ws / "ledger.json").read_text()), indent=1))


TOOL_TIMEOUT_S = 900   # amendment A3 (2026-11-13): fixed tools that execute the agent's code get a deadline
TIMED_TOOLS = {"idaes_check", "validate_module", "optimize_design", "check_model", "check_atomic", "run_analysis", "run_three_optima", "run_sensitivity", "assess_assumptions",
               "check_records", "submit_flowsheet"}


class ToolTimeout(Exception):
    pass


def holdout_needles(holdout):
    h = holdout or {}
    return [d.lower() for d in h.get("dois", [])] + [u.lower() for u in h.get("url_fragments", [])]


def _norm(text):
    """Lower case, '&' read as 'and', everything but letters and digits dropped: 'STORE&GO', 'Store & Go' and
    'storeandgo' all become 'storeandgo' (ch4_v34_t4/t5, 2026-11-15, reached the held-out report through 'STORE&GO')."""
    return re.sub(r"[^0-9a-z\u00c0-\u024f]+", "", (text or "").lower().replace("&", "and"))


def named_only(run):
    """A21 (user 2026-11-27): when the agent itself writes a held-out name or DOI into a tool argument or a message,
    nothing from the held-out source has reached it, so the call is refused unexecuted and the build goes on; the event is
    counted in holdout_named. Up to A20 this stopped the build as invalid: ch4_a21_d1 (query naming STORE&GO, turn 45)
    and pdh_a21_d1 (query naming the plant operator, turn 36) were lost this way, as were five earlier ch4 builds. A
    search whose results touch a held-out source is still withheld (A15), and a hosted search action still stops."""
    import a21
    if not hasattr(run, "holdout_named"):
        run.holdout_named = []
    return a21.a21_on(run)


def holdout_hit(holdout, text):
    """First held-out DOI, URL fragment or keyword set in text, else None; matched on the raw lower-case text and on the
    normalised text. Checked on web-search actions, agent messages and every tool-call argument, so a held-out DOI the
    agent writes into sources.csv stops the build at once (ch4_v34_t5 cited 10.1002/cite.202000187 and ran to the end).
    A build that reaches a held-out source is invalid under the preregistration, so it is stopped instead of spending the
    rest of its turns (nh3dec_b5 turn 62 opened the held-out TEA paper; nh3dec_b4 opened the held-out cracking-plant study)."""
    t = (text or "").lower()
    n = _norm(text)
    for needle in holdout_needles(holdout):
        if needle in t or (len(_norm(needle)) >= 6 and _norm(needle) in n):
            return needle
    for ks in (holdout or {}).get("keyword_sets", []):
        if ks and all(k.lower() in t or (len(_norm(k)) >= 4 and _norm(k) in n) for k in ks):
            return " + ".join(ks)
    return None


def drop_holdout(holdout, results):
    """Remove held-out works from literature-search results, so their titles and abstracts never reach the agent (V3.1
    showed them in search results and blocked only the download; every nh3dec build saw two held-out abstracts)."""
    needles = holdout_needles(holdout)
    return [r for r in results if not any(n in json.dumps(r, ensure_ascii=False).lower() for n in needles)]


# Outputs that only the fixed tools write (gate results). An agent edit through write_file/run_python is reverted, so a gate
# result cannot be forged (nh3dec_b6 turn 206, 2026-11-13: the agent wrote its own empty evidence_debt.json).
SEALED_OUTPUTS = ("registry.py", "interfaces.py", "workflow.py", "interface_check.json", "module_coverage.json", "workflow_events.jsonl", "design_opt.json", "model_check.json", "evidence_debt.json", "critique.json", "sensitivity.json", "analysis.json",
                  "atomic_check.json", "three_optima.json", "unitops.py", "physics_gate.py", "mkm_solver.py", "prices.json",
                  # A21: the harness-computed paper weights and the logged estimates/database values the source check
                  # trusts are written only by fixed tools
                  "paper_weights.json", "estimates.json",
                  # A22: the task card and the kinetics helper are fixed by the task / harness
                  "task_card.json", "kinetics_fit.py", "unitops_equipment.py")
AGENT_WRITERS = {"write_file", "run_python", "replace_function"}   # A17: replace_function writes files too


def seal_snapshot(ws, extra=()):
    names = set(SEALED_OUTPUTS).union(extra)
    names.update(str(p.relative_to(ws)) for pattern in ('workflow/*.json', 'modules/*.validation.json') for p in ws.glob(pattern))
    return {n: ((ws / n).read_bytes() if (ws / n).exists() else None) for n in names}


def seal_restore(ws, snap):
    changed = []
    extra = {str(p.relative_to(ws)) for pattern in ('workflow/*.json', 'modules/*.validation.json') for p in ws.glob(pattern)}-set(snap)
    snap = dict(snap, **{n:None for n in extra})
    for n, b in snap.items():
        p = ws / n
        now = p.read_bytes() if p.exists() else None
        if now != b:
            changed.append(n)
            if b is None:
                p.unlink()
            else:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b)
    if not changed:
        return ""
    return ("\n[reverted] " + ", ".join(changed) + " are written only by the fixed tools (check_model, assess_assumptions, "
            "resolve_debt, request_critique/respond_critique, run_sensitivity, run_analysis, check_atomic, run_three_optima); "
            "your change to them was undone. Call the tool instead.")


def completion_guidance(h, blockers):
    if not blockers:
        return "All finish checks pass. Call finish."
    steps = []
    if not a25.model_checkpoint(h):
        steps.append("pass check_model on current inputs before validating model nodes")
    if any(b in blockers for b in ("missing evidence_debt.json", "missing critique.json", "request_critique required")):
        steps.append("set_stage feedback; check_model there runs the analysis and debt chain; request_critique and answer open issues")
    if any(b.startswith("mandatory workflow node") for b in blockers):
        steps.append("compare workflow node validation_policy with artifacts, then revise_workflow for evidenced nodes in dependency order")
    return ("NOT FINISHED. " + ". ".join(steps) + "\nCurrent blockers: " + json.dumps(blockers[:14], ensure_ascii=False)
            + (f" (+{len(blockers)-14} more; recheck after fixes)" if len(blockers) > 14 else ""))


def a274_finish_errors(h):
    """finish_errors; from A27.4 the deterministic tools rerun first when only their outputs are out of date."""
    blockers = finish_errors(h)
    if blockers and a274.on(h):
        blockers, log = a274.finish_reruns(h, blockers, finish_errors)
        if log:
            h.log({"a274_finish_reruns": log, "remaining": blockers[:14]})
    return blockers


def finish_errors(h):
    """build_finish_errors that reports unreadable or malformed tool outputs as errors instead of ending the run
    (nh3dec_b6, 2026-11-13: KeyError on a hand-written evidence_debt.json ended the build at finish)."""
    try:
        return h.build_finish_errors()
    except Exception as e:  # noqa: BLE001
        return [f"tool outputs unreadable ({type(e).__name__}: {str(e)[:200]}); rerun the tools that write them"]


def run_tree(cmd, cwd, timeout, env=None):
    """subprocess.run with a timeout that ends the whole process tree. On Windows, killing only the direct child (bash)
    leaves the interpreter it started alive and holding the output pipe, so the call never returns (nh3dec_b6 turn 261,
    2026-11-13: 42 min past a 900 s limit). Returns (returncode, stdout, stderr); returncode None on timeout."""
    p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                         errors="replace", env=env)
    try:
        so, se = p.communicate(timeout=timeout)
        return p.returncode, so, se
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
        else:
            p.kill()
        try:
            p.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            pass
        return None, "", ""


def run_with_deadline(fn, seconds):
    """Run fn() in the main thread; after `seconds` interrupt it (KeyboardInterrupt at the next Python bytecode) and raise
    ToolTimeout. A hung tool would otherwise block the whole build (nh3dec_b1, 2026-11-13: 30 min at full CPU in one tool)."""
    if not seconds:
        return fn()
    import _thread
    import threading
    state = {"fired": False, "done": False}
    lock = threading.Lock()

    def fire():
        with lock:
            if not state["done"]:
                state["fired"] = True
                _thread.interrupt_main()
    timer = threading.Timer(seconds, fire)
    timer.daemon = True
    timer.start()
    try:
        return fn()
    except KeyboardInterrupt:
        if state["fired"]:
            raise ToolTimeout() from None
        raise
    finally:
        with lock:
            state["done"] = True
        timer.cancel()


_COMPACTED = set()
MAX_USD_PER_BUILD = 80.0   # A8 (2026-11-14) 60 USD; A16 (user 2026-11-23) 80 USD: hard per-build spend cap, list-price basis
TOOL_HINTS = {"plan_workflow": "workflow", "revise_workflow": "workflow", "record_decision": "decisions",
              "submit_flowsheet": "flowsheet", "check_atomic": "atomic"}   # A16: fixed format hint on a tool exception
BUDGET_WARN = 0.85         # at 85 % of the cap the agent is told to write the report and finish
# A9 (2026-11-14): observation masking with batched eviction. Only the last KEEP_FULL_TURNS tool outputs stay in full (SWE-agent
# keeps the last 5 observations; Lindenbauer et al. 2025, "The Complexity Trap", arXiv 2508.21433: masking old observations
# halves cost at equal solve rate). Older outputs are masked in batches of MASK_BATCH, so the resent prefix is unchanged
# between batches and the provider's prompt cache can be reused (per-turn eviction rewrites the prefix every call).
# History: A2 kept 60 tool calls, A8 30.
KEEP_FULL_TURNS = 10
MASK_BATCH = 20


def compact_history(items, keep_last=KEEP_FULL_TURNS, batch=MASK_BATCH, compacted=None):
    """Generic context compaction for long build runs (history is resent every turn with store=False): tool outputs and long
    tool arguments (file contents, code) older than the last `keep_last` tool calls are cut to a short head, in batches of
    `batch` calls. The agent's own messages and the call names stay; the full text stays in the workspace files and
    trace.jsonl, and the agent can re-read any file."""
    outs = [i for i, it in enumerate(items) if isinstance(it, dict) and it.get("type") == "function_call_output"]
    compacted = _COMPACTED if compacted is None else compacted
    n_mask = ((len(outs) - keep_last) // batch) * batch if len(outs) > keep_last else 0
    if not n_mask:
        return
    limit = outs[n_mask - 1]
    old = [i for i in range(limit + 1) if isinstance(items[i], dict) and items[i].get("type") in ("function_call_output", "function_call")]
    for i in old:
        it = items[i]
        if id(it) in compacted:
            continue
        if it["type"] == "function_call_output" and len(it.get("output", "")) > 400:
            it["output"] = it["output"][:300] + " ...[older output masked; re-run the tool or read the file]"
        elif it["type"] == "function_call" and len(it.get("arguments", "")) > 1500:
            try:
                a = json.loads(it["arguments"])
                for k, v in list(a.items()):
                    if isinstance(v, str) and len(v) > 400:
                        a[k] = v[:300] + " ...[compacted]"
                it["arguments"] = json.dumps(a, ensure_ascii=False)
            except (ValueError, AttributeError):
                pass
        compacted.add(id(it))   # tracked outside the item: unknown keys would be rejected by the API


OUTAGE_EXIT = 75                 # EX_TEMPFAIL: the build was stopped from outside, not by its own result
OPEN_STATUSES = (None, "running", "starting")


def close_after_exception(run, exc):
    """A35.3: every build that started ends with a terminal ledger (A35.2 lost 8 of 9 slots as 'process ended without
    terminal ledger'). An upstream outage longer than llm_route.OUTAGE_MAX_S, or no route at all, becomes
    'interrupted: upstream outage' with exit code 75, which the campaign driver keeps as an external interruption;
    a manual stop becomes 'interrupted: stopped'; any other crash 'error: <type>'. Returns the exit code to use when the
    caller should exit instead of re-raising."""
    if isinstance(exc, SystemExit) and exc.code in (0, None):
        return None
    outage = isinstance(exc, llm_route.UpstreamOutage) or (isinstance(exc, SystemExit) and "no route serves" in str(exc.code))
    status = ("interrupted: upstream outage" if outage else "interrupted: stopped" if isinstance(exc, KeyboardInterrupt)
              else f"error: {type(exc).__name__}")
    if outage or run is None:
        import traceback
        traceback.print_exception(exc)
        print(f"{status} ({exc})", flush=True)
    if run is not None:
        try:
            p = run.ws / "ledger.json"
            if (json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}).get("status") in OPEN_STATUSES:
                run.stop_reason = status.partition(": ")[2] if outage else f"harness {status}"
                run.log({"terminated": status, "detail": f"{type(exc).__name__}: {str(exc)[:500]}"})
                run.write_ledger(status)
        except Exception as e:  # noqa: BLE001 - the original exception is what matters
            print(f"terminal ledger not written: {type(e).__name__}: {e}", flush=True)
    return OUTAGE_EXIT if outage else None


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("reaction")
    ap.add_argument("--model", default="gpt-5.6-sol")
    ap.add_argument("--max-turns", type=int, default=90)
    ap.add_argument("--max-usd", type=float, default=None,
                    help=f"stop the run when its spend (gpt-5.5 list-price equivalent) reaches this; build default {MAX_USD_PER_BUILD}")
    ap.add_argument("--db", default=None, help="pdh | ch4: masked literature database instead of downloading papers")
    ap.add_argument("--budget-frac", type=float, default=0.3)
    ap.add_argument("--full", action="store_true", help="complete autonomous run from the reaction name")
    ap.add_argument("--n-target", type=int, default=12)
    ap.add_argument("--n-max", type=int, default=20)
    ap.add_argument("--extract-model", default="gpt-5.6-sol")
    ap.add_argument("--lean", default=None, help="pdh|ch4|nh3dec|rwgs|etoh: lean autonomous run with the fixed plant model")
    ap.add_argument("--build", default=None, help="pdh|ch4|nh3|meoh: the agent builds the plant model itself (workspace D:/agent_runs)")
    ap.add_argument("--reuse-extraction", action="store_true", help="opt in to V3.4 PDF/prompt/model extraction cache")
    ap.add_argument("--atomic", action="store_true", help="with --build: literature-built atomic model and three optima")
    ap.add_argument("--atomic-report-only", action="store_true",
                    help="with --atomic: the atomic layer is built and reported but does not block finish (A36.1)")
    a = ap.parse_args()
    if a.atomic and not a.build:
        ap.error("--atomic requires --build")
    try:
        run = Run(a.name, a.reaction, a.model, a.max_turns, a.db, a.budget_frac, a.full, a.n_target, a.n_max,
                  a.extract_model, a.lean, a.build, a.atomic, a.max_usd, a.reuse_extraction)
    except BaseException as exc:            # nothing ran yet; the campaign driver reads the printed cause
        sys.exit(close_after_exception(None, exc) or 1)
    run.atomic_report_only = bool(a.atomic_report_only and a.atomic)
    try:
        run.run()
    except BaseException as exc:
        code = close_after_exception(run, exc)
        if code == OUTAGE_EXIT:
            sys.exit(code)
        raise
