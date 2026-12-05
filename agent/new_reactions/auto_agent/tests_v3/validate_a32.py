"""A32 offline checks: feed-pressure routing of reactants only, catalyst-inventory saturation, workflow messages.
The archived-run replay is tests_v3/replay_a32.py (machine-specific paths); this file uses synthetic inputs."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import a26
import a32
import development_gate as gate


def fired_plant():
    """Liquid NH3 pumped to a 25 bar cracker heated by a tail-gas furnace that burns ambient air (the design
    nh3dec_a31_r3 had before turn 224)."""
    units = [dict(name="feed pump", type="pump", P_in_bar=10.0, P_out_bar=26.0, shaft_power_GJ_per_t=0.02),
             dict(name="cracker", type="reactor"),
             dict(name="air blower", type="compressor", P_in_bar=1.01325, P_out_bar=1.2, shaft_power_GJ_per_t=0.1),
             dict(name="furnace", type="furnace")]
    physics = dict(units=units, reactor=dict(name="cracker", P_bar=25.0),
                   boundary=dict(in_t_per_t={"NH3": 5.7, "O2": 2.0, "N2": 6.6}))
    streams = [dict(name="nh3", species=["NH3"], **{"from": "boundary", "to": "feed pump"}),
               dict(name="feed", species=["NH3"], **{"from": "feed pump", "to": "cracker"}),
               dict(name="air", species=["O2", "N2"], **{"from": "boundary", "to": "air blower"}),
               dict(name="air2", species=["O2", "N2"], **{"from": "air blower", "to": "furnace"})]
    feeds = {"NH3": (10.0, 298.15), "O2": (1.01325, 298.15), "N2": (1.01325, 298.15)}
    return physics, dict(streams=streams), feeds


class A32(unittest.TestCase):
    def test_version(self):
        self.assertTrue(gate.at_least(gate.VERSION, 32))
        self.assertTrue(a32.on(SimpleNamespace(amendment="A32")))
        self.assertFalse(a32.on(SimpleNamespace(amendment="A31")))

    def test_feed_routes_reactants_only(self):
        physics, flowsheet, feeds = fired_plant()
        old = a26.feed_routes(physics, flowsheet, feeds)
        self.assertFalse(old["O2"]["passed"])          # A26-A31: combustion air "must reach" the cracker
        self.assertTrue(old["NH3"]["passed"])
        new = a26.feed_routes(physics, flowsheet, feeds, a32.reactants({"nu": {"NH3": -2, "N2": 1, "H2": 3}}))
        self.assertEqual(set(new), {"NH3"})
        self.assertTrue(new["NH3"]["passed"])
        physics["units"][0]["P_out_bar"] = 12.0           # a real shortfall of the reactant is still caught
        self.assertFalse(a26.feed_routes(physics, flowsheet, feeds, {"NH3"})["NH3"]["passed"])

    def test_inventory_saturation(self):
        out = dict(physics=dict(units=[dict(type="reactor", catalyst_kg=1234.5)]), operating=dict(per_pass_conversion=0.3))
        key = a32.inventory_key(out)
        self.assertEqual(key, (1234.5, 0.3))
        clamped = {key: {"p1|a": 1.0, "p2|b": 9.1}}
        self.assertEqual(len(a32.saturation_failures(clamped)), 1)
        self.assertIn("never use them as min/max bounds", a32.saturation_failures(clamped)[0])
        self.assertEqual(a32.saturation_failures({key: {"p1|a": 1.0}}), [])            # one catalyst, many records
        self.assertEqual(a32.saturation_failures({key: {"p1|a": 1.0, "p2|b": 2.0}}), [])  # similar activity
        self.assertEqual(a32.saturation_failures({(0.0, 0.3): {"p1|a": 1.0, "p2|b": 9.0}}), [])  # no inventory

    def test_workflow_messages(self):
        self.assertEqual(a32.RECORD_ALIASES["X"], "key_conversion")
        self.assertIn("task_card.json", a32.task_card_hint("basis.capacity_t_per_y.evidence"))
        self.assertEqual(a32.task_card_hint("basis.feeds.NH3.P_bar.evidence"), "")
        with TemporaryDirectory() as tmp:
            (Path(tmp) / "decisions.jsonl").write_text("", encoding="utf-8")
            self.assertIn("decisions.jsonl", a32.missing_file(Path(tmp), "decisions.json"))

    def test_physics_gate_names_missing_field(self):
        src = (Path(__file__).resolve().parents[1] / "physics_gate.py").read_text(encoding="utf-8")
        self.assertEqual(src.count("missing field {e} (every unit in physics.units carries it"), 2)


if __name__ == "__main__":
    unittest.main()
