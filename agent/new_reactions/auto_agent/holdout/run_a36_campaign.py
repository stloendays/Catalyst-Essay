"""A36 historical improvement series: the two development builds, then nh3dec, nh3 and meoh, three replicates each.

A36 = A35.2 science plus: upstream outages waited out inside a build with a terminal ledger always written (A35.3),
TRC-based heat capacities above 575-675 K, wide-range vapour pressures, new species and prices, and the reaction
registry (reactions.json)."""
import run_a276_campaign as driver   # first: puts auto_agent on sys.path
import run_a352_campaign


class Campaign(run_a352_campaign.Campaign):
    version = "A36"            # literal (a module-level development_gate import made the freeze use the checkout)
    run_tag = "a36"
    base_registration = "PREREG_A352_BLIND3.json"
    registration = "PREREG_A36_BLIND3.json"
    scheduling = run_a352_campaign.Campaign.scheduling + (
        " An upstream outage is waited out inside the build for up to LLM_OUTAGE_MAX_S (default 4 h, waiting time);"
        " a longer outage ends the build as 'interrupted: upstream outage', kept without a paid retry.")


if __name__ == "__main__":
    driver.SUFFIXES = ("",)
    driver.main(Campaign)
