"""Common problems and fixes from the development-set builds only (A16, user 2026-11-23).

Reads the traces of the development reactions (CO2 methanation ch4_*, propane dehydrogenation pdh_*) in D:/agent_runs,
counts every failed tool call by problem class, and writes
  dev_common_problems.json   shown once to the agent at its first modeling stage (feedback.common_problems)
  docs/DEV_COMMON_PROBLEMS.md human summary with counts.
No blind-test run (NH3 decomposition, NH3 synthesis, methanol) is read: run directories are selected by the development
prefixes and any other name is refused. Problem and fix texts are generic (unit types, fields, tools); raw messages, unit
names and numbers from the traces are not copied into the output.
"""
from __future__ import annotations

import os
import json
import re
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNS = Path(os.environ.get("AGENT_RUNS", r"D:\agent_runs"))
DEV_PREFIXES = ("ch4_", "pdh_")
BLIND_MARKERS = ("nh3", "meoh")

# (class id, tool regex, output regex, problem, fix) -- every matching class is counted
CLASSES = [
    ("workflow_fields", r"plan_workflow|revise_workflow", r"node missing|invalid stage/status|depends_on list|inputs/outputs",
     "workflow nodes sent with missing or misnamed fields",
     "send every node with node_id, node_type, stage, depends_on (list), inputs and outputs (mappings), validation_policy, "
     "status; skip_reason (>= 30 characters) only for a skipped optional node"),
    ("workflow_modules", r"plan_workflow|revise_workflow", r"unknown module|module_id|mandatory node|KeyError",
     "workflow nodes naming unknown modules, unknown node ids, or skipping mandatory nodes",
     "take module_id and module_version from list_modules (or experimental:<name>); revise only existing node_ids; "
     "mandatory node types (evidence, basis, flowsheet, model_check, interface_check, independent_validation, report) stay"),
    ("flowsheet_species", r"submit_flowsheet|check_model", r"invalid formula|species missing",
     "flowsheet streams carrying heat, utilities or solids, or species keys that are names instead of formulas",
     "streams carry chemical species only, keyed by formula; heat, cooling, fuel and catalyst moves are unit fields "
     "(duties, recovered_heat_GJ_per_t), not streams; purge/vent/recycle are stream names, never species keys"),
    ("flowsheet_graph", r"submit_flowsheet|check_model", r"inlets inconsistent|outlets inconsistent|unreachable|checklist",
     "unit inlet/outlet lists not matching the streams, or checklist entries incomplete",
     "list in each unit exactly the streams whose 'to'/'from' is that unit; give every checklist category either "
     "{'included': [units]} or {'excluded': reason of >= 40 characters}"),
    ("basis_evidence", r"submit_flowsheet|check_model", r"evidence must be a mapping|URL/DOI and location|NoneType|value must be numeric",
     "basis values without the value/unit/evidence structure or with incomplete evidence",
     "write every basis number as {'value', 'unit', 'evidence'}; published/measured evidence needs a URL/DOI and an exact "
     "location, assumptions need low and high around the value"),
    ("basis_feeds", r"submit_flowsheet|check_model", r"absent from feeds|boundary species",
     "species entering at the boundary without a basis feed entry",
     "every species on a stream from 'boundary' needs basis.feeds.<formula> with T_K, P_bar and purity_mol_frac"),
    ("compressor_direction", r"check_model|run_sensitivity", r"P_out <= P_in",
     "compressors whose inlet pressure is not below the outlet",
     "set P_in_bar from the actual upstream stream (the basis feed state for a boundary feed); drop the compressor or use a "
     "let-down when the feed is already above the required pressure"),
    ("compressor_power", r"check_model", r"isothermal minimum|compressor_upper",
     "compressor power outside the thermodynamic bounds",
     "compute compressors with unitops.compressor from kmol_per_t, T_in_K, P_in_bar, P_out_bar (staged with intercooling); "
     "purchased energy = power / primary efficiency"),
    ("separation_energy", r"check_model|run_sensitivity", r"mixing minimum|mole fractions|separation component|separator cannot leave|feed pressure",
     "separation units with unbalanced or unphysical streams, or energy below the ideal minimum",
     "use unitops.separator_energy with a feed and outlets whose components balance and whose mole fractions are >= 0 and "
     "sum to 1; outlets of a pressure-driven separator do not leave above the feed pressure"),
    ("reaction_heat", r"check_model", r"reactor heat duty|heat supply below duty|heat-duty sign",
     "reactor heat duty with the wrong sign or magnitude",
     "derive the duty from the reaction enthalpy at reactor temperature times the extent per t product (negative when "
     "heat is removed); an endothermic reactor needs fired or purchased heat at least equal to the duty"),
    ("boundary_balance", r"check_model", r"boundary imbalance|total mass imbalance|product .* out <",
     "boundary mass or element balances not closing",
     "put every leaving species (product, purge, vent, by-products, water) on the out side under its formula; keep feed "
     "and product in t per t product"),
    ("capital_units", r"check_model", r"capital_plausibility|USD/kW",
     "equipment capital per kW far outside the range for its type",
     "check kW against MW, per unit against total, and the cost year; scale source costs with unitops.scaled_capex"),
    ("capital_basis", r"check_model", r"capital_double_count|capital_scaling|capex_basis",
     "capital counted twice or plant-level costs not scaled to capacity",
     "apply installation factors once; plant-level costs: state source cost, source capacity and exponent, scale to the "
     "model capacity, and keep the shares of one plant cost <= 1"),
    ("cooling_utility", r"check_model|run_sensitivity", r"cooling_utility|cannot cool below|cooling_medium",
     "cooling duty counted as purchased energy, or cooling water used below its reach",
     "use unitops.cooling_utility: only fan/pump/refrigeration power is purchased; below ambient + approach use refrigeration"),
    ("params_link", r"check_model", r"PARAMS",
     "model parameters differing from sources/basis or read at import time",
     "keep model.PARAMS equal to the sources.csv/basis values and read PARAMS inside plant_cost() so that sensitivity runs move the cost"),
    ("sources_file", r"check_model|read_file|run_sensitivity", r"sources\.csv|type must be|without URL/DOI|without low/high",
     "sources.csv missing, misplaced or with rows that break the type rules",
     "write sources.csv at the workspace top level with columns parameter,value,unit,type,source,location,low,high; types "
     "measured/published need URL/DOI and location, assumption needs low and high, prices are type price_table"),
    ("model_code_error", r"check_model|run_sensitivity|run_analysis", r"NameError|AttributeError|TypeError|IndexError|KeyError",
     "model.py raising Python errors (undefined names, missing keys)",
     "after every edit run reference() once; rewrite whole functions instead of patching variable names"),
    ("infeasible_point", r"check_model|run_sensitivity", r"no feasible|no thermodynamically feasible|no equilibrium-feasible",
     "no feasible operating point found for some records",
     "search the operating point inside declared bounds that respect equilibrium; when none exists, raise naming the bound "
     "or constraint that failed, so the record can be traced"),
    ("timeout", r".*", r"timeout: .* exceeded",
     "fixed tools timing out on slow model code",
     "vectorise or cache inside plant_cost, use fewer grid points or solver iterations; check_model and sensitivity call it many times"),
    ("finish_order", r"finish", r"rerun|pass check_model|missing evidence_debt|missing critique|plan_workflow required|not validated",
     "finish called before the closing steps ran on the current inputs",
     "after the last input change run check_model, assess_assumptions, run_sensitivity, request_critique and update the "
     "workflow nodes to validated; then write report.md and call finish"),
    ("finish_report", r"finish", r"report must list",
     "report.md missing required warnings or uncertainties",
     "copy every WARNING text from check_model and every open uncertainty from evidence_debt.json into report.md"),
    ("file_names", r"read_file|extract_papers|request_critique", r"No such file",
     "reading files that no tool writes or before their tool ran",
     "read only files listed by workspace_digest; each output file is written by one tool (for example evidence_debt.json "
     "by assess_assumptions, critique.json by request_critique); records come from check_records, not from a file"),
    ("module_validation", r"validate_module|idaes_check", r"subprocess failed|infeasible|reason",
     "experimental modules or the independent IDAES check failing",
     "give experimental modules META inputs/outputs/units and compute()/tests() that pass offline; feed idaes_check the "
     "flowsheet streams with full state (T, P, composition)"),
]


