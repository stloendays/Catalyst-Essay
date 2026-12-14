"""A36 reaction registry (reactions.json): roles, task text, atomic flag and evaluator of every reaction.

Adding a reaction: an entry in reactions.json, task_cards/<key>.json and holdout/<key>.json. development_gate,
run_ledger and the campaign drivers read the roles from here instead of keeping their own lists."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
_DATA = json.loads((HERE / "reactions.json").read_text(encoding="utf-8"))
REACTIONS = _DATA["reactions"]
INSTRUCTION = _DATA["instruction"]


def keys(role=None, series=None):
    return tuple(k for k, v in REACTIONS.items()
                 if (role is None or v["role"] == role) and (series is None or v["series"] == series))


def development():
    """{key: atomic} of the development reactions (the prospective gate before any test series)."""
    return {k: REACTIONS[k]["atomic"] for k in keys("development")}


def test_keys():
    return set(keys("test"))


def flags(key):
    atomic = REACTIONS[key]["atomic"]
    return ["--atomic", "--atomic-report-only"] if atomic == "report" else ["--atomic"] if atomic else []


def task(key):
    """The build question and flags of a test reaction, in the registration format of PREREG_*_BLIND3.json."""
    r = REACTIONS[key]
    evaluation = (f"audit_holdout.py <run> {key}; evaluate_builds.main('{key}', runs) against holdout/{key}.json targets"
                  if r["evaluation"] == "tea_targets" else f"audit_holdout.py <run> {key}; blind_eval.py {key} <runs>")
    return dict(reaction=f"{r['question']}. {INSTRUCTION}", flags=flags(key), evaluation=evaluation)


def disabled(key):
    """Catalyst property groups switched off for this reaction (task card disabled_properties; see a22.DISABLEABLE)."""
    card = json.loads((HERE / "task_cards" / f"{key}.json").read_text(encoding="utf-8"))
    import a22
    return a22.disabled(card)


def key_of(text):
    t = (text or "").lower()
    return next((k for k, v in REACTIONS.items() if v["match"] in t), "other")


def check(root=HERE):
    """Every registered reaction has its task card and holdout file; returns the list of problems."""
    problems = []
    for k in REACTIONS:
        for path in (root / "task_cards" / f"{k}.json", root / "holdout" / f"{k}.json"):
            if not path.is_file():
                problems.append(f"{k}: missing {path.relative_to(root).as_posix()}")
        if (root / "task_cards" / f"{k}.json").is_file():
            try:
                disabled(k)
            except ValueError as e:
                problems.append(f"{k}: {e}")
    return problems
