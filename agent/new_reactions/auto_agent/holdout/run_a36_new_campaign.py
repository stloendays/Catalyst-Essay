"""A36 new reactions: the two development builds, then ODHE, OCM, propylene oxidation and glycerol dehydration
(reactions.json series 'new'), three replicates each, scored against the public plant studies in holdout/<key>.json.

Start only after the advisor has accepted the four reactions; no rule may be changed by looking at their results."""
import run_a276_campaign as driver   # first: puts auto_agent on sys.path
import run_a36_campaign
import reactions  # noqa: E402


class Campaign(run_a36_campaign.Campaign):
    version = "A36.2"          # the release the new-reaction series runs on (A36.1 oxidation, A36.2 by-products and decay)
    run_tag = "a362n"
    order = reactions.keys("test", "new")
    registration = "PREREG_A36_NEW4.json"
    shared_within_reaction = "Literature discovery and screening only, with fresh build contexts."
    scheduling = ("New-reaction series. Both development builds must finish before registration. Different reactions run "
                  "together, replicates within a reaction in order. One paid attempt per slot; an upstream outage is waited "
                  "out inside the build. Audit and score only after all builds exit.")


if __name__ == "__main__":
    driver.SUFFIXES = ("",)
    driver.main(Campaign)
