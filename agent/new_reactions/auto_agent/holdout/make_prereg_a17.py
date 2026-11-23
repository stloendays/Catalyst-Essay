"""Amendment A17 (user, 2026-11-23) and the freeze of the three-reaction blind test on it.

A17 (fewer tokens; keeps all of A16): lookup_api (library card + one function's documentation instead of reading library
sources), lookup_price (one price item and its exact sources.csv row instead of reading prices.json), replace_function
(replace one function/class/method/assignment instead of rewriting a file), several independent tool calls per reply;
the common-problems list and the library card go out as one message at the first modeling stage. No gate threshold,
price, held-out list, target, tolerance or scoring change. Details: docs/A17_TOKENS.md.

Blind round on A17 (PREREG_A17_BLIND3.json): NH3 decomposition, NH3 synthesis, methanol synthesis, 3 independent runs
each, every run reported including failures (advisor 2026-11-21); reaction by reaction (all three NH3-decomposition runs,
then NH3 synthesis, then methanol), one run at a time (user 2026-11-23); 80 USD cap, own API-YES GPT-personal quota only,
waiting for resets (user 2026-11-22); machine interruptions repeated under the next suffix (rule of PREREG_V36_BLIND3_A1).
The A16 round (PREREG_A16_BLIND3*.json) is superseded; its attempts stay as history.
Recorded as context: A17 was decided from a token analysis that used the development run ch4_v36_t14 and the usage
counts (not the model content) of the superseded A15 attempts nh3dec_v36_r1d / nh3_v36_r1d.
"""
import hashlib
import json
import subprocess
from datetime import datetime
from pathlib import Path

H = Path(__file__).resolve().parent
A = H.parent
NEW = ['a17_tools.py', 'docs/A17_TOKENS.md', 'tests_v3/validate_a17.py', 'tests_v3/run_v36_acceptance.py', 'holdout/make_prereg_a17.py']
previous = json.loads((H / 'PREREG_V31_A16.json').read_text(encoding='utf-8'))
files = list(dict.fromkeys(list(previous['frozen_sha256']) + NEW))
blind = json.loads((H / 'PREREG_A16_BLIND3.json').read_text(encoding='utf-8'))
tracked = subprocess.run(['git', 'ls-files'], cwd=A, capture_output=True, text=True, check=True).stdout.split('\n')
EXCLUDE = ('evaluation/', 'runs/', 'reveal/', 'docs/figures/', '__pycache__', 'holdout/PREREG_A17_BLIND3', 'holdout/PREREG_V31_A17')
blind_files = sorted(set(f for f in tracked if f and not f.startswith(EXCLUDE)) | set(NEW)
                     | {'../chain.py', '../normalize.py', '../../extraction/llm_route.py'})
dirty = subprocess.run(['git', 'status', '--porcelain', '--', *blind_files], cwd=A, capture_output=True, text=True).stdout.strip()
if dirty:
    raise SystemExit('commit the A17 files first:\n' + dirty)
head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=A, capture_output=True, text=True, check=True).stdout.strip()
sha = lambda fs: {f: hashlib.sha256((A / f).read_bytes()).hexdigest() for f in fs}
now = datetime.now().isoformat(timespec='seconds')

amend = dict(id='V3.1-A17', written=now, amends='PREREG_V31_A16.json', build_mode_version='V3.6-hybrid-workflow',
             build_amendment='A17', unit_library='UO-2.0', usd_cap_per_build=80.0, change=__doc__.strip(),
             git_commit=head, frozen_sha256=sha(files))
(H / 'PREREG_V31_A17.json').write_text(json.dumps(amend, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')

runs = []
for rxn, t in blind['tasks'].items():          # reaction by reaction (user 2026-11-23)
    for trial in (1, 2, 3):
        name = f'{rxn}_a17_r{trial}'
        runs.append(dict(run=name, reaction_key=rxn, trial=trial,
                         command=['runner.py', name, t['reaction'], '--build', rxn, *t['flags'], '--max-turns', '300', '--max-usd', '80']))
doc = dict(blind, id='A17-BLIND3', written=now, extends='PREREG_V31_A17.json', supersedes='PREREG_A16_BLIND3.json (A16 round)',
           harness=dict(build_mode_version='V3.6-hybrid-workflow', amendment='A17', unit_library='UO-2.0', git_commit=head,
                        private_repo='stloendays/Catalyst-Modeling-Harness', private_tag='v3.6-a17-blind3'),
           agent=dict(blind['agent'], usd_cap_per_run=80.0,
                      route_policy=r'D:\agent_runs\_route_policy_blind3.json (own API-YES GPT-personal only; user 2026-11-22)',
                      wall_time='working time only; quota waits reported as wait_minutes (A16)'),
           runs=runs,
           interruptions='a run interrupted by the machine (standby, shutdown, crash) is repeated under the next suffix and both are '
                         'reported (rule of PREREG_V36_BLIND3_A1, user 2026-11-22); listed in PREREG_A17_BLIND3_A<n>.json',
           schedule='reaction by reaction, one run at a time (launcher --parallel 1; user 2026-11-23)',
           history='superseded rounds: V3.6-A15 (nh3dec_v36_r1..r1d, nh3_v36_r1..r1d, meoh_v36_r1, nh3dec_v36_r2) and A16 '
                   '(nh3dec_a16_r1, nh3_a16_r1 ended by a Windows logoff; meoh_a16_r1, nh3dec_a16_r2 stopped at the switch to A17 '
                   'in the screening stage, 0.4 and 0.7 USD)',
           context='A17 was decided from a token analysis of the development run ch4_v36_t14 and of usage counts of the superseded '
                   'A15 attempts; no model content of blind runs was used.',
           frozen_sha256=sha(blind_files))
(H / 'PREREG_A17_BLIND3.json').write_text(json.dumps(doc, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
print(f'written PREREG_V31_A17.json ({len(files)} files) and PREREG_A17_BLIND3.json ({len(blind_files)} files, {len(runs)} runs); commit {head[:8]}')
