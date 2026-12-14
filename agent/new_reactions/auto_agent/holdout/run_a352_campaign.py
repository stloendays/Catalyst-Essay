"""A35.2. Two prospective development builds, then the three historical reactions in independent lanes."""
from concurrent.futures import ThreadPoolExecutor
from copy import copy
from threading import Lock

import run_a276_campaign as driver
import run_a31_campaign
from run_a35_development import Development, isolated_environment


class Campaign(run_a31_campaign.Campaign):
    version = Development.version
    run_tag = Development.run_tag
    registration = "PREREG_A352_BLIND3.json"
    scheduling = ("Historical improvement series. Both development builds must finish before registration. "
                  "Different reactions can run together, replicates within a reaction run in order. "
                  "One paid attempt per slot. Audit and score only after all builds exit.")

    def lane(self, rx):
        # Each worker owns its process handle and mutable state. Only the parent publishes the ledger.
        worker = copy(self)
        worker.rx = rx
        worker.state = {key: {k: v for k, v in self.state[key].items() if v["reaction"] == rx}
                        for key in ("slots", "attempts")}
        folder = self.directory / "reactions" / rx
        folder.mkdir(parents=True, exist_ok=True)
        private = isolated_environment(folder)
        worker.dev_env = dict(self.dev_env, **private)
        worker.blind_env = dict(self.blind_env, **private)

        def publish(phase, message):
            with self.lock:
                for key in ("slots", "attempts"):
                    self.state[key].update(worker.state[key])
                self.state.setdefault("active", {})[rx] = worker.state.get("current")
                self.state.setdefault("messages", {})[rx] = message
                self.status(phase, f"{rx}: {message}")
        worker.status = publish
        return worker

    def reaction(self):
        rx = self.rx
        if rx in driver.DEV:
            question, flags = driver.DEV[rx]
            result = self.build("development", self.dev_names[rx], rx, question, flags)
            Development.require_complete(self, result, flags)
            self.status("development", f"{result['run']} complete with current artifacts")
            return
        task = self.frozen["tasks"][rx]
        for slot in self.frozen["slots"]:
            if slot["reaction"] == rx:
                name = slot["slot"]
                try:
                    self.build("blind", name, rx, task["reaction"], task["flags"])
                except RuntimeError:
                    attempt = self.state["attempts"].get(name, {})
                    if attempt.get("status") != "external interruption":
                        raise
                    self.state["slots"][name] = attempt
                    self.status("blind", f"{name} interrupted, retained without retry")

    def parallel(self, reactions):
        lanes = [self.lane(rx) for rx in reactions]
        with ThreadPoolExecutor(max_workers=len(lanes)) as pool:
            futures = [pool.submit(lane.reaction) for lane in lanes]
            for task in futures:
                task.result()

    def run(self, prepare_only):
        self.prepare()
        if prepare_only:
            self.status("prepared", "Snapshot and inputs prepared. No model calls.")
            return
        self.lock = Lock()
        self.parallel(driver.DEV)
        self.freeze()
        self.status("blind", "Development verified. Historical reaction series registered.")
        self.parallel(driver.ORDER)
        for rx in driver.ORDER:
            self.score(rx)
        complete = all(self.state["scores"][rx]["status"] == "complete" for rx in driver.ORDER)
        self.status("complete" if complete else "attention", "All builds ended. See scores for eligible counts.")


if __name__ == "__main__":
    driver.SUFFIXES = ("",)
    driver.main(Campaign)
