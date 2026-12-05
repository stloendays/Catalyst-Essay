"""Replay the A33 reference-plant checks and the report-number pool on archived workspaces (local CPU, no model calls).

For each workspace: internal_fuel_first and reactant_loss on its own reference plant, and, when report_fields.json
exists, the report numbers that the A32 pool refused and the A33 pool (harness-printed report numbers added) still
refuses.
"""
import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import a19_tools
import a33
import replay_a32


def report_numbers(source):
    fields = a19_tools._json(source / "report_fields.json") or {}
    if not fields:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        for name in a19_tools.RESULT_FILES + ("report.md", "report_fields.json"):
            if (source / name).exists():
                shutil.copy2(source / name, Path(tmp) / name)
        pool_a33 = a19_tools.file_numbers(tmp)
        (Path(tmp) / "report.md").unlink(missing_ok=True)
        pool_a32 = a19_tools.file_numbers(tmp)
        out = {}
        for k, text in fields.items():
            nums = a19_tools.text_numbers(str(text))
            a = [s for s, x, suf in nums if not a19_tools._matches(s, x, suf, pool_a32)]
            b = [s for s, x, suf in nums if not a19_tools._matches(s, x, suf, pool_a33)]
            if a or b:
                out[k] = dict(a32=a, a33=b)
        return out


def replay(source):
    row = dict(run=source.name)
    with tempfile.TemporaryDirectory() as tmp:
        try:
            h = replay_a32.harness(source, Path(tmp))
            m = h._load_model()
            ref = m.reference()
            fails = a33.reference_failures(ref, m.REACTION)
            row.update({k: [x[:220] for x in v] for k, v in fails.items()})
            row["fails"] = sorted(k for k, v in fails.items() if v)
        except Exception as e:  # noqa: BLE001
            row["error"] = f"{type(e).__name__}: {str(e)[:200]}"
    row["report_numbers"] = report_numbers(source)
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspaces", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rows = [replay(ws) for ws in args.workspaces]
    args.output.write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    for r in rows:
        print(r["run"], r.get("error") or r["fails"], "| report:", r["report_numbers"])
