"""A35. Check the same price floor and the evaluation contract on the complete usable set."""
import math

import a34
import development_gate

VERSION = "A35.3"


def revision_351(version):
    major, _, minor = (version or "").partition(".")
    return development_gate.at_least(version, 36) or (major == "A35" and minor.isdecimal() and int(minor) >= 1)


def on(h):
    return development_gate.at_least(getattr(h, "amendment", ""), 35)


def stage_additions(stage):
    # The atomic functions themselves require a current model / atomic checkpoint.
    return {"atomic_model": {"run_three_optima"}, "analysis": {"check_atomic", "record_decision"},
            "feedback": {"run_three_optima"}}.get(stage, set())


def feed_check(out, rates, label, failures):
    boundary = out["physics"]["boundary"]["in_t_per_t"]
    feed = out["parts"]["feed"]
    priced = {s: float(boundary[s]) * rate for s, rate in rates.items() if s in boundary}
    minimum = math.fsum(priced.values())
    if not math.isfinite(feed) or not math.isfinite(minimum) or feed < a34.FEED_FLOOR * minimum:
        terms = ", ".join(f"{s} {cost:.5g}" for s, cost in priced.items())
        failures.append(f"{label} parts.feed={feed:.6g} USD/t, fresh priced reactants={minimum:.6g} USD/t "
                        f"({terms}). Charge fresh inlet tonnes at prices.json, USD/kg x 1000 before use.")


class RecordAudit:
    """Compare paired inputs without treating a change of available evidence as invalid."""

    def __init__(self, reaction, ws, failures):
        prices = a34._prices(ws)
        reactants = {s for s, v in reaction["nu"].items() if v < 0}
        self.rates = {}
        for s in sorted(reactants):
            entry = prices.get(a34.PRICED_SPECIES.get(s))
            factor = a34.fresh_feed.per_tonne(s, entry) if entry else None
            if factor is not None:
                self.rates[s] = entry["value"] * factor
        self.selectivities = {}
        self.paper_costs = {}
        self.fees = failures.setdefault("feed_price", [])
        self.invalid = failures.setdefault("record_portability", [])
        self.summary = dict(priced_reactants=sorted(self.rates),
                            unpriced_reactants=sorted(reactants - self.rates.keys()),
                            paired=0, different_at_1ppm=0, max_relative_difference=0.0, largest=None)

    def choice_transfer(self):
        """Within-paper diagnostic only. These sets do not enforce matched experimental conditions."""
        def leaders(rows, index):
            lowest = min(r[index] for r in rows)
            return {r[0] for r in rows if math.isclose(r[index], lowest, rel_tol=1e-9)}

        compared, changed = 0, []
        for paper, rows in self.paper_costs.items():
            if len({r[0] for r in rows}) < 2:
                continue
            compared += 1
            if leaders(rows, 1) != leaders(rows, 2):
                changed.append(paper)
        return dict(multi_candidate_papers=compared, changed_first_choice=len(changed), examples=changed[:3])

    def selectivity_transfer(self):
        """Summarize actual reactor selectivity from reaction extents, excluding the reference and duplicates
        from the reduced-contract replay. Shared values can be physically justified, so this is descriptive."""
        rows = [row for group in self.selectivities.values() for row in group]
        stats = dict(records=len(rows), lab_values=len({s for s, _ in rows}), plant_values=len(self.selectivities))
        shared = [(v, group) for v, group in self.selectivities.items()
                  if len({s for s, _ in group}) > 1 and len({c for _, c in group if c}) > 1]
        if shared:
            v, group = max(shared, key=lambda item: len(item[1]))
            values = [s for s, _ in group]
            stats["largest_shared"] = dict(plant_S=v, records=len(group), lab_S=[min(values), max(values)],
                                           catalysts=len({c for _, c in group if c}))
        return stats

    def check(self, model, rec, out, tag):
        feed_check(out, self.rates, tag, self.fees)
        if rec is None:
            return
        reaction = out.get("accounting", {}).get("engineering", {}).get("reaction") or {}
        selectivity = reaction.get("selectivity", {}).get("actual_key_selectivity")
        if selectivity is not None and rec.get("S") is not None:
            self.selectivities.setdefault(round(float(selectivity), 8), []).append(
                (round(float(rec["S"]), 8), rec.get("catalyst")))
        try:
            other = model.plant_cost(a34.portable(rec))
            cost = float(other["cost_usd_per_t"])
            if not math.isfinite(cost) or cost <= 0:
                raise ValueError(f"invalid cost {cost}")
            issues = other.get("accounting", {}).get("engineering", {}).get("failures", [])
            if issues:
                raise ValueError(issues[0])
            if not math.isclose(sum(other["parts"].values()), cost, rel_tol=1e-6, abs_tol=1e-6):
                raise ValueError("contract cost parts do not sum to total")
            feed_check(other, self.rates, f"{tag} contract", self.fees)
        except Exception as exc:  # Per-record boundary for generated model code. Continue scoring other records.
            self.invalid.append(f"{tag} contract: {type(exc).__name__}: {str(exc)[:150]}. "
                                "Use the supplied record directly when paper and idx are absent.")
            return
        full = out["cost_usd_per_t"]
        if math.isfinite(full) and full > 0:
            if rec.get("paper") and rec.get("catalyst"):
                self.paper_costs.setdefault(rec["paper"], []).append((rec["catalyst"], full, cost))
            diff = abs(cost / full - 1)
            stats = self.summary
            stats["paired"] += 1
            stats["different_at_1ppm"] += int(diff > 1e-6)
            if diff > stats["max_relative_difference"]:
                stats.update(max_relative_difference=diff, largest=dict(record=tag, full=full, contract=cost))


