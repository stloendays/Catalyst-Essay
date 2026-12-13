"""A35. Check the same price floor and the evaluation contract on the complete usable set."""
import math

import a34
import development_gate

VERSION = "A35.1"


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
            if entry and entry["unit"] in a34.TO_USD_PER_T:
                self.rates[s] = entry["value"] * a34.TO_USD_PER_T[entry["unit"]]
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


PROMPT = """
A35.1: open local data beside model.py with Path(__file__).with_name("sources.csv"). Use the
purchased_fuel_GJ_per_t returned by unitops.fired_heater. Do not add purchased_energy_GJ_per_t
again or modify library functions. catalyst_inventory takes production in kg product per hour
(capacity_t_per_y*1000/hours_per_y), rate in kg product/kg catalyst/h and mean activity separately.
The reduced input must also close the cost sum and pass engineering.
Review record_audit.selectivity_transfer.largest_shared if different lab selectivities become the same
plant value. A single catalyst benchmark cannot establish a floor for all catalysts. Check its scope
against the source and operating conditions. For a shared assumption, test how it affects the choice.
A35: check_model applies the feed price floor to the reference and every usable record, including
the version without paper or idx. Use finite positive costs. Review record_audit in model_check.json
for cost changes when the evaluation fields alone are available. If a kinetic fit needs paper-specific
evidence, check choice_transfer for changes in the cheapest catalyst within a paper. Explain how you
would price a record with no known paper. This test does not replace matched-condition comparisons.
For atomic work, collect sources with web_search in parameters before atomic_model, write atomic.py
before the first check_model, pass check_atomic and run_analysis on current inputs before run_three_optima. Recheck
atomic inputs in analysis when necessary. Read decisions.jsonl for the decisions. Before finish,
fill all required report fields with fill_report.
Report descriptor_support.matched / usable. Above-peak and no-root records use residuals; they are not
descriptor solutions. If the reference needs a multiplier, label the cost change as conditional on that
multiplier. Check rate units and site density against sources, preserving the declared physical domain.
"""
