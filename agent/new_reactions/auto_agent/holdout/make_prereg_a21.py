"""Amendments A20 and A21 (users 2026-11-26/27) and the freeze of the three-reaction blind test on A21.

A20 (fixed review; on for builds stamped amendment >= "A20"): program checks P1-P6 (units, balances, ranges, extracted
values against the parsed text), a fixed critic checklist instead of free review, and issue grades by cost impact (only
issues that move the reference cost block convergence). Details: docs/A20_FIXED_REVIEW_PLAN.md.

A21 (deterministic first; on for builds stamped amendment >= "A21"): literature source weights computed by the program
(journal resolved per DOI through OpenAlex, citations, year); literature stages search -> screening -> download_ocr ->
extraction set by the harness; extract_papers runs the OCR first; check_model chains run_analysis, run_sensitivity,
assess_assumptions (check_atomic, run_three_optima) once it passes on new inputs, and returns its last result for
unchanged inputs; knowledge cache for property lookups and correlation estimates; compact tool outputs (full output in
tool_outputs/); open DFT database (Alexandria) for the atomic layer; a call whose arguments name a held-out source is
refused unexecuted and logged (ledger.holdout_named) instead of stopping the run; extraction text trimmed of references,
acknowledgements and other non-data sections (md_trim-1, 0 of 11,143 printed values lost on 62 development papers);
cross-run extraction cache (D:/agent_runs/_extraction_cache, keyed by PDF bytes, extraction prompt, schema, text sent,
image hashes and extraction model: extraction-model output only, no agent output); verified engineering database ed-1
(query_knowledge: 43 entries, CEPCI 2000-2024, Turton vessel and compressor correlations, scale exponents, Lang factor,
operating hours, ECB exchange rate, cooling-water temperatures; every entry checked against its cited source text;
seeded from the development builds and the published analyses of the Catalyst-Essay paper, no blind-reaction content);
lookup_price matches element symbols by case (CO is not cobalt) and gives no substring guess; physics gate cooling check
uses the unit's own ambient and approach temperature; NIST thermo fits extrapolate down to 250 K; the reaction-heat
failure states the 0.9 x reaction-heat rule. No gate threshold, price, held-out list, target, tolerance or scoring
change; 80 USD cap; 15 USD feedback stop. Details: docs/A21_DETERMINISTIC_FIRST.md.

Validated on the development set before the freeze (ch4 and pdh; A20 builds ch4_a20_d1, pdh_a20_d1 against the A19
builds, D:/论文-AI4S/work/monitor_a20_dev/compare.md; A21 builds ch4_a21_d2, pdh_a21_d2 against the A20 builds,
D:/论文-AI4S/work/monitor_a21_dev/compare.md; ch4_a21_d1 and pdh_a21_d1 were void because the agent wrote a held-out
source name into a search query, which A21 now refuses). The freeze refuses unless every A20/A21 development build
listed finished with model_check passed.

Blind round on A21 (PREREG_A21_BLIND3.json): NH3 decomposition, NH3 synthesis, methanol synthesis, 3 independent runs
each, every run reported including failures (advisor 2026-11-21); reaction by reaction, one run at a time (user
2026-11-23); 80 USD cap, own API-YES GPT-personal quota, then GPT-PRO; runs ended by quota or any other external
condition are interruptions, repeated under the next suffix (rule of PREREG_A17_BLIND3_A2, user 2026-11-24). The A19
round (PREREG_A19_BLIND3*.json; nh3dec_a19_r1 stopped by the user) is superseded; its runs stay as history.
"""
import csv
import hashlib
import json
import subprocess
from datetime import datetime
from pathlib import Path

H = Path(__file__).resolve().parent
A = H.parent
RUNS = Path(r"D:\agent_runs")
DEV = [Path(r"D:\论文-AI4S\work\monitor_a20_dev\compare.md"), Path(r"D:\论文-AI4S\work\monitor_a21_dev\compare.md")]
NEW = ['a20.py', 'a21.py', 'md_trim.py', 'engineering_db.py', 'engineering_db.json', 'engineering_db_seed.py',
       'engineering_db_seed.json', 'engineering_db_verify.py', 'dft_db.py', 'paper_library.py', 'correlations.py',
       'docs/A20_FIXED_REVIEW_PLAN.md', 'docs/A21_DETERMINISTIC_FIRST.md', 'tests_v3/validate_a20.py',
       'tests_v3/validate_a21.py', 'tests_v3/validate_cooling_window.py', 'tests_v3/validate_holdout_named.py',
       'tests_v3/validate_price_lookup.py', 'tests_v3/run_v36_acceptance.py', 'holdout/make_prereg_a21.py']
