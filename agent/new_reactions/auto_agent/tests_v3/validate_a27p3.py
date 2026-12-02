"""Reproduce the multi-reactor diagnostic and the development-before-blind launch gate offline."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import a26
import a22
import development_gate as gate
import runner
from types import SimpleNamespace


class Regression(unittest.TestCase):
    def test_separator_pressure_shapes(self):
        unit = dict(type="separation", name="splitter", energy_method="unitops.separator_energy", P_in_bar=20.)
        out = {"physics": {"units": [unit]}}
        for values, passes in (([20., 1.], True), ([{"P_out_bar": 20}, {"P_out_bar": 1}], True),
                               ({"product": 20, "tail": 1}, True), ([1., 1.], False),
                               ([None, 1.], False), ([float("nan"), 1.], False), (20., False)):
            with self.subTest(values=values):
                unit["outlet_pressures"] = values
                self.assertEqual(not a22.separator_failures(out, structured_only=False), passes)

    def test_two_reactors(self):
        physics = dict(reactor={}, units=[dict(name=n, type="reactor") for n in ("main", "guard")],
                       thermal_service_owners={"heat": dict(unit="heater", field="heat_duty_GJ_per_t",
                                                           source="fuel", sink="main")})
        physics["units"].append(dict(name="heater", heat_duty_GJ_per_t=3, purchased_fuel_GJ_per_t=4))
        reaction = {"heat_GJ_per_t": 3}
        with self.assertRaisesRegex(ValueError, r"physics.reactor.name.*main.*guard"):
            a26.heat_supply(physics, reaction, set())
        physics["reactor"]["name"] = "main"
        self.assertEqual(a26.heat_supply(physics, reaction, set()), 3)
        physics["thermal_service_owners"]["heat"]["sink"] = "guard"
        with self.assertRaisesRegex(ValueError, "sink='main'"):
            a26.heat_supply(physics, reaction, set())

    def test_launch_gate(self):
        with TemporaryDirectory() as tmp, patch.object(runner, "AGENT_ROOT", Path(tmp)):
            root = Path(tmp)
            digest = gate.harness_digest()
            for rxn, atomic in gate.DEVELOPMENT.items():
                ws = root / f"{rxn}_a273_d1"
                ws.mkdir()
                stamp = dict(amendment=gate.VERSION, reaction_key=rxn, atomic=atomic,
                             prospective=True, harness_sha256=digest)
                (ws / "build_version.json").write_text(json.dumps(stamp))
                (ws / "model_check.json").write_text('{"passed":true}')
                (ws / "ledger.json").write_text(json.dumps({"status":"finished" if atomic else "turn limit"}))
            for blind in gate.BLIND:
                with self.assertRaisesRegex(ValueError, "pdh development"):
                    runner.Run("blind", "unused", "unused", 1, build=blind)
            self.assertFalse((root / "blind").exists())
            (ws / "ledger.json").write_text('{"status":"finished"}')
            gate.require(root, gate.VERSION, digest)
            for key, value in (("prospective", False), ("atomic", True), ("amendment", "A27.2"),
                               ("harness_sha256", "outdated"), ("reaction_key", "ch4")):
                with self.subTest(key=key):
                    (ws / "build_version.json").write_text(json.dumps({**stamp, key:value}))
                    with self.assertRaisesRegex(ValueError, "pdh development"):
                        gate.require(root, gate.VERSION, digest)

    def test_finish_refusal_lists_next_tools(self):
        with TemporaryDirectory() as tmp:
            h = SimpleNamespace(ws=Path(tmp), _fingerprint=lambda: "test")
            blockers = ["mandatory workflow node not validated: interface_check",
                        "missing evidence_debt.json", "missing critique.json"]
            message = runner.completion_guidance(h, blockers)
            for tool in ("check_model", "set_stage feedback", "request_critique", "revise_workflow"):
                self.assertIn(tool, message)
            self.assertIn("interface_check", message)
            self.assertIn("Call finish", runner.completion_guidance(h, []))


if __name__ == "__main__":
    unittest.main()