def is_dev(name: str) -> bool:
    return name.startswith(DEV_PREFIXES) and not any(b in name for b in BLIND_MARKERS)


def failed(rec: dict) -> bool:
    out = str(rec.get("output", ""))
    return out.startswith(("ERROR", "NOT FINISHED")) or '"passed": false' in out[:40] or '"ok": false' in out[:40]


def collect(runs_dir: Path = RUNS):
    counts, runs = defaultdict(int), defaultdict(set)
    dev = sorted(d for d in runs_dir.iterdir() if d.is_dir() and is_dev(d.name))
    for d in dev:
        assert is_dev(d.name), d.name
        trace = d / "trace.jsonl"
        if not trace.exists():
            continue
        for line in trace.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if not rec.get("tool") or not failed(rec):
                continue
            out = str(rec.get("output", ""))
            for cid, tool_re, out_re, *_ in CLASSES:      # one output (e.g. check_model) can hold several problems
                if re.fullmatch(tool_re, rec["tool"]) and re.search(out_re, out):
                    counts[cid] += 1
                    runs[cid].add(d.name)
    return dev, counts, runs


def main():
    dev, counts, runs = collect()
    by_id = {c[0]: c for c in CLASSES}
    order = sorted(counts, key=lambda c: (-len(runs[c]), -counts[c]))
    problems = [dict(id=c, problem=by_id[c][3], fix=by_id[c][4], failures=counts[c], builds=len(runs[c])) for c in order]
    doc = dict(source="development set only: " + ", ".join(DEV_PREFIXES) + " runs in D:/agent_runs",
               runs=len(dev), problems=problems)
    (HERE / "dev_common_problems.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    md = ["# 开发集常见问题与修法（A16，2026-11-23）", "",
          f"来源：只读开发集（甲烷化 ch4_*、丙烷脱氢 pdh_*）{len(dev)} 次建模的 trace，按问题类别统计失败的工具调用。"
          "不读任何盲测运行。问题和修法按单元类型、字段和工具写，不含具体反应、催化剂或工厂。", "",
          "AI 第一次进入建模阶段（reactor_flowsheet、parameters 或 model_code）时看到下面这份清单（英文原文见 dev_common_problems.json）。", "",
          "| # | 类别 | 出现次数 | 涉及建模次数 | 问题 | 修法 |", "|---:|---|---:|---:|---|---|"]
    for i, p in enumerate(problems, 1):
        md.append(f"| {i} | {p['id']} | {p['failures']} | {p['builds']} | {p['problem']} | {p['fix']} |")
    (HERE / "docs" / "DEV_COMMON_PROBLEMS.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"{len(dev)} development builds, {len(problems)} problem classes, {sum(counts.values())} failed calls classified")


if __name__ == "__main__":
    main()
