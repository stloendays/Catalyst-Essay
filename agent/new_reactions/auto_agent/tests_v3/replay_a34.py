"""Replay the A34 checks on archived workspaces (local CPU, no model calls): feed_price on the reference plant and
record_portability on the usable records, with the workspace's own kinetics_fit.py replaced by the A34 harness copy
(the copy an A34 build receives)."""
import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import a34
import replay_a32


def replay(source, harness_kinetics):
    row = dict(run=source.name)
    with tempfile.TemporaryDirectory() as tmp:
        try:
            h = replay_a32.harness(source, Path(tmp))
            if harness_kinetics:
                shutil.copy2(HERE / "kinetics_fit.py", Path(tmp) / "kinetics_fit.py")
            m = h._load_model()
            ref = m.reference()
            recs = h._records()
            row["feed_price"] = [x[:260] for x in a34.feed_price_failures(ref, m.REACTION, Path(tmp))]
            row["record_portability"] = [x[:260] for x in a34.portability_failures(m, recs)]
            row["fails"] = sorted(k for k in ("feed_price", "record_portability") if row[k])
        except Exception as e:  # noqa: BLE001
            row["error"] = f"{type(e).__name__}: {str(e)[:200]}"
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspaces", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--own-kinetics", action="store_true", help="keep the workspace's kinetics_fit.py")
    args = parser.parse_args()
    rows = [replay(ws, not args.own_kinetics) for ws in args.workspaces]
    args.output.write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    for r in rows:
        print(r["run"], r.get("error") or r["fails"])
