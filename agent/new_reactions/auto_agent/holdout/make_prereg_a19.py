"""Amendment A19 (users 2026-11-26) and the freeze of the three-reaction blind test on it.

A19 (keeps A16-A18; on for builds stamped amendment >= "A19"): run_python runs the script with the runner's own
interpreter (fixes the WSL bash failure that made every agent script fail under A17/A18) and the path guard no longer
reads "https://" as a drive letter (both fixes apply to all versions); feedback convergence needs every major critique
issue answered; close-out at a feedback stop (the harness reruns check_model, run_analysis, run_sensitivity,
assess_assumptions, check_atomic and run_three_optima, then gives the agent at most 3 USD and 12 turns for the open
review, the other finish errors and the report fields; the last 4 turns allow only report writing while a field is
empty); report.md rendered by the harness from the workspace files with four agent text fields (fill_report);
declare_selectivity (S = 1 for single-product records without a printed selectivity, with a stated reason); infeasible
sensitivity bounds recorded instead of aborting run_sensitivity; the critic rechecks rejected critique answers (at most
2 checks per issue, then only "fixed" is accepted); every number in the report text must be found in the result files;
modules declared in computed_by must be called by reference(); correct_record (literature errors, with kind, location,
reason, range checks and a cap); lookup_property (chemicals 1.5.2 / thermo 0.6.1, MIT); estimate_constant with 13
documented empirical correlations whose error bands enter the sensitivity analysis; show_example (generic A -> B + C).
No gate threshold, price, held-out list, target, tolerance or scoring change; 80 USD cap; 15 USD feedback stop.
Details: docs/A19_REVIEW_REPORT_CLOSEOUT.md.

Validated on the development set before the freeze (ch4 and pdh; A19 builds ch4_a19_d1, pdh_a19_d1 and the ch4 rerun
ch4_a19_d2 after the pre-blind upgrades, compared with the A18 development builds ch4_a18_d1b and pdh_a18_d1; user
2026-11-26: rerun methanation only; comparisons in D:/论文-AI4S/work/monitor_a19_dev/compare.md and
D:/论文-AI4S/work/monitor_a19_dev2/compare.md, embedded below). The close-out rerun fix of 490d2484 was checked by
replaying the ch4_a19_d2 workspace. The freeze refuses unless every A19 development build finished with model_check
passed.

Blind round on A19 (PREREG_A19_BLIND3.json): NH3 decomposition, NH3 synthesis, methanol synthesis, 3 independent runs
each, every run reported including failures (advisor 2026-11-21); reaction by reaction, one run at a time (user
2026-11-23); 80 USD cap, own API-YES GPT-personal quota, then GPT-PRO once it is used up, waiting for whichever resets
first (users 2026-11-22, 2026-11-25, 2026-11-26); runs ended by quota or any other external condition are
interruptions, repeated under the next suffix (rule of PREREG_A17_BLIND3_A2, user 2026-11-24). The A18 round
(PREREG_A18_BLIND3*.json) is superseded; its runs stay as history.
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
DEV = [Path(r"D:\论文-AI4S\work\monitor_a19_dev\compare.md"), Path(r"D:\论文-AI4S\work\monitor_a19_dev2\compare.md")]
NEW = ['a19.py', 'a19_tools.py', 'correlations.py', 'docs/A19_REVIEW_REPORT_CLOSEOUT.md', 'tests_v3/validate_a19.py',
       'tests_v3/run_v36_acceptance.py', 'holdout/make_prereg_a19.py']
DEV_RUNS = {"ch4": ("ch4_a18_d1", "ch4_a19_d1", "ch4_a19_d2"), "pdh": ("pdh_a18_d1", "pdh_a19_d1")}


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
bad = [n for n, d in dev.items() if "_a19_" in n and not (d["status"] == "finished" and d["model_check_passed"])]
if bad:
    raise SystemExit("A19 development builds not finished with model_check passed: " + ", ".join(bad))
previous = json.loads((H / 'PREREG_V31_A18.json').read_text(encoding='utf-8'))
files = list(dict.fromkeys(list(previous['frozen_sha256']) + NEW))
blind = json.loads((H / 'PREREG_A18_BLIND3.json').read_text(encoding='utf-8'))
tracked = subprocess.run(['git', 'ls-files'], cwd=A, capture_output=True, text=True, check=True).stdout.split('\n')
EXCLUDE = ('evaluation/', 'runs/', 'reveal/', 'docs/figures/', '__pycache__', 'holdout/PREREG_A19_BLIND3', 'holdout/PREREG_V31_A19',
           'holdout/PREREG_A18_BLIND3', 'holdout/PREREG_A17_BLIND3')
blind_files = sorted(set(f for f in tracked if f and not f.startswith(EXCLUDE)) | set(NEW)
                     | {'../chain.py', '../normalize.py', '../../extraction/llm_route.py'})
dirty = subprocess.run(['git', 'status', '--porcelain', '--', *blind_files], cwd=A, capture_output=True, text=True).stdout.strip()
if dirty:
    raise SystemExit('commit the A19 files first:\n' + dirty)
head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=A, capture_output=True, text=True, check=True).stdout.strip()
sha = lambda fs: {f: hashlib.sha256((A / f).read_bytes()).hexdigest() for f in fs}
now = datetime.now().isoformat(timespec='seconds')

amend = dict(id='V3.1-A19', written=now, amends='PREREG_V31_A18.json', build_mode_version='V3.6-hybrid-workflow',
             build_amendment='A19', unit_library='UO-2.0', usd_cap_per_build=80.0, change=__doc__.strip(),
             development_check=dict(runs=dev, comparison=[str(p) for p in DEV],
                                    comparison_text=[p.read_text(encoding="utf-8") if p.exists() else None for p in DEV]),
             git_commit=head, frozen_sha256=sha(files))
(H / 'PREREG_V31_A19.json').write_text(json.dumps(amend, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')

runs = []
for rxn, t in blind['tasks'].items():          # reaction by reaction (user 2026-11-23)
    for trial in (1, 2, 3):
        name = f'{rxn}_a19_r{trial}'
        runs.append(dict(run=name, reaction_key=rxn, trial=trial,
                         command=['runner.py', name, t['reaction'], '--build', rxn, *t['flags'], '--max-turns', '300', '--max-usd', '80']))
doc = dict(blind, id='A19-BLIND3', written=now, extends='PREREG_V31_A19.json', supersedes='PREREG_A18_BLIND3.json (A18 round)',
           harness=dict(build_mode_version='V3.6-hybrid-workflow', amendment='A19', unit_library='UO-2.0', git_commit=head,
                        private_repo='stloendays/Catalyst-Modeling-Harness', private_tag='v3.6-a19-blind3'),
           agent=dict(blind['agent'], usd_cap_per_run=80.0,
                      route_policy=r'D:\agent_runs\_route_policy_blind3.json (own API-YES GPT-personal, then GPT-PRO; users 2026-11-22, 2026-11-25, 2026-11-26)',
                      wall_time='working time only; quota waits reported as wait_minutes (A16)',
                      feedback_stop='A18: stop_reason in ledger.json; A19: answered review first, then close-out',
                      property_tools='A19: chemicals 1.5.2, thermo 0.6.1, pint 0.26.2 in the runner environment'),
           runs=runs,
           interruptions='a run ended by quota or any other external condition (usage limits, gateway or provider, network, '
                         'machine sleep/shutdown/crash/logoff, memory or disk) is an interruption, repeated under the next '
                         'suffix, both reported (rule of PREREG_A17_BLIND3_A2, user 2026-11-24); listed in '
                         'PREREG_A19_BLIND3_A<n>.json',
           schedule='reaction by reaction, one run at a time (launcher --parallel 1; user 2026-11-23)',
           history='superseded rounds: V3.6-A15, A16, A17 (nh3dec_a17_r1 interrupted, nh3dec_a17_r2 finished 71.49 USD) and A18 '
                   '(nh3dec_a18_r1 finished, model_check passed, 57.66 USD; nh3dec_a18_r2 stopped by the user, PREREG_A18_BLIND3_A1); '
                   'their runs stay as history',
           context='A19 was decided from environment failures and harness behaviour: run_python failures and the unanswered review '
                   'in the A17/A18 runs, and, for declare_selectivity, the observation in nh3dec_a18_r1 that most papers lacked a '
                   'selectivity (the user added it on 2026-11-26 as a generic rule with its source stated); no model content of a '
                   'blind run enters prompts or tools; validated on the development set.',
           frozen_sha256=sha(blind_files))
(H / 'PREREG_A19_BLIND3.json').write_text(json.dumps(doc, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
print(f'written PREREG_V31_A19.json ({len(files)} files) and PREREG_A19_BLIND3.json ({len(blind_files)} files, {len(runs)} runs); commit {head[:8]}')
