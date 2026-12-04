"""Check A28 on archived PDH and CO2 methanation development models, using local CPU only."""

import argparse
from collections import Counter
import json
import math
from pathlib import Path
import shutil
import sys
from time import perf_counter
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import a19
import a25
import build_mode
import sensitivity_decision as sd


REACTIONS = {
    "pdh": "non-oxidative propane dehydrogenation to propylene (C3H8 -> C3H6 + H2)",
    "ch4": "CO2 methanation to synthetic natural gas (CO2 + 4 H2 -> CH4 + 2 H2O)",
}


class Replay(build_mode.BuildMixin):
    def _load_model(self):
        m = super()._load_model()
        for name in ("plant_cost", "reference"):
            fn = getattr(m, name)

            def counted(*args, func=fn, label=name, **kwargs):
                self.calls[label] += 1
                return func(*args, **kwargs)

            setattr(m, name, counted)
        return m


def verify_decision(records, evaluated, result):
    matrix = np.asarray([costs for _, costs, _ in evaluated], dtype=float)
    matrix[~np.isfinite(matrix) | (matrix <= 0)] = np.nan
    valid = np.any(np.isfinite(matrix), axis=1)
    assert valid[0] and result["n_evaluated_endpoints"] == int(valid.sum()) - 1
    matrix = matrix[valid]
    complete = np.all(np.isfinite(matrix), axis=0)
    assert result["n_complete_records"] == int(complete.sum())
    if result["status"] != "evaluated":
        return {}
    premia = matrix - np.nanmin(matrix, axis=1)[:, None]
    winner = sd.record_key(result["minimax"]["record"])
    chosen = next(i for i, record in enumerate(records) if sd.record_key(record) == winner)
    nominal = sd.record_key(result["nominal"]["record"])
    base = next(i for i, record in enumerate(records) if sd.record_key(record) == nominal)
    assert complete[chosen] and matrix[0, base] == np.nanmin(matrix[0])
    expected = np.max(premia[:, complete], axis=0).min()
    actual = result["minimax"]["worst_case"]["regret_usd_per_t"]
    assert math.isclose(actual, expected, abs_tol=1e-9)
    if complete[base]:
        saving = premia[:, base].max() - expected
        assert math.isclose(result["worst_case_savings_usd_per_t"], saving, abs_tol=1e-9)
    return dict(choice_verified=True, nominal_at_scenario_minimum=int(np.sum(premia[:, base] == 0)),
                worst_premium_verified=float(expected))


def replay(source, dest):
    stamp = a25.json_file(source / "build_version.json")
    reaction = stamp["reaction_key"]
    if reaction not in REACTIONS or a25.json_file(source / "model_check.json").get("passed") is not True:
        raise ValueError("Use an accepted PDH or CO2 methanation development model")
    dest.mkdir()
    for path in source.iterdir():
        if path.is_file() and path.suffix in (".py", ".json", ".csv", ".jsonl") and path.name != "trace.jsonl":
            shutil.copy2(path, dest / path.name)
        if path.is_dir() and path.name in ("modules", "data", "extracted"):
            shutil.copytree(path, dest / path.name)
    (dest / "ocr").mkdir()
    for path in (source / "ocr").glob("*.md"):
        shutil.copy2(path, dest / "ocr" / path.name)
    best = a25.json_file(source / "analysis.json")
    card = next(x["args"] for x in map(json.loads, (source / "trace.jsonl").read_text(encoding="utf-8").splitlines())
                if x.get("tool") == "check_records")
    h = Replay()
    h.ws, h.build_version, h.amendment, h.rxn = dest, stamp["version"], sd.VERSION, reaction
    h.reaction, h.card, h.stage = REACTIONS[reaction], (card["key"], card["product"], card.get("cofeed")), "analysis"
    h.flowsheet_sha256 = h._flow_hash(dest / "flowsheet.json")
    # Replay inputs come from the archive. The digest and prospective flag belong only to real builds.
    stamp.update(amendment=sd.VERSION, prospective=False, harness_sha256=None)
    (dest / "build_version.json").write_text(json.dumps(stamp), encoding="utf-8")
    h._records()
    best["input_fingerprint"] = h._fingerprint()
    (dest / "analysis.json").write_text(json.dumps(best), encoding="utf-8")

    def evaluate(feature):
        h.calls = Counter()
        path = dest / "sensitivity.json"
        path.unlink(missing_ok=True)
        start = perf_counter()
        with patch.object(sd, "enabled", return_value=feature):
            reply = h.b_run_sensitivity()
        return json.loads(path.read_text(encoding="utf-8")), reply, dict(h.calls), perf_counter() - start

    baseline, reply0, calls0, seconds0 = evaluate(False)
    independent = {}
    compare = sd.compare

    def checked(records, evaluated, excluded, **context):
        result = compare(records, evaluated, excluded, **context)
        independent.update(verify_decision(records, evaluated, result))
        return result

    with patch.object(sd, "compare", side_effect=checked):
        augmented, reply1, calls1, seconds1 = evaluate(True)
    decision = augmented.pop("scenario_decision")
    assert json.dumps(augmented) == json.dumps(baseline)
    assert reply1 == reply0
    assert decision["n_total_records"] == best["n_usable"]
    assert decision["nominal_matches_full_ranking"]
    assert calls1["reference"] == calls0["reference"]
    assert calls1["plant_cost"] - calls0["plant_cost"] <= calls1["reference"] * decision["added_full_nominal_record"]
    assert a25.checkpoint(h, "run_sensitivity")
    a19.render(h, closing=True)
    assert "Catalyst choice across sensitivity endpoints" in (dest / "report.md").read_text(encoding="utf-8")
    archived = a25.json_file(source / "sensitivity.json")
    archived.pop("input_fingerprint", None)
    baseline.pop("input_fingerprint")
    return dict(run=source.name, identical_legacy_fields=True, identical_tool_reply=True,
                same_archived_sensitivity=json.dumps(baseline, sort_keys=True) == json.dumps(archived, sort_keys=True),
                legacy_calls=calls0, augmented_calls=calls1, legacy_seconds=seconds0, augmented_seconds=seconds1,
                report_added_chars=len("\n".join(a19._scenario_decision_lines(decision))),
                new_llm_calls=0, independent=independent, decision=decision)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspaces", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    results = []
    for work in args.workspaces:
        result = replay(work, args.output / work.name)
        results.append(result)
        print(work.name, result["independent"], result["legacy_calls"], result["augmented_calls"], flush=True)
        (args.output / "replay_results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
