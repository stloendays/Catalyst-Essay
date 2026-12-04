"""A28 decision regressions, including the normal sensitivity tool and rendered report."""

import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import a19
import a20
import a25
import build_mode
import sensitivity_decision as sd


def record(i, name):
    return dict(paper="paper_a", idx=i, catalyst=name, page=12, location=f"Table 2, row {i}")


class Model:
    def __init__(self):
        self.PARAMS = {"feed_price": 2}
        self.plant_calls = 0

    def reference(self):
        return dict(cost_usd_per_t=500, balances={"energy_GJ_per_t": 3})

    def plant_cost(self, rec):
        self.plant_calls += 1
        i, scenario = rec["idx"], self.PARAMS["feed_price"]
        costs = {4: {1: 130, 2: 100, 3: 130},
                 0: {1: 108, 2: 103, 3: 108},
                 1: {1: 100, 2: math.nan, 3: math.nan}}
        return dict(cost_usd_per_t=costs[i][scenario] if i in costs else 170 + i)


class Harness(build_mode.BuildMixin):
    build_version = "V3.6-hybrid-workflow"

    def __init__(self, ws, amendment):
        self.ws, self.amendment = ws, amendment
        self.model = Model()

    def _records(self):
        names = {0: "complete record", 1: "partial record", 4: "full nominal winner"}
        return [record(i, names.get(i, f"candidate {i}")) for i in range(100)]

    def _parameters(self):
        return {"feed_price": dict(value=2, evidence=dict(type="assumption", low=1, high=3))}

    def _load_model(self):
        return self.model

    def _fingerprint(self):
        return "inputs"


