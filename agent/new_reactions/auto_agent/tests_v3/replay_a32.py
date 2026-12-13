"""Replay the two A32 checks on archived A31 workspaces (local CPU, no model calls).

inventory_saturation: every usable record of each build through its own model, loaded the way check_model loads it. feed_routes: the reference physics against the build's basis feeds, once with
every feed species (A26-A31) and once with the reactants only (A32).
"""
import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import a25
import a26
import a32
import build_mode
import equipment_auto


class Replay(build_mode.BuildMixin):
    pass


def harness(source, dest):
    for path in source.iterdir():
        if path.is_file() and path.suffix in (".py", ".json", ".csv", ".jsonl") and path.name != "trace.jsonl":
            shutil.copy2(path, dest / path.name)
        if path.is_dir() and path.name in ("modules", "data", "extracted"):
            shutil.copytree(path, dest / path.name)
        if path.is_dir() and path.name == "ocr":
            # The normalizer reads the paper text to distinguish total and partial pressure.
            (dest / path.name).mkdir(exist_ok=True)
            for text in path.glob("*.md"):
                shutil.copy2(text, dest / path.name / text.name)
    stamp = a25.json_file(source / "build_version.json")
    card = next(x["args"] for x in map(json.loads, (source / "trace.jsonl").read_text(encoding="utf-8").splitlines())
                if x.get("tool") == "check_records")
    h = Replay()
    h.ws, h.build_version, h.amendment, h.rxn = dest, stamp["version"], stamp["amendment"], stamp["reaction_key"]
    # _card_cfg parses the equation from the original task to convert a feed rate to product.
    # Without it, all coefficients default to a 1:1 product-to-feed molar ratio.
    h.reaction = a25.json_file(source / "ledger.json")["reaction"]
    h.card, h.stage = (card["key"], card["product"], card.get("cofeed")), "analysis"
    return h


def replay(source):
    with tempfile.TemporaryDirectory() as tmp:
        h = harness(source, Path(tmp))
        m = h._load_model()
        recs = h._records()
        groups, refused = {}, 0
        for rec in recs:
            try:
                out = m.plant_cost(dict(rec))
            except Exception:  # noqa: BLE001  records the model refuses are not inventory evidence
                refused += 1
                continue
            cats = groups.setdefault(a32.inventory_key(out), {})
            key = f"{rec['paper']}|{str(rec.get('catalyst', '')).lower()}"
            cats[key] = max(cats.get(key, 0.0), float(rec.get("r") or 0.0))
        saturation = a32.saturation_failures(groups)
        ref = m.reference()
        physics = ref["physics"]
        flowsheet = json.loads((Path(tmp) / "flowsheet.json").read_text(encoding="utf-8"))
        feeds = equipment_auto._basis_feeds(Path(tmp))
        react = a32.reactants(m.REACTION)

        def routes(reactants):
            try:
                rows = a26.feed_routes(physics, flowsheet, feeds, reactants)
                return {s: r["passed"] for s, r in rows.items()}
            except Exception as e:  # noqa: BLE001
                return f"{type(e).__name__}: {e}"
        return dict(run=source.name, records=len(recs), refused_records=refused,
                    inventory_saturation_fails=bool(saturation), saturation=[x[:160] for x in saturation[:2]],
                    reactants=sorted(react), feeds=sorted(feeds),
                    feed_routes_all_species=routes(None), feed_routes_reactants=routes(react))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspaces", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    out = []
    for ws in args.workspaces:
        try:
            row = replay(ws)
        except Exception as e:  # noqa: BLE001
            row = dict(run=ws.name, error=f"{type(e).__name__}: {str(e)[:300]}")
        print(json.dumps(row, ensure_ascii=False), flush=True)
        out.append(row)
    args.output.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
