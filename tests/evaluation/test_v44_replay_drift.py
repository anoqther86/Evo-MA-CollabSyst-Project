"""An old positive critic response cannot authorize a changed author protocol."""
from test_exact_draft_critic_recovery import helper, scripted_pass


def test_old_approval_cannot_be_replayed_after_author_protocol_changes():
    bundle = helper.bundle()
    critic = helper.ScriptedCritic([scripted_pass(bundle)])
    result = helper.replay_offline(bundle, critic)
    assert result["state"]["mismatch"] and critic.calls == 0
    assert not result["actual_delivery_performed"]
    assert not result["would_return_accepted_write_under_scripted_judgment"]
