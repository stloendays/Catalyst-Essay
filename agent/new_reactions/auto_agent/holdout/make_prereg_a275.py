"""Amendment A27.5 (user 2026-12-03) and the freeze of the three-reaction blind test on it.

Since the A23 freeze: A24 engineering closure, A25 durable checkpoints and chained check_model, A26 physical routing
(feed pressure, fuel material, reactor heat), A27 decision evidence, reconciled cost accounts and independent solver
coverage (A27.1-A27.3, Codex, branch codex/a27-independent-solver), and A27.4/A27.5 (Claude, branch
claude/a27.4-closeout-hints, from the A27.2/A27.3 PDH development builds):
- open evidence-debt items say how they are answered (client-basis values and items under a 10 % cost swing:
  resolve_debts kept_as_uncertainty); the check_model chain gives the whole close-out order and the turns left;
- stage refusals and empty knowledge-base results name only tools of the current stage;
- the A19 close-out also starts when 12 turns remain;
- finish reruns the deterministic tools itself when its only blockers are out-of-date outputs;
- the reactor-heat routing error names the source it received and the allowed forms;
- workflow.json holds the current workflow revision;
- draw_bfd: the harness draws the block flow diagram of the build's flowsheet (bfd.py), shown in report.md.
Prompts outside these items, gate thresholds, prices, holdout targets, tolerances and the spend basis are unchanged.

Validated before the freeze: tests_v3/validate_a27p4.py, V3.6 acceptance (31 checks), and one development build each of
PDH and methanation on A27.5 (pdh_a275_d1, ch4_a275_d1; D:/论文-AI4S/work/monitor_a275_dev/compare.md). The freeze
refuses unless both finished with model_check passed.

Blind round on A27.5 (PREREG_A275_BLIND3.json): NH3 decomposition, NH3 synthesis, methanol synthesis, 3 independent runs
each, every run reported including failures; reaction by reaction, one run at a time; NH3 decomposition is released
first and the next reaction starts after the user has seen the previous reaction's result. The A23 round
(nh3dec_a23_r1-r3 finished; nh3 and meoh not run) stays as history.
"""
import hashlib
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

H = Path(__file__).resolve().parent
A = H.parent
RUNS = Path(r"D:\agent_runs")
DEV = [Path(r"D:\论文-AI4S\work\monitor_a275_dev\compare.md")]
DEV_RUNS = {"pdh": ("pdh_a275_d1",), "ch4": ("ch4_a275_d1",)}
CAP_USD, FEEDBACK_USD = 40.0, 7.5


