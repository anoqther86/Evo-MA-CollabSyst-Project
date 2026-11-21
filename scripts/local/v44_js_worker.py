"""One real v4.4 agent step, isolated from credentials, network and private rubrics."""
import json
import os
import sys

from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.agents.reviewer import ReviewerAgentV4
from evo_ma.agents.temporal_evidence import TemporalPolicy
from evo_ma.contracts import AgentContext, AgentServices, ModelResult, TaskInput


class BridgeModel:
    def generate_json(self, messages, schema, budget):
        print(json.dumps({'type': 'model_request', 'messages': messages, 'schema': schema,
                          'budget': budget.model_dump(mode='json')}, ensure_ascii=False), flush=True)
        line = sys.stdin.readline(1024 * 1024 + 1)
        if not line or len(line) > 1024 * 1024:
            raise ValueError('Missing or oversized controller response.')
        return ModelResult.model_validate(json.loads(line))


def run(packet, model):
    phase = packet['phase']
    if phase not in {'generate', 'review-initial', 'revise', 'review-final'}:
        raise ValueError('Unknown phase.')
    role = 'researcher' if phase in {'generate', 'revise'} else 'reviewer'
    task = TaskInput.model_validate(packet['task']); context = AgentContext.model_validate(packet['context'])
    if task.assigned_agent != role:
        raise ValueError('Phase/role mismatch.')
    options = {'cache_layout': True, 'temporal_policy': TemporalPolicy(packet['as_of']),
               'source_mode': packet.get('source_mode', 'web')}
    agent = (ResearcherAgentV4(proposal_audit=True, **options) if role == 'researcher'
             else ReviewerAgentV4(quote_preflight=True, **options))
    events = []
    reply = agent.step(task, context, AgentServices(model=model,
        tool_catalog=['files.read', 'files.write', 'search.fetch', 'search.query', 'artifacts.export']
                     if role == 'researcher' else ['files.read', 'search.fetch', 'code.test'],
        log=lambda name, data: events.append({'event': name, 'data': data})))
    return {'type': 'final', 'reply': reply.model_dump(mode='json'), 'events': events,
            'prompt_version': agent.prompt_version, 'actual_delivery_performed': False,
            'scope': 'Fresh real model report generation and review; supplied sources; no implemented coding application claim.'}


def main():
    if os.environ.get('EVO_LLM_API_KEY') or os.environ.get('EVO_LLM_CREDENTIAL_PROVIDER'):
        raise ValueError('Credentials must remain outside the worker.')
    line = sys.stdin.readline(1024 * 1024 + 1)
    if not line or len(line) > 1024 * 1024:
        raise ValueError('Missing or oversized packet.')
    print(json.dumps(run(json.loads(line), BridgeModel()), ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
