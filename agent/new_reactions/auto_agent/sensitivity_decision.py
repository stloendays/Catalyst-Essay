"""Finite-scenario catalyst selection from the plant costs already evaluated in sensitivity."""

import math
from pathlib import Path
import traceback


VERSION = "A28"
METHOD = "oat_endpoint_minimax_regret"


def enabled(h):
    major = getattr(h, "amendment", "").partition(".")[0]
    return major.startswith("A") and major[1:].isdecimal() and int(major[1:]) >= int(VERSION[1:])


def record_key(record):
    return record.get("paper"), record.get("idx")


def record_source(record):
    return {k: record.get(k) for k in ("paper", "idx", "catalyst", "page", "location")}


def _valid(cost):
    return math.isfinite(cost) and cost > 0


def evaluation_error(exc, workspace):
    result = dict(code="evaluation_error", detail=f"{type(exc).__name__}: {exc}"[:180])
    for frame, line in traceback.walk_tb(exc.__traceback__):
        path = Path(frame.f_code.co_filename)
        if path.is_relative_to(workspace):
            rel = path.relative_to(workspace)
            if rel.as_posix() == "model.py" or rel.parts[:1] == ("modules",):
                result["location"] = f"{rel.as_posix()}:{line}"
    return result


def compare(records, evaluated, excluded, *, n_total, analysis_best, added_nominal):
    """Minimize the largest premium over the best feasible panel record per evaluated scenario.

    A candidate with a failed solve can set the benchmark where it is feasible. A single
    record must cost successfully in every included scenario to enter the minimax choice.
    """
    sources = [record_source(r) for r in records]
    preferred = next((i for i, r in enumerate(records) if record_key(r) == analysis_best), None)
    usable, skipped = [], list(excluded)
    for scenario, costs, failures in evaluated:
        feasible = [i for i, cost in enumerate(costs) if _valid(cost)]
        if not feasible:
            skipped.append(dict(scenario, reason="no_evaluable_record"))
            continue
        winner = min(feasible, key=lambda i: (costs[i], i != preferred, i))
        usable.append((scenario, costs, failures, winner))

    out = dict(method=METHOD, n_records=len(records), n_total_records=n_total,
               added_full_nominal_record=added_nominal, n_requested_endpoints=len(evaluated) - 1 + len(excluded),
               n_evaluated_endpoints=sum(s["side"] != "nominal" for s, _, _, _ in usable),
               excluded_scenarios=skipped, n_complete_records=0, nominal=None, minimax=None,
               worst_case_savings_usd_per_t=None, nominal_premium_usd_per_t=None)
    if not usable or usable[0][0]["side"] != "nominal":
        return dict(out, status="no_nominal_cost")

    _, nominal_costs, _, nominal = usable[0]

    def decision(i):
        margins, failed = [], []
        for scenario, costs, failures, winner in usable:
            if not _valid(costs[i]):
                issue = failures.get(i, dict(code="invalid_cost", detail="Expected a positive finite cost in USD/t."))
                failed.append(dict(scenario=scenario, **issue))
                continue
            margins.append(dict(scenario=scenario, regret_usd_per_t=costs[i] - costs[winner],
                                candidate_cost_usd_per_t=costs[i], best_cost_usd_per_t=costs[winner],
                                best_record=sources[winner]))
        return dict(record=sources[i], nominal_cost_usd_per_t=nominal_costs[i],
                    worst_case=max(margins, key=lambda x: x["regret_usd_per_t"]) if not failed else None,
                    failed_evaluations=failed)

    out["nominal"] = decision(nominal)
    out["nominal_matches_full_ranking"] = nominal == preferred
    complete = [i for i in range(len(records)) if all(_valid(costs[i]) for _, costs, _, _ in usable)]
    out["n_complete_records"] = len(complete)
    if not out["n_evaluated_endpoints"]:
        return dict(out, status="no_feasible_endpoint")
    if not complete:
        return dict(out, status="no_common_record")

    choices = [decision(i) for i in complete]
    selected = min(choices, key=lambda c: (c["worst_case"]["regret_usd_per_t"], c["nominal_cost_usd_per_t"]))
    out["minimax"] = selected
    out["nominal_premium_usd_per_t"] = selected["nominal_cost_usd_per_t"] - nominal_costs[nominal]
    base = out["nominal"]["worst_case"]
    if base:
        out["worst_case_savings_usd_per_t"] = base["regret_usd_per_t"] - selected["worst_case"]["regret_usd_per_t"]
    return dict(out, status="evaluated")


def reviewer_failure(result):
    """Send the first nominal-choice failure to the existing review call as a bounded diagnostic."""
    nominal = result.get("nominal") or {}
    failures = nominal.get("failed_evaluations") or []
    if not failures:
        return {}
    first = failures[0]
    r = nominal["record"]
    return dict(record=f"{r['paper']}#{r['idx']}", catalyst=str(r["catalyst"])[:80],
                scenario=first["scenario"], evaluation=first["code"], detail=first["detail"],
                location=first.get("location"), failed_endpoints=len(failures))
