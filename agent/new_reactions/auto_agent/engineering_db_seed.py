"""Curated seed of the engineering database (user 2026-11-27: seed with generic data verified in the development builds
and in the three reactions of the published analysis). Writes the seed list used by engineering_db_verify.py --seed.

1 CEPCI annual averages 2000-2024, parsed from the Chemical Engineering index table that a development build cited
  (fetched and cached by engineering_db_verify.fetch_text; each value is matched as 'YYYY CE INDEX value').
2 Generic inputs of the published ammonia and methanol analyses (Catalyst-Essay), each checked against its file and
  line there and carrying the primary reference those files give (Turton 5th ed. App. A; Campos et al. 2022; ECB).
  The third reaction (CO oxidation over Au/TiO2) uses no generic economic input. Values the harness price table or the
  unit-operation library already set (prices, compressor staging, refrigeration, fired-heater efficiency) are left out.
"""
import os
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import engineering_db_verify as ver  # noqa: E402

CE_URL = ("https://www.chemengonline.com/wp-content/plugins/ce-base/views/pci-cost-download.php?"
          "From_Year=2000&To_Year=2024&type=year")
ESSAY = Path(os.environ.get("CATALYST_ESSAY", r"D:\论文-AI4S\Catalyst-Essay"))
TURTON = ("Turton, Bailie, Whiting, Shaeiwitz, Bhattacharyya, Analysis, Synthesis and Design of Chemical Processes, "
          "5th ed., Appendix A")
CAMPOS = "Lacerda de Oliveira Campos et al., Processes 10, 1535 (2022), doi:10.3390/pr10081535"


def cepci_entries():
    from engineering_db import _json
    cands = _json(__import__("engineering_db").CANDIDATES, {}) or {}
    url = next((c["source"] for c in cands.values() if "chemengonline" in c["source"]), CE_URL)
    text = ver.fetch_text(url)
    if not text:
        return []
    out = []
    for m in re.finditer(r"\b(20[0-2]\d)\s+CE INDEX\s+([\d,]+\.\d)", text):
        y, v = int(m.group(1)), float(m.group(2).replace(",", ""))
        out.append(dict(parameter=f"capital.cepci_{y}", aliases=["cepci", "CE plant cost index", f"cepci {y}"],
                        category="capital_basis", value=v, low=v, high=v, unit="1",
                        applicability=f"Chemical Engineering Plant Cost Index, annual average {y} (1957-59 = 100)",
                        source=url, location=f"index table, row '{y} CE INDEX'",
                        evidence=text[max(0, m.start() - 60): m.end() + 60].replace("\n", " "),
                        verification="value parsed from the cited index table", origin=["ch4 development build"]))
    return out


def essay_line(rel, line, pattern):
    """The line of the Catalyst-Essay file, checked to contain the value."""
    t = (ESSAY / rel).read_text(encoding="utf-8").splitlines()[line - 1]
    if not re.search(pattern, t):
        raise ValueError(f"{rel}:{line} does not contain {pattern!r}: {t!r}")
    return f"Catalyst-Essay {rel.replace(chr(92), '/')}:{line}"