def revision_352(version):
    major, _, minor = (version or "").partition(".")
    return development_gate.at_least(version, 36) or (major == "A35" and minor.isdecimal() and int(minor) >= 2)


def matched_transfer(model, groups, records, plant_s, ranges):
    """Reprice intact matched groups. A failed alternative never removes a competitor from a group."""
    import a22
    import a25
    import a27

    def winners(rows, costs):
        best = min(costs)
        return sorted({a22._catkey(r["catalyst"]) for r, c in zip(rows, costs, strict=True)
                       if math.isclose(c, best, rel_tol=1e-9, abs_tol=1e-9)})

    def priced(out):
        cost = float(a25.engineering_costed(out)["cost_usd_per_t"])
        if not math.isfinite(cost) or cost <= 0:
            raise ValueError("invalid plant cost")
        return cost

    baselines, compressed = [], []
    for rows in groups:
        ids = [(r["paper"], r["idx"]) for r in rows]
        lab = [a27.number(r.get("S")) for r in rows]
        plant = [a27.number(plant_s[k]) for k in ids]
        if None not in lab and None not in plant and len(set(lab)) > 1 and len({round(x, 8) for x in plant}) == 1:
            compressed.append(dict(paper=ids[0][0], indices=[i for _, i in ids],
                                   lab_S=[min(lab), max(lab)], plant_S=plant[0]))
        baselines.append((rows, ids, winners(rows, [r["cost"] for r in rows])))

    def compare(portable):
        changed, excluded = [], []
        for rows, ids, before in baselines:
            group = dict(paper=ids[0][0], indices=[i for _, i in ids])
            costs = []
            try:
                for r, key in zip(rows, ids, strict=True):
                    rec = records[key]
                    out = model.plant_cost(a34.portable(rec) if portable else dict(rec))
                    costs.append(priced(out))
                    point = out["operating"]
                    if any(round(float(point[field]), 8) != round(float(r[axis]), 8)
                           for field, axis in zip(("T_K", "P_bar", "per_pass_conversion"), a27.PLANT, strict=True)):
                        raise ValueError("operating point changed")
            except Exception as error:  # Generated models can reject a bound or lack evidence on a reduced record.
                if type(error).__name__ == "ToolTimeout":
                    raise
                excluded.append(dict(group, reason=str(error)[:150]))
                continue
            after = winners(rows, costs)
            if after != before:
                # Give every tied original winner its best entry under the alternative.
                retained = min(c for r, c in zip(rows, costs, strict=True) if a22._catkey(r["catalyst"]) in before)
                best = min(costs)
                changed.append(dict(group, before=before, after=after, retained_cost=retained,
                                    new_minimum=best, extra_pct=100 * (retained / best - 1)))
        return dict(comparable=len(groups) - len(excluded), changed=len(changed), changes=changed, excluded=excluded,
                    max_extra_pct=max((r["extra_pct"] for r in changed), default=0.) if len(groups) > len(excluded) else None)

    reduced = compare(True)
    endpoints = []
    for key, low, high, _ in ranges:
        if not groups or "selectiv" not in key.lower():
            continue
        original = model.PARAMS[key]
        try:
            for side, v in (("low", low), ("high", high)):
                if v == original:
                    continue
                model.PARAMS[key] = v
                case = dict(parameter=key, side=side, value=v)
                try:
                    priced(model.reference())
                except Exception as error:
                    if type(error).__name__ == "ToolTimeout":
                        raise
                    endpoints.append(dict(case, comparable=0, changed=0, reference_error=str(error)[:150]))
                    continue
                endpoints.append(dict(case, **compare(False)))
        finally:
            model.PARAMS[key] = original
    summary = dict(groups=len(groups), collapsed_S=len(compressed),
                   reduced_changed=reduced["changed"], reduced_comparable=reduced["comparable"],
                   reduced_max_extra_pct=reduced["max_extra_pct"],
                   selectivity_endpoints=len(endpoints), comparable_endpoints=sum(x["comparable"] > 0 for x in endpoints))
    if endpoints:
        extreme = max(endpoints, key=lambda x: (x["changed"], x.get("max_extra_pct") or 0., x["comparable"]))
        summary["most_changes"] = {k: extreme.get(k) for k in ("parameter", "side", "changed", "comparable", "max_extra_pct")}
    return dict(summary=summary, collapsed=compressed, reduced=reduced, selectivity_endpoints=endpoints)


PROMPT = """
A35.2: open data relative to Path(__file__).with_name("sources.csv"). Count fired_heater.purchased_fuel_GJ_per_t
once. Pass catalyst_inventory production (capacity_t_per_y*1000/hours_per_y), rate and mean activity separately.
check_model checks full and ten-field records (without paper or idx) for engineering, fresh feed prices and
cost sums. Use the supplied measurements when source-specific fits are unavailable.
Derive plant selectivity per catalyst and condition. A single catalyst cannot establish a common floor.
For a shared transfer assumption, name its ranged parameter with "selectivity" and cite the applicable
evidence. Review matched_transfer in analysis.json: collapsed_S counts matched groups losing all measured
selectivity variation. max_extra_pct is the largest cost penalty for keeping a nominal winner under
that scenario. Check the evidence where choices are costly to reverse. Never tune to keep a winner.
For atomic work, collect sources with web_search in parameters, write atomic.py before check_model, pass
check_atomic and run_analysis before run_three_optima. Report descriptor_support.matched / usable.
Above-peak and no-root rates need residuals. Check rate units, site density and reference multipliers
against evidence. Read decisions.jsonl and complete required fields with fill_report before finish.
"""
