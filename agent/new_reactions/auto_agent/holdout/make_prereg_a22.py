"""Amendment A22 (users 2026-11-27) and the freeze of the three-reaction blind test on A22.

A22 (run-to-run consistency; on for builds stamped amendment >= "A22"), motivated by the A21 ammonia-decomposition
builds whose reference costs differed by 382 USD/t (11.6 %) and whose cheapest catalysts differed
(work/a22_upgrade/claude_findings_2026-11-27.md). Details: docs/A22_CONSISTENCY.md.
- Program checks in check_model: no .get fallback on agent-module outputs; the lab temperature reaches the plant rate;
  one catalyst's temperature series maps to one plant activity (<= 10x); records near equilibrium are lower bounds;
  pressure-driven separators keep one outlet near the feed pressure; task card (product purity/pressure, capacity,
  hours, purchased fuel; tasks/task_cards); design keys are type=design, four canonical design names, a general design
  envelope, settings that act on the plant; stoichiometric minimum from nu; purchased heat only in heating units;
  parts.energy = the energy ledger at the price table; priceable units carry sizing fields.
- Fixed programs: capital from the harness (capex_fixed.py, Turton bare module, CEPCI 2023, grass roots, CRF 8 %/20 y
  + 4 % fixed O&M); design search loads harness modules first (every hybrid optimize_design since A21 had failed on an
  agent's unitops_equipment stand-in); finish needs a feasible design optimum and the reference within 1 % of it.
- Ranking on the catalyst-dependent cost (plant cost minus the ideal-catalyst plant), leading group within 10 %; three
  named cost metrics (variance attribution, one-factor perturbation, counterfactual Shapley contribution); two report
  figures in the manuscript's visual system (figstyle/).
- Attention: impact map after check_model (part shares, elasticities, ranking movers; HIGH items need a source or
  optimisation, LOW items a typical value; one line after every turn; the critic fails only HIGH items; literature
  tools close when the catalyst-dependent share < 1 % and the leading group is set); evidence debts below 1 % kept by
  the harness, answers carried over while the swing holds; review C3 judges a stated and bounded extrapolation;
  minor issues may be deferred.
- Literature: one pool of candidates and one screening decision per paper across the builds of a reaction
  (a22_select.py; held-out sources filtered).
- Spend: list price per model with cached input (cost_model.py; gpt-5.6-sol 5 / 0.5 / 30, gpt-5.6-luna 0.2 / 0.02 /
  1.2 USD per M tokens); the cap is 40 USD and the feedback stop 7.5 USD on this basis (about the 80 and 15 USD of the
  flat gpt-5.5 basis of A18-A21); the ledger also keeps the flat value.
- replicate_compare.py: method spread with every model on one common setting, split by setting and cost part,
  ranking agreement on the same pooled records, literature overlap.

Validated on the development set before the freeze (ch4_a22_d1, pdh_a22_d1, ch4_a22_d2, pdh_a22_d2 against the A21
builds; D:/论文-AI4S/work/monitor_a22_dev/compare.md). The capital program, the spend basis, the energy-ledger checks,
the literature pool and the impact map were added after d2 started; they were checked by replay on copies of finished
workspaces (tests_v3/validate_a22.py 19/19, V3.6 acceptance 23/23), not by a full development build (user 2026-11-27:
start the blind round once d2 has finished). The freeze refuses unless every listed development build finished with
model_check passed.

Blind round on A22 (PREREG_A22_BLIND3.json): NH3 decomposition, NH3 synthesis, methanol synthesis, 3 independent runs
each, every run reported including failures; reaction by reaction, one run at a time; the next reaction starts after
the user has seen the previous reaction's result (user 2026-11-27); runs ended by quota or any other external condition
are interruptions, repeated under the next suffix. The A21 round (nh3dec_a21_r1 interrupted, r1b, r2, r3 finished; the
user's verdict on the r1b/r2 holdout-audit false positives pending) stays as history.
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
DEV = [Path(r"D:\论文-AI4S\work\monitor_a22_dev\compare.md")]
NEW = ['a22.py', 'a22_metrics.py', 'a22_figures.py', 'a22_impact.py', 'a22_select.py', 'capex_fixed.py', 'cost_model.py',
       'kinetics_fit.py', 'replicate_compare.py', 'figstyle/style.py', 'figstyle/tweak.py',
       'task_cards/nh3dec.json', 'task_cards/nh3.json', 'task_cards/meoh.json', 'task_cards/ch4.json', 'task_cards/pdh.json',
       'docs/A22_CONSISTENCY.md', 'tests_v3/validate_a22.py', 'tests_v3/a22_replay.py', 'tests_v3/a22_metrics_replay.py',
       'tests_v3/a22_impact_replay.py', 'holdout/make_prereg_a22.py']
DEV_RUNS = {"ch4": ("ch4_a22_d1", "ch4_a22_d2"), "pdh": ("pdh_a22_d1", "pdh_a22_d2")}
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
    for rx, pair in DEV_RUNS.items():
        for base in pair:
            name = latest(base)
            led, mc = jread(RUNS / name / "ledger.json"), jread(RUNS / name / "model_check.json")
            out[name] = dict(status=led.get("status"), stop_reason=led.get("stop_reason"),
                             usd_flat_gpt55=led.get("usd_equivalent_at_gpt55_list_price"),
                             usd_list_cached=round(cost_model.usd(led.get("tokens") or {}), 2),
                             model_check_passed=mc.get("passed"))
    return out


dev = dev_summary()
bad = [n for n, d in dev.items() if not (d["status"] == "finished" and d["model_check_passed"])]
if bad:
    raise SystemExit("A22 development builds not finished with model_check passed: " + ", ".join(bad))
previous = json.loads((H / 'PREREG_V31_A21.json').read_text(encoding='utf-8'))
files = list(dict.fromkeys(list(previous['frozen_sha256']) + NEW))
blind = json.loads((H / 'PREREG_A21_BLIND3.json').read_text(encoding='utf-8'))
tracked = subprocess.run(['git', 'ls-files'], cwd=A, capture_output=True, text=True, check=True).stdout.split('\n')
EXCLUDE = ('evaluation/', 'runs/', 'reveal/', 'docs/figures/', '__pycache__', 'holdout/PREREG_A22_BLIND3', 'holdout/PREREG_V31_A22',
           'holdout/PREREG_A21_BLIND3', 'holdout/PREREG_A19_BLIND3', 'holdout/PREREG_A18_BLIND3', 'holdout/PREREG_A17_BLIND3')
blind_files = sorted(set(f for f in tracked if f and not f.startswith(EXCLUDE)) | set(NEW)
                     | {'../chain.py', '../normalize.py', '../../extraction/llm_route.py'})
dirty = subprocess.run(['git', 'status', '--porcelain', '--', *blind_files], cwd=A, capture_output=True, text=True).stdout.strip()
if dirty:
    raise SystemExit('commit the A22 files first:\n' + dirty)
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
    raise SystemExit('literature pools of the blind reactions must start empty: ' + ', '.join(pools_blind))

amend = dict(id='V3.1-A22', written=now, amends='PREREG_V31_A21.json', build_mode_version='V3.6-hybrid-workflow',
             build_amendment='A22', includes=['A20', 'A21', 'A22'], unit_library='UO-2.0', usd_cap_per_build=CAP_USD,
             usd_basis='list price per model with cached input (cost_model.py); flat gpt-5.5 value kept in the ledger',
             feedback_stop_usd=FEEDBACK_USD, change=__doc__.strip(), engineering_db=engineering_db,
             development_check=dict(runs=dev, comparison=[str(p) for p in DEV],
                                    comparison_text=[p.read_text(encoding="utf-8") if p.exists() else None for p in DEV]),
             git_commit=head, frozen_sha256=sha(files))
(H / 'PREREG_V31_A22.json').write_text(json.dumps(amend, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')

runs = []
for rxn, t in blind['tasks'].items():          # reaction by reaction
    for trial in (1, 2, 3):
        name = f'{rxn}_a22_r{trial}'
        runs.append(dict(run=name, reaction_key=rxn, trial=trial,
                         command=['runner.py', name, t['reaction'], '--build', rxn, *t['flags'], '--max-turns', '300',
                                  '--max-usd', str(int(CAP_USD))]))
indep = [x for x in blind['independence']]
indep[0] = ('separate workspace D:/agent_runs/<run> per run; fresh agent context; no agent output of another run is given to '
            'the agent; shared stores hold inputs and model output keyed by its exact inputs: the paper library (PDF bytes, '
            'Docling parses), the user download folder, the extraction cache, and (A22) the literature pool of the reaction: '
            'candidate papers found by earlier trials and one screening decision per paper (light-model output on title and '
            'abstract); trials of one reaction therefore share literature, not models, analyses or reports')
indep[2] = ('outputs are not looked at for system changes until all 9 runs are finished; after each reaction the user sees '
            'its result and decides whether the next reaction starts (user 2026-11-27); no code change in between')
doc = dict(blind, id='A22-BLIND3', written=now, extends='PREREG_V31_A22.json',
           supersedes='PREREG_A21_BLIND3.json (A21 round: nh3dec_a21_r1 interrupted, r1b, r2, r3 finished; nh3 and meoh not run)',
           harness=dict(build_mode_version='V3.6-hybrid-workflow', amendment='A22', unit_library='UO-2.0', git_commit=head,
                        engineering_db=engineering_db,
                        private_repo='stloendays/Catalyst-Modeling-Harness', private_tag='v3.6-a22-blind3'),
           agent=dict(blind['agent'], usd_cap_per_run=CAP_USD, usd_basis=amend['usd_basis'], feedback_stop_usd=FEEDBACK_USD,
                      literature_pool='on (A22): D:/agent_runs/_paper_library/pools/<reaction>.json, empty at the freeze'),
           shared_stores_at_freeze=shared, independence=indep, runs=runs,
           interruptions='a run ended by quota or any other external condition is an interruption, repeated under the next '
                         'suffix, both reported (rule of PREREG_A17_BLIND3_A2); listed in PREREG_A22_BLIND3_A<n>.json',
           schedule='reaction by reaction, one run at a time; the next reaction starts after the user has seen the result of '
                    'the previous one (launcher --only <reaction>)',
           evaluation_added='replicate_compare.py per reaction (method spread at one common setting, ranking agreement on '
                            'pooled records, literature overlap), in addition to the frozen task evaluations',
           history='superseded rounds: V3.6-A15 to A21; their runs stay as history',
           context='A22 was decided from the A21 ammonia-decomposition replicates (silent fallback in an activity transfer, PSA '
                   'pressure bookkeeping, recovery/fuel choices, capital method spread, design search failure) and from user '
                   'requests (consistency, harmonised recompute, catalyst-dependent ranking, recommended configuration, '
                   'figures, named cost metrics, programmatic capital, cached-token pricing, impact map); no model content of a '
                   'blind run enters prompts or tools.',
           frozen_sha256=sha(blind_files))
(H / 'PREREG_A22_BLIND3.json').write_text(json.dumps(doc, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
print(f'written PREREG_V31_A22.json ({len(files)} files) and PREREG_A22_BLIND3.json ({len(blind_files)} files, {len(runs)} runs); '
      f'commit {head[:8]}; dev {json.dumps(dev)}')