class SensitivityDecisionTests(unittest.TestCase):
    def test_thinned_panel_and_cached_normal_entry(self):
        with TemporaryDirectory() as folder:
            ws = Path(folder)
            legacy, current = (Harness(ws, version) for version in ("A27.6", sd.VERSION))
            best = dict(record(4, "full nominal winner"), cost=100)
            (ws / "analysis.json").write_text(json.dumps(dict(input_fingerprint="inputs", n_usable=100, cheapest=best)))
            (ws / "costs.csv").touch()
            legacy_reply = legacy.b_run_sensitivity()
            sens = ws / "sensitivity.json"
            legacy_file = json.loads(sens.read_text(encoding="utf-8"))
            self.assertFalse(a25.checkpoint(current, "run_sensitivity"))

            self.assertEqual(current.b_run_sensitivity(), legacy_reply)
            current_file = json.loads(sens.read_text(encoding="utf-8"))
            d = current_file.pop("scenario_decision")
            self.assertEqual(current_file, legacy_file)
            self.assertEqual(legacy.model.plant_calls, 3 * 80)
            self.assertEqual(current.model.plant_calls, 3 * 81)
            self.assertTrue(d["added_full_nominal_record"])
            self.assertTrue(d["nominal_matches_full_ranking"])
            self.assertEqual(d["nominal"]["record"]["idx"], 4)
            self.assertEqual(d["nominal"]["worst_case"]["regret_usd_per_t"], 30)
            self.assertEqual(d["minimax"]["record"]["idx"], 0)
            self.assertEqual(d["minimax"]["worst_case"]["regret_usd_per_t"], 8)
            self.assertEqual(d["minimax"]["worst_case"]["best_record"]["idx"], 1)
            self.assertEqual(d["minimax"]["record"]["location"], "Table 2, row 0")
            self.assertEqual(d["nominal_premium_usd_per_t"], 3)
            self.assertEqual(d["worst_case_savings_usd_per_t"], 22)
            self.assertEqual(d["n_complete_records"], 80)
            self.assertEqual(current.model.PARAMS["feed_price"], 2)

            report = "\n".join(a19._scenario_decision_lines(d))
            self.assertIn("reduces the worst observed premium by 22.0 USD/t", report)
            self.assertIn("`feed_price` low", report)
            self.assertTrue(a25.checkpoint(current, "run_sensitivity"))
            current.b_run_sensitivity()
            self.assertEqual(current.model.plant_calls, 3 * 81)

    def test_failed_scenarios_and_record_identity(self):
        same_label = [record(0, "nickel"), record(1, "nickel")]
        nominal = (dict(side="nominal"), [100, 105], {})
        failure = dict(code="evaluation_error", detail="ValueError: heat demand must be positive")
        low = (dict(parameter="feed_price", side="low", value=1), [math.nan, 102], {0: failure})
        high = (dict(parameter="activity", side="high"), [-1, math.inf], {})
        kwargs = dict(n_total=2, analysis_best=("paper_a", 0), added_nominal=False)
        d = sd.compare(same_label, [nominal, low, high], [], **kwargs)
        self.assertEqual(d["n_requested_endpoints"], 2)
        self.assertEqual(d["n_evaluated_endpoints"], 1)
        self.assertEqual(d["excluded_scenarios"][0]["reason"], "no_evaluable_record")
        self.assertEqual(d["minimax"]["record"]["idx"], 1)
        self.assertEqual(d["minimax"]["worst_case"]["regret_usd_per_t"], 5)
        self.assertIsNone(d["nominal"]["worst_case"])
        self.assertIsNone(d["worst_case_savings_usd_per_t"])
        self.assertEqual(d["nominal"]["failed_evaluations"], [dict(scenario=low[0], **failure)])
        self.assertEqual(sd.reviewer_failure(d)["detail"], failure["detail"])
        self.assertIn(failure["detail"], "\n".join(a19._scenario_decision_lines(d)))

        self.assertEqual(sd.compare(same_label, [nominal, high], [], **kwargs)["status"], "no_feasible_endpoint")
        other = (dict(parameter="feed_price", side="high"), [90, math.nan], {})
        self.assertEqual(sd.compare(same_label, [nominal, low, other], [], **kwargs)["status"], "no_common_record")
        self.assertEqual(sd.compare(same_label, [(nominal[0], high[1], {}), low], [], **kwargs)["status"], "no_nominal_cost")

    def test_existing_review_receives_only_a_current_failure(self):
        with TemporaryDirectory() as folder:
            ws = Path(folder)
            h = Harness(ws, sd.VERSION)
            h.tok = {}
            h.log = lambda entry: None
            failure = dict(code="evaluation_error", detail="ValueError: negative duty",
                           scenario=dict(parameter="heat.recovery", side="high", value=.95))
            data = dict(method=sd.METHOD, nominal=dict(record=record(4, "full nominal winner"),
                                                      failed_evaluations=[failure]))
            checklist = [dict(id=cid, verdict="pass") for cid, _ in a20.checklist_for(h)]
            for fp in ("stale_inputs", "inputs"):
                (ws / "sensitivity.json").write_text(json.dumps(dict(input_fingerprint=fp, scenario_decision=data)))
                with patch.object(a20, "program_checks", return_value=dict(checks={}, issues=[])), \
                     patch.object(a20, "sample_records", return_value=[]), \
                     patch.object(h, "_critic_call", create=True, return_value=(dict(checklist=checklist), 1, 1)) as critic:
                    a20.request_critique(h)
                critic.assert_called_once()
                actual = critic.call_args.args[0].get("nominal_sensitivity_evaluation_failure")
                self.assertEqual(actual, sd.reviewer_failure(data) if fp == "inputs" else None)
            self.assertFalse(sd.enabled(Harness(ws, "A9")))

    def test_evaluation_error_points_to_the_workspace_model(self):
        with TemporaryDirectory() as folder:
            ws = Path(folder)
            program = compile("raise ValueError('negative duty')", str(ws / "model.py"), "exec")
            try:
                exec(program, {})
            except ValueError as exc:
                failure = sd.evaluation_error(exc, ws)
            self.assertEqual(failure["location"], "model.py:1")
            self.assertEqual(failure["detail"], "ValueError: negative duty")


if __name__ == "__main__":
    unittest.main()
