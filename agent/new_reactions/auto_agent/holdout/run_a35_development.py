"""Run one isolated A35 development reaction using A34's input policy. Never starts evaluation slots."""
from pathlib import Path
import shutil

import run_a276_campaign as driver
import run_a31_campaign


class Development(run_a31_campaign.Campaign):
    version = "A35.1"
    run_tag = "a351"

    def __init__(self, directory, ref, dev_index):
        self.rx = directory.name.removeprefix(self.run_tag + "_")
        if self.rx not in driver.DEV or directory.parent != driver.RUNS / "_a30_campaign":
            raise ValueError("Use D:/agent_runs/_a30_campaign/a351_pdh or a351_ch4")
        super().__init__(directory, ref, dev_index)

    def environment(self, phase):
        env = super().environment(phase)
        env.update(LLM_SPEND_FILE=str(self.directory / "route_spend.json"),
                   KNOWLEDGE_CACHE=str(self.directory / "knowledge"),
                   EXTRACTION_CACHE_DIR=str(self.directory / "extraction"))
        return env

    def prepare(self):
        super().prepare()
        for key, folder in (("KNOWLEDGE_CACHE", "_knowledge_cache"), ("EXTRACTION_CACHE_DIR", "_extraction_cache")):
            dest = Path(self.dev_env[key])
            if not dest.exists():
                dest.mkdir()
                for path in (driver.RUNS / folder).glob("*.json"):
                    shutil.copy2(path, dest / path.name)

    def run(self, prepare_only):
        self.prepare()
        if prepare_only:
            self.status("prepared", "Development inputs prepared without model calls.")
            return
        question, flags = driver.DEV[self.rx]
        name = self.dev_names[self.rx]
        result = self.build("development", name, self.rx, question, flags)
        ws = Path(result["workspace"])
        analysis, sensitivity = (driver.read(ws / f"{key}.json") for key in ("analysis", "sensitivity"))
        stamp, check = (driver.read(ws / f"{key}.json") for key in ("build_version", "model_check"))
        fp = check.get("input_fingerprint")
        if not (stamp.get("amendment") == self.version and stamp.get("prospective") is True
                and stamp.get("reaction_key") == self.rx and stamp.get("atomic") is bool(flags)
                and result["returncode"] == 0 and result["status"] == "finished" and result["model_check"] is True
                and fp and fp == analysis.get("input_fingerprint") == sensitivity.get("input_fingerprint")
                and analysis.get("n_usable", 0) > 0 and sensitivity.get("scenario_decision")
                and check["record_audit"]["paired"] == check["records_tested"]
                and (ws / "report.md").is_file()):
            raise RuntimeError(f"{name} needs review. Preserve the workspace and inspect its ledger and analysis.")
        if flags and not (driver.read(ws / "atomic_check.json").get("passed") is True
                          and driver.read(ws / "three_optima.json").get("grid_points") == 201):
            raise RuntimeError(f"{name} missing valid atomic results")
        self.status("complete", f"{name} development complete. No evaluation slots requested.")


if __name__ == "__main__":
    driver.SUFFIXES = ("",)  # External interruptions are reviewed before another paid attempt.
    driver.main(Development)
