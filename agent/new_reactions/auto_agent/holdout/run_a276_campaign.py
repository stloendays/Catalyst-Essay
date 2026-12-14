"""Run the A27.6 development gate, nine blind slots and held-out scoring on Windows."""

import argparse
import ctypes
from datetime import datetime
import hashlib
import json
import msvcrt
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from zipfile import ZipFile

REVIEW = Path(__file__).resolve().parents[1]
REPO = REVIEW.parents[2]
SUBTREE = Path("agent/new_reactions/auto_agent")
RUNS = Path(os.environ.get("AGENT_RUNS", "D:/agent_runs"))
POLICY = RUNS / "_route_policy_blind3.json"
VERSION = "A27.6"
MODEL = "gpt-5.6-sol"
sys.path.insert(0, str(REVIEW))
import reactions  # noqa: E402  A36: development reactions, questions and evaluators from reactions.json
DEV = {rx: (reactions.REACTIONS[rx]["question"], reactions.flags(rx)) for rx in reactions.development()}
ORDER = ("nh3dec", "nh3", "meoh")
SUFFIXES = ("", "b", "c")
NOWIN = subprocess.CREATE_NO_WINDOW
IDENTIFIERS = ("dois", "url_fragments", "keyword_sets")
RUNTIME_PACKAGES = {"figstyle", "idaes_runner", "task_cards"}
ROUTES = ["api-yes-personal", "api-yes-gptpro"]
PROBE = """import llm_route
def ping(client):
    for _ in client.responses.create(model='gpt-5.6-sol', input=[{'role':'user','content':'Reply with OK.'}],
                                      store=False, stream=True, max_output_tokens=16):
        pass
llm_route.Router('gpt-5.6-sol').call(ping)
"""
EXTERNAL = re.compile(r"(?:no route serves|APIConnectionError:|APITimeoutError:|UpstreamOutage:|"
                      r"interrupted: upstream outage|(?:InternalServerError|BadGatewayError):.*(?:502|503|504))", re.I)
OPEN = (None, "running", "starting")


def classify(returncode, terminal, log_tail):
    """Slot status after a build exits. A35.3: the runner writes 'interrupted: ...' itself after waiting out an
    outage (exit 75) and 'error: <type>' for a crash; older builds that died without a terminal ledger are still
    recognised from the end of their log."""
    if returncode and (str(terminal).startswith("interrupted:") or (terminal in OPEN and EXTERNAL.search(log_tail))):
        return "external interruption"
    return terminal if terminal not in OPEN else "process ended without terminal ledger"


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}


def write(path, value):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def is_build_input(name):
    path = Path(name)
    if path.is_relative_to(SUBTREE):
        rel = path.relative_to(SUBTREE)
        if len(rel.parts) == 1:
            return rel.suffix in (".py", ".json")
        return bool(rel.parts) and rel.parts[0] in RUNTIME_PACKAGES
    return path.parent in (Path("agent/new_reactions"), Path("agent/extraction")) and path.suffix == ".py"


def git(*args):
    return subprocess.run(["git", "-C", str(REPO), *args], check=True, text=True, encoding="utf-8",
                          stdout=subprocess.PIPE, creationflags=NOWIN).stdout.strip()


class MemoryStatus(ctypes.Structure):
    _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
                ("total", ctypes.c_uint64), ("available", ctypes.c_uint64),
                ("page_total", ctypes.c_uint64), ("page_available", ctypes.c_uint64),
                ("virtual_total", ctypes.c_uint64), ("virtual_available", ctypes.c_uint64),
                ("extended_available", ctypes.c_uint64)]


