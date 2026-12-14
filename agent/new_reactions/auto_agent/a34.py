"""A34 (user 2026-12-13: "你先把咱们这个升级一下，A34注意完整的升级哦"), from the A33 campaign.

1. Feed cost follows the price table. nh3_a33_r1 priced hydrogen as price.hydrogen (3.0 USD/kg) x tonnes, so its feed
   cost was 0.54 instead of 538 USD/t NH3 and its reference cost 55.8 USD/t against 577-593 for the other builds.
   feed_price fails when parts.feed is below FEED_FLOOR of the fresh reactants entering the battery limit priced at
   prices.json (converted to USD/t from the table's own unit).
2. plant_cost works from the record contract alone. meoh_a33_r2 anchored each record on kinetics_fit.nearest_record,
   which looks the record up by paper and catalyst in the workspace's records.csv and returns None for any other record;
   every held-out record then failed (TypeError) and the build could not be compared on common records.
   kinetics_fit.nearest_record now falls back to the record itself, and record_portability fails when plant_cost raises
   on a record reduced to the contract fields (RECORD_CONTRACT, the fields every evaluation record carries).
3. Harness defects found in the A33 traces: idaes_check crashed on a scalar vapor/liquid total (AttributeError, 8
   calls); computed_by "unitops_equipment.<f>" was refused although unitops re-exports <f> (5 calls); submit_flowsheet
   was refused outside reactor_flowsheet (17 calls in parameters, model_checks and feedback, where A33's fuel and
   reactant checks send the agent back to its flowsheet); run_python was refused in extraction (3 calls).
"""
import json
from pathlib import Path

import development_gate

VERSION = "A34"
FEED_FLOOR = 0.9
RECORD_CONTRACT = ("T_K", "P_bar", "X", "S", "r", "y_key", "y_cofeed", "components", "t_cycle_h", "catalyst",
                   "S_by", "kd_h", "kd_order")      # A36.2: by-product selectivities and printed deactivation (or None)
PORTABILITY_SAMPLE = 8
# species -> prices.json item
import fresh_feed
PRICED_SPECIES = dict(fresh_feed.COMMODITIES, C2H5OH="ethanol", CH3CH2OH="ethanol")   # A36: one map, in fresh_feed
TO_USD_PER_T = {"USD/t": 1.0, "USD/kg": 1000.0}
FLOWSHEET_STAGES = ("parameters", "mechanism_kinetics", "model_code", "model_checks", "atomic_model", "feedback")


def on(h):
    return development_gate.at_least(getattr(h, "amendment", ""), 34)


def _prices(ws):
    for p in (Path(ws) / "prices.json", Path(__file__).with_name("prices.json")):
        try:
            return json.loads(p.read_text(encoding="utf-8"))["prices"]
        except (OSError, ValueError, KeyError):
            continue
    return {}


def feed_price_failures(ref, reaction, ws):
    prices = _prices(ws)
    fed = (((ref or {}).get("physics") or {}).get("boundary") or {}).get("in_t_per_t") or {}
    feed = ((ref or {}).get("parts") or {}).get("feed")
    if not fed or not isinstance(feed, (int, float)):
        return []
    rows, floor = [], 0.0
    for s, v in ((reaction or {}).get("nu") or {}).items():
        item = PRICED_SPECIES.get(s)
        if v >= 0 or item not in prices or not fed.get(s):
            continue
        unit = prices[item].get("unit")
        factor = fresh_feed.per_tonne(s, prices[item])
        if factor is None:
            continue
        usd = float(fed[s]) * float(prices[item]["value"]) * factor
        floor += usd
        rows.append(f"{s} {float(fed[s]):.4g} t/t x {prices[item]['value']} {unit} = {usd:.4g} USD/t")
    if floor <= 0 or feed >= FEED_FLOOR * floor:
        return []
    return [f"reference: parts.feed is {feed:.4g} USD/t but the fresh reactants entering the battery limit cost "
            f"{floor:.4g} USD/t at prices.json ({'; '.join(rows)}). Convert every price to USD per t of feed before "
            "multiplying by t feed per t product (USD/kg x 1000), and charge every purchased reactant"]


def portable(rec):
    """The record reduced to the evaluation contract."""
    return {k: rec.get(k) for k in RECORD_CONTRACT}


def portability_failures(m, recs):
    for rec in recs[:PORTABILITY_SAMPLE]:
        try:
            out = m.plant_cost(portable(rec))
            c = float(out["cost_usd_per_t"])
            if not c > 0:
                raise ValueError(f"cost_usd_per_t = {c}")
        except Exception as e:  # noqa: BLE001
            return [f"{rec.get('paper')}#{rec.get('idx')}: plant_cost raised {type(e).__name__}: {str(e)[:160]} on the "
                    f"record reduced to its contract fields {list(RECORD_CONTRACT)}. plant_cost must cost any record "
                    "from these fields alone: no lookup by paper, idx or row in records.csv (kinetics_fit.nearest_record "
                    "returns the record itself when records.csv has no match)"]
    return []


def canonical_module(mid):
    """unitops re-exports the unitops_equipment functions; their registered ids are unitops.<f>."""
    if isinstance(mid, str) and mid.startswith("unitops_equipment."):
        return "unitops." + mid.split(".", 1)[1]
    return mid


PROMPT = """
A34 checks on the reference plant and records (check_model):
- feed_price: parts.feed covers the fresh reactants at prices.json; convert USD/kg to USD/t (x 1000) before use.
- record_portability: plant_cost(rec) must work on a record that carries only T_K, P_bar, X, S, r, y_key, y_cofeed,
  components, t_cycle_h and catalyst (the held-out evaluation sends records in this form).
submit_flowsheet is available in every modelling stage: resubmit the flowsheet whenever a check sends you back to it.
"""
