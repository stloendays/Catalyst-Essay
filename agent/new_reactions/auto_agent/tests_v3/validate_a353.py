"""A35.3 offline checks: upstream outages are waited out on the same route and every build ends with a terminal ledger.

Reproduces the A35.2 campaign failure (2026-12-14): API-YES returned 502 '连接上游失败' for about two hours, builds died
after four quick retries without a terminal ledger, and connection errors were read as quota exhaustion."""
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest

HERE = Path(__file__).resolve().parents[1]
os.environ.setdefault("LLM_POLICY_FILE", str(Path(tempfile.mkdtemp()) / "none.json"))
os.environ["LLM_SPEND_FILE"] = str(Path(tempfile.mkdtemp()) / "spend.json")
sys.path[:0] = [str(HERE), str(HERE / "holdout"), str(HERE.parents[1] / "extraction")]
import httpx  # noqa: E402
import openai  # noqa: E402
import llm_route as L  # noqa: E402

RUNS = Path(os.environ.get("AGENT_RUNS", r"D:\agent_runs"))
A352 = [f"{rx}_a352_r{i}" for rx in ("nh3dec", "nh3", "meoh") for i in (1, 2, 3)]
UPSTREAM = ("Error code: 502 - {'error': {'message': '连接上游失败：fetch failed（Connect Timeout Error (attempted address: "
            "chatgpt.com:443, timeout: 10000ms)） → https://chatgpt.com/backend-api/codex/responses', "
            "'type': 'api_yes_proxy_error', 'code': 502}}")


def status_error(cls, code, message):
    response = httpx.Response(code, request=httpx.Request("POST", "http://127.0.0.1:8788/v1/responses"))
    return cls(message, response=response, body=None)


class Classification(unittest.TestCase):
    def test_upstream_outage_is_transient_not_exhausted(self):
        e = status_error(openai.InternalServerError, 502, UPSTREAM)
        self.assertTrue(L.is_transient(e))
        self.assertFalse(L.is_exhausted(e))
        conn = openai.APIConnectionError(request=httpx.Request("POST", "http://127.0.0.1:8788/v1/responses"))
        self.assertTrue(L.is_transient(conn))
        self.assertFalse(L.is_exhausted(conn), "a connection error must not mark the personal route exhausted")
        self.assertTrue(L.is_transient(httpx.RemoteProtocolError("peer closed connection")))
        self.assertTrue(L.is_transient(RuntimeError("stream ended without a final response")))

    def test_quota_and_credential_still_switch_route(self):
        limit = status_error(openai.RateLimitError, 429,
                             "Error code: 429 - {'type': 'usage_limit_reached', 'resets_at': 1767000000}")
        self.assertFalse(L.is_transient(limit))
        self.assertTrue(L.is_exhausted(limit))
        refused = status_error(openai.InternalServerError, 502, "连接上游失败：upstream 401 unauthorized: token expired")
        self.assertFalse(L.is_transient(refused))
        self.assertTrue(L.is_exhausted(refused))
        bad = status_error(openai.BadRequestError, 400, "Invalid schema for function 'x'")
        self.assertFalse(L.is_transient(bad) or L.is_exhausted(bad))

    def test_a352_trace_errors_replay(self):
        lines = []
        for name in A352:
            trace = RUNS / name / "trace.jsonl"
            if trace.is_file():
                lines += [json.loads(x)["error"] for x in trace.read_text(encoding="utf-8").splitlines()
                          if '"error"' in x and x.startswith("{")]
        if not lines:
            self.skipTest("A35.2 workspaces not on this machine")
        upstream = [x for x in lines if "502" in x]
        self.assertGreaterEqual(len(upstream), 20)
        for text in upstream:
            self.assertTrue(L.is_transient(status_error(openai.InternalServerError, 502, text.split(": ", 1)[1])), text)
        print(f"A35.2 trace replay: {len(upstream)}/{len(lines)} logged errors are upstream 502s, all transient")


