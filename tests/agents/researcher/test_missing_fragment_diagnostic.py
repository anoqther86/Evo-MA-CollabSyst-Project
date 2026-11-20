import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from evo_ma.agents.researcher.proposal_audit import (
    _expand_fact_pointers, _issue_claim_anchors, _judgment_diagnostic, validate_judgment,
)
from evo_ma.contracts import TaskInput


def test_actual_repeated_critic_omission_is_located_without_filling_in_an_opinion():
    root = Path(__file__).resolve().parents[3] / "docs/reports/role_b_scope_coverage_20261120/fresh"
    def read(name):
        return json.loads((root / name).read_text(encoding="utf-8"))
    view = json.loads(read("call-03-request.json")["messages"][1]["content"])
    report = view["proposed_report"]
    anchors = _issue_claim_anchors(report["claims"], report["content"])
    reply = SimpleNamespace(payload=SimpleNamespace(arguments={"content": report["content"]}), resume_state=report)
    for call in (3, 4):
        raw = read(f"call-{call:02d}-result.json")["result"]["content"]
        expanded = _expand_fact_pointers(raw, view["claim_fragment_catalog"], anchors)
        with pytest.raises(ValueError) as caught:
            validate_judgment(expanded, reply, TaskInput.model_validate(view["task"]))
        errors = _judgment_diagnostic(caught.value)["errors"]
        assert errors == [{"path":["claim_checks", 1, "assertion_checks"],
                           "expected_part_indices":[0, 1, 2, 3], "missing_part_indices":[3]}]
