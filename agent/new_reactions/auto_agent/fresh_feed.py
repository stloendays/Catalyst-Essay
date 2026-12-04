"""Mass-based pricing of material entering the process at its accounting boundary."""

from collections import defaultdict
import csv
import math


COMMODITIES = {"CO2": "carbon_dioxide", "H2": "hydrogen", "C3H8": "propane", "NH3": "ammonia"}
TO_PER_TONNE = {"USD/t": 1.0, "USD/kg": 1000.0}


def parameters(path):
    rows = defaultdict(list)
    if not path.is_file():
        return rows
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if (row["type"] or "").strip().lower() == "price_table":
                key = (row["source"] or "").strip().removeprefix("prices.json:")
                if key in COMMODITIES.values():
                    rows[key].append(row["parameter"])
    return rows


def account(boundary, prices, inputs, price_parameters):
    """Price the completely covered inlet or state which materials lack a table price."""
    detailed, missing = {}, []
    for species, amount in (boundary.get("in_t_per_t") or {}).items():
        mass = float(amount)
        if not math.isfinite(mass) or mass < 0:
            raise ValueError(f"{species}: boundary feed mass must be finite and nonnegative")
        if mass <= 0:
            continue
        key = COMMODITIES.get(species)
        entry = prices.get(key) or {}
        factor = TO_PER_TONNE.get(entry.get("unit"))
        if factor is None:
            missing.append(species)
            continue
        nominal = float(entry["value"])
        changed = {float(inputs[name]) for name in price_parameters.get(key, ()) if name in inputs
                   and not math.isclose(float(inputs[name]), nominal, rel_tol=1e-12)}
        if len(changed) > 1:
            raise ValueError(f"conflicting sensitivity values for the shared {key} price")
        value = changed.pop() if changed else nominal
        price = value * factor
        detailed[species] = dict(t_per_t=mass, price_key=key, price_usd_per_t=price,
                                 usd_per_t_product=mass * price)
    complete = bool(detailed) and not missing
    return dict(complete=complete, uncovered_species=missing, inputs=detailed,
                usd_per_t_product=math.fsum(item["usd_per_t_product"] for item in detailed.values()) if complete else None)
