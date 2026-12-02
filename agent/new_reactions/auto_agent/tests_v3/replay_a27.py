"""Apply A27 decision analysis to archived development costs, preserving the original plant and workspace."""
import argparse
import csv
from collections import Counter
import hashlib
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import a22
import a23
import a25
import a27
import build_mode


def replay(source, scratch, *, amendment=a27.VERSION):
    work = scratch / source.name
    work.mkdir()
    for path in [*source.glob("*.py"), *(source/name for name in
                 ("sources.csv", "records.csv", "task_card.json", "prices.json", "build_version.json", "flowsheet.json", "basis.json"))]:
        shutil.copy2(path, work/path.name)
    for name in ("modules", "data"):
        if (source/name).is_dir():
            shutil.copytree(source/name, work/name)
    model = a23.load_build(work)
    fixes = build_mode.a19_tools.corrections_map(source)
    with (work/"records.csv").open(encoding="utf-8") as f:
        records = {(r["paper"], int(r["idx"])): r for r in csv.DictReader(f)}
    papers, contexts, repriced = {}, {}, []
    rows, original_saturated = [], 0
    with (source/"costs.csv").open(encoding="utf-8") as f:
        for value in csv.DictReader(f):
            paper, idx = value["paper"], int(value["idx"])
            if paper not in papers:
                papers[paper] = json.loads((source/"extracted"/(paper+".json")).read_text(encoding="utf-8"))["records"]
                if amendment >= a27.DECISION_VERSION:
                    contexts[paper] = build_mode.chain.total_pressure_evidence(source/"ocr"/(paper+".md"), model.REACTION["key"])
            raw, record = dict(papers[paper][idx]), records[paper, idx]
            for fix in fixes.get((paper, idx), []):
                raw[fix["field"]] = fix["corrected"]
            reported = build_mode.chain.nz.pres_bar(raw["pressure"])
            row = {k: a27.number(v) for k, v in value.items() if k in (*a27.LAB, *a27.PLANT, "X", "S", "r", "t_cycle_h", "cost")}
            row.update(paper=paper, idx=idx, catalyst=value["catalyst"], location=value["location"], page=value["page"],
                       components=json.loads(record["elements"]), sv=record["sv"], sv_basis=raw.get("space_velocity_basis"),
                       time_on_stream_h=build_mode.chain.comparison_age_hours(raw.get("time_on_stream")), r_src=record["r_src"],
                       lab_pressure_reported=bool(reported and reported > 0))
            if amendment >= a27.ACCOUNT_VERSION:
                row.update({k: a27.number(v) for k, v in value.items() if k.startswith("part_")})
            original_saturated += a22.saturated(model, row)
            if amendment >= a27.DECISION_VERSION:
                contact, volume_basis = build_mode.chain.comparison_mass_contact(raw.get("catalyst_mass"), raw.get("total_flow"))
                row.update(mass_contact_g_min_ml=contact, flow_volume_basis=volume_basis)
                explicit_fix = any(f["field"] == "pressure" for f in fixes.get((paper, idx), []))
                total, note = build_mode.chain.resolve_lab_pressure(reported, row["y_key"], {} if explicit_fix else contexts[paper])
                row.update(extracted_pressure_bar=reported, total_pressure_evidence=note)
                if note:
                    plant_fields = {k: v for k, v in row.items() if k not in (*a27.PLANT, "cost") and not k.startswith("part_")}
                    before = a25.engineering_costed(model.plant_cost(plant_fields))["cost_usd_per_t"]
                    if abs(before - row["cost"]) > .01:
                        raise ValueError(f"{paper} record {idx}: archived cost did not reproduce ({before} vs {row['cost']})")
                    priced = a25.engineering_costed(model.plant_cost(dict(plant_fields, P_bar=total)))
                    op = priced["operating"]
                    if amendment >= a27.ACCOUNT_VERSION:
                        row.update({"part_" + k: v for k, v in priced["parts"].items()})
                    row.update(P_bar=total, cost=priced["cost_usd_per_t"], plant_T_K=op["T_K"], plant_P_bar=op["P_bar"],
                               per_pass=op["per_pass_conversion"])
                    repriced.append(dict(paper=paper, idx=idx, old_P_bar=reported, total_P_bar=total, evidence=note,
                                         original_usd_per_t=before, revised_usd_per_t=row["cost"]))
            row["lab_equilibrium_status"] = a27.equilibrium_status(a27.record_limit(model.REACTION, row), row["X"])
            rows.append(row)
    result = a27.matched_choices(model, rows, amendment=amendment)
    return dict(run=source.name, archived_amendment=a23.stamp(work), prior_lower_bounds=original_saturated, repriced=repriced,
                equilibrium_status=dict(Counter(r["lab_equilibrium_status"] for r in rows)),
                cost_table_sha256=hashlib.sha256((source/"costs.csv").read_bytes()).hexdigest(), matched_choices=result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspaces", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--amendment", choices=(a27.VERSION, a27.DECISION_VERSION, a27.ACCOUNT_VERSION), default=a27.VERSION)
    args = parser.parse_args()
    args.output.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=args.output.parent) as tmp:
        cases = [replay(run, Path(tmp), amendment=args.amendment) for run in args.workspaces]
    args.output.write_text(json.dumps(dict(scope="Development replay on archived plant costs", analysis_amendment=args.amendment, cases=cases),
                                      ensure_ascii=False, indent=2), encoding="utf-8")
    for case in cases:
        print(case["run"], case["equilibrium_status"])
        print("\n".join(a27.report_lines(case["matched_choices"])))
