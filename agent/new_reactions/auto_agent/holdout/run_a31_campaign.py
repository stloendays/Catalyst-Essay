"""Run the A31 close-out repair on the previously prepared A30 literature inputs."""
from pathlib import Path
import shutil

import run_a276_campaign as driver
import run_a30_campaign


DESIGN_HANDOFF = (
    "After the first passing check_model, run optimize_design on the declared design variables before "
    "entering feedback. Apply the feasible optimum if it materially improves the current reference, "
    "then check the updated model. Refresh the optimization only if subsequent edits change its inputs. "
    "Complete this in a modeling or analysis stage before writing the report."
)


def with_design_handoff(question):
    return f"{question}. {DESIGN_HANDOFF}"


class Campaign(run_a30_campaign.Campaign):
    version = "A31"
    run_tag = "a31"
    registration = "PREREG_A31_BLIND3.json"

    def __init__(self, directory, ref, dev_index):
        super().__init__(directory, ref, dev_index)
        for rx in self.dev_names:
            finished = next((base for base, row in self.state["slots"].items()
                             if row["phase"] == "development" and row["reaction"] == rx
                             and row["status"] == "finished" and row["model_check"] is True), None)
            if finished:
                self.dev_names[rx] = finished
        self.previous["tasks"] = {
            rx: dict(task, reaction=with_design_handoff(task["reaction"]))
            for rx, task in self.previous["tasks"].items()
        }
        self.previous["agent"] = dict(self.previous["agent"], design_optimization_handoff=DESIGN_HANDOFF,
                                     launcher_revision=driver.git("rev-parse", "HEAD"))

    def build(self, phase, base, rx, question, flags):
        if phase == "development":
            question = with_design_handoff(question)
        return super().build(phase, base, rx, question, flags)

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
