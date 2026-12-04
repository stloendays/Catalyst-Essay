"""Run A32: prospective PDH and CO2-methanation development, the frozen nine-slot blind campaign (NH3 decomposition,
NH3 synthesis, methanol, three each) and held-out scoring, on the A31 driver and literature inputs (user 2026-12-04:
"你来再升级一下，然后重新开始跑完完整的流程"). A32 = A31 + feed-pressure routing of reactants only, catalyst-inventory
saturation check, workflow messages for the A31 turn sinks (a32.py)."""
import run_a276_campaign as driver
import run_a31_campaign


class Campaign(run_a31_campaign.Campaign):
    version = "A32"
    run_tag = "a32"
    registration = "PREREG_A32_BLIND3.json"


if __name__ == "__main__":
    driver.main(Campaign)
