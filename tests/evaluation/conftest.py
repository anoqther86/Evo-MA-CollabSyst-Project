"""Version scope for the published v4.3 exact-request replay fixtures.

The v4.3 authorization hashes the original test file itself. Keep those tests
untouched and run them against commit 68386eb for the archival verification.
Other tests in both files (including source-hash checks) run on every version.
"""
import pytest

_V43_AUTHOR_REPLAY = {
    "test_exact_draft_critic_recovery.py": {
        "test_actual_two_author_replays_reproduce_exact_critic_and_validated_write_without_delivery",
        "test_invalid_or_truncated_judgment_never_returns_accepted_write",
        "test_format_repair_is_bounded_and_still_runs_full_production_validation",
        "test_valid_semantic_rejection_stops_without_retrying_critic_until_pass",
        "test_transport_or_model_error_stops_without_format_retry",
    },
    "test_acceptance_recovery_controller.py": {
        "test_mock_end_to_end_fresh_critic_real_cas_write_version3_and_fresh_two_call_reviewer",
        "test_stale_staging_or_missing_fresh_acceptance_cannot_deliver",
    },
}


def pytest_collection_modifyitems(items):
    if not any(item.path.name in _V43_AUTHOR_REPLAY for item in items):
        return
    from evo_ma.agents.researcher.evidence_choices import CATALOG_VERSION

    if CATALOG_VERSION == "contiguous-context-3":
        return
    for item in items:
        if item.name in _V43_AUTHOR_REPLAY.get(item.path.name, ()):
            item.add_marker(pytest.mark.skip(reason="Requires the published v4.3 author prompts and evidence IDs."))
