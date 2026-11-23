import json

import pytest

from evo_ma.integration.native_provider import group_provider


def test_active_binding_survives_reopening_legacy_group(tmp_path):
    ledger = tmp_path / "model-calls.json"
    assert group_provider({}, ledger) == "hkgai"
    assert group_provider({"model_provider":"deepseek"}, ledger) == "deepseek"
    ledger.write_text(json.dumps({"binding":{"provider":"deepseek"}}))
    assert group_provider({"model_provider":"hkgai"}, ledger) == "deepseek"
    ledger.write_text(json.dumps({"binding":{"provider":"unknown"}}))
    with pytest.raises(ValueError, match="unsupported"):
        group_provider({}, ledger)
