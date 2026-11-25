"""Amendment A18 (user 2026-11-24) and the freeze of the three-reaction blind test on it.

A18 (fewer tokens in the feedback stage; keeps all of A16 and A17): run_state.json updated after every check and every
change of model.py; from the feedback stage on, every stage change resets the conversation to run_state.json, a summary
of model.py and the current check result (stage_handoff); generic feedback stop once model_check passes on the current
inputs (and check_atomic for atomic runs): 3 feedback iterations without a substantive model change, only report wording
left, or feedback-stage spend above 15 USD; the harness then runs run_analysis / run_sensitivity / run_three_optima;
stop_reason in ledger.json. No gate threshold, price, held-out list, target, tolerance or scoring change; 80 USD cap.
Details: docs/A18_FEEDBACK_STATE.md.

Validated on the development set before the freeze (ch4 and pdh, one A18 build each, compared with the latest finished historical development build of the same reaction: ch4_v36_t14 (A15) and pdh_v2_d1 (V2); user 2026-11-25 "只跑A18"; comparison in
D:/论文-AI4S/work/monitor_a18_dev/compare.md, embedded below). The freeze refuses unless both A18 development builds
finished with model_check passed.

Blind round on A18 (PREREG_A18_BLIND3.json): NH3 decomposition, NH3 synthesis, methanol synthesis, 3 independent runs
each, every run reported including failures (advisor 2026-11-21); reaction by reaction, one run at a time (user
2026-11-23); 80 USD cap, own API-YES GPT-personal quota, then GPT-PRO once it is used up, waiting for whichever resets first (users 2026-11-22, 2026-11-25); runs ended by quota or
any other external condition are interruptions, repeated under the next suffix (rule of PREREG_A17_BLIND3_A2, user
2026-11-24). The A17 round (PREREG_A17_BLIND3*.json) is superseded; its runs stay as history.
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
DEV = Path(r"D:\论文-AI4S\work\monitor_a18_dev\compare.md")
NEW = ['a18_state.py', 'docs/A18_FEEDBACK_STATE.md', 'tests_v3/validate_a18.py', 'tests_v3/run_v36_acceptance.py',
       'holdout/make_prereg_a18.py']
DEV_RUNS = {"ch4": ("ch4_v36_t14", "ch4_a18_d1"), "pdh": ("pdh_v2_d1", "pdh_a18_d1")}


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
bad = [n for n, d in dev.items() if "_a18_" in n and not (d["status"] == "finished" and d["model_check_passed"])]
if bad:
    raise SystemExit("A18 development builds not finished with model_check passed: " + ", ".join(bad))
previous = json.loads((H / 'PREREG_V31_A17.json').read_text(encoding='utf-8'))
files = list(dict.fromkeys(list(previous['frozen_sha256']) + NEW))
blind = json.loads((H / 'PREREG_A17_BLIND3.json').read_text(encoding='utf-8'))
tracked = subprocess.run(['git', 'ls-files'], cwd=A, capture_output=True, text=True, check=True).stdout.split('\n')
EXCLUDE = ('evaluation/', 'runs/', 'reveal/', 'docs/figures/', '__pycache__', 'holdout/PREREG_A18_BLIND3', 'holdout/PREREG_V31_A18',
           'holdout/PREREG_A17_BLIND3')
blind_files = sorted(set(f for f in tracked if f and not f.startswith(EXCLUDE)) | set(NEW)
                     | {'../chain.py', '../normalize.py', '../../extraction/llm_route.py'})
dirty = subprocess.run(['git', 'status', '--porcelain', '--', *blind_files], cwd=A, capture_output=True, text=True).stdout.strip()
if dirty:
    raise SystemExit('commit the A18 files first:\n' + dirty)
head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=A, capture_output=True, text=True, check=True).stdout.strip()
sha = lambda fs: {f: hashlib.sha256((A / f).read_bytes()).hexdigest() for f in fs}
now = datetime.now().isoformat(timespec='seconds')

amend = dict(id='V3.1-A18', written=now, amends='PREREG_V31_A17.json', build_mode_version='V3.6-hybrid-workflow',
             build_amendment='A18', unit_library='UO-2.0', usd_cap_per_build=80.0, change=__doc__.strip(),
             development_check=dict(runs=dev, comparison=str(DEV),
                                    comparison_text=DEV.read_text(encoding="utf-8") if DEV.exists() else None),
             git_commit=head, frozen_sha256=sha(files))
(H / 'PREREG_V31_A18.json').write_text(json.dumps(amend, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')

runs = []
for rxn, t in blind['tasks'].items():          # reaction by reaction (user 2026-11-23)
    for trial in (1, 2, 3):
        name = f'{rxn}_a18_r{trial}'
        runs.append(dict(run=name, reaction_key=rxn, trial=trial,
                         command=['runner.py', name, t['reaction'], '--build', rxn, *t['flags'], '--max-turns', '300', '--max-usd', '80']))
doc = dict(blind, id='A18-BLIND3', written=now, extends='PREREG_V31_A18.json', supersedes='PREREG_A17_BLIND3.json (A17 round)',
           harness=dict(build_mode_version='V3.6-hybrid-workflow', amendment='A18', unit_library='UO-2.0', git_commit=head,
                        private_repo='stloendays/Catalyst-Modeling-Harness', private_tag='v3.6-a18-blind3'),
           agent=dict(blind['agent'], usd_cap_per_run=80.0,
                      route_policy=r'D:\agent_runs\_route_policy_blind3.json (own API-YES GPT-personal, then GPT-PRO; users 2026-11-22, 2026-11-25)',
                      wall_time='working time only; quota waits reported as wait_minutes (A16)',
                      feedback_stop='A18: stop_reason in ledger.json'),
           runs=runs,
           interruptions='a run ended by quota or any other external condition (usage limits, gateway or provider, network, '
                         'machine sleep/shutdown/crash/logoff, memory or disk) is an interruption, repeated under the next '
                         'suffix, both reported (rule of PREREG_A17_BLIND3_A2, user 2026-11-24); listed in '
                         'PREREG_A18_BLIND3_A<n>.json',
           schedule='reaction by reaction, one run at a time (launcher --parallel 1; user 2026-11-23)',
           history='superseded rounds: V3.6-A15, A16 and A17 (nh3dec_a17_r1 interrupted by the weekly quota window, '
                   'PREREG_A17_BLIND3_A2; nh3dec_a17_r2 finished, model_check passed, 71.49 USD); their runs stay as history',
           context='A18 was decided from token usage only: the stage ledgers of the development run ch4_v36_t14 and of the '
                   'A17 blind run nh3dec_a17_r2 (usage counts, not model content); validated on the development set.',
           frozen_sha256=sha(blind_files))
(H / 'PREREG_A18_BLIND3.json').write_text(json.dumps(doc, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
print(f'written PREREG_V31_A18.json ({len(files)} files) and PREREG_A18_BLIND3.json ({len(blind_files)} files, {len(runs)} runs); commit {head[:8]}')
