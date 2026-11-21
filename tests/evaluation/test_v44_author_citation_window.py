"""The real author now sees one selectable window for a previously split relation."""
import json
from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts/local"))
import closed_loop_worker
from evo_ma.contracts import ErrorInfo, ModelResult


def test_alternatives_and_comparative_recommendation_are_exposed_in_one_choice():
    packet = json.loads((REPO / "docs/reports/role_b_v44/python/inputs/author.json").read_text(encoding="utf-8"))
    offered = []

    class Capture:
        def generate_json(self, messages, schema, budget):
            for message in messages:
                if message["role"] == "user" and message["content"].startswith("{"):
                    envelope = json.loads(message["content"])
                    offered.extend(envelope.get("evidence_choice_catalog", {}).get("choices", []))
            return ModelResult(ok=False, error=ErrorInfo(code="MODEL_ERROR", message="Local capture only"))

    closed_loop_worker.run(packet, Capture())
    assert any("either make sure not to delete the file upon closure" in row["quote"] and
               "The latter approach is recommended as it provides assistance in automatic cleaning" in row["quote"]
               for row in offered)
