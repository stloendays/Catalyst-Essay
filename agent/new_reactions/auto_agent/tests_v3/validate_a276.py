"""A27.6 regressions for exact cached solves and parallel descriptor mapping."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import atomic_layer
import a22_impact
import build_mode
import correlations
import mkm_solver
import runner


class Regression(unittest.TestCase):
    def test_impact_map_tracks_the_current_source_declaration(self):
        with TemporaryDirectory() as folder:
            ws = Path(folder)
            sources = ws / "sources.csv"
            params = {"separator.duty": 2.}
            model = SimpleNamespace(PARAMS=params, reference=lambda: {"cost_usd_per_t": params["separator.duty"]})
            sources.write_text("parameter,value,type\nseparator.duty,2,assumption\n", encoding="utf-8")
            a22_impact.compute(ws, model, model.reference(), [], input_fingerprint="before")
            self.assertTrue(a22_impact.high_assumptions(ws, "before"))
            self.assertFalse(a22_impact.high_assumptions(ws, "after"))
            sources.write_text("parameter,value,type\nseparator.duty,2,published\n", encoding="utf-8")
            a22_impact.compute(ws, model, model.reference(), [], input_fingerprint="after")
            self.assertFalse(a22_impact.high_assumptions(ws, "after"))
            self.assertEqual(json.loads((ws / a22_impact.FILE).read_text(encoding="utf-8"))["high"][0]["type"], "published")

    def test_saturation_enthalpy_lookup_uses_process_temperature_and_exact_log(self):
        with TemporaryDirectory() as folder:
            h = build_mode.BuildMixin()
            h.ws, h.amendment = Path(folder), "A27.6"
            args = ("propylene", ["Hvap_J_mol"])
            warmer = json.loads(h.b_lookup_property(*args, T_K=326.))["values"]["Hvap_J_mol"]
            cooler = json.loads(h.b_lookup_property(*args, T_K=300.))["values"]["Hvap_J_mol"]
            self.assertLess(warmer["value"], cooler["value"])
            self.assertEqual(warmer["unit"], "J/mol")
            self.assertNotEqual(warmer["id"], cooler["id"])
            self.assertEqual(json.loads(h.b_lookup_property(*args, T_K=400.))["missing"], ["Hvap_J_mol"])
            row = dict(warmer["sources_row"], parameter="separator.duty", value=warmer["value"] / 1000., unit="kJ/mol")
            self.assertFalse(correlations.source_failures(h.ws, [row]))
            self.assertTrue(correlations.source_failures(h.ws, [dict(row, value=18.468)]))

    def test_steady_state_cache_keeps_pressure_and_results_independent(self):
        spec = dict(species={"A*": 1}, gases={"A2": 4., "B2": 1.}, T_K=600.,
                    overall={"A2": -1, "B2": 1}, steps=[
                        dict(stoich={"A2": -1, "*": -2, "A*": 2}, Ea=0., dE=0., prefactor=1.),
                        dict(stoich={"A*": -2, "B2": 1, "*": 2}, Ea=0., dE=0., prefactor=1.),
                    ])
        expected = mkm_solver.solve(spec, drc=False)
        with mkm_solver.reuse_solutions(), patch.object(mkm_solver, "root", wraps=mkm_solver.root) as root:
            first = mkm_solver.solve(spec, drc=False)
            calls = root.call_count
            first["coverages"]["A*"] = 0.
            self.assertEqual(mkm_solver.solve(spec, drc=False), expected)
            self.assertEqual(root.call_count, calls)
            spec["gases"]["A2"] = 1.
            self.assertAlmostEqual(mkm_solver.solve(spec, drc=False)["TOF"], 0.)
            self.assertGreater(root.call_count, calls)
        with patch.object(mkm_solver, "root", wraps=mkm_solver.root) as root:
            mkm_solver.solve(spec, drc=False)
            self.assertGreater(root.call_count, 0)

    def test_grouped_workers_keep_each_records_inputs_and_order(self):
        with TemporaryDirectory() as folder:
            ws = Path(folder)
            (ws / "atomic.py").write_text(
                "DESCRIPTORS = {'X': {'value': 0.5}}\n"
                "def rate_from_descriptor(d, record):\n"
                "    return record['loading'] * (2.0 - (d - 0.25)**2)\n",
                encoding="utf-8",
            )
            atomic = atomic_layer.load_atomic(ws)
            grid = np.linspace(0., 1., 201)
            rows = [(i, dict(T_K=700. + i % 4, P_bar=1., loading=1. + i / 20.,
                             r=1.6 + i / 20., catalyst="X", idx=i), "X") for i in range(32)]
            serial = atomic_layer._map_lab_descriptors(atomic, ws, grid, rows, parallel=False)
            parallel = atomic_layer._map_lab_descriptors(atomic, ws, grid, rows, parallel=True)
            self.assertEqual(parallel, serial)

    def test_worker_wait_allows_the_tool_deadline_to_interrupt(self):
        with TemporaryDirectory() as folder:
            ws = Path(folder)
            (ws / "atomic.py").write_text(
                "import time\nDESCRIPTORS = {'X': {'value': 0.5}}\n"
                "def rate_from_descriptor(d, record):\n"
                "    time.sleep(15)\n    return 1.0\n", encoding="utf-8",
            )
            atomic = atomic_layer.load_atomic(ws)
            rows = [(i, {"T_K": 450. + i % 4, "P_bar": 1., "r": 1., "catalyst": "X"}, "X") for i in range(32)]
            start = time.monotonic()
            with self.assertRaises(runner.ToolTimeout):
                runner.run_with_deadline(
                    lambda: atomic_layer._map_lab_descriptors(atomic, ws, np.linspace(0., 1., 5), rows, parallel=True), 2.,
                )
            self.assertLess(time.monotonic() - start, 10.)

    def test_timeout_is_retried_after_scientific_inputs_change(self):
        h = build_mode.BuildMixin()
        h.amendment = "A27.6"
        h._three_optima_timed_out = "original"
        h._fingerprint = lambda: "original"
        with patch.object(build_mode.a25, "checkpoint", side_effect=lambda _, tool: tool == "run_analysis"), \
                patch.object(atomic_layer, "three_optima", return_value={"ok": True}) as solve:
            self.assertIn("timed out on these same inputs", h.b_run_three_optima())
            solve.assert_not_called()
            h._fingerprint = lambda: "corrected"
            self.assertEqual(h.b_run_three_optima(), '{"ok": true}')
            solve.assert_called_once_with(h)


if __name__ == "__main__":
    unittest.main()
