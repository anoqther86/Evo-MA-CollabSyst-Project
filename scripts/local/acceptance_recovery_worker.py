"""Isolated exact-draft recovery worker; no credentials, provider or file writes.

The controller owns authorization, the additive ledger and any guarded staging
transaction. Historical author responses reproduce the unchanged Researcher
guard; only a fresh internal critic (and its existing format repair) is bridged.
Reviewer requests use a separately supplied current task/context and fresh model.
"""
from copy import deepcopy
import hashlib
import json
import os
import sys

from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.agents.researcher.proposal_audit import AUDIT_PROMPT
from evo_ma.agents.reviewer import ReviewerAgentV4
from evo_ma.agents.temporal_evidence import TemporalPolicy
from evo_ma.contracts import (
    AgentContext, AgentServices, ErrorInfo, ModelResult, ModelUsage, TaskInput,
    canonical_json,
)


EXPECTED_DRAFT_SHA = '56cc64a3c67aa5c3024f51f8347ad6ab2b78f7788a3c6e673183fbdb5f7d8644'
EXPECTED_PREDECESSOR_SHA = 'defe76f6a055bb1e30e084e674544c147f67241ef317f832ca7ba8d56084403d'
MAX_PACKET_BYTES = 1024 * 1024


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def rejected(message):
    return ModelResult(ok=False, error=ErrorInfo(code='MODEL_ERROR', message=message),
                       usage=ModelUsage())


class BridgeModel:
    def generate_json(self, messages, schema, budget):
        print(json.dumps({'type': 'model_request', 'messages': messages, 'schema': schema,
                          'budget': budget.model_dump(mode='json')}, ensure_ascii=False), flush=True)
        line = sys.stdin.readline(MAX_PACKET_BYTES + 1)
        if not line or len(line.encode('utf-8')) > MAX_PACKET_BYTES:
            raise ValueError('Missing/oversized controller response.')
        return ModelResult.model_validate(json.loads(line))


def checked_bundle(raw):
    data = deepcopy(raw)
    if not isinstance(data, dict):
        raise ValueError('Missing exact historical recovery bundle.')
    if len(data.get('author_requests', [])) != 2 or len(data.get('author_results', [])) != 2:
        raise ValueError('Exactly two historical author responses are required.')
    draft, audit, critic = data['draft'], data['audit'], data['critic_request']
    if (draft.get('sha256') != EXPECTED_DRAFT_SHA
            or sha(draft['text'].encode('utf-8')) != EXPECTED_DRAFT_SHA
            or draft.get('accepted') is not False
            or draft.get('stage') != 'rejected_diagnostic_draft'
            or audit.get('verdict') != 'unavailable'
            or audit['audit_input']['proposed_report']['content'] != draft['text']
            or json.loads(critic['messages'][-1]['content']) != audit['audit_input']
            or sha(canonical_json(audit['audit_input']).encode('utf-8')) != audit['input_sha256']
            or audit['audit_input']['audit_binding']['report_sha256'] != EXPECTED_DRAFT_SHA):
        raise ValueError('Frozen unavailable audit and exact draft do not match.')
    for historical in data['author_results']:
        if not ModelResult.model_validate(historical).ok:
            raise ValueError('Historical author response was not a completed response.')
    arguments = data['author_results'][1]['content']['payload']['arguments']
    if (arguments.get('path') != 'research.md' or arguments.get('mode') != 'update'
            or arguments.get('expected_sha256') != EXPECTED_PREDECESSOR_SHA):
        raise ValueError('Historical pending write does not bind the expected predecessor.')
    return data


