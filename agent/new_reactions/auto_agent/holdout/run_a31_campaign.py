"""Run the A31 close-out repair on the previously prepared A30 literature inputs."""
from pathlib import Path
import shutil

import run_a276_campaign as driver
import run_a30_campaign


class Campaign(run_a30_campaign.Campaign):
    version = "A31"
    run_tag = "a31"
    registration = "PREREG_A31_BLIND3.json"

    def prepare(self):
        driver.Campaign.prepare(self)
        previous_dir = self.directory.parent / "verified"
        previous = driver.read(previous_dir / "campaign_status.json")
        base = previous_dir / f"source_{previous['ref'][:10]}"
        for name in ("starting_bibliographies", "bibliography_catalog"):
            dest = self.source / name
            if not dest.exists():
                shutil.copytree(base / name, dest)
        policy = Path(self.dev_env["LLM_POLICY_FILE"])
        if not policy.exists():
            shutil.copyfile(base / policy.name, policy)
        super().prepare()


if __name__ == "__main__":
    driver.main(Campaign)
