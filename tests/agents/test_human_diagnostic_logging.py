"""Worker logs preserve bounded repair causes without rejected user/model text."""
import json

import pytest

from evo_ma.role_b import _diagnostic_log


@pytest.mark.parametrize("event", ["researcher_validation_failure", "reviewer_validation_failure",
    "reviewer_repair", "reviewer_repair_exhausted"])
def test_worker_logs_preserve_known_human_reason_and_index(event, capsys):
    _diagnostic_log(event, {"prompt_version": "test", "code": "HUMAN_DECISION_REQUIRED",
        "reason": "EFFECT_LENGTH", "row_index": 2, "rejected_row": "secret-value", "raw_response": "private-text"})
    output = capsys.readouterr().err
    payload = json.loads(output)
    assert payload["reason"] == "EFFECT_LENGTH" and payload["row_index"] == 2
    assert "secret-value" not in output and "private-text" not in output


@pytest.mark.parametrize("reason,index", [("rejected-secret", 100), ({"secret": "text"}, True),
    (["UNKNOWN_ID"], "0"), ("x" * 2000, -2)])
def test_worker_does_not_log_arbitrary_reason_or_unbounded_index(reason, index, capsys):
    _diagnostic_log("researcher_validation_failure", {"reason": reason, "row_index": index})
    payload = json.loads(capsys.readouterr().err)
    assert "reason" not in payload and "row_index" not in payload
