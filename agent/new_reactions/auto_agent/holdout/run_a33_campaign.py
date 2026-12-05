"""Run A33: prospective PDH and CO2-methanation development, the frozen nine-slot blind campaign (NH3 decomposition,
NH3 synthesis, methanol, three each) and held-out scoring, on the A31 driver and literature inputs (user 2026-12-05:
"做 A33，改完重新跑完整流程，要确保结果很好，完整"). A33 = A32 + internal fuel burned before heat is bought, reactant
loss bound, harness-printed report numbers accepted, numeric elasticity base in run_analysis (a33.py)."""
import run_a276_campaign as driver
import run_a31_campaign


class Campaign(run_a31_campaign.Campaign):
    version = "A33"
    run_tag = "a33"
    registration = "PREREG_A33_BLIND3.json"


if __name__ == "__main__":
    driver.main(Campaign)
