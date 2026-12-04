"""A25 cache inputs, deterministic checkpoints and bounded runner observations."""

import csv
import hashlib
import io
import json
from pathlib import Path

import sensitivity_decision

VERSION = "A25"
GENERATED = {"a22_catalysts.csv", "accounting.json", "focus.json", "impact_map.json", "model_skeleton.py",
             "holdout_audit.json", "estimates.json", "atomic_calls.log",
             "workflow.json"}                  # A27.4: copy of the current workflow revision, written by the harness
BASIS_FILES = {"prices.json", "task_card.json", "paper_weights.json"}
INPUT_EXTENSIONS = {".py", ".json", ".jsonl", ".csv", ".tsv", ".yaml", ".yml", ".txt", ".toml", ".npy", ".npz"}
ARTIFACTS = {
    "run_analysis": ("analysis.json", ("costs.csv",)),
    "run_sensitivity": ("sensitivity.json", ()),
    "assess_assumptions": ("evidence_debt.json", ()),
    "check_atomic": ("atomic_check.json", ()),
    "run_three_optima": ("three_optima.json", ()),
}


def enabled(h):
    return getattr(h, "amendment", "") >= VERSION


def json_file(path):
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def _content(p):
    raw = p.read_bytes()
    if p.suffix in (".json", ".jsonl", ".csv"):
        try:
            text = raw.decode("utf-8")
            if p.suffix == ".json":
                obj = json.loads(text)
            elif p.suffix == ".jsonl":
                obj = [json.loads(line) for line in text.splitlines() if line.strip()]
            else:
                obj = list(csv.reader(io.StringIO(text, newline=""), strict=True))
            # Preserve key order and text within fields because a model can use both.
            return json.dumps(obj, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
        except (ValueError, csv.Error):
            pass
    return raw


def fingerprint(ws, harness_files):
    """Hash root inputs, module/data dependencies and fixed price/design bases by relative path."""
    excluded = (set(harness_files) | GENERATED) - BASIS_FILES
    paths = [p for p in ws.iterdir() if p.is_file() and p.name not in excluded and p.suffix in INPUT_EXTENSIONS]
    for name in ("modules", "data"):
        paths.extend(p for p in (ws / name).rglob("*") if p.is_file() and p.suffix in INPUT_EXTENSIONS
                     and "__pycache__" not in p.parts)
    digest = hashlib.sha256()
    for p in sorted(paths):
        name = p.relative_to(ws).as_posix().encode("utf-8")
        digest.update(len(name).to_bytes(4, "big") + name)
        digest.update(hashlib.sha256(_content(p)).digest())
    return digest.hexdigest()


def checkpoint(h, tool, fp=None):
    """A durable successful artifact is valid only against this version of the scientific inputs."""
    if not enabled(h):
        return {}
    name, companion = ARTIFACTS[tool]
    doc = json_file(h.ws / name)
    if not doc or doc.get("input_fingerprint") != (fp or h._fingerprint()) or doc.get("passed") is False:
        return {}
    if tool == "check_atomic" and not doc.get("passed"):
        return {}
    if tool == "run_sensitivity" and sensitivity_decision.enabled(h):
        decision = doc.get("scenario_decision")
        if not isinstance(decision, dict) or decision.get("method") != sensitivity_decision.METHOD:
            return {}
    if not all((h.ws / f).is_file() for f in companion):
        return {}
    return doc


def model_checkpoint(h, fp=None):
    fp = fp or h._fingerprint()
    doc = json_file(h.ws / "model_check.json")
    return (doc.get("passed") and doc.get("input_fingerprint") == fp
            and doc.get("check_inputs_key") == h._check_inputs_key(fp))


def reuse_reply(tool):
    return json.dumps(dict(reused=True, artifact=ARTIFACTS[tool][0], note="Inputs match the completed step."))


def engineering_costed(out):
    failures = ((out.get("accounting") or {}).get("engineering") or {}).get("failures") or []
    if failures:
        raise ValueError("engineering checks: " + " | ".join(failures[:3]))
    return out


def bounded_output(ws, tool, turn, output, limit):
    """Preserve complete long replies and return navigable diagnostics in the conversation."""
    if len(output) <= limit:
        return output
    folder = ws / "tool_outputs"
    folder.mkdir(exist_ok=True)
    seq = 1
    while True:
        file = folder / f"{turn:03d}_{tool}_overflow_{seq}.txt"
        try:
            with file.open("x", encoding="utf-8") as f:
                f.write(output)
            break
        except FileExistsError:
            seq += 1
    path = file.relative_to(ws).as_posix()
    try:
        doc = json.loads(output)
    except ValueError:
        doc = None
    if isinstance(doc, dict):
        priority = ("passed", "status", "error", "exception_location", "next_action", "chained", "failures", "reference")
        summary = {k: doc[k] for k in priority if k in doc}
        if isinstance(summary.get("failures"), dict):
            summary["failures"] = {k: v[:1] if isinstance(v, list) else v for k, v in summary["failures"].items()}
        response = json.dumps(dict(summary, full_output=path), ensure_ascii=False, default=str)
        if summary and len(response) <= limit:
            return response
    suffix = f"\n[truncated response; full output in {path}]"
    available = limit - len(suffix) - 12
    head = available * 2 // 3
    return output[:head] + "\n[...]\n" + output[-(available - head):] + suffix
