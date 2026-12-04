"""A32 (user 2026-12-04: "你来再升级一下，然后重新开始跑完完整的流程"), from the two A31 blind outliers.

1. Feed-pressure routing checks the reactants only. A26 required every species of basis.feeds to reach the reactor
   pressure along the flowsheet, combustion air included. Air feeds a fired heater and never reaches the reactor, so
   nh3dec_a31_r3 was refused 16 times (turns 84-248), retyped its tail-gas firebox as a reactor, and finally removed it
   for an electric heater (126 GJ/t H2 against 45.6); nh3dec_a31_r1 declared ambient air at 10 bar to pass.
   Reactants are the species the reaction consumes (negative stoichiometric coefficient in model.REACTION["nu"]).
2. Catalyst inventory must follow catalyst activity. nh3_a31_r3 clamped the catalyst inventory between two industrial
   iron-catalyst inventories (30 and 170 kg per daily tonne), so records up to 100x less active cost the same and its
   ranking fell to Spearman 0.47 against the other two builds. monotone_activity (cost must not rise when activity
   doubles) passes such a clamp. inventory_saturation fails when catalysts whose measured activities differ by
   3x or more get the same catalyst inventory and per-pass conversion.
3. Workflow messages for the largest A31 turn sinks: correct_record accepts the record field names, read_file of a
   missing file names the files that exist, task-card basis values get the evidence form, a missing unit field
   is named as one, and the read-only query_knowledge is allowed in every stage.
"""
from pathlib import Path

import development_gate

VERSION = "A32"
MESSAGE = ("a bound, cap or saturation in plant_cost replaced the kinetics: size the catalyst (and anything else "
           "activity sets) from each catalyst's own transferred rate. Industrial catalyst inventories describe one "
           "catalyst: cite them as references, never use them as min/max bounds")


def on(h):
    return development_gate.at_least(getattr(h, "amendment", ""), 32)


def reactants(reaction):
    """Species the main reaction consumes."""
    return {s for s, v in (reaction or {}).get("nu", {}).items() if v < 0}


# ---------------------------------------------------------------- catalyst inventory saturation (replaces the r x 0.5
# probe of the first draft: most builds transfer activity from conversion and space velocity, not from rec["r"], so a
# perturbation of r does not test them; the outcome test below does)
SPREAD = 3.0


def _sig(x):
    return float(f"{float(x):.6g}")


def inventory_key(out):
    """(catalyst inventory, per-pass conversion) of one plant_cost output, to six significant digits."""
    inv = sum(float(u.get("catalyst_kg") or 0) for u in (out.get("physics") or {}).get("units", [])
              if u.get("type") == "reactor")
    return _sig(inv), _sig((out.get("operating") or {}).get("per_pass_conversion") or 0)


def saturation_failures(groups):
    """groups: (inventory, conversion) -> {catalyst key: highest measured rate}. Two catalysts whose measured
    activities differ by SPREAD or more cannot get the same inventory and conversion unless a bound replaced the
    kinetics."""
    out = []
    for (inv, x), cats in groups.items():
        rates = {c: r for c, r in cats.items() if r and r > 0}
        if inv <= 0 or len(rates) < 2:
            continue
        lo, hi = min(rates, key=rates.get), max(rates, key=rates.get)
        if rates[hi] / rates[lo] >= SPREAD:
            out.append(f"{len(rates)} catalysts ({lo} ... {hi}, measured activity x{rates[hi] / rates[lo]:.3g}) get the "
                       f"same catalyst inventory {inv:g} kg and per-pass conversion {x:g}: {MESSAGE}")
    return out


# ---------------------------------------------------------------- workflow messages (A31 turn sinks)
RECORD_ALIASES = {"X": "key_conversion", "P_bar": "pressure", "T_K": "temperature", "S": "product_selectivity",
                  "y_key": "key_reactant_fraction"}
TASK_CARD_FIELDS = ("basis.capacity_t_per_y", "basis.operating_hours_per_y", "basis.product.")


def missing_file(ws, path):
    import difflib
    names = sorted(p.name for p in ws.iterdir() if p.is_file())
    close = difflib.get_close_matches(Path(path).name, names, n=3, cutoff=0.5)
    return (f"{path} does not exist in the workspace" + (f"; did you mean {close}?" if close else "") +
            " Result files appear only after their tool has run (analysis.json: run_analysis; decisions: decisions.jsonl).")


def task_card_hint(field):
    if field.startswith(TASK_CARD_FIELDS):
        return (" This value is fixed by the client task card: write evidence {\"type\": \"assumption\", "
                "\"source\": \"task_card.json\", \"location\": \"<field>\", \"low\": value, \"high\": value}.")
    return ""