def essay_entries():
    NY = r"provenance\nh3_final_1_1\source_harness\configs\nh3_final.yaml"
    MD = r"data\meoh\meoh_d01_model.py"
    RV = r"analysis\meoh_plant_benchmark_2026_10_06\reference_values.csv"
    CP = r"analysis\meoh_catalyst_cost_2026_10_06\catalyst_prices.py"

    def e(parameter, value, unit, cat, cond, source, location, check, aliases=()):
        return dict(parameter=parameter, aliases=list(aliases), category=cat, value=value, low=value, high=value,
                    unit=unit, applicability=cond, source=source, location=location,
                    verification=f"input of the published analysis, {check}", origin=["Catalyst-Essay"])
    v = []
    for i, (k, val) in enumerate(zip(("K1", "K2", "K3"), (3.4974, 0.4485, 0.1074))):
        v.append(e(f"capital.turton_vertical_vessel_{k}", val, "1", "capital_basis",
                   "Turton purchased cost log10(Cp0) = K1 + K2 log10(V) + K3 (log10 V)^2, vertical process vessel, "
                   "V 0.3-520 m3, CEPCI 397 basis", TURTON, "Table A.1", essay_line(NY, 93 + i, re.escape(str(val))),
                   ("turton vessel", "vessel purchased cost", "process vessel cost")))
    v.append(e("capital.turton_vessel_B2", 1.82, "1", "capital_basis", "Turton bare-module factor B2, vertical vessel",
               TURTON, "Table A.4", essay_line(NY, 99, r"1\.82"), ("bare module factor vessel",)))
    v.append(e("capital.turton_vessel_volume_range_max", 520.0, "m3", "capital_basis",
               "upper validity limit of the Turton vertical-vessel correlation (lower 0.3 m3); beyond it scale with "
               "exponent 0.6", TURTON, "Table A.1", essay_line(NY, 97, r"520")))
    for i, (k, val) in enumerate(zip(("K1", "K2", "K3"), (2.2897, 1.3604, -0.1027))):
        v.append(e(f"capital.turton_centrifugal_compressor_{k}", val, "1", "capital_basis",
                   "Turton purchased cost log10(Cp0) = K1 + K2 log10(W) + K3 (log10 W)^2, centrifugal compressor, "
                   "W 450-3000 kW shaft power, CEPCI 397 basis", TURTON, "Table A.1",
                   essay_line(NY, 110 + i, re.escape(str(val))), ("turton compressor", "compressor purchased cost")))
    v.append(e("capital.turton_centrifugal_compressor_F_BM", 2.8, "1", "capital_basis",
               "Turton bare-module factor, centrifugal compressor (carbon steel)", TURTON, "Table A.6",
               essay_line(NY, 116, r"2\.8"), ("bare module factor compressor",)))
    v.append(e("capital.turton_cepci_base", 397.0, "1", "capital_basis",
               "CEPCI of the Turton 5th-ed. purchased-cost correlations (2001 basis used by the book)", TURTON,
               "Appendix A", essay_line(NY, 87, r"397"), ("turton cepci",)))
    v.append(e("capital.scale_exponent_vessels_extrapolation", 0.6, "1", "capital_basis",
               "capacity exponent to extrapolate vessel cost beyond the correlation range", TURTON, "Appendix A",
               essay_line(NY, 98, r"0\.6"), ("six-tenths", "scale exponent vessel")))
    v.append(e("capital.scale_exponent_compressors", 0.67, "1", "capital_basis",
               "capacity exponent of compressor cost (extrapolation beyond the correlation range)", TURTON, "Appendix A",
               essay_line(NY, 115, r"0\.67"), ("scale exponent compressor",)))
    v.append(e("capital.lang_factor_fluid_processing", 4.86, "1", "capital_basis",
               "total capital / delivered equipment cost, fluid-processing plant (Campos 2022, section 2.7)", CAMPOS,
               "p11, Section 2.7", essay_line(RV, 30, r"4\.86"), ("lang factor",)))
    v.append(e("plant.operating_hours_per_year", 8000.0, "h/y", "operation",
               "continuous chemical plant, annual on-stream time", CAMPOS, "p4, Section 2.1",
               essay_line(RV, 3, r"8000"), ("operating hours", "annual hours", "on-stream time")))
    v.append(e("finance.usd_per_eur_2025", 1.1299831, "USD/EUR", "finance",
               "ECB reference rate, annual average 2025", "European Central Bank, series EXR.A.USD.EUR.SP00.A",
               "annual average 2025", essay_line(CP, 31, r"1\.1299831"), ("exchange rate", "usd eur", "eur usd")))
    return v


if __name__ == "__main__":
    out = cepci_entries() + essay_entries()
    p = Path(sys.argv[1] if len(sys.argv) > 1 else HERE / "engineering_db_seed.json")
    p.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(len(out), "seed entries ->", p)
    for x in out:
        print(f"  {x['parameter']} = {x['value']} {x['unit']}")
