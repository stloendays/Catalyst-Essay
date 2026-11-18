"""Amendment A15 (2026-11-18): efficiency and two accuracy fixes, from the development-set runs ch4_v36_t13/t14/t15.

(1) plan/revise_workflow tools state every required node field, the allowed stage/status values and an example;
validation reports every problem in one error (t14: 51 of 221 turns were format retries). (2) the agent receives the full
tool list every turn so the request prefix stays cacheable; stage limits are enforced on the call. (3) web_search is a
function tool: a separate request without build history searches; its actions, sources and text are screened against the
held-out list and a search that touched a held-out source is withheld whole while the run continues (t13, t15 were
invalidated by a hosted search reaching the held-out plant report); a held-out source named by the agent still stops the
run. (4) parallel open-access downloads and background OCR. (5) shared paper library (user request): DOI hits are copied
instead of downloaded, Docling parses cached by PDF bytes + OCR script + scale. (6) IDAES inlet states derived from the
flowsheet streams; a unit IDAES cannot solve no longer voids the check. (7) reactor outlet change must be explained by
REACTION['nu'] plus optional side_reactions, and per_pass_conversion must match the key reactant consumed.
No holdout list, target, tolerance, price or gate threshold change; no API or LLM call in the tests.
"""
import hashlib
import json
from datetime import datetime
from pathlib import Path

H = Path(__file__).resolve().parent
A = H.parent
previous = json.loads((H / 'PREREG_V31_A14.json').read_text(encoding='utf-8'))
files = list(dict.fromkeys(list(previous['frozen_sha256']) + [
    'paper_library.py', 'run_ledger.py', 'tests_v3/validate_a15.py', 'docs/A15_EFFICIENCY_ACCURACY.md',
    'holdout/make_prereg_a15.py']))
doc = dict(id='V3.1-A15', written=datetime.now().isoformat(timespec='seconds'), amends='PREREG_V31_A14.json',
           build_mode_version='V3.6-hybrid-workflow', unit_library='UO-2.0',
           paper_library=r'D:\agent_runs\_paper_library', download_workers=6,
           change=__doc__.strip(), frozen_sha256={f: hashlib.sha256((A / f).read_bytes()).hexdigest() for f in files})
(H / 'PREREG_V31_A15.json').write_text(json.dumps(doc, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
print('written PREREG_V31_A15.json; frozen files:', len(files))
