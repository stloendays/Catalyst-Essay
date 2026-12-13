#!/usr/bin/env python3
"""Aggregate-only QA for the public CADS OCM HTE CSV.

The CADS page marks the source dataset "Not for redistribution". This script
requires a user-downloaded local copy and emits aggregate metadata only. It
never copies, republishes, or writes row-level source data.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import statistics
from collections import Counter
from pathlib import Path
from typing import Optional

REQUIRED = {
    "Name", "Temp", "Total_flow", "Ar_flow", "CH4_flow", "O2_flow", "CT",
    "CH4_conv", "C2y", "C2s", "COs", "CO2s"
}
CORE_PERFORMANCE = ["CH4_conv", "C2y", "C2H6y", "C2H4y", "COy", "CO2y"]
CONDITION_FIELDS = ["Temp", "Total_flow", "Ar_flow", "CH4_flow", "O2_flow", "CT", "CH4/O2"]
SELECTIVITY_FIELDS = ["C2s", "C2H6s", "C2H4s", "COs", "CO2s"]
CLOSURE_FIELDS = ["C2s", "COs", "CO2s"]
KEY_FIELDS = ["Name", "Temp", "Total_flow", "Ar_flow", "CH4_flow", "O2_flow", "CT"]


def number(value: object) -> Optional[float]:
    if value is None:
        return None
    s = str(value).strip()
    if not s or s.lower() in {"n.a.", "na", "nan", "none", "null"}:
        return None
    try:
        x = float(s)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def is_missing(value: object) -> bool:
    return value is None or not str(value).strip() or str(value).strip().lower() in {
        "n.a.", "na", "nan", "none", "null"
    }


def pct(n: int, total: int) -> float:
    return round(100.0 * n / total, 2) if total else 0.0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("csv_path", type=Path, help="Local CADS CSV; do not commit or redistribute it")
    ap.add_argument("--out", type=Path, help="Optional path for aggregate JSON report")
    args = ap.parse_args()

    raw_bytes = args.csv_path.read_bytes()
    source_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    with args.csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        sample = fh.read(8192)
        fh.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(fh, dialect=dialect)
        if not reader.fieldnames:
            raise SystemExit("ERROR: CSV has no header row")
        rows = [{(k or "").strip().lstrip("\ufeff"): v for k, v in row.items()} for row in reader]

    if not rows:
        raise SystemExit("ERROR: CSV contains no data rows")
    columns = sorted({k for row in rows for k in row})
    missing_required = sorted(REQUIRED - set(columns))
    if missing_required:
        raise SystemExit("ERROR: missing required columns: " + ", ".join(missing_required))

    n = len(rows)
    label_counts = Counter((row.get("Name") or "").strip() for row in rows)
    blank_rows = label_counts.get("Blank", 0)
    nonblank_labels = len([name for name in label_counts if name and name != "Blank"])
    label_count_distribution = Counter(label_counts.values())

    condition_levels = {}
    for col in CONDITION_FIELDS:
        values = {row.get(col, "").strip() for row in rows if row.get(col, "").strip()}
        def sort_key(v: str):
            x = number(v)
            return (x is None, x if x is not None else v)
        condition_levels[col] = sorted(values, key=sort_key)

    missing_by_column = {}
    for col in columns:
        count = sum(is_missing(row.get(col)) for row in rows)
        if count:
            missing_by_column[col] = count

    missing_core_rows = sum(
        any(number(row.get(col)) is None for col in CORE_PERFORMANCE)
        for row in rows
    )

    seen = set()
    duplicate_condition_keys = 0
    for row in rows:
        key = tuple((row.get(col) or "").strip() for col in KEY_FIELDS)
        if key in seen:
            duplicate_condition_keys += 1
        else:
            seen.add(key)

    closure = []
    closure_by_label = Counter({name: 0 for name in label_counts})
    c2_yield_gt_conversion = 0
    selectivity_over_100 = Counter()
    rows_any_selectivity_over_100 = 0

    for row in rows:
        vals = [number(row.get(col)) for col in CLOSURE_FIELDS]
        if all(v is not None for v in vals):
            proxy = sum(vals)
            closure.append(proxy)
            label = (row.get("Name") or "").strip()
            if 90.0 <= proxy <= 110.0:
                closure_by_label[label] += 1

        any_over = False
        for col in SELECTIVITY_FIELDS:
            v = number(row.get(col))
            if v is not None and v > 100.0:
                selectivity_over_100[col] += 1
                any_over = True
        if any_over:
            rows_any_selectivity_over_100 += 1

        cy = number(row.get("C2y"))
        conv = number(row.get("CH4_conv"))
        if cy is not None and conv is not None and cy > conv:
            c2_yield_gt_conversion += 1

    closure_sorted = sorted(closure)
    closure_near = sum(90.0 <= x <= 110.0 for x in closure)
    closure_low = sum(x < 90.0 for x in closure)
    closure_high = sum(x > 110.0 for x in closure)
    per_label_pass = list(closure_by_label.values())

    report = {
        "source": {
            "dataset": "CADS High-throughput OCM data",
            "dataset_id": "21010bbe-0a5c-4d12-a5fa-84eea540e4be",
            "source_url": "https://cads.eng.hokudai.ac.jp/datamanagement/datasources/21010bbe-0a5c-4d12-a5fa-84eea540e4be/",
            "license_notice": "CADS page states: Not for redistribution. This report contains aggregate diagnostics only.",
            "local_csv_sha256": source_sha256,
        },
        "schema": {
            "column_count_including_index": len(columns),
            "scientific_field_count_excluding_index": len([c for c in columns if c != "index"]),
            "columns": columns,
        },
        "coverage": {
            "rows": n,
            "unique_name_labels_including_blank": len(label_counts),
            "nonblank_catalyst_labels": nonblank_labels,
            "blank_control_rows": blank_rows,
            "rows_per_label_count_distribution": {str(k): v for k, v in sorted(label_count_distribution.items())},
            "condition_levels": condition_levels,
        },
        "missingness": {
            "nonzero_missing_by_column": missing_by_column,
            "rows_missing_any_core_performance_field": missing_core_rows,
        },
        "duplicate_check": {
            "key_fields": KEY_FIELDS,
            "duplicate_condition_keys": duplicate_condition_keys,
        },
        "derived_quality_diagnostics": {
            "selectivity_closure_proxy_definition": "C2s + COs + CO2s; this is a diagnostic derived from published fields, not a source-defined carbon-balance metric.",
            "rows_with_all_three_selectivities": len(closure),
            "proxy_90_to_110": {"count": closure_near, "percent": pct(closure_near, len(closure))},
            "proxy_below_90": {"count": closure_low, "percent": pct(closure_low, len(closure))},
            "proxy_above_110": {"count": closure_high, "percent": pct(closure_high, len(closure))},
            "proxy_range": [round(closure_sorted[0], 3), round(closure_sorted[-1], 3)] if closure_sorted else None,
            "labels_with_at_least_50_rows_in_90_to_110_band": sum(v >= 50 for v in per_label_pass),
            "minimum_rows_per_label_in_90_to_110_band": min(per_label_pass) if per_label_pass else 0,
            "median_rows_per_label_in_90_to_110_band": statistics.median(per_label_pass) if per_label_pass else 0,
            "rows_with_any_selectivity_above_100": rows_any_selectivity_over_100,
            "individual_selectivity_values_above_100": dict(selectivity_over_100),
            "rows_where_C2_yield_exceeds_CH4_conversion": c2_yield_gt_conversion,
            "filtering_policy": "Do not automatically remove these records. Preserve the full dataset and report sensitivity analyses until source definitions and QC causes are resolved.",
        },
        "handling": {
            "raw_csv_written": False,
            "row_level_data_written": False,
            "redistribution": "prohibited by source page notice; do not commit the raw CSV",
        },
    }

    rendered = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out:
        args.out.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
