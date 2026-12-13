"""A33 offline checks: internal fuel first, reactant loss, harness-printed report numbers, numeric elasticity base.
The archived-run replay is tests_v3/replay_a33.py (machine-specific paths); this file uses synthetic inputs."""
from pathlib import Path
import json
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import a19_tools
import a33
import development_gate as gate

REACTION = {"product": "H2", "nu": {"NH3": -2, "N2": 1, "H2": 3}}


def plant(out, units, fed=None):
    return {"physics": {"units": units, "boundary": {"in_t_per_t": fed or {"NH3": 5.7}, "out_t_per_t": out}}}


class A33(unittest.TestCase):
    def test_version(self):
        self.assertTrue(gate.at_least(gate.VERSION, 33))
        self.assertTrue(a33.on(SimpleNamespace(amendment="A33")))
        self.assertFalse(a33.on(SimpleNamespace(amendment="A32")))

    def test_tail_gas_out_and_electric_heat_fails(self):
        units = [dict(name="trim heater", type="other", heat_duty_GJ_per_t=24.1, electricity_GJ_per_t=24.4,
                      purchased_energy_GJ_per_t=64.1),
                 dict(name="PSA", type="separation", power_GJ_per_t=5.9, electricity_GJ_per_t=5.9)]
        ref = plant({"H2": 1.05, "N2": 4.7, "NH3": 0.2}, units)
        bad = a33.internal_fuel_failures(ref, REACTION)
        self.assertEqual(len(bad), 1)
        self.assertIn("trim heater 24.4", bad[0])
        self.assertNotIn("PSA", bad[0].split("process heat")[1])     # shaft work is not bought heat

    def test_burned_tail_gas_passes(self):
        units = [dict(name="furnace", type="furnace", internal_fuel_GJ_per_t=24.2, heat_duty_GJ_per_t=20.6),
                 dict(name="trim heater", type="other", heat_duty_GJ_per_t=11.0, electricity_GJ_per_t=11.0)]
        ref = plant({"H2": 1.04, "N2": 4.7, "NH3": 0.2}, units)
        self.assertEqual(a33.internal_fuel_failures(ref, REACTION), [])

    def test_fuel_out_without_bought_heat_passes(self):
        units = [dict(name="cooler", type="heat_exchanger", heat_duty_GJ_per_t=5.0, cooling_duty_GJ_per_t=5.0,
                      electricity_GJ_per_t=0.1)]
        self.assertEqual(a33.internal_fuel_failures(plant({"H2": 1.2}, units), REACTION), [])

    def test_purchased_fuel_counts(self):
        units = [dict(name="charge heater", type="furnace", purchased_fuel_GJ_per_t=28.7, internal_fuel_GJ_per_t=0.2)]
        rx = {"product": "C3H6", "nu": {"C3H8": -1, "C3H6": 1, "H2": 1}}
        bad = a33.internal_fuel_failures(plant({"C3H6": 1.0, "H2": 0.05}, units, {"C3H8": 1.1}), rx)
        self.assertEqual(len(bad), 1)

    def test_reactant_loss(self):
        rx = {"product": "CH3OH", "nu": {"CO2": -1, "H2": -3, "CH3OH": 1, "H2O": 1}}
        ok = plant({"CH3OH": 1.0, "CO2": 0.1, "H2": 0.01}, [], {"CO2": 1.5, "H2": 0.2})
        self.assertEqual(a33.reactant_loss_failures(ok, rx), [])
        bad = plant({"CH3OH": 1.0, "CO2": 0.5, "H2": 0.08}, [], {"CO2": 2.0, "H2": 0.3})
        msgs = a33.reactant_loss_failures(bad, rx)
        self.assertEqual(len(msgs), 2)
        self.assertIn("25% of the fresh CO2", msgs[0])

    def test_reactant_burned_as_fuel_is_not_lost(self):
        units = [dict(name="furnace", type="furnace", internal_fuel_GJ_per_t=30.0)]
        ref = plant({"H2": 1.0, "NH3": 1.2}, units, {"NH3": 7.0})
        self.assertEqual(a33.reactant_loss_failures(ref, REACTION), [])

    def test_harness_report_numbers_count(self):
        with TemporaryDirectory() as tmp:
            ws = Path(tmp)
            agent = "selectivity contributes -3300.518 USD/t of its -3295.501 USD/t difference"
            (ws / "report_fields.json").write_text(json.dumps({"interpretation": agent}), encoding="utf-8")
            (ws / "report.md").write_text("# Report\n\nh-In2O3-R vs the reference (difference -3295.501 USD/t): "
                                          "selectivity -3300.518\n\n## Interpretation\n\n" + agent + "\n"
                                          "Invented 1234.567 here only.\n", encoding="utf-8")
            self.assertEqual(a19_tools.unmatched_numbers(ws, agent), [])
            self.assertEqual(a19_tools.unmatched_numbers(ws, "a made-up 777.123 USD/t"), ["777.123"])
            self.assertNotIn(-3295.501 * 2, a33.harness_report_numbers(ws))

    def test_elasticity_base_numeric(self):
        src = (Path(__file__).resolve().parents[1] / "build_mode.py").read_text(encoding="utf-8")
        self.assertIn("step(float(base[field]))", src)
        self.assertIn("a33.reference_failures(ref", src)


if __name__ == "__main__":
    unittest.main()
