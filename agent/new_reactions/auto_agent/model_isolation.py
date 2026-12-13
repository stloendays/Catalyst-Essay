"""A23 isolated loading of a build's model.py (user 2026-11-28: systematic error handling, cross-run contamination).

Why: nh3dec_a22_r1b's model.py replaced the shared library function unitops.pump at import time
(setattr(unitops, "pump", ...)). The evaluator loaded three builds in one process, so the next build ran on the patched
library and failed with "dict + float". The model loaders only isolated the module `atomic`.

What this module does, for every load:
1 the harness library modules (LIBRARY) are taken out of sys.modules and loaded fresh from the build's own frozen copies
  (the harness copies when a build has none), so a build never sees another build's or the harness's module objects;
2 the unit-operation functions of the fresh copies are wrapped by a recorder (TRACED): during one plant_cost / reference
  call the harness sees which unit operations the model computed and how large they were (equipment_auto audits them
  against physics.units);
3 after the model is executed, every public attribute of the fresh library copies is compared with what was loaded: a
  replaced function or table is recorded in m._library_patches (A23 check 'library_patch' fails the gate on it);
4 every module that the load added to sys.modules (library copies, the build's own helper modules such as modules/*.py,
  atomic) is removed again and the entries that were there before are restored. The model keeps private references;
  nothing it imported can reach the next load or the harness.
Generic: no reaction, catalyst or plant names.
"""
import contextlib
import importlib.util
import io
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIBRARY = ("unitops_equipment", "physics_gate", "unitops", "mkm_solver", "kinetics_fit", "correlations")
# Equipment trace sizes use GJ/t except for the explicitly separated catalyst inventory in kg.
TRACED = {
    "catalyst_inventory": ("inventory", lambda a, k, r: r.get("catalyst_kg")),
    "compressor": ("shaft", lambda a, k, r: r.get("power_GJ_per_t") if isinstance(r, dict) else None),
    "pump": ("shaft", lambda a, k, r: r if isinstance(r, (int, float)) else None),
    "fired_heater": ("heat", lambda a, k, r: a[0] if a else k.get("duty_GJ_per_t")),
    "heat_recovery": ("exchange", lambda a, k, r: r.get("recovered_heat_GJ_per_t") if isinstance(r, dict) else None),
    "cooling_utility": ("exchange", lambda a, k, r: r.get("cooling_duty_GJ_per_t") if isinstance(r, dict) else None),
    "steam_generation": ("exchange", lambda a, k, r: a[0] if a else k.get("duty")),
}
_state = threading.local()


def _depth():
    return getattr(_state, "depth", 0)


def start_trace():
    _state.calls = []
    _state.depth = 0


def trace_active():
    return getattr(_state, "calls", None) is not None


def peek():
    return list(getattr(_state, "calls", None) or [])


def stop_trace():
    calls = getattr(_state, "calls", None)
    _state.calls = None
    return calls or []


def _traced(name, fn):
    role, size = TRACED[name]

    def wrapper(*a, **k):
        calls = getattr(_state, "calls", None)
        _state.depth = _depth() + 1
        try:
            r = fn(*a, **k)
        finally:
            _state.depth -= 1
        if calls is not None and _depth() == 0:       # top-level calls only (compressor() inside separator_energy is not one)
            try:
                q = size(a, k, r)
                q = float(q) if q is not None else None
            except Exception:  # noqa: BLE001
                q = None
            if role == "inventory" and q is not None:
                calls.append(dict(function=name, role=role, catalyst_kg=q, production_kg_per_h=r["production_kg_per_h"],
                                  rate_kg_per_kgcat_h=r["rate_kg_per_kgcat_h"], mean_activity=r["mean_activity"]))
            elif q is not None and q > 0:
                alt = r.get("fuel_fired_GJ_per_t") if (name == "fired_heater" and isinstance(r, dict)) else None
                calls.append(dict(function=name, role=role, GJ_per_t=q, alt_GJ_per_t=alt))
        return r
    wrapper.__name__ = getattr(fn, "__name__", name)
    wrapper.__doc__ = getattr(fn, "__doc__", None)
    wrapper.__wrapped__ = fn
    wrapper._a23_traced = True
    return wrapper


def _exec_file(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _snapshot(mod):
    return {k: v for k, v in vars(mod).items() if not k.startswith("_")}


def load(ws, name=None, trace=True, quiet=False):
    """Load ws/model.py in isolation; returns the module with m._library_patches (list of str) and m._isolated = True."""
    ws = Path(ws)
    saved = {n: sys.modules.pop(n) for n in list(LIBRARY) + ["atomic"] if n in sys.modules}
    before = set(sys.modules)
    sys.path.insert(0, str(ws))
    libs, snaps = {}, {}
    try:
        for n in LIBRARY:                       # fresh copies, in dependency order (unitops imports unitops_equipment)
            src = ws / f"{n}.py"
            if not src.exists():
                src = HERE / f"{n}.py"
            if not src.exists():
                continue
            try:
                mod = _exec_file(n, src)
            except Exception:  # noqa: BLE001     a library a build does not use may not import in its folder
                sys.modules.pop(n, None)
                continue
            libs[n] = mod
            if trace and n in ("unitops_equipment", "unitops"):
                for fname in TRACED:
                    f = getattr(mod, fname, None)
                    if callable(f) and not getattr(f, "_a23_traced", False):
                        setattr(mod, fname, _traced(fname, f))
            snaps[n] = _snapshot(mod)
        if trace and "unitops" in libs and "unitops_equipment" in libs:   # re-exports bound before the wrap
            for fname in TRACED:
                if hasattr(libs["unitops_equipment"], fname) and hasattr(libs["unitops"], fname):
                    setattr(libs["unitops"], fname, getattr(libs["unitops_equipment"], fname))
            snaps["unitops"] = _snapshot(libs["unitops"])
        if (ws / "atomic.py").exists():
            try:
                from atomic_layer import load_atomic
                sys.modules["atomic"] = load_atomic(ws)
            except Exception:  # noqa: BLE001
                _exec_file("atomic", ws / "atomic.py")
        spec = importlib.util.spec_from_file_location(name or f"agent_model_{time.time_ns()}", ws / "model.py")
        m = importlib.util.module_from_spec(spec)
        ctx = contextlib.redirect_stdout(io.StringIO()) if quiet else contextlib.nullcontext()
        with ctx:
            exec(compile((ws / "model.py").read_text(encoding="utf-8"), str(ws / "model.py"), "exec"), m.__dict__)
        patches = []
        for n, mod in libs.items():
            now = _snapshot(mod)
            for k, v in snaps[n].items():
                if now.get(k) is not v:
                    patches.append(f"{n}.{k}")
            patches += [f"{n}.{k} (added)" for k in now if k not in snaps[n]]
        m._library_patches = patches
        m._library = libs
        m._isolated = True
        return m
    finally:
        sys.path.remove(str(ws)) if str(ws) in sys.path else None
        root = str(ws.resolve()).lower()
        for n in set(sys.modules) - before:    # what this load added from the build: library copies, helpers, atomic
            mod = sys.modules.get(n)
            f = str(getattr(mod, "__file__", "") or next(iter(getattr(mod, "__path__", None) or []), "") or "")
            if n in LIBRARY or n == "atomic" or (f and str(Path(f).resolve()).lower().startswith(root)):
                sys.modules.pop(n, None)
        sys.modules.update(saved)
