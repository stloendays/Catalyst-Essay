"""A35.3. A35.2 science unchanged. Builds wait out upstream outages on the same route and always end with a terminal
ledger, so an outage no longer consumes slots (A35.2: 8 of 9 slots lost to a two-hour API-YES outage)."""
import run_a276_campaign as driver
import run_a352_campaign


class Campaign(run_a352_campaign.Campaign):
    version = "A35.3"
    run_tag = "a353"
    base_registration = "PREREG_A352_BLIND3.json"
    registration = "PREREG_A353_BLIND3.json"
    scheduling = run_a352_campaign.Campaign.scheduling + (
        " A35.3: an upstream outage is waited out inside the build for up to LLM_OUTAGE_MAX_S (default 4 h, waiting"
        " time); a longer outage ends the build as 'interrupted: upstream outage', kept without a paid retry.")


if __name__ == "__main__":
    driver.SUFFIXES = ("",)
    driver.main(Campaign)
