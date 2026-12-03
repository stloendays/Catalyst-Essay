"""A27.4 (user, 2026-12-02): close-out after a passed model.

pdh_a272_d1 passed check_model at turn 291 of 300 and ended at the turn limit without finishing. Turns 296-299: the two
open evidence-debt items were client-basis boundary values (product pressure, ambient temperature; cost swing 5.5 % and
5.9 %), query_knowledge answered "search the literature or the web", web_search is refused in the feedback stage, the
agent called it twice, then went back to the parameters stage (context reset) and ran out of turns. pdh_a273_d1 repeated
the pattern five times (turns 166, 207). Every hint the agent gets in a stage now names a tool of that stage, each open
debt item says how it is answered, and the close-out starts from the turn budget, not only from a feedback stop.
"""

import lean_chem

VERSION = "A27.4"
SOURCE_SWING_PCT = 10.0        # an open debt at or above this cost swing is worth sourcing (assess_assumptions opens > 10 %)
LITERATURE_TOOLS = set(lean_chem.LITERATURE) | {"web_search"}


def on(h):
    return getattr(h, "amendment", "") >= VERSION


def turns_left(h):
    """Turns after the current one."""
    return max(0, int(getattr(h, "max_turns", 0) or 0) - int(getattr(h, "_turn", 0) or 0))


def boundary_item(item):
    return str(item).startswith("basis.")


def debt_handling(x):
    """How one open evidence-debt item is answered, written into evidence_debt.json and the check_model chain."""
    item, swing = x.get("item", ""), float(x.get("cost_swing_pct") or 0)
    keep = (f"resolve_debts action=kept_as_uncertainty with a note >= 40 characters giving the probed range "
            f"[{x.get('low')}, {x.get('high')}] and the {swing:.1f} % cost swing")
    if boundary_item(item):
        return keep + "; this is a client/site basis value, so no literature search is needed"
    if swing < SOURCE_SWING_PCT:
        return keep + f"; the cost swing is below {SOURCE_SWING_PCT:.0f} %, so sourcing it is optional"
    return ("worth sourcing: set_stage parameters, web_search, cite it in sources.csv, then check_model again "
            "(the stage change resets the context); or make it type=design for optimize_design; or " + keep)


def annotate_debts(items):
    for x in items:
        if x.get("status") == "open":
            x["handling"] = debt_handling(x)
    return items


def debt_next_action(h, items):
    """next_action of the check_model chain while debt items are open: the answer for each item, then the order of the
    remaining close-out steps."""
    open_items = [x for x in items if x.get("status") == "open"]
    each = "; ".join(f"{x['item']}: {x.get('handling') or debt_handling(x)}" for x in open_items)
    return (f"answer the open debt items in one resolve_debts call ({each}). Then request_critique, answer every issue "
            "with respond_critiques, revise_workflow for the validated nodes, fill_report for empty fields, finish. "
            f"{turns_left(h)} turns left.")


def refusal_hint(h, tool):
    """Appended to a stage refusal: what to do in this stage instead."""
    if tool not in LITERATURE_TOOLS or h.stage not in ("feedback", "analysis", "report"):
        return ""
    return (f" In stage {h.stage}, an open evidence-debt item is answered with resolve_debts "
            "(action kept_as_uncertainty, note >= 40 characters) unless evidence_debt.json marks it worth sourcing; "
            "sourcing it needs set_stage parameters, which resets the context and requires check_model to pass again. "
            f"{turns_left(h)} turns left.")


def knowledge_note(h):
    """Note for an empty query_knowledge result that names only tools the current stage allows."""
    stage = getattr(h, "stage", None)
    if not stage or "web_search" in lean_chem.stage_allowed(stage, hybrid=True):
        return "no verified entry; search the literature or the web"
    return (f"no verified entry. web_search is not available in stage {stage}: answer an open debt item with resolve_debts "
            "(kept_as_uncertainty, note >= 40 characters), or set_stage parameters first if evidence_debt.json marks it "
            "worth sourcing")


def closeout_due(h, closeout_turns):
    """The turn-budget close-out starts when the remaining turns equal the close-out length."""
    return (on(h) and not getattr(h, "closeout", None) and not getattr(h, "_budget_closeout_tried", False)
            and turns_left(h) <= closeout_turns)


# ---------------------------------------------------------------- block flow diagram and finish reruns
BFD_TOOL = {"type": "function", "name": "draw_bfd", "strict": True,
            "description": "Draw the block flow diagram fig_bfd.{png,svg,pdf} from flowsheet.json and energy_ledger.csv "
                           "with the harness's own layout code (no arguments; nothing to write). report.md shows it. "
                           "Call it once the flowsheet and check_model pass, and again after the flowsheet changes.",
            "parameters": {"type": "object", "additionalProperties": False, "properties": {}, "required": []}}
TOOLS = [BFD_TOOL]
ALWAYS = {"draw_bfd"}
PROMPT = """
A27.4 close-out: after check_model passes, call draw_bfd (block flow diagram from flowsheet.json, drawn by the harness)
and follow the next_action of check_model: answer open debts with resolve_debts, request_critique, answer it,
revise_workflow, fill_report, finish. finish reruns the deterministic tools (check_model chain, draw_bfd) itself when
only their outputs are out of date, so do not spend turns rerunning them before finish.
Fixed physical properties are evidence inputs. For a separation duty that uses a saturation enthalpy, call
lookup_property with Hvap_J_mol and the process temperature, and cite that record with matching units. Check the
applicability to the mixture. A derived ratio requires its own evidence and numerical basis; a component vapour
pressure is a different quantity. Use design bounds for controllable process variables.
"""
BFD_STALE = "draw_bfd: fig_bfd.png missing or older than flowsheet.json / energy_ledger.csv"
RERUN_PREFIXES = ("run current ", "rerun ", "pass check_model on current inputs", BFD_STALE)


def bfd_errors(h):
    import bfd
    if not (h.ws / "flowsheet.json").exists():
        return []
    return [] if bfd.current(h.ws) else [BFD_STALE]


def draw_bfd(h):
    import json
    import bfd
    return json.dumps(bfd.draw(h.ws))


def needs_rerun(blockers):
    return any(str(b).startswith(RERUN_PREFIXES) for b in blockers)


def finish_reruns(h, blockers, errors_fn):
    """When some finish blockers only say that deterministic outputs are out of date, run those tools (A19's
    deterministic close-out set, then draw_bfd) and check again. Returns (blockers, log)."""
    if not needs_rerun(blockers):
        return blockers, []
    import a19
    log = a19._deterministic_tools(h)          # includes draw_bfd from A27.4
    return errors_fn(h), log
