"""lookup_price matches table keys case-insensitively, maps element names and symbols to metal_<symbol>, and never returns
a value for a near spelling (A20/A21 development builds, 2026-11-26: 'metal_Co' returned metal_Sc, 'alumina' returned
ammonia, 'metal_Ga' returned metal_Ta)."""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from a17_tools import lookup_price  # noqa: E402

keys = ["natural_gas", "hydrogen", "carbon_dioxide", "ammonia", "metal_Co", "metal_Sc", "metal_Ga", "metal_Ta", "metal_Pt",
        "metal_Sn", "metal_Zn", "metal_Ni", "metal_Ru"]
table = {"prices": {k: dict(value=float(i + 1), unit="USD/kg", source="test") for i, k in enumerate(keys)}}
p = Path(tempfile.mkdtemp()) / "prices.json"
p.write_text(json.dumps(table), encoding="utf-8")


def items(q):
    out = lookup_price(q, p)
    return [json.loads(line)["item"] for line in out.splitlines() if line.startswith("{")], out


cases = {"metal_Co": ["metal_Co"], "metal_co": ["metal_Co"], "Co": ["metal_Co"], "cobalt": ["metal_Co"],
         "metal cobalt": ["metal_Co"], "metal_Ga": ["metal_Ga"], "platinum": ["metal_Pt"], "metal_Sn": ["metal_Sn"],
         "nickel": ["metal_Ni"], "ruthenium": ["metal_Ru"], "hydrogen": ["hydrogen"], "Natural gas": ["natural_gas"],
         "carbon dioxide": ["carbon_dioxide"], "alumina": [], "metal_Rh": [],
         "CO": [], "co": [], "carbon": [], "metal_CO": ["metal_Co"], "Pt": ["metal_Pt"], "PT": []}
fails = 0
for q, want in cases.items():
    got, out = items(q)
    ok = got == want
    fails += not ok
    print("PASS" if ok else "FAIL", repr(q), "->", got, "" if ok else out[:160])
assert "metal_Sc" not in lookup_price("metal_Co", p)
print(f"{len(cases) - fails}/{len(cases)}")
sys.exit(1 if fails else 0)
