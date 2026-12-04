"""Run A30 development and nine serial blind slots with shared starting bibliographies."""

import json
from pathlib import Path
import shutil
import subprocess
import sys

import run_a276_campaign as driver


SEARCHES = {
    "pdh": ("catalyst propane dehydrogenation conversion selectivity stability experiment", "propane dehydrogenation"),
    "ch4": ("carbon dioxide methanation catalytic conversion activity stability experiment", "CO2 methanation"),
    "nh3dec": ("ammonia decomposition catalyst hydrogen activity conversion stability experiment", "ammonia decomposition"),
    "nh3": ("ammonia synthesis catalyst nitrogen hydrogen activity productivity experiment", "ammonia synthesis"),
    "meoh": ("carbon dioxide hydrogenation to methanol catalyst selectivity productivity experiment", "CO2 methanol"),
}
SEED_SCRIPT = """
from pathlib import Path
import sys, json
from literature_search import discover
from runner import holdout_hit
rx, query, terms = sys.argv[1:4]
selector = json.loads((Path("holdout") / (rx + ".json")).read_text(encoding="utf-8"))
rows, status = discover(query, terms, 24, 1990,
                        lambda row, doi: not holdout_hit(selector, json.dumps(dict(row, doi=doi), ensure_ascii=False)))
print(json.dumps(dict(reaction=rx, query=query, title_terms=terms, limit=24, from_year=1990,
                      candidates=rows, service_status=status), ensure_ascii=False))
"""


class Campaign(driver.Campaign):
    version = "A30"
    run_tag = "a30"
    base_registration = "PREREG_A276_BLIND3.json"
    registration = "PREREG_A30_BLIND3.json"
    literature_pool = "Frozen starting bibliography and per-build screening pools"
    shared_within_reaction = ("Identical first bibliographic candidates and verified source caches. "
                              "Supplementary searches, screening, engineering stores and model workspaces are independent.")

    def environment(self, phase):
        env = super().environment(phase)
        env.update(A30_BIBLIOGRAPHY_DIR=str(self.source / "starting_bibliographies"),
                   PAPER_CATALOG_DIR=str(self.source / "bibliography_catalog"),
                   LLM_POLICY_FILE=str(self.source / "route_policy.json"))
        return env

    def prepare(self):
        super().prepare()
        route_file = Path(self.dev_env["LLM_POLICY_FILE"])
        if not route_file.is_file():
            driver.write(route_file, driver.read(driver.POLICY))
        catalog = Path(self.dev_env["PAPER_CATALOG_DIR"])
        if not catalog.is_dir():
            catalog.mkdir()
            library = Path(self.dev_env.get("PAPER_LIBRARY", str(driver.RUNS / "_paper_library")))
            for path in sorted((library / "catalog").glob("*.csv")):
                shutil.copy2(path, catalog / path.name)
        seed_dir = Path(self.dev_env["A30_BIBLIOGRAPHY_DIR"])
        seed_dir.mkdir(exist_ok=True)
        for rx, (query, terms) in SEARCHES.items():
            path = seed_dir / f"{rx}.json"
            if path.is_file():
                continue
            self.status("preparation", f"Preparing {rx} starting bibliography.")
            result = subprocess.run([sys.executable, "-X", "utf8", "-c", SEED_SCRIPT, rx, query, terms],
                                    cwd=self.runtime, env=self.dev_env, capture_output=True, text=True, encoding="utf-8",
                                    creationflags=driver.NOWIN, check=True, timeout=120)
            seed = json.loads(result.stdout.splitlines()[-1])
            if not seed["candidates"]:
                raise ValueError(f"{rx} starting bibliography is empty ({seed['service_status']})")
            driver.write(path, seed)
            self.status("preparation", f"{rx} starting bibliography has {len(seed['candidates'])} eligible candidates.")

    def build_environment(self, phase, name):
        env = dict(super().build_environment(phase, name))
        env["PAPER_POOL_DIR"] = str(Path(env["PAPER_POOL_DIR"]) / name)
        env["ENGINEERING_DB_DIR"] = str(Path(env["ENGINEERING_DB_DIR"]) / name)
        return env

    def freeze(self):
        for rx, name in self.dev_names.items():
            ws = Path(self.state["slots"][name]["workspace"])
            analysis = driver.read(ws / "analysis.json")
            sensitivity = driver.read(ws / "sensitivity.json")
            if (not analysis.get("input_fingerprint") or analysis.get("input_fingerprint") !=
                    sensitivity.get("input_fingerprint") or analysis.get("n_usable", 0) < 1 or
                    not sensitivity.get("scenario_decision")):
                raise ValueError(f"{rx} development needs current analysis and sensitivity artifacts before freezing")
        super().freeze()


if __name__ == "__main__":
    driver.main(Campaign)
