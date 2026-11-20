from dataclasses import replace
import json
from pathlib import Path

from evo_ma.agents.citation_semantics import citation_concerns
from evo_ma.agents.evidence import source_evidence
from evo_ma.contracts import AgentContext


def test_archived_doc_version_and_unrelated_numeric_signature_default():
    directory = Path(__file__).resolve().parents[2] / "docs/reports/role_b_python_acceptance_20261120"
    packet = json.loads((directory / "trial-2/public/input.json").read_text(encoding="utf-8"))
    record = json.loads((directory / "selection-trace.json").read_text(encoding="utf-8-sig"))[1]["proposals"][0]["claims"][0]
    sources = source_evidence(AgentContext.model_validate(packet["context"]))
    def flagged(statement, receipts):
        return any(item["code"] == "QUANTITY_NOT_ESTABLISHED" for item in
                   citation_concerns(statement, record["quote"], sources=receipts))
    assert flagged(record["statement"], [])
    assert not flagged(record["statement"], sources)
    assert flagged(record["statement"].replace("3.12", "3.10"), sources)
    assert flagged(record["statement"] + " It also accepts 3.12 seconds.", sources)
    assert flagged(record["statement"], sources + [replace(sources[0], url="https://example.org/latest/")])
    alternative = replace(sources[0], text="Nimbus 7.4 reference. " + record["quote"], url="https://example.org/v7.4/ref")
    assert not flagged("In Nimbus 7.4, the mode has a buffering default of -1.", [alternative])
