"""Amendment A23 (user 2026-11-28) and the freeze of the three-reaction blind test on A23.

A23 (harness equipment list, independent accounting, systematic error handling; on for builds stamped amendment >=
"A23"), decided from the harness defects of the A22 ammonia-decomposition round (nh3dec_a22_r1b, r2, r3; details and
replay: docs/A23_ACCOUNTING.md):
- equipment identified by the harness from the unit fields, the physics reactor, heat and feed-pressure closures and an
  audit of the unit operations the model computes, not from the agent's type labels (an electric heater typed "other"
  was priced at zero in two builds); missing equipment is priced and fails check_model;
- capital, energy (one primary basis), balances and the cost total written by the harness (builds wrote capex 0 and
  electricity on different bases; the evaluation read those fields);
- isolated model loads with fresh library copies; replacing a library function fails check_model (one build's patch of
  unitops.pump broke the next build in the evaluation);
- impact-map steps inside the valid range with domain limits reported (the A22 UNSTABLE flags were steps outside the
  range, e.g. a recovery of 1.045);
- an evaluation records a failing build and evaluates the others.
Prompts, gate thresholds, prices, holdout targets, tolerances and the spend basis are unchanged from A22.

Validated before the freeze: tests_v3/validate_a23.py, V3.6 acceptance (24 checks), replay on the A22 workspaces, and
one development build each of methanation and PDH on A23 (ch4_a23_d1, pdh_a23_d1; D:/论文-AI4S/work/monitor_a23_dev/
compare.md). The freeze refuses unless both finished with model_check passed.

Blind round on A23 (PREREG_A23_BLIND3.json): NH3 decomposition, NH3 synthesis, methanol synthesis, 3 independent runs
each, every run reported including failures; reaction by reaction, one run at a time; the next reaction starts after the
user has seen the previous reaction's result. NH3 decomposition is the reaction whose A22 builds exposed the defects A23
fixes: its A23 runs test the fixes on that reaction (the harness was changed with knowledge of its A22 builds, not of any
target value); NH3 synthesis and methanol have not been run on A22 or A23. The A22 round (nh3dec_a22_r1 interrupted, r1b,
r2, r3 finished; nh3 and meoh not run) stays as history.
"""
import hashlib
import json
import subprocess
from datetime import datetime
from pathlib import Path

H = Path(__file__).resolve().parent
A = H.parent
RUNS = Path(r"D:\agent_runs")
DEV = [Path(r"D:\论文-AI4S\work\monitor_a23_dev\compare.md")]
NEW = ['a23.py', 'equipment_auto.py', 'model_isolation.py', 'docs/A23_ACCOUNTING.md', 'tests_v3/validate_a23.py',
       'holdout/make_prereg_a23.py']
DEV_RUNS = {"ch4": ("ch4_a23_d1",), "pdh": ("pdh_a23_d1",)}
CAP_USD, FEEDBACK_USD = 40.0, 7.5


def jread(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def latest(base):
    names = [base + s for s in ("", "b", "c", "d", "e") if (RUNS / (base + s)).exists()]
    return names[-1] if names else base


def dev_summary():
    import sys
    sys.path.insert(0, str(A))
    import cost_model
    out = {}
    for rx, names in DEV_RUNS.items():
        for base in names:
            name = latest(base)
            led, mc = jread(RUNS / name / "ledger.json"), jread(RUNS / name / "model_check.json")
            acc = jread(RUNS / name / "accounting.json")
            out[name] = dict(status=led.get("status"), stop_reason=led.get("stop_reason"),
                             usd_list_cached=round(cost_model.usd(led.get("tokens") or {}), 2),
                             model_check_passed=mc.get("passed"),
                             capex_usd_per_t_y=acc.get("capex_usd_per_t_y"), equipment_items=len(acc.get("equipment") or []))
    return out


dev = dev_summary()
bad = [n for n, d in dev.items() if not (d["status"] == "finished" and d["model_check_passed"])]
if bad:
    raise SystemExit("A23 development builds not finished with model_check passed: " + ", ".join(bad))
previous = json.loads((H / 'PREREG_V31_A22.json').read_text(encoding='utf-8'))
files = list(dict.fromkeys(list(previous['frozen_sha256']) + NEW))
blind = json.loads((H / 'PREREG_A22_BLIND3.json').read_text(encoding='utf-8'))
tracked = subprocess.run(['git', 'ls-files'], cwd=A, capture_output=True, text=True, check=True).stdout.split('\n')
EXCLUDE = ('evaluation/', 'runs/', 'reveal/', 'docs/figures/', '__pycache__', 'holdout/PREREG_A23_BLIND3', 'holdout/PREREG_V31_A23',
           'holdout/PREREG_A22_BLIND3', 'holdout/PREREG_V31_A22', 'holdout/PREREG_A21_BLIND3', 'holdout/PREREG_A19_BLIND3',
           'holdout/PREREG_A18_BLIND3', 'holdout/PREREG_A17_BLIND3')
blind_files = sorted(set(f for f in tracked if f and not f.startswith(EXCLUDE)) | set(NEW)
                     | {'../chain.py', '../normalize.py', '../../extraction/llm_route.py'})
dirty = subprocess.run(['git', 'status', '--porcelain', '--', *blind_files], cwd=A, capture_output=True, text=True).stdout.strip()
if dirty:
    raise SystemExit('commit the A23 files first:\n' + dirty)
head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=A, capture_output=True, text=True, check=True).stdout.strip()
sha = lambda fs: {f: hashlib.sha256((A / f).read_bytes()).hexdigest() for f in fs}   # noqa: E731
now = datetime.now().isoformat(timespec='seconds')


