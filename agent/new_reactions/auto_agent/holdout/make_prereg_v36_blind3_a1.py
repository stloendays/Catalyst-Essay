"""Amendment A1 to PREREG_V36_BLIND3.json (user, 2026-11-22), written before any build output of the round was evaluated.

What happened: nh3dec_v36_r1b and nh3_v36_r1b started 2026-11-21 21:40 and reached the search/extraction stages (16 and
19 agent turns); at 22:17/22:28 the personal API-YES quota ran out and both waited for its reset (the advisor key had no
credits); the laptop entered standby at 23:33 and shut down unexpectedly at 00:41 (System log events 506, 41, 6008);
all processes were gone at the 08:27 restart. No model, check or evaluation of these runs exists or was looked at.

Changes (run configuration only; no frozen file changes):
1. A run interrupted by the machine (standby, shutdown, power loss) while the agent was still working is an
   infrastructure interruption, not an agent failure. It is kept and reported, and the run is repeated under the next
   suffix (r1b -> r1c). Interrupted runs are listed here by name; the list is extended only by a new amendment.
2. LLM route: the user's own API-YES credential GPT-个人 (route api-yes-personal) only; the advisor key is not used.
   When the quota is used up the run waits for its reset (LLM_WAIT_ON_LIMIT=1). Policy file below.
"""
import json
from datetime import datetime
from pathlib import Path

H = Path(__file__).resolve().parent
POLICY = Path(r"D:\agent_runs\_route_policy_blind3.json")
POLICY.write_text(json.dumps({"routes": ["api-yes-personal"], "advisor_cap_usd": 0, "return_after_s": 0,
                              "note": "user 2026-11-22: V3.6 blind test on the user's own API-YES (GPT-个人) only; wait for resets"},
                             ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
doc = dict(id='V36-BLIND3-A1', written=datetime.now().isoformat(timespec='seconds'), amends='PREREG_V36_BLIND3.json',
           change=__doc__.strip(),
           interrupted=['nh3dec_v36_r1b', 'nh3_v36_r1b'],
           route_policy_file=str(POLICY), routes=['api-yes-personal'], wait_on_limit=True,
           machine='keep-awake requested for the duration of the round; laptop on mains power')
(H / 'PREREG_V36_BLIND3_A1.json').write_text(json.dumps(doc, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
print('written PREREG_V36_BLIND3_A1.json and', POLICY)
