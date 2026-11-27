"""Impact map on a copy of a finished workspace (no LLM). Usage: python tests_v3/a22_impact_replay.py RUN_DIR [card]"""
import importlib.util
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

A = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(A))
sys.path.insert(0, str(A / "tests_v3"))
import registry, interfaces, unitops_equipment  # noqa: E401,E402,F401
import a22  # noqa: E402
import a22_impact  # noqa: E402
import a22_replay  # noqa: E402

src = Path(sys.argv[1])
tmp = Path(tempfile.mkdtemp())
ws = tmp / src.name
shutil.copytree(src, ws, ignore=shutil.ignore_patterns("pdf", "ocr", "extracted", "tool_outputs", "trace.jsonl", "__pycache__"))
if len(sys.argv) > 2:
    shutil.copyfile(A / "task_cards" / f"{sys.argv[2]}.json", ws / "task_card.json")
sys.path.insert(0, str(ws))
spec = importlib.util.spec_from_file_location("model", ws / "model.py")
m = importlib.util.module_from_spec(spec)
sys.modules["model"] = m
spec.loader.exec_module(m)
a22.wrap_model(m, ws)
t = time.time()
ref = m.reference()
doc = a22_impact.compute(ws, m, ref, a22_replay.records(ws))
print(json.dumps(dict(run=src.name, seconds=round(time.time() - t, 1), n_params=len(doc["high"]) + len(doc["low"]),
                      high=[(p["parameter"], p["type"], p["elasticity"], p["moves_ranking"]) for p in doc["high"]][:10],
                      n_low=len(doc["low"]), high_parts=doc["high_parts"], dep=doc["catalyst_dependent_share"],
                      high_assumptions=a22_impact.high_assumptions(ws)[:4]), default=str))
print(a22_impact.summary(ws))
shutil.rmtree(tmp, ignore_errors=True)
