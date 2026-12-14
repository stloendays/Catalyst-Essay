"""Prospective development evidence required by the nine-run blind campaign."""
import hashlib
import json
from pathlib import Path

A276 = "A27.6"
VERSION = "A36.2"
import reactions
BLIND = reactions.test_keys()          # A36: roles from reactions.json (test reactions need the development gate)
DEVELOPMENT = reactions.development()  # {key: atomic}


def at_least(version, amendment):
    major = (version or "").partition(".")[0]
    return major.startswith("A") and major[1:].isdecimal() and int(major[1:]) >= amendment


def a29_on(h):
    return at_least(getattr(h, "amendment", ""), 29)


def harness_digest():
    root = Path(__file__).resolve().parent
    digest = hashlib.sha256()
    patterns = ("*.py", "*.json", "idaes_runner/*.py", "task_cards/*.json", "figstyle/*.py")
    paths = [path for pattern in patterns for path in root.glob(pattern)]
    paths.extend(root / "holdout" / f"{key}.json" for key in sorted(BLIND | DEVELOPMENT.keys())
                 if (root / "holdout" / f"{key}.json").exists())
    paths.extend((root.parents[1] / "extraction").glob("*.py"))
    for path in sorted(paths):
        name = path.relative_to(root.parents[1]).as_posix()
        digest.update(name.encode() + b"\0" + hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).digest())
    return digest.hexdigest()


def read(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def require(root, amendment, digest):
    for reaction, atomic in DEVELOPMENT.items():
        for ws in root.glob(f"{reaction}_*_d*"):
            stamp = read(ws / "build_version.json")
            if (stamp.get("amendment") == amendment and stamp.get("harness_sha256") == digest
                    and stamp.get("reaction_key") == reaction and stamp.get("atomic") is atomic
                    and stamp.get("prospective") is True and read(ws / "ledger.json").get("status") == "finished"
                    and read(ws / "model_check.json").get("passed") is True):
                break
        else:
            raise ValueError(f"Blind start refused: {reaction} development build ({reaction}_*_d*, atomic={atomic}) "
                             f"must finish and pass model_check with the same {amendment} harness.")
