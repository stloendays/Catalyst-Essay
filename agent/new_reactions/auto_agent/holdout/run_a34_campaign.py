"""Run A34: prospective PDH and CO2-methanation development, the frozen nine-slot campaign (NH3 decomposition,
NH3 synthesis, methanol, three each) and held-out scoring, on the A31 driver and literature inputs (user 2026-12-13:
"你先把咱们这个升级一下，A34注意完整的升级哦"). A34 = A33 + feed priced from prices.json, record-contract portability,
nearest_record fallback, module id alias, idaes scalar phase totals, flowsheet in every modelling stage (a34.py)."""
import run_a276_campaign as driver
import run_a31_campaign


class Campaign(run_a31_campaign.Campaign):
    version = "A34"
    run_tag = "a34"
    registration = "PREREG_A34_BLIND3.json"


if __name__ == "__main__":
    driver.main(Campaign)
