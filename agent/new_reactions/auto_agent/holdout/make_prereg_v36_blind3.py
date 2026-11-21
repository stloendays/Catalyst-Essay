"""Freeze for the three-reaction blind test of V3.6 (advisor, 2026-11-21; Notion page 43).

Advisor directives (verbatim intent, Notion 43):
- CO2 methanation is the development set; stop running it. Its results are development history, never test evidence.
- Blind tests: ammonia decomposition, ammonia synthesis, methanol synthesis; each built independently three times
  (9 runs); every run is reported, failed runs included.

This file freezes the harness used for those 9 runs: build mode V3.6-hybrid-workflow with amendment A15 (commit
9f0cb414, private repository stloendays/Catalyst-Modeling-Harness tag v3.6). No code, prompt, gate, threshold, price,
held-out list, target, tolerance or agreement rule changes relative to PREREG_V31_A15.json; this record only adds the
run plan. Any later code change makes a new harness version; runs made with it are labelled with that version and are
not counted in this round.
"""
import hashlib
import json
import subprocess
from datetime import datetime
from pathlib import Path

H = Path(__file__).resolve().parent
A = H.parent
REPO = A.parents[2]
OUT = H / 'PREREG_V36_BLIND3.json'
EXCLUDE = ('evaluation/', 'runs/', 'reveal/', 'docs/figures/', '__pycache__')

tracked = subprocess.run(['git', 'ls-files'], cwd=A, capture_output=True, text=True, check=True).stdout.split('\n')
files = sorted(f for f in tracked if f and not f.startswith(EXCLUDE) and f != 'holdout/PREREG_V36_BLIND3.json')
files += ['../chain.py', '../normalize.py', '../../extraction/llm_route.py']
dirty = subprocess.run(['git', 'status', '--porcelain', '--', *files], cwd=A, capture_output=True, text=True).stdout.strip()
dirty = [l for l in dirty.splitlines() if 'make_prereg_v36_blind3.py' not in l]
if dirty:
    raise SystemExit('frozen files have uncommitted changes:\n' + '\n'.join(dirty))
a15 = json.loads((H / 'PREREG_V31_A15.json').read_text(encoding='utf-8'))
sha = {f: hashlib.sha256((A / f).read_bytes()).hexdigest() for f in files}
changed = [f for f, h in a15['frozen_sha256'].items() if sha.get(f) != h]
if changed:
    raise SystemExit('files differ from the A15 freeze: ' + ', '.join(changed))

TASKS = {
    'nh3dec': dict(reaction='ammonia decomposition to hydrogen (2 NH3 -> N2 + 3 H2)', flags=['--atomic'],
                   evaluation='audit_holdout.py <run> nh3dec; evaluate_builds.main("nh3dec", runs) against holdout/nh3dec.json '
                              '(targets and tolerances of PREREG_AI_BUILD_NH3DEC.json)'),
    'nh3': dict(reaction='ammonia synthesis from N2 and H2 (N2 + 3 H2 -> 2 NH3)', flags=['--atomic'],
                evaluation='audit_holdout.py <run> nh3; blind_eval.py nh3 <runs> (rules of PREREG_BLIND_NH3.json)'),
    'meoh': dict(reaction='CO2 hydrogenation to methanol (CO2 + 3 H2 -> CH3OH + H2O)', flags=[],
                 evaluation='audit_holdout.py <run> meoh; blind_eval.py meoh <runs> (rules of PREREG_BLIND_MEOH.json)'),
}
runs = []
for trial in (1, 2, 3):
    for rxn, t in TASKS.items():
        name = f'{rxn}_v36_r{trial}'
        runs.append(dict(run=name, reaction_key=rxn, trial=trial,
                         command=['runner.py', name, t['reaction'], '--build', rxn, *t['flags'], '--max-turns', '300', '--max-usd', '60']))

head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=A, capture_output=True, text=True, check=True).stdout.strip()
doc = dict(
    id='V36-BLIND3', written=datetime.now().isoformat(timespec='seconds'), extends='PREREG_V31_A15.json',
    directive='Advisor 2026-11-21 (Notion 43): private GitHub archive; methanation = development set, stop running it; '
              'blind tests NH3 decomposition, NH3 synthesis, methanol synthesis, 3 independent runs each, report every run '
              'including failures.',
    harness=dict(build_mode_version='V3.6-hybrid-workflow', amendment='A15', unit_library='UO-2.0',
                 git_commit=head, private_repo='stloendays/Catalyst-Modeling-Harness', private_tag='v3.6'),
    agent=dict(model='gpt-5.6-sol', extraction_model='gpt-5.6-sol', critic_model='gpt-5.6-luna',
               route_policy=r'D:\agent_runs\_route_policy.json (personal quota first; advisor key capped at 40 USD shared)',
               wait_on_limit=True, max_turns=300, usd_cap_per_run=60.0,
               extraction_cache='off (--reuse-extraction not used): every run extracts its own papers',
               paper_library=r'D:\agent_runs\_paper_library (A15: PDF bytes and Docling parses only, no agent output)'),
    tasks=TASKS, runs=runs,
    independence=['separate workspace D:/agent_runs/<run> per run; fresh agent context; no file from another run is given to the agent',
                  'no code change between the first and the last of the 9 runs',
                  'outputs are not looked at for system changes until all 9 runs are finished'],
    reporting=['all 9 runs are reported with status, stage reached, turns, tokens, USD, wall time, model_check, holdout audit and '
               'evaluation; a failed or invalid run is reported as such and keeps its place in the 3',
               'an extra run (infrastructure failure before the agent produced any output) is labelled r<n>b and reported next to '
               'the run it follows; both appear in the results'],
    development_set=['CO2 methanation (ch4_*), propane dehydrogenation (pdh_*): not run in this round'],
    note_on_prior_use='NH3 decomposition, NH3 synthesis and methanol were built under V3.1 on 2026-11-13 (nh3dec_b*, nh3_b1..b3, '
                      'meoh_b1..b3); V3.3 flowsheet rules referred to issues seen in the NH3-decomposition V3.1 builds '
                      '(docs/TRAIN_TEST_SPLIT.md section 6).',
    frozen_sha256=sha)
OUT.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
print(f'written {OUT.name}; commit {head[:8]}; frozen files: {len(files)}; runs: {len(runs)}')
