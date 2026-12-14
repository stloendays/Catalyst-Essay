"""Replay the A36.1 and A36.2 checks on archived workspaces (local CPU, no model calls): the oxidation checks, and the
by-product / deactivation checks on the workspace's own records (records extracted before A36.2 carry no S_by or
printed kd, so closure and outlet stay inactive; regeneration and stability_used act on t_cycle_h)."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import a22
import a36
import a362
import replay_a32


def replay(source):
    row = dict(run=source.name)
    with tempfile.TemporaryDirectory() as tmp:
        try:
            h = replay_a32.harness(source, Path(tmp))
            m = h._load_model()
            ref = m.reference()
            recs = h._records()
            off = a22.disabled(a22._json(Path(tmp) / a22.CARD_FILE))
            out = dict(a36.check(ref), **a362.check(h, m, ref, recs, off))
            row.update({k: [x[:260] for x in v] for k, v in out.items()})
            row["fails"] = sorted(k for k, v in out.items() if v)
            row["records"] = len(recs)
            row["records_with_t_cycle"] = sum(1 for r in recs if r.get("t_cycle_h"))
        except Exception as e:  # noqa: BLE001
            row["error"] = f"{type(e).__name__}: {str(e)[:200]}"
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspaces", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rows = [replay(ws) for ws in args.workspaces]
    args.output.write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    for r in rows:
        print(r["run"], r.get("error") or (r["fails"], r["records"], r["records_with_t_cycle"]))