def jread(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def latest(base):
    names = [base + s for s in ("", "b", "c", "d", "e") if (RUNS / (base + s)).exists()]
    return names[-1] if names else base


sys.path.insert(0, str(A))
import cost_model            # noqa: E402
import development_gate      # noqa: E402

digest = development_gate.harness_digest()
dev = {}
for rx, names in DEV_RUNS.items():
    for base in names:
        name = latest(base)
        led, mc = jread(RUNS / name / "ledger.json"), jread(RUNS / name / "model_check.json")
        stamp, acc = jread(RUNS / name / "build_version.json"), jread(RUNS / name / "accounting.json")
        dev[name] = dict(status=led.get("status"), stop_reason=led.get("stop_reason"),
                         usd_list_cached=round(cost_model.usd(led.get("tokens") or {}), 2),
                         turns=(led.get("tokens") or {}).get("agent_calls"), model_check_passed=mc.get("passed"),
                         amendment=stamp.get("amendment"), harness_sha256=stamp.get("harness_sha256"),
                         prospective=stamp.get("prospective"), capex_usd_per_t_y=acc.get("capex_usd_per_t_y"))
bad = [n for n, d in dev.items() if not (d["status"] == "finished" and d["model_check_passed"]
                                         and d["amendment"] == development_gate.VERSION and d["harness_sha256"] == digest)]
if bad:
    raise SystemExit(f"{development_gate.VERSION} development builds not finished with model_check passed on this "
                     "harness: " + ", ".join(bad))
previous = json.loads((H / 'PREREG_V31_A23.json').read_text(encoding='utf-8'))
blind = json.loads((H / 'PREREG_A23_BLIND3.json').read_text(encoding='utf-8'))
tracked = subprocess.run(['git', 'ls-files'], cwd=A, capture_output=True, text=True, check=True).stdout.split('\n')
top_level = [f for f in tracked if f and '/' not in f and f.endswith(('.py', '.json'))]
NEW = sorted(set(top_level) | {f for f in tracked if f.startswith(('figstyle/', 'task_cards/', 'idaes_runner/'))}
             | {'tests_v3/validate_a27p4.py', 'holdout/make_prereg_a275.py'})
files = list(dict.fromkeys(list(previous['frozen_sha256']) + NEW))
files = [f for f in files if (A / f).exists()]
EXCLUDE = ('evaluation/', 'runs/', 'reveal/', 'docs/figures/', '__pycache__', 'holdout/PREREG')
blind_files = sorted(set(f for f in tracked if f and not f.startswith(EXCLUDE)) | set(NEW)
                     | {'../chain.py', '../normalize.py', '../../extraction/llm_route.py'})
dirty = subprocess.run(['git', 'status', '--porcelain', '--', *blind_files], cwd=A, capture_output=True, text=True).stdout.strip()
if dirty:
    raise SystemExit('commit the A27.5 files first:\n' + dirty)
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
    raise SystemExit('literature pools of the blind reactions must start empty (archive the A23 pool first): '
                     + ', '.join(pools_blind))

amend = dict(id='V3.1-A27.5', written=now, amends='PREREG_V31_A23.json', build_mode_version='V3.6-hybrid-workflow',
             build_amendment=development_gate.VERSION, includes=['A20', 'A21', 'A22', 'A23', 'A24', 'A25', 'A26', 'A27',
                                                                'A27.4', 'A27.5'],
             unit_library='UO-2.0', usd_cap_per_build=CAP_USD, usd_basis=previous.get('usd_basis'),
             feedback_stop_usd=FEEDBACK_USD, change=__doc__.strip(), engineering_db=engineering_db,
             harness_sha256=digest,
             development_check=dict(runs=dev, comparison=[str(p) for p in DEV],
                                    comparison_text=[p.read_text(encoding="utf-8") if p.exists() else None for p in DEV]),
             git_commit=head, frozen_sha256=sha(files))
(H / 'PREREG_V31_A275.json').write_text(json.dumps(amend, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')

runs = []
for rxn, t in blind['tasks'].items():          # reaction by reaction
    for trial in (1, 2, 3):
        name = f'{rxn}_a275_r{trial}'
        runs.append(dict(run=name, reaction_key=rxn, trial=trial,
                         command=['runner.py', name, t['reaction'], '--build', rxn, *t['flags'], '--max-turns', '300',
                                  '--max-usd', str(int(CAP_USD))]))
doc = dict(blind, id='A27.5-BLIND3', written=now, extends='PREREG_V31_A275.json',
           supersedes='PREREG_A23_BLIND3.json (A23 round: nh3dec_a23_r1, r2, r3 finished; nh3 and meoh not run)',
           harness=dict(build_mode_version='V3.6-hybrid-workflow', amendment=development_gate.VERSION, unit_library='UO-2.0',
                        git_commit=head, harness_sha256=digest, engineering_db=engineering_db,
                        branch='claude/a27.4-closeout-hints', private_tag='v3.6-a275-blind3'),
           agent=dict(blind['agent'], usd_cap_per_run=CAP_USD, feedback_stop_usd=FEEDBACK_USD,
                      literature_pool='on (A22): D:/agent_runs/_paper_library/pools/<reaction>.json, empty at the freeze '
                                      '(the A23 nh3dec pool archived under pools/_archive)'),
           shared_stores_at_freeze=shared, runs=runs,
           interruptions='a run ended by quota or any other external condition is an interruption, repeated under the next '
                         'suffix, both reported; listed in PREREG_A275_BLIND3_A<n>.json',
           schedule='reaction by reaction, one run at a time; the next reaction starts after the user has seen the result of '
                    'the previous one (launcher --only <reaction>)',
           history='superseded rounds: V3.6-A15 to A23; their runs stay as history',
           context='A24-A27.5 were decided from development builds (PDH, methanation) and the A23 NH3-decomposition round; '
                   'no target value and no model content of a blind run enters prompts or tools.',
           frozen_sha256=sha(blind_files))
(H / 'PREREG_A275_BLIND3.json').write_text(json.dumps(doc, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
print(f'written PREREG_V31_A275.json ({len(files)} files) and PREREG_A275_BLIND3.json ({len(blind_files)} files, '
      f'{len(runs)} runs); commit {head[:8]}; dev {json.dumps(dev)}')