DEV_RUNS = {"ch4": ("ch4_a20_d1", "ch4_a21_d2"), "pdh": ("pdh_a20_d1", "pdh_a21_d2")}


def jread(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def latest(base):
    """Last attempt of a development run (suffixes after external interruptions)."""
    names = [base + s for s in ("", "b", "c", "d", "e") if (RUNS / (base + s)).exists()]
    return names[-1] if names else base


def dev_summary():
    out = {}
    for rx, pair in DEV_RUNS.items():
        for base in pair:
            name = latest(base)
            led, mc = jread(RUNS / name / "ledger.json"), jread(RUNS / name / "model_check.json")
            fin = fusd = 0.0
            try:
                for r in csv.DictReader(open(RUNS / name / "stage_ledger.csv", encoding="utf-8")):
                    if r["stage"] == "feedback":
                        fin += sum(float(r.get(k) or 0) for k in ("agent_in", "critic_in", "search_in"))
                        fusd += float(r.get("usd_gpt55") or 0)
            except OSError:
                pass
            out[name] = dict(status=led.get("status"), stop_reason=led.get("stop_reason"),
                             usd=led.get("usd_equivalent_at_gpt55_list_price"), feedback_input_tokens=int(fin),
                             feedback_usd=round(fusd, 2), model_check_passed=mc.get("passed"))
    return out


dev = dev_summary()
bad = [n for n, d in dev.items() if ("_a20_" in n or "_a21_" in n) and not (d["status"] == "finished" and d["model_check_passed"])]
if bad:
    raise SystemExit("A20/A21 development builds not finished with model_check passed: " + ", ".join(bad))
previous = json.loads((H / 'PREREG_V31_A19.json').read_text(encoding='utf-8'))
files = list(dict.fromkeys(list(previous['frozen_sha256']) + NEW))
blind = json.loads((H / 'PREREG_A19_BLIND3.json').read_text(encoding='utf-8'))
tracked = subprocess.run(['git', 'ls-files'], cwd=A, capture_output=True, text=True, check=True).stdout.split('\n')
EXCLUDE = ('evaluation/', 'runs/', 'reveal/', 'docs/figures/', '__pycache__', 'holdout/PREREG_A21_BLIND3', 'holdout/PREREG_V31_A21',
           'holdout/PREREG_A19_BLIND3', 'holdout/PREREG_A18_BLIND3', 'holdout/PREREG_A17_BLIND3')
blind_files = sorted(set(f for f in tracked if f and not f.startswith(EXCLUDE)) | set(NEW)
                     | {'../chain.py', '../normalize.py', '../../extraction/llm_route.py'})
dirty = subprocess.run(['git', 'status', '--porcelain', '--', *blind_files], cwd=A, capture_output=True, text=True).stdout.strip()
if dirty:
    raise SystemExit('commit the A21 files first:\n' + dirty)
head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=A, capture_output=True, text=True, check=True).stdout.strip()
sha = lambda fs: {f: hashlib.sha256((A / f).read_bytes()).hexdigest() for f in fs}
now = datetime.now().isoformat(timespec='seconds')

def tree_state(d, pattern="*"):
    """Count and combined hash of the file names in a shared store (state at the freeze)."""
    names = sorted(x.name for x in Path(d).glob(pattern)) if Path(d).exists() else []
    return dict(path=str(d), files=len(names), names_sha256=hashlib.sha256("\n".join(names).encode()).hexdigest())


edb = json.loads((A / 'engineering_db.json').read_text(encoding='utf-8'))
engineering_db = dict(file='engineering_db.json', version=edb.get('version'), entries=len(edb.get('entries', [])),
                      sha256=hashlib.sha256((A / 'engineering_db.json').read_bytes()).hexdigest())
shared = dict(extraction_cache=tree_state(RUNS / '_extraction_cache', '*.json'),
              paper_library_pdf=tree_state(RUNS / '_paper_library' / 'pdf', '*.pdf'),
              user_downloads=tree_state(Path(r'D:\论文-AI4S\literature\pdf'), '*.pdf'))