class Campaign:
    scheduling = "Commit before first blind slot, one at a time in reaction order, full nine authorized."
    version = VERSION
    run_tag = "a276"
    base_registration = "PREREG_A275_BLIND3.json"
    registration = "PREREG_A276_BLIND3.json"
    literature_pool = "A27.6 campaign pool, initially empty"
    shared_within_reaction = "Literature discovery and screening only, with fresh build contexts."

    def __init__(self, directory, ref, dev_index):
        self.directory = directory
        self.ref = git("rev-parse", ref)
        self.dev_names = {rx: f"{rx}_{self.run_tag}_d{dev_index}" for rx in DEV}
        self.order = tuple(getattr(self, "order", ORDER))
        self.previous = read(REVIEW / "holdout" / self.base_registration)
        self.source = directory / f"source_{self.ref[:10]}"
        self.runtime = self.source / SUBTREE
        self.results = directory / "evaluation"
        self.results.mkdir(exist_ok=True)
        self.state_path = directory / "campaign_status.json"
        self.state = read(self.state_path) or dict(version=self.version, ref=self.ref, slots={}, attempts={}, scores={})
        if self.state["ref"] != self.ref:
            raise ValueError("Campaign directory already belongs to a different implementation")
        self.dev_env = self.environment("development")
        self.blind_env = self.environment("blind")

    def status(self, phase, message):
        self.state.update(phase=phase, message=message, updated=datetime.now().isoformat(timespec="seconds"))
        write(self.state_path, self.state)
        print(self.state["updated"], message, flush=True)

    def environment(self, phase):
        return dict(os.environ, LLM_POLICY_FILE=str(POLICY), LLM_WAIT_ON_LIMIT="1",
                    PAPER_POOL_DIR=str(self.directory / f"{phase}_pools"),
                    ENGINEERING_DB_DIR=str(self.directory / f"{phase}_engineering"),
                    PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", OPENBLAS_NUM_THREADS="1")

    def prepare(self):
        if self.runtime.is_dir():
            return
        archive = self.directory / f"source_{self.ref[:10]}.zip"
        git("archive", "--format=zip", f"--output={archive}", self.ref,
            "agent/new_reactions", "agent/extraction")
        with ZipFile(archive) as z:
            members = [name for name in z.namelist() if is_build_input(name)]
            z.extractall(self.source, members)
            holdout = self.runtime / "holdout"
            holdout.mkdir(exist_ok=True)
            for rx in (*DEV, *self.order):
                name = f"{rx}.json"
                selector = json.loads(z.read(f"{SUBTREE.as_posix()}/holdout/{name}"))
                write(holdout / name, {key: selector[key] for key in IDENTIFIERS if key in selector})

    def ready(self, phase, env):
        policy = read(Path(env["LLM_POLICY_FILE"]))
        if policy["routes"] != ROUTES or policy["advisor_cap_usd"] != 0:
            raise ValueError("The campaign requires the established personal/GPT-PRO policy with zero advisor spend")
        probe_env = dict(env, PYTHONPATH=str(self.source / "agent/extraction"))
        probe_env.pop("LLM_WAIT_ON_LIMIT")
        probe_env["LLM_OUTAGE_MAX_S"] = "0"      # the probe reports an outage at once; this loop does the waiting
        while True:
            mem = MemoryStatus()
            mem.length = ctypes.sizeof(mem)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem))
            if mem.available < 2.5 * 1024**3:
                self.status(phase, f"Waiting for 2.5 GiB available RAM ({mem.available / 1024**3:.2f} GiB)")
                time.sleep(60)
                continue
            try:
                check = subprocess.run([sys.executable, "-c", PROBE], cwd=self.runtime, env=probe_env,
                                       capture_output=True, timeout=300, creationflags=NOWIN)
                if check.returncode == 0:
                    return
                details = check.stderr.lower()
                reason = "route quota" if any(x in details for x in (b"429", b"usage limit", b"usage_limit")) else "route unavailable"
            except subprocess.TimeoutExpired:
                reason = "route probe deadline"
            self.status(phase, f"Waiting for API-YES personal/GPT-PRO ({reason})")
            time.sleep(300)

    def build_environment(self, phase, name):
        return self.dev_env if phase == "development" else self.blind_env

    def build(self, phase, base, rx, question, flags):
        if base in self.state["slots"]:
            return self.state["slots"][base]
        for suffix in SUFFIXES:
            name = base + suffix
            if name in self.state["attempts"]:
                continue
            ws = RUNS / name
            if ws.exists():
                raise RuntimeError(f"Unexpected existing workspace {ws}. Verify its ledger and process before resuming.")
            env = self.build_environment(phase, name)
            self.ready(phase, env)
            if phase == "blind":
                self.verify_freeze()
            logfile = RUNS / f"{name}.stdout.txt"
            command = [sys.executable, "-u", "runner.py", name, question, "--build", rx, *flags,
                       "--model", MODEL, "--extract-model", MODEL, "--max-turns", "300", "--max-usd", "40"]
            with logfile.open("x", encoding="utf-8") as log:
                child = subprocess.Popen(command, cwd=self.runtime, env=env, stdout=log,
                                         stderr=subprocess.STDOUT, creationflags=NOWIN)
                self.state["current"] = dict(run=name, slot=base, pid=child.pid, log=str(logfile))
                self.status(phase, f"{name} started (PID {child.pid})")
                returncode = child.wait()
            ledger = read(ws / "ledger.json")
            terminal = ledger.get("status")
            error = logfile.read_text(encoding="utf-8", errors="replace")[-9000:]
            # A realistic route failure can terminate a build before it writes a ledger or at an API call.
            # A normal finish, scientific refusal, timeout and invalidity all consume their formal slots.
            status = classify(returncode, terminal, error)
            interrupted = status == "external interruption"
            attempt = dict(run=name, workspace=str(ws), reaction=rx, phase=phase, returncode=returncode, status=status,
                           turns=ledger.get("tokens", {}).get("agent_calls"), wall_minutes=ledger.get("wall_minutes"),
                           wait_minutes=ledger.get("wait_minutes"), usd=ledger.get("usd_list_price"),
                           model_check=read(ws / "model_check.json").get("passed"), stop=ledger.get("stop_reason"))
            self.state["attempts"][name] = attempt
            self.state["current"] = None
            if not interrupted:
                self.state["slots"][base] = attempt
            self.status(phase, f"{name} ended: {attempt['status']}")
            if not interrupted:
                return attempt
        raise RuntimeError(f"{base}: interruption retries exhausted")

    def tasks(self, prior):
        """Registered tasks of this campaign's test reactions (historical series: the base registration's text)."""
        return {rx: prior["tasks"][rx] if rx in prior.get("tasks", {}) else reactions.task(rx) for rx in self.order}

    def freeze(self):
        prior = self.previous
        file = REVIEW / "holdout" / self.registration
        if file.exists():
            self.frozen = read(file)
            self.verify_freeze()
            return
        # A36 fix: load the gate from the build snapshot by path. A plain import returned the module already imported
        # from the repository checkout, whose digest covers the full holdout files rather than the snapshot's
        # identifier-only copies, and refused development builds that had passed (a36, 2026-12-14).
        import importlib.util
        spec = importlib.util.spec_from_file_location(f"snapshot_gate_{self.ref[:10]}", self.runtime / "development_gate.py")
        gate = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(self.runtime))
        try:
            spec.loader.exec_module(gate)
        finally:
            sys.path.pop(0)
        harness = gate.harness_digest()
        gate.require(RUNS, self.version, harness)
        evidence = {rx: self.state["slots"][base] for rx, base in self.dev_names.items()}
        for rx, row in evidence.items():
            ws = Path(row["workspace"])
            stamp = read(ws / "build_version.json")
            if not (row["status"] == "finished" and row["model_check"] is True
                    and stamp["harness_sha256"] == harness and stamp["prospective"] is True
                    and stamp["reaction_key"] == rx and stamp["atomic"] is gate.DEVELOPMENT[rx]):
                raise ValueError(f"Development gate failed for {row['run']}")
            if gate.DEVELOPMENT[rx] and not (read(ws / "atomic_check.json").get("passed") is True and
                                             read(ws / "three_optima.json").get("grid_points") == 201):
                raise ValueError(f"Atomic development outputs incomplete for {row['run']}")
        if any(Path(self.blind_env["PAPER_POOL_DIR"]).rglob("*.json")):
            raise ValueError("Blind screening pool must start empty")
        files = {
            str(p.relative_to(self.source).as_posix()): digest(p) for p in self.source.rglob("*")
            if p.is_file() and p.suffix in (".py", ".json", ".csv") and "__pycache__" not in p.parts
        }
        score_files = {
            path: digest(REVIEW / path) for path in prior.get("scoring_sha256", prior.get("frozen_sha256", {}))
            if (REVIEW / path).is_file()
        }
        plan = [dict(slot=f"{rx}_{self.run_tag}_r{i}", reaction=rx, trial=i) for rx in self.order for i in (1, 2, 3)]
        self.frozen = dict(id=f"{self.version}-BLIND3", written=datetime.now().isoformat(timespec="seconds"),
                           base=self.base_registration, implementation=self.ref, harness_sha256=harness,
                           agent=dict(prior["agent"], literature_pool=self.literature_pool),
                           tasks=self.tasks(prior), slots=plan, development=evidence,
                           shared_within_reaction=self.shared_within_reaction,
                           scheduling=self.scheduling,
                           runtime_sha256=files, scoring_sha256=score_files)
        write(file, self.frozen)
        rel = str(file.relative_to(REPO))
        git("add", "--", rel)
        git("commit", "-m", f"Register {self.version} three-reaction blind campaign after prospective development", "--", rel)
        self.verify_freeze()

    def verify_freeze(self):
        if self.frozen["implementation"] != self.ref:
            raise ValueError("Registered implementation differs from active snapshot")
        relative = f"agent/new_reactions/auto_agent/holdout/{self.registration}"
        if json.loads(git("show", f"HEAD:{relative}")) != self.frozen:
            raise ValueError(f"{self.version} registration must be committed before a blind run")
        for root, key in ((self.source, "runtime_sha256"), (REVIEW, "scoring_sha256")):
            changed = [p for p, want in self.frozen[key].items() if digest(root / p) != want]
            if changed:
                raise ValueError("Registered files changed: " + ", ".join(changed))

    def score(self, rx):
        if self.state["scores"].get(rx, {}).get("status") == "complete":
            return
        candidates = [row for row in self.state["attempts"].values() if row["phase"] == "blind" and row["reaction"] == rx]
        input_script = """import contextlib
import sys
from pathlib import Path
from audit_holdout import audit
with contextlib.redirect_stdout(sys.stderr):
    rx, dest = sys.argv[1:3]
    for arg in sys.argv[3:]:
        ws = Path(arg)
        if (ws / 'trace.jsonl').is_file():
            audit(ws, rx, output_dir=Path(dest) / 'audits' / ws.name)
"""
        log_path = self.results / f"{rx}_evaluation.log"
        with log_path.open("w", encoding="utf-8") as log:
            def score_command(args):
                subprocess.run([sys.executable, "-X", "utf8", *args], cwd=REVIEW, env=self.blind_env, stdout=log,
                               stderr=subprocess.STDOUT, creationflags=NOWIN, check=True, timeout=5400)

            try:
                score_command(["-c", input_script, rx, str(self.results), *(row["workspace"] for row in candidates)])
                eligible = []
                for row in candidates:
                    audit = read(self.results / "audits" / row["run"] / "holdout_audit.json")
                    row["audit"] = {key: audit.get(key) for key in ("eligible", "leak", "review_required", "named_refused")}
                    if row["status"] == "finished" and row["model_check"] is True and audit.get("eligible") is True:
                        eligible.append(row["workspace"])
                if eligible:
                    if reactions.REACTIONS[rx]["evaluation"] == "tea_targets":   # A36: nh3dec and the new reactions
                        evaluate = "import sys; from evaluate_builds import main; main(sys.argv[1], sys.argv[3:], output_dir=sys.argv[2])"
                        score_command(["-c", evaluate, rx, str(self.results), *eligible])
                    else:
                        score_command(["blind_eval.py", rx, *eligible, "--output-dir", str(self.results)])
                if len(eligible) >= 2:
                    score_command(["replicate_compare.py", str(self.results / rx), *eligible])
                self.state["scores"][rx] = dict(status="complete", eligible=len(eligible), planned=3)
            except (subprocess.SubprocessError, OSError, ValueError) as exc:
                self.state["scores"][rx] = dict(status="attention", log=str(log_path), error=str(exc))
        self.status("scoring", f"{rx} scoring: {self.state['scores'][rx]['status']}")

    def run(self, prepare_only):
        self.prepare()
        if prepare_only:
            self.status("prepared", "Isolated build source prepared; model APIs were not called.")
            return
        for rx, (question, flags) in DEV.items():
            result = self.build("development", self.dev_names[rx], rx, question, flags)
            if not (result["status"] == "finished" and result["model_check"] is True):
                raise RuntimeError(f"{result['run']} failed the prospective development gate")
        self.freeze()
        self.status("blind", f"{self.version} locked; starting nine blind slots.")
        for rx in self.order:
            target = self.frozen["tasks"][rx]
            for slot in self.frozen["slots"]:
                if slot["reaction"] == rx:
                    self.build("blind", slot["slot"], rx, target["reaction"], target["flags"])
        # Score after every build has ended. Scoring artifacts are kept outside build and cache paths.
        for rx in self.order:
            self.score(rx)
        complete = all(row["status"] == "complete" for row in self.state["scores"].values())
        self.status("complete" if complete else "attention", "All nine blind slots ended; " +
                    ("held-out scoring and audit complete." if complete else "inspect scorer outputs."))


def main(campaign_type=Campaign):
    parser = argparse.ArgumentParser(description=campaign_type.__doc__ or __doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--ref", required=True)
    parser.add_argument("--dev-index", type=int, default=1)
    parser.add_argument("--prepare-only", action="store_true")
    options = parser.parse_args()
    options.directory.mkdir(parents=True, exist_ok=True)
    with (options.directory / "campaign.lock").open("a+b") as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001 | 0x00000002)
        campaign = campaign_type(options.directory, options.ref, options.dev_index)
        try:
            campaign.run(options.prepare_only)
        except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
            campaign.status("attention", str(exc))
            raise


if __name__ == "__main__":
    main()