def tree_state(d, pattern="*"):
    names = sorted(x.name for x in Path(d).glob(pattern)) if Path(d).exists() else []
    return dict(path=str(d), files=len(names), names_sha256=hashlib.sha256("\n".join(names).encode()).hexdigest())


edb = json.loads((A / 'engineering_db.json').read_text(encoding='utf-8'))
engineering_db = dict(file='engineering_db.json', version=edb.get('version'), entries=len(edb.get('entries', [])),
                      sha256=hashlib.sha256((A / 'engineering_db.json').read_bytes()).hexdigest())
shared = dict(extraction_cache=tree_state(RUNS / '_extraction_cache', '*.json'),
              paper_library_pdf=tree_state(RUNS / '_paper_library' / 'pdf', '*.pdf'),
              literature_pools=tree_state(RUNS / '_paper_library' / 'pools', '*.json'),
              user_downloads=tree_state(Path(r'D:\论文-AI4S\literature\pdf'), '*.pdf'))
pools_blind = [p for p in ('nh3dec', 'nh3', 'meoh') if (RUNS / '_paper_library' / 'pools' / f'{p}.json').exists()]
if pools_blind:
    raise SystemExit('literature pools of the blind reactions must start empty (archive the A22 pool first): ' + ', '.join(pools_blind))

amend = dict(id='V3.1-A23', written=now, amends='PREREG_V31_A22.json', build_mode_version='V3.6-hybrid-workflow',
             build_amendment='A23', includes=['A20', 'A21', 'A22', 'A23'], unit_library='UO-2.0', usd_cap_per_build=CAP_USD,
             usd_basis=previous.get('usd_basis'), feedback_stop_usd=FEEDBACK_USD, change=__doc__.strip(),
             engineering_db=engineering_db,
             development_check=dict(runs=dev, comparison=[str(p) for p in DEV],
                                    comparison_text=[p.read_text(encoding="utf-8") if p.exists() else None for p in DEV]),
             git_commit=head, frozen_sha256=sha(files))
(H / 'PREREG_V31_A23.json').write_text(json.dumps(amend, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')

runs = []
for rxn, t in blind['tasks'].items():          # reaction by reaction
    for trial in (1, 2, 3):
        name = f'{rxn}_a23_r{trial}'
        runs.append(dict(run=name, reaction_key=rxn, trial=trial,
                         command=['runner.py', name, t['reaction'], '--build', rxn, *t['flags'], '--max-turns', '300',
                                  '--max-usd', str(int(CAP_USD))]))
doc = dict(blind, id='A23-BLIND3', written=now, extends='PREREG_V31_A23.json',
           supersedes='PREREG_A22_BLIND3.json (A22 round: nh3dec_a22_r1 interrupted, r1b, r2, r3 finished; nh3 and meoh not run)',
           harness=dict(build_mode_version='V3.6-hybrid-workflow', amendment='A23', unit_library='UO-2.0', git_commit=head,
                        engineering_db=engineering_db,
                        private_repo='stloendays/Catalyst-Modeling-Harness', private_tag='v3.6-a23-blind3'),
           agent=dict(blind['agent'], usd_cap_per_run=CAP_USD, feedback_stop_usd=FEEDBACK_USD,
                      literature_pool='on (A22): D:/agent_runs/_paper_library/pools/<reaction>.json, empty at the freeze '
                                      '(the A22 nh3dec pool archived under pools/_archive)'),
           shared_stores_at_freeze=shared, runs=runs,
           interruptions='a run ended by quota or any other external condition is an interruption, repeated under the next '
                         'suffix, both reported; listed in PREREG_A23_BLIND3_A<n>.json',
           schedule='reaction by reaction, one run at a time; the next reaction starts after the user has seen the result of '
                    'the previous one (launcher --only <reaction>)',
           history='superseded rounds: V3.6-A15 to A22; their runs stay as history',
           context='A23 was decided from the harness defects of the A22 ammonia-decomposition builds (equipment priced by type '
                   'label, balance fields written by each build, a library patch crossing builds in the evaluation, '
                   'impact steps outside the valid range, evaluation stopped by one build) and the user request of '
                   '2026-11-28; no target value and no model content of a blind run enters prompts or tools. The NH3 '
                   'decomposition runs of this round repeat the reaction whose A22 builds exposed these defects.',
           frozen_sha256=sha(blind_files))
(H / 'PREREG_A23_BLIND3.json').write_text(json.dumps(doc, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
print(f'written PREREG_V31_A23.json ({len(files)} files) and PREREG_A23_BLIND3.json ({len(blind_files)} files, {len(runs)} runs); '
      f'commit {head[:8]}; dev {json.dumps(dev)}')
