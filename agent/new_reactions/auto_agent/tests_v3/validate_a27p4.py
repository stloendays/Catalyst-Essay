"""A27.4: close-out after a passed model. Replays the hints pdh_a272_d1 (turns 296-299) and pdh_a273_d1 (turns 166, 207)
received in the feedback stage, and the turn at which the turn-budget close-out starts."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import a19
import a274
import development_gate as gate
import engineering_db
import lean_chem

# open items of pdh_a272_d1/evidence_debt.json after the turn-296 chain
A272_OPEN = [
    {"item": "basis.product.C3H6.P_bar", "low": 10.0, "high": 20.0, "cost_swing_pct": 5.4936978044055325,
     "energy_swing_pct": 15.158603929711964, "status": "open"},
    {"item": "basis.utilities.ambient_temperature", "low": 288.15, "high": 308.15, "cost_swing_pct": 5.888093395640916,
     "energy_swing_pct": 42.05399632523486, "status": "open"},
]


def harness(stage, turn, max_turns=300):
    return SimpleNamespace(amendment=gate.VERSION, stage=stage, _turn=turn, max_turns=max_turns, ws=Path("."))


class A274(unittest.TestCase):
    def test_version(self):
        self.assertGreaterEqual(gate.VERSION, a274.VERSION)
        self.assertFalse(a274.on(SimpleNamespace(amendment="A27.3")))

    def test_a272_debts_answered_in_feedback(self):
        items = a274.annotate_debts([dict(x) for x in A272_OPEN])
        for x in items:
            self.assertIn("kept_as_uncertainty", x["handling"])
            self.assertNotIn("web_search", x["handling"])
        nxt = a274.debt_next_action(harness("feedback", 296), items)
        for step in ("resolve_debts", "request_critique", "respond_critiques", "revise_workflow", "finish", "4 turns left"):
            self.assertIn(step, nxt)
        self.assertNotIn("web_search", nxt)

    def test_high_impact_debt_may_be_sourced(self):
        x = a274.annotate_debts([{"item": "reactor.catalyst_life_y", "low": 1, "high": 5, "cost_swing_pct": 27.0,
                                  "status": "open"}])[0]
        self.assertIn("set_stage parameters", x["handling"])
        self.assertIn("kept_as_uncertainty", x["handling"])

    def test_hints_name_tools_of_the_stage(self):
        for stage, turn in (("feedback", 298), ("feedback", 166), ("feedback", 207)):
            h = harness(stage, turn)
            allowed = lean_chem.stage_allowed(stage, hybrid=True)
            self.assertNotIn("web_search", allowed)
            note = engineering_db.query(h, "standard ambient design temperature", ["ambient temperature"]) \
                if hasattr(engineering_db, "query") else None
            for text in filter(None, (a274.knowledge_note(h), (note or {}).get("note"), a274.refusal_hint(h, "web_search"))):
                self.assertIn("resolve_debts", text)
                self.assertNotIn("search the literature or the web", text)
        self.assertEqual(a274.knowledge_note(harness("parameters", 10)),
                         "no verified entry; search the literature or the web")
        self.assertEqual(a274.refusal_hint(harness("model_checks", 10), "web_search"), "")

    def test_budget_closeout_turn(self):
        due = [t for t in range(1, 301) if a274.closeout_due(harness("feedback", t), a19.CLOSEOUT_TURNS)]
        self.assertEqual(due[0], 300 - a19.CLOSEOUT_TURNS)
        h = harness("feedback", 290)
        h._budget_closeout_tried = True
        self.assertFalse(a274.closeout_due(h, a19.CLOSEOUT_TURNS))
        h = harness("feedback", 290)
        h.closeout = {"turn0": 288}
        self.assertFalse(a274.closeout_due(h, a19.CLOSEOUT_TURNS))
        self.assertFalse(a274.closeout_due(SimpleNamespace(amendment="A27.3", _turn=295, max_turns=300),
                                           a19.CLOSEOUT_TURNS))

    def test_runner_wiring(self):
        src = (Path(__file__).resolve().parents[1] / "runner.py").read_text(encoding="utf-8")
        self.assertIn("a274.refusal_hint(self, c.name)", src)
        self.assertIn("a274.closeout_due(self, a19.CLOSEOUT_TURNS)", src)


FLOWSHEET = {  # generic: a feed loop with a feed-effluent exchanger, a recycle and a long fuel return
    "units": [dict(name=n, type=t) for n, t in (
        ("mixer", "other"), ("feed exchanger", "heat_exchanger"), ("fired heater", "furnace"), ("reactor", "reactor"),
        ("effluent compressor", "compressor"), ("flash", "separation"), ("product column", "separation"),
        ("purge splitter", "other"), ("fuel header", "other"))],
    "streams": [dict(name=n, species=sp, **{"from": a, "to": b}) for n, a, b, sp in (
        ("fresh feed", "boundary", "mixer", ["A"]), ("mixed feed", "mixer", "feed exchanger", ["A"]),
        ("warm feed", "feed exchanger", "fired heater", ["A"]), ("hot feed", "fired heater", "reactor", ["A"]),
        ("hot effluent", "reactor", "feed exchanger", ["A", "B", "C"]),
        ("cooled effluent", "feed exchanger", "effluent compressor", ["A", "B", "C"]),
        ("compressed effluent", "effluent compressor", "flash", ["A", "B", "C"]),
        ("light gas", "flash", "fuel header", ["C"]), ("liquid", "flash", "product column", ["A", "B"]),
        ("product", "product column", "boundary", ["B"]), ("bottoms", "product column", "purge splitter", ["A"]),
        ("recycle", "purge splitter", "mixer", ["A"]), ("purge", "purge splitter", "fuel header", ["A"]),
        ("internal fuel", "fuel header", "fired heater", ["A", "C"]),
        ("combustion air", "boundary", "fired heater", ["O2", "N2"]), ("flue gas", "fired heater", "boundary", ["CO2"]))]}


class A274Close(unittest.TestCase):
    def test_bfd_layout(self):
        import bfd
        lay = bfd.layout(FLOWSHEET)
        self.assertEqual(lay["cycles"], {"hot effluent", "recycle"})
        self.assertEqual(lay["longs"], {"internal fuel"})      # the fuel return does not push the heater right
        self.assertEqual(lay["rank"]["reactor"], lay["rank"]["fired heater"] + 1)
        self.assertEqual(bfd._crossings(lay), 0)
        self.assertEqual(bfd._pretty("hydrogen_psa"), "Hydrogen PSA")
        self.assertEqual(bfd._formula("C3H8"), "C$_{3}$H$_{8}$")

    def test_bfd_draw_and_finish_blocker(self):
        import bfd
        with TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "flowsheet.json").write_text(json.dumps(FLOWSHEET), encoding="utf-8")
            (ws / "basis.json").write_text(json.dumps({"product": {"species": "B"}}), encoding="utf-8")
            h = SimpleNamespace(amendment=gate.VERSION, ws=ws)
            self.assertEqual(a274.bfd_errors(h), [a274.BFD_STALE])
            out = json.loads(a274.draw_bfd(h))
            for ext in ("png", "svg", "pdf"):
                self.assertTrue((ws / f"fig_bfd.{ext}").stat().st_size > 1000)
            self.assertEqual(out["crossings"], 0)
            self.assertEqual(a274.bfd_errors(h), [])
            self.assertIn("fig_bfd.png", "\n".join(bfd.report_lines(ws)))

    def test_finish_reruns_deterministic_tools(self):
        state = {"ran": 0}
        h = SimpleNamespace(amendment=gate.VERSION)
        orig = a19._deterministic_tools
        a19._deterministic_tools = lambda h: state.update(ran=state["ran"] + 1) or ["check_model: ok", "draw_bfd: ok"]
        try:
            stale = ["rerun run_analysis on current inputs with a complete costs.csv", "rerun run_sensitivity after input changes"]
            left, log = a274.finish_reruns(h, stale, lambda h: [])
            self.assertEqual((left, state["ran"]), ([], 1))
            real = ["unanswered major: r1:C2"]
            left, log = a274.finish_reruns(h, real, lambda h: real)
            self.assertEqual((left, log, state["ran"]), (real, [], 1))
        finally:
            a19._deterministic_tools = orig

    def test_reactor_heat_message_names_the_source(self):
        import a26
        physics = dict(reactor={"name": "r"}, units=[dict(name="r", type="reactor"),
                                                     dict(name="heater", heat_duty_GJ_per_t=3, purchased_fuel_GJ_per_t=4)],
                       thermal_service_owners={"q": dict(unit="heater", field="heat_duty_GJ_per_t",
                                                         source="purchased_fuel", sink="r")})
        with self.assertRaisesRegex(ValueError, r"source='purchased_fuel'.*source='fuel'"):
            a26.heat_supply(physics, {"heat_GJ_per_t": 3}, set())

    def test_workflow_json_and_plan_refusal(self):
        import build_mode as bm
        import workflow
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from validate_a15 import valid_nodes
        with TemporaryDirectory() as tmp:
            workflow.plan(tmp, valid_nodes(), bm.STAGES)
            self.assertEqual(json.loads((Path(tmp) / "workflow.json").read_text(encoding="utf-8"))["revision"], 1)
            with self.assertRaisesRegex(ValueError, r"revision 1, workflow.json.*'report': 'planned'.*revise_workflow"):
                workflow.plan(tmp, valid_nodes(), bm.STAGES)


if __name__ == "__main__":
    unittest.main()