class Waiting(unittest.TestCase):
    def setUp(self):
        self.saved = L.OUTAGE_STEPS_S, L.OUTAGE_MAX_S, L.make_client
        L.OUTAGE_STEPS_S = (0.02,)
        L.make_client = lambda route, model: types.SimpleNamespace(_route=route)
        L.SPEND_FILE.unlink(missing_ok=True)

    def tearDown(self):
        L.OUTAGE_STEPS_S, L.OUTAGE_MAX_S, L.make_client = self.saved

    def test_outage_waited_on_same_route(self):
        L.OUTAGE_MAX_S = 5.0
        router, calls, w0 = L.Router("m"), [], L.waited_s()
        first = router.client._route

        def fn(client):
            calls.append(client._route)
            if len(calls) < 4:
                raise status_error(openai.InternalServerError, 502, UPSTREAM)
            return "ok"
        self.assertEqual(router.call(fn), "ok")
        self.assertEqual(set(calls), {first}, "an outage must not move the build to the fallback route")
        self.assertNotIn("first_exhausted_at", L._spend())
        self.assertGreater(L.waited_s() - w0, 0.05, "outage time is waiting time")

    def test_outage_on_fallback_returns_to_reset_first_route(self):
        import time
        L.OUTAGE_MAX_S = 5.0
        router = L.Router("m")
        router._next(Exception("Error code: 429 - {'type': 'usage_limit_reached', 'resets_at': %d}" % (time.time() - 120)))
        self.assertNotEqual(router.client._route, router.first)
        calls = []

        def fn(client):
            calls.append(client._route)
            if len(calls) == 1:
                raise status_error(openai.InternalServerError, 502, UPSTREAM)
            return "ok"
        self.assertEqual(router.call(fn), "ok")
        self.assertEqual(calls[-1], router.first)

    def test_long_outage_raises(self):
        L.OUTAGE_MAX_S = 0.06
        router = L.Router("m")

        def fn(client):
            raise status_error(openai.InternalServerError, 502, UPSTREAM)
        with self.assertRaises(L.UpstreamOutage):
            router.call(fn)


class TerminalLedger(unittest.TestCase):
    def fake_run(self, status):
        ws = Path(tempfile.mkdtemp())
        if status:
            (ws / "ledger.json").write_text(json.dumps({"status": status}), encoding="utf-8")
        run = types.SimpleNamespace(ws=ws, logged=[])
        run.log = run.logged.append
        run.write_ledger = lambda s: (ws / "ledger.json").write_text(
            json.dumps({"status": s, "stop_reason": run.stop_reason}), encoding="utf-8")
        return run

    def ledger(self, run):
        return json.loads((run.ws / "ledger.json").read_text(encoding="utf-8"))

    def test_outage_and_crash_statuses(self):
        import runner
        run = self.fake_run("running")
        self.assertEqual(runner.close_after_exception(run, L.UpstreamOutage("x")), runner.OUTAGE_EXIT)
        self.assertEqual(self.ledger(run), {"status": "interrupted: upstream outage", "stop_reason": "upstream outage"})
        run = self.fake_run(None)
        self.assertIsNone(runner.close_after_exception(run, ValueError("bad record")))
        self.assertEqual(self.ledger(run)["status"], "error: ValueError")
        run = self.fake_run("finished")
        runner.close_after_exception(run, OSError("report write failed after the ledger"))
        self.assertEqual(self.ledger(run)["status"], "finished", "a terminal ledger is never overwritten")
        run = self.fake_run("running")
        self.assertEqual(runner.close_after_exception(run, SystemExit("no route serves gpt-5.6-sol")), runner.OUTAGE_EXIT)
        self.assertIsNone(runner.close_after_exception(self.fake_run("running"), SystemExit(0)))

    def test_campaign_classification(self):
        import run_a276_campaign as driver
        self.assertEqual(driver.classify(75, "interrupted: upstream outage", ""), "external interruption")
        self.assertEqual(driver.classify(1, "error: RuntimeError", "Traceback"), "error: RuntimeError")
        self.assertEqual(driver.classify(0, "finished", ""), "finished")
        self.assertEqual(driver.classify(1, "running", "RuntimeError: LLM call failed 4 times"),
                         "process ended without terminal ledger")
        self.assertEqual(driver.classify(1, None, "openai.InternalServerError: Error code: 502 - x"),
                         "external interruption")

    def test_versions(self):
        import a35
        import development_gate
        import run_a36_campaign as c
        import run_a36_new_campaign as n
        self.assertTrue(development_gate.at_least(development_gate.VERSION, 36))
        self.assertTrue(a35.on(types.SimpleNamespace(amendment="A36")) and a35.revision_351("A36"))
        self.assertEqual(c.Campaign.version, "A36")                  # the historical series run of 2026-12-14
        self.assertEqual(n.Campaign.version, development_gate.VERSION)  # the new-reaction series uses this release


if __name__ == "__main__":
    unittest.main(verbosity=2)
