"""Amendment A16 (user, 2026-11-23) and the freeze of the three-reaction blind test on it.

A16: spend cap 80 USD per build; quota waits excluded from wall/stage/tool time; errors with file, line, call chain and
the producer of a missing file or key; one fixed hint per check type (field path, legal values, minimal example);
stoichiometry failures name the worst species and amounts; each check marked fixed / new / still failing (Nth), check
source attached after three consecutive failures; development-set common problems (ch4_*, pdh_* only) shown once at the
first modeling stage. No gate threshold, price, held-out list, target, tolerance or scoring change. Details:
docs/A16_FEEDBACK.md.

Blind round on A16 (PREREG_A16_BLIND3.json): NH3 decomposition, NH3 synthesis, methanol synthesis, 3 independent runs
each, every run reported including failures (advisor 2026-11-21); route = the user's own API-YES GPT-personal only,
waiting for quota resets (user 2026-11-22); machine interruptions repeated under the next suffix (rule of
PREREG_V36_BLIND3_A1). The V3.6-A15 round (PREREG_V36_BLIND3*.json) is superseded; its attempts stay as history.
Recorded as context: A16 was asked for after the progress and spend of the first A15 blind attempts were seen; it uses
no content of blind-test outputs.
"""
import hashlib
import json
import subprocess
from datetime import datetime
from pathlib import Path

H = Path(__file__).resolve().parent
A = H.parent
NEW = ['feedback.py', 'dev_common_problems.py', 'dev_common_problems.json', 'docs/A16_FEEDBACK.md', 'docs/DEV_COMMON_PROBLEMS.md',
       'tests_v3/validate_a16.py', 'tests_v3/run_v36_acceptance.py', 'holdout/make_prereg_a16.py']
previous = json.loads((H / 'PREREG_V31_A15.json').read_text(encoding='utf-8'))
files = list(dict.fromkeys(list(previous['frozen_sha256']) + NEW))
blind = json.loads((H / 'PREREG_V36_BLIND3.json').read_text(encoding='utf-8'))
tracked = subprocess.run(['git', 'ls-files'], cwd=A, capture_output=True, text=True, check=True).stdout.split('\n')
EXCLUDE = ('evaluation/', 'runs/', 'reveal/', 'docs/figures/', '__pycache__', 'holdout/PREREG_A16_BLIND3', 'holdout/PREREG_V31_A16')
blind_files = sorted(set(f for f in tracked if f and not f.startswith(EXCLUDE)) | set(NEW)
                     | {'../chain.py', '../normalize.py', '../../extraction/llm_route.py'})
dirty = subprocess.run(['git', 'status', '--porcelain', '--', *blind_files], cwd=A, capture_output=True, text=True).stdout.strip()
if dirty:
    raise SystemExit('commit the A16 files first:\n' + dirty)
head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=A, capture_output=True, text=True, check=True).stdout.strip()
sha = lambda fs: {f: hashlib.sha256((A / f).read_bytes()).hexdigest() for f in fs}
now = datetime.now().isoformat(timespec='seconds')

amend = dict(id='V3.1-A16', written=now, amends='PREREG_V31_A15.json', build_mode_version='V3.6-hybrid-workflow',
             build_amendment='A16', unit_library='UO-2.0', usd_cap_per_build=80.0, change=__doc__.strip(),
             git_commit=head, frozen_sha256=sha(files))
(H / 'PREREG_V31_A16.json').write_text(json.dumps(amend, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')

runs = []
for trial in (1, 2, 3):
    for rxn, t in blind['tasks'].items():
        name = f'{rxn}_a16_r{trial}'
        runs.append(dict(run=name, reaction_key=rxn, trial=trial,
                         command=['runner.py', name, t['reaction'], '--build', rxn, *t['flags'], '--max-turns', '300', '--max-usd', '80']))
doc = dict(blind, id='A16-BLIND3', written=now, extends='PREREG_V31_A16.json', supersedes='PREREG_V36_BLIND3.json (V3.6-A15 round)',
           harness=dict(build_mode_version='V3.6-hybrid-workflow', amendment='A16', unit_library='UO-2.0', git_commit=head,
                        private_repo='stloendays/Catalyst-Modeling-Harness', private_tag='v3.6-a16-blind3'),
           agent=dict(blind['agent'], usd_cap_per_run=80.0,
                      route_policy=r'D:\agent_runs\_route_policy_blind3.json (own API-YES GPT-personal only; user 2026-11-22)',
                      wall_time='working time only; quota waits reported as wait_minutes (A16)'),
           runs=runs,
           interruptions='a run interrupted by the machine (standby, shutdown, crash) is repeated under the next suffix and both are '
                         'reported (rule of PREREG_V36_BLIND3_A1, user 2026-11-22); listed in PREREG_A16_BLIND3_A<n>.json',
           history='V3.6-A15 attempts of the superseded round: nh3dec_v36_r1/r1b/r1c/r1d, nh3_v36_r1/r1b/r1c/r1d, meoh_v36_r1, '
                   'nh3dec_v36_r2 (infrastructure failures, machine interruptions, and r1d stopped at the user\'s switch to A16)',
           context='A16 was requested after the progress and spend of the first A15 blind attempts were seen; it changes the form of '
                   'the feedback and uses development-set records only.',
           frozen_sha256=sha(blind_files))
(H / 'PREREG_A16_BLIND3.json').write_text(json.dumps(doc, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
print(f'written PREREG_V31_A16.json ({len(files)} files) and PREREG_A16_BLIND3.json ({len(blind_files)} files, {len(runs)} runs); commit {head[:8]}')