amend = dict(id='V3.1-A21', written=now, amends='PREREG_V31_A19.json', build_mode_version='V3.6-hybrid-workflow',
             build_amendment='A21', includes=['A20', 'A21'], unit_library='UO-2.0', usd_cap_per_build=80.0,
             change=__doc__.strip(), engineering_db=engineering_db,
             development_check=dict(runs=dev, void=['ch4_a21_d1', 'pdh_a21_d1 (held-out source name written into a query)'],
                                    comparison=[str(p) for p in DEV],
                                    comparison_text=[p.read_text(encoding="utf-8") if p.exists() else None for p in DEV]),
             git_commit=head, frozen_sha256=sha(files))
(H / 'PREREG_V31_A21.json').write_text(json.dumps(amend, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')

runs = []
for rxn, t in blind['tasks'].items():          # reaction by reaction (user 2026-11-23)
    for trial in (1, 2, 3):
        name = f'{rxn}_a21_r{trial}'
        runs.append(dict(run=name, reaction_key=rxn, trial=trial,
                         command=['runner.py', name, t['reaction'], '--build', rxn, *t['flags'], '--max-turns', '300', '--max-usd', '80']))
indep = [x for x in blind['independence']]
indep[0] = ('separate workspace D:/agent_runs/<run> per run; fresh agent context; no agent output of another run is given to '
            'the agent; shared stores hold only inputs and extraction-model output keyed by its exact inputs: the paper library '
            '(PDF bytes, Docling parses, A15), the user download folder and the A21 extraction cache (records of a paper are '
            'reused when the PDF bytes, prompt, schema, text sent, images and model are identical), so trials of one reaction '
            'share the extraction of a paper they both select')
doc = dict(blind, id='A21-BLIND3', written=now, extends='PREREG_V31_A21.json',
           supersedes='PREREG_A19_BLIND3.json (A19 round; nh3dec_a19_r1 stopped by the user, PREREG_A19_BLIND3_A1)',
           harness=dict(build_mode_version='V3.6-hybrid-workflow', amendment='A21', unit_library='UO-2.0', git_commit=head,
                        engineering_db=engineering_db,
                        private_repo='stloendays/Catalyst-Modeling-Harness', private_tag='v3.6-a21-blind3'),
           agent=dict(blind['agent'], usd_cap_per_run=80.0,
                      extraction_cache='on (A21): D:/agent_runs/_extraction_cache, extraction-model output keyed by its exact '
                                       'inputs; trimmed text (md_trim-1)',
                      route_policy=r'D:\agent_runs\_route_policy_blind3.json (own API-YES GPT-personal, then GPT-PRO; users 2026-11-22, 2026-11-25, 2026-11-26)',
                      holdout='A21: a call naming a held-out source is refused unexecuted and logged in ledger.holdout_named; '
                              'search results touching a held-out source are withheld (A15)'),
           shared_stores_at_freeze=shared, independence=indep, runs=runs,
           interruptions='a run ended by quota or any other external condition (usage limits, gateway or provider, network, '
                         'machine sleep/shutdown/crash/logoff, memory or disk) is an interruption, repeated under the next '
                         'suffix, both reported (rule of PREREG_A17_BLIND3_A2, user 2026-11-24); listed in '
                         'PREREG_A21_BLIND3_A<n>.json',
           schedule='reaction by reaction, one run at a time (launcher --parallel 1; user 2026-11-23)',
           history='superseded rounds: V3.6-A15, A16, A17 (nh3dec_a17_r1 interrupted, nh3dec_a17_r2 finished 71.49 USD), A18 '
                   '(nh3dec_a18_r1 finished, 57.66 USD; nh3dec_a18_r2 stopped by the user) and A19 (nh3dec_a19_r1 stopped by the '
                   'user in extraction, 9.29 USD); their runs stay as history',
           context='A20 and A21 were decided from development-set behaviour (review coverage and cost, repeated extraction and web '
                   'search, the held-out name in a query, a wrong price lookup, cooling and thermo dead ends) and from user '
                   'requests (fixed review strategy, deterministic first, source weights, engineering database, Markdown '
                   'trimming); the engineering database holds development-set and published Catalyst-Essay values only; no model '
                   'content of a blind run enters prompts or tools; validated on the development set (user 2026-11-27: start the '
                   'blind round once the methanation comparison is fine).',
           frozen_sha256=sha(blind_files))
(H / 'PREREG_A21_BLIND3.json').write_text(json.dumps(doc, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
print(f'written PREREG_V31_A21.json ({len(files)} files) and PREREG_A21_BLIND3.json ({len(blind_files)} files, {len(runs)} runs); '
      f'commit {head[:8]}; engineering_db {engineering_db["version"]} {engineering_db["entries"]} entries; shared {shared}')
