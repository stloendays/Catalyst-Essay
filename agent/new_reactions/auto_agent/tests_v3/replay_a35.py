"""Recheck all usable development records in temporary workspace copies. No model API."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import a35
import replay_a32


def replay(source):
    with TemporaryDirectory() as tmp:
        h = replay_a32.harness(source, Path(tmp))
        m = h._load_model()
        rows = h._records()
        failures = {}
        audit = a35.RecordAudit(m.REACTION, h.ws, failures)
        audit.check(m, None, m.reference(), "reference")
        for rec in rows:
            audit.check(m, rec, m.plant_cost(dict(rec)), f"{rec['paper']}#{rec['idx']}")
        return dict(run=source.name, records=len(rows), failures=failures, **audit.summary)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("workspaces", type=Path, nargs="+")
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    results = []
    for ws in args.workspaces:
        row = replay(ws)
        print(row["run"], row["paired"], row["different_at_1ppm"], row["max_relative_difference"],
              {k: len(v) for k, v in row["failures"].items()}, flush=True)
        results.append(row)
    args.output.write_text(json.dumps(results, indent=2), encoding="utf-8")