def critic_run(packet, model):
    data = checked_bundle(packet['bundle'])
    task = TaskInput.model_validate(data['packet']['task'])
    context = AgentContext.model_validate(data['packet']['context'])
    if task.assigned_agent != 'researcher' or data['packet'].get('phase') != 'revise':
        raise ValueError('Historical packet is not the actual Researcher revision.')
    events = []
    state = {'author_replays': 0, 'critic_calls': 0, 'mismatch': None}

    class ExactReplay:
        def refuse(self, message):
            state['mismatch'] = message
            return rejected(message)

        def generate_json(self, messages, schema, budget):
            index = state['author_replays']
            if index < 2:
                original = data['author_requests'][index]
                identity = {'messages': messages, 'schema': schema}
                if canonical_json(identity) != canonical_json({key: original[key] for key in identity}):
                    return self.refuse('Historical author request no longer reproduces exactly.')
                state['author_replays'] += 1
                historical = ModelResult.model_validate(data['author_results'][index])
                return historical.model_copy(update={'usage': ModelUsage()})
            if (not messages or messages[0].get('content') != AUDIT_PROMPT
                    or state['critic_calls'] >= 2):
                return self.refuse('Only the fresh critic and one existing format repair are permitted; no new author call.')
            original = data['critic_request']
            if (schema != original['schema'] or messages[:2] != original['messages'][:2]
                    or state['critic_calls'] == 0 and messages != original['messages']):
                return self.refuse('Regenerated critic messages/schema differ from the frozen failed audit.')
            try:
                audit_input = json.loads(messages[1]['content'])
            except (ValueError, TypeError, KeyError, IndexError):
                return self.refuse('Regenerated critic audit input is invalid.')
            if (audit_input != data['audit']['audit_input']
                    or sha(canonical_json(audit_input).encode('utf-8')) != data['audit']['input_sha256']):
                return self.refuse('Regenerated report/source/task/policy audit binding changed.')
            state['critic_calls'] += 1
            return model.generate_json(messages, schema, budget)

    agent = ResearcherAgentV4(proposal_audit=True, cache_layout=True,
                             temporal_policy=TemporalPolicy(data['packet']['as_of']))
    reply = agent.step(task, context, AgentServices(model=ExactReplay(), tool_catalog=[
        'search.query', 'search.fetch', 'files.read', 'files.write', 'artifacts.export'],
        log=lambda event, payload: events.append({'event': event, 'data': payload})))
    accepted = reply.kind == 'tool' and reply.payload.tool_name == 'files.write'
    artifact = None
    if accepted:
        stamp = reply.resume_state.get('proposal_audit', {})
        arguments = reply.payload.arguments
        expected_binding = data['audit']['audit_input']['audit_binding']
        if (state['mismatch'] is not None or state['author_replays'] != 2 or state['critic_calls'] < 1
                or arguments.get('content') != data['draft']['text']
                or arguments.get('path') != 'research.md' or arguments.get('mode') != 'update'
                or arguments.get('expected_sha256') != EXPECTED_PREDECESSOR_SHA
                or stamp.get('verdict') != 'pass'
                or any(stamp.get(key) != value for key, value in expected_binding.items())):
            raise ValueError('Accepted action does not retain the exact guarded draft and validated audit binding.')
        artifact = {'text': arguments['content'], 'sha256': sha(arguments['content'].encode('utf-8')),
                    'stage': 'accepted_pending_write', 'exported': False, 'submitted': False}
    return {'type': 'final', 'reply': reply.model_dump(mode='json'), 'events': events,
            **state, 'accepted_action': accepted, 'artifact': artifact,
            'actual_delivery_performed': False, 'prompt_version': agent.prompt_version,
            'scope': 'Historical author replay uses zero calls; only fresh production critic judgments can accept the unchanged pending write. Controller must execute a separate guarded staging transaction.'}


def reviewer_run(packet, model):
    task = TaskInput.model_validate(packet['task'])
    context = AgentContext.model_validate(packet['context'])
    if task.assigned_agent != 'reviewer' or 'bundle' in packet:
        raise ValueError('Reviewer requires only its fresh current task and context.')
    events = []
    state = {'reviewer_calls': 0}

    class BoundedReviewer:
        def generate_json(self, messages, schema, budget):
            if state['reviewer_calls'] >= 2:
                return rejected('Fresh Reviewer phase permits at most two requests.')
            state['reviewer_calls'] += 1
            return model.generate_json(messages, schema, budget)

    agent = ReviewerAgentV4(quote_preflight=True, cache_layout=True,
                           temporal_policy=TemporalPolicy(packet['as_of']))
    reply = agent.step(task, context, AgentServices(model=BoundedReviewer(),
        tool_catalog=['files.read', 'search.fetch', 'code.test'],
        log=lambda event, payload: events.append({'event': event, 'data': payload})))
    return {'type': 'final', 'reply': reply.model_dump(mode='json'), 'events': events,
            'author_replays': 0, 'critic_calls': 0, **state,
            'accepted_action': False, 'artifact': None, 'actual_delivery_performed': False,
            'prompt_version': agent.prompt_version,
            'scope': 'Fresh actual Reviewer step on controller-supplied accepted artifact receipts; no historical Reviewer judgment replay.'}


def run(packet, model):
    if not isinstance(packet, dict) or packet.get('phase') not in {'critic', 'reviewer'}:
        raise ValueError('Unknown recovery phase.')
    return critic_run(packet, model) if packet['phase'] == 'critic' else reviewer_run(packet, model)


def main():
    if os.environ.get('EVO_LLM_API_KEY') or os.environ.get('EVO_LLM_CREDENTIAL_PROVIDER'):
        raise ValueError('Worker must not receive credentials.')
    line = sys.stdin.readline(MAX_PACKET_BYTES + 1)
    if not line or len(line.encode('utf-8')) > MAX_PACKET_BYTES:
        raise ValueError('Missing/oversized packet.')
    print(json.dumps(run(json.loads(line), BridgeModel()), ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
