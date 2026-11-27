"""A21: an agent-written held-out name is refused, not fatal. Drives Run.run with a scripted model: turn 1 calls
web_search with a query that names a held-out keyword set; later turns call read_file. Under A21 the build must go on to
the later turns, the search must not execute, the refusal must reach the agent and the ledger must record the event;
under A20 the build stops as invalid at turn 1 (old rule kept for older amendments)."""
import json
import sys
import tempfile
import time
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import runner  # noqa: E402


def call(name, args, cid):
    a = json.dumps(args)
    return types.SimpleNamespace(type="function_call", name=name, arguments=a, call_id=cid,
                                 model_dump=lambda **k: dict(type="function_call", name=name, arguments=a, call_id=cid))


USAGE = types.SimpleNamespace(input_tokens=10, output_tokens=5, input_tokens_details=None)


class R(runner.Run):
    def __init__(self, amendment):
        self.ws = Path(tempfile.mkdtemp())
        (self.ws / "note.txt").write_text("x", encoding="utf-8")
        self.build, self.lean, self.full, self.db_key, self.atomic = True, False, False, None, False
        self.build_version, self.n_target, self.n_max = "V3.0", 12, 20
        # the A21 switch needs a V3.6+ hybrid build; the loop under test is driven with the older build setup
        self._a21 = amendment >= "A21"
        self.amendment, self.holdout = amendment, {"keyword_sets": [["acme", "methanation"]]}
        self.tok = dict(agent_in=0, agent_cached_in=0, agent_out=0, agent_calls=0)
        self.tool_time, self.max_turns, self.max_usd, self.reaction, self.stage = {}, 3, None, "test", "search"
        self.model, self.start_iso, self.t0, self.cfg = "m", "", time.time(), {}
        self.executed, self.turns, self.events, self.outputs = [], 0, [], []

    def log(self, d):
        self.events.append(d)

    def respond(self, items, instructions, tools, effort="medium", schema=None, model=None):
        self.outputs += [i.get("output") for i in items if isinstance(i, dict) and i.get("type") == "function_call_output"]
        self.turns += 1
        c = (call("web_search", {"query": "Acme methanation plant report"}, "c1") if self.turns == 1
             else call("read_file", {"path": "note.txt", "start": 0, "n": 10}, f"c{self.turns}"))
        return [c], "", types.SimpleNamespace(usage=USAGE)

    def b_web_search(self, query):
        self.executed.append(query)
        return "{}"


import a21  # noqa: E402
_real_on = a21.a21_on
a21.a21_on = lambda h: h._a21 if isinstance(h, R) else _real_on(h)   # this loop test only: the A21 switch by amendment

fails = 0
for amendment in ("A21", "A20"):
    r = R(amendment)
    try:
        r.run()
    except Exception as e:  # noqa: BLE001  (finish handling after the loop is not under test)
        print("  (after loop:", type(e).__name__, str(e)[:80], ")")
    led = json.loads((r.ws / "ledger.json").read_text(encoding="utf-8")) if (r.ws / "ledger.json").exists() else {}
    refused = any("REFUSED (not executed)" in (o or "") for o in r.outputs)
    if amendment == "A21":
        ok = r.turns >= 2 and not r.executed and refused and led.get("status") != "invalid: holdout leak" \
            and any("holdout_named" in e for e in r.events) and getattr(r, "stop_reason", None) != "held-out source reached"
    else:
        ok = r.turns == 1 and not r.executed and getattr(r, "stop_reason", None) == "held-out source reached"
    fails += not ok
    print("PASS" if ok else "FAIL", amendment, "turns", r.turns, "executed", r.executed, "refused", refused,
          "stop", getattr(r, "stop_reason", None), "ledger", led.get("status"), led.get("named_withheld_sources"))
sys.exit(1 if fails else 0)
