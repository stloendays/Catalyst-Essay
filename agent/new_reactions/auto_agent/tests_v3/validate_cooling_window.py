"""No process outlet temperature may be refused both as cooling water (unitops.cooling_utility) and as refrigeration
(physics_gate ledger check). pdh_a21_d2 (2026-11-27) set ambient 308.15 K; outlets of 313-318 K were refused by both,
because the gate assumed 298.15 K, and four check rounds were lost. For ambients 288-318 K and outlets 280-360 K, at
least one medium must be accepted by both sides, and the medium unitops picks automatically must pass the gate."""
import importlib.util
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if os.environ.get("PG_FILE"):            # replay against another physics_gate.py (e.g. the version before the fix)
    _s = importlib.util.spec_from_file_location("physics_gate", os.environ["PG_FILE"])
    pg = importlib.util.module_from_spec(_s)
    sys.modules["physics_gate"] = pg
    _s.loader.exec_module(pg)
else:
    import physics_gate as pg  # noqa: E402
import unitops  # noqa: E402


def gate_errors(unit):
    u = dict(unit, name="cooler", type="heat_exchanger", boundary_role=pg.BOUNDARY_ROLES[0])
    failures = []
    pg.ledger_checks([u], {}, {}, failures)
    return [f for f in failures if "cool" in f or "refriger" in f]


bad = []
for amb in (288.15, 298.15, 308.15, 318.15):
    for t in range(280, 361, 1):
        ok = []
        for medium in ("cooling_water", "refrigeration"):
            try:
                unit = unitops.cooling_utility(1.0, float(t), medium, T_ambient_K=amb)
            except ValueError:
                continue
            if not gate_errors(unit):
                ok.append(medium)
        auto = unitops.cooling_utility(1.0, float(t), "auto", T_ambient_K=amb)
        if not ok or gate_errors(auto):
            bad.append((amb, t, ok, gate_errors(auto)))
print("cases with no accepted medium or a refused automatic choice:", len(bad))
for b in bad[:10]:
    print("  ", b)
sys.exit(1 if bad else 0)
