"""Synthetic offline test of the Human Inbox/Role B resolution boundary.

Run in the fixed r6 image, with networking disabled and this directory mounted
at /output. No model client is constructed and no teacher answer is simulated as
an actual teacher conversation. Only the shared human-decision gate is checked;
passing it does not authorize a write or establish research/review completion.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import platform

from evo_ma.agents.requirements import (
    HumanDecisionError, apply_human_update, human_requirement_control,
    prepare_role_context, requirement_fingerprint, stamp_requirement_reply,
    validate_human_decisions,
)
from evo_ma.agents.researcher.proposal_audit import AUDIT_VERSION
from evo_ma.contracts import AgentContext, AgentReply, Observation, TaskInput


OUTPUT = Path('/output/human-bridge.json')


def evaluate_gate(task, context, rows=None):
    action = AgentReply(
        task_id=task.task_id, kind='tool',
        payload={'tool_name': 'files.write', 'arguments': {'path': 'report.md', 'content': 'Probe only.'}},
        resume_state={} if rows is None else {'human_decisions': rows},
    )
    try:
        validate_human_decisions(action, task, context)
    except HumanDecisionError as error:
        return {'gate': 'rejected', 'code': error.code, 'reason': error.reason}
    return {'gate': 'accepted', 'executed_tool': False,
            'limitation': 'Only human-decision validation ran; source, artifact, audit and permission gates did not run.'}


def main():
    if OUTPUT.exists():
        raise SystemExit('Preserve existing evidence; output already exists.')
    assert AUDIT_VERSION == 'research-proposal-audit-v42-6'
    task = TaskInput(
        task_id='offline-bridge-task', run_id='offline-bridge-run', assigned_agent='researcher',
        scope_id='group:offline-bridge', goal='Research booking cancellation while retaining booking history.',
        acceptance=['Explain availability after cancellation and retain audit history.'],
    )
    context = AgentContext(remaining_budget={'steps_remaining': 12, 'remaining_seconds': 90.0})
    conflicting_id = 'ambiguous-cancellation'
    task, context = apply_human_update(
        task, context, message_id=conflicting_id,
        content='Delete cancelled booking records, but also preserve their full history.',
        expected_fingerprint=requirement_fingerprint(task, context),
    )
    prepared = prepare_role_context(task, context)
    asking = AgentReply(
        task_id=task.task_id, kind='ask_human',
        payload={'question_type': 'clarification',
                 'question': 'Should cancelled bookings remain as history records or be physically deleted?',
                 'options': ['Keep records marked cancelled', 'Physically delete records']},
        resume_state={'human_decisions': [{'message_id': conflicting_id,
            'disposition': 'needs_clarification',
            'rationale': 'Physical deletion conflicts with the current audit-history requirement.',
            'effect': 'Pause completion until the human selects the intended retention policy.'}]},
    )
    validate_human_decisions(asking, task, prepared)
    stamped = stamp_requirement_reply(asking, task, prepared)
    latched = context.model_copy(deep=True)
    latched.resume_state = deepcopy(stamped.resume_state)
    original = latched.model_dump(mode='json')
    initial_control = human_requirement_control(task, latched)
    assert initial_control['pending_clarification_ids'] == [conflicting_id]

    answer = 'Keep records marked cancelled. Cancelled records no longer occupy a room.'
    ordinary = latched.model_copy(deep=True)
    # This payload matches Dispatcher._consume_inbox's ordinary clarification
    # observation. It is synthetic trusted-controller test data, never a source.
    ordinary.observations.append(Observation(
        request_id='offline-inbox-answer', type='human', status='success',
        payload={'answer': answer, 'decision': None}, evidence_event_ids=['offline-human-event'],
    ))
    ordinary = prepare_role_context(task, ordinary)
    ordinary_control = human_requirement_control(task, ordinary)
    ordinary_gate = evaluate_gate(task, ordinary)
    assert ordinary_control['pending_clarification_ids'] == [conflicting_id]
    assert ordinary_gate['reason'] == 'UNRESOLVED_CONFLICT'

    revised, resolved = apply_human_update(
        task, latched, message_id='retention-answer', content=answer,
        expected_fingerprint=requirement_fingerprint(task, latched),
        goal=task.goal + ' Keep cancelled records marked cancelled and exclude them from availability conflicts.',
        resolved_message_ids=[conflicting_id],
    )
    resolved = prepare_role_context(revised, resolved)
    resolved_control = human_requirement_control(revised, resolved)
    resolved_gate = evaluate_gate(revised, resolved, [{
        'message_id': 'retention-answer', 'disposition': 'applied',
        'rationale': 'The trusted controller explicitly resolved the old message and updated the goal.',
        'effect': 'Use retained cancellation records for history while freeing their booking interval.',
    }])
    assert resolved_control['pending_clarification_ids'] == []
    assert resolved_gate['gate'] == 'accepted'
    assert [(row['message_id'], row['controller_applied']) for row in resolved_control['requests']] == [('retention-answer', True)]
    assert (revised.task_id, revised.run_id, revised.scope_id) == (task.task_id, task.run_id, task.scope_id)
    assert resolved.remaining_budget == latched.remaining_budget
    assert latched.model_dump(mode='json') == original

    result = {
        'observed_at_utc': datetime.now(timezone.utc).isoformat(),
        'mode': 'offline_synthetic_component_probe',
        'teacher_task_execution': False, 'teacher_dialogue': False,
        'paid_api_calls': 0, 'network_required': False,
        'python_version': platform.python_version(), 'installed_critic_version': AUDIT_VERSION,
        'probe_assertions': 'passed',
        'initial_pending_clarification_ids': initial_control['pending_clarification_ids'],
        'ordinary_inbox_shape': {
            'payload': {'answer': answer, 'decision': None},
            'pending_clarification_ids': ordinary_control['pending_clarification_ids'],
            'active_request_ids': [row['message_id'] for row in ordinary_control['requests']],
            'completion_human_gate': ordinary_gate,
            'effective_goal_changed': False,
        },
        'explicit_requirement_resolution': {
            'resolved_message_ids': [conflicting_id],
            'pending_clarification_ids': resolved_control['pending_clarification_ids'],
            'active_request_ids': [row['message_id'] for row in resolved_control['requests']],
            'completion_human_gate': resolved_gate,
            'effective_goal': revised.goal,
            'identity_preserved': True, 'remaining_budget_preserved': True,
        },
        'input_context_unchanged': True,
        'finding': 'An ordinary trusted answer observation does not resolve a previously latched material conflict. The explicit controller resolution clears it without resetting identity or budget.',
        'limits': ['No Researcher or Reviewer LLM step was executed.',
                   'No tool was executed and no artifact was approved.',
                   'The ordinary observation was constructed with the owning Dispatcher payload shape; this is not a full CLI/Inbox end-to-end test.',
                   'This fixture answer is not an actual teacher reply or a graded mid-term outcome.'],
    }
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'output': str(OUTPUT), 'probe_assertions': 'passed',
                      'ordinary': ordinary_gate, 'explicit_resolution': resolved_gate, 'paid_api_calls': 0}))


if __name__ == '__main__':
    main()
