"""One real installed-agent step; stdio model bridge, no network or credential.

Input contains only the public task, actual source snapshot receipts and (for
review) a selected artifact. It does not contain expected grades/control labels.
This stage evaluation is deliberately not a full search/export/submit workflow.
"""
import hashlib
import json
import os
from pathlib import Path
import sys

from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.agents.reviewer import ReviewerAgentV4
from evo_ma.contracts import AgentContext, AgentServices, ModelResult, TaskInput


class BridgeModel:
    def __init__(self):
        self.returned = []

    def generate_json(self, messages, schema, budget):
        print(json.dumps({'type':'model_request', 'messages':messages, 'schema':schema,
                          'budget':budget.model_dump(mode='json')}, ensure_ascii=False), flush=True)
        line = sys.stdin.readline(1024 * 1024 + 1)
        if not line or len(line) > 1024 * 1024:
            raise ValueError('Controller response absent or oversized.')
        result = ModelResult.model_validate(json.loads(line))
        self.returned.append(result.model_dump(mode='json'))
        return result


def run(packet, model):
    task = TaskInput.model_validate(packet['task'])
    context = AgentContext.model_validate(packet['context'])
    if packet['arm'] not in {'baseline', 'candidate'}:
        raise ValueError('Unknown comparison arm.')
    role = 'researcher' if packet['phase'] == 'researcher' else 'reviewer'
    if task.assigned_agent != role:
        raise ValueError('Task role differs from trusted evaluation phase.')
    options = {'cache_layout':True}
    from evo_ma.agents.temporal_evidence import TemporalPolicy
    options['temporal_policy'] = TemporalPolicy(packet['as_of'])
    agent = (ResearcherAgentV4(proposal_audit=True, **options) if role == 'researcher'
             else ReviewerAgentV4(**options))
    events = []
    services = AgentServices(model=model, tool_catalog=(
        ['search.query', 'search.fetch', 'files.write', 'artifacts.export'] if role == 'researcher'
        else ['files.read', 'search.fetch', 'code.test']),
        log=lambda event, data: events.append({'event':event, 'data':data}))
    reply = agent.step(task, context, services)
    artifact = None
    if role == 'researcher' and reply.kind == 'tool' and reply.payload.tool_name == 'files.write':
        text = reply.payload.arguments['content']
        # Execute only this accepted text write at a fixed private temporary
        # path; never execute a model-provided path, shell command or other tool.
        target = Path('/tmp/live-research-brief.md')
        target.write_text(text, encoding='utf-8')
        raw = target.read_bytes()
        artifact = {'text':raw.decode('utf-8'), 'sha256':hashlib.sha256(raw).hexdigest(),
                    'stage':'accepted_write_only', 'exported':False, 'submitted':False}
    audits = [event['data'] for event in events if event['event']=='researcher_proposal_audit']
    draft = None
    if role == 'researcher' and artifact is None and audits:
        proposal = audits[-1].get('audit_input',{}).get('proposed_report',{})
        if isinstance(proposal.get('content'),str):
            draft = {'text':proposal['content'],'sha256':hashlib.sha256(proposal['content'].encode()).hexdigest(),
                     'stage':'rejected_diagnostic_draft','accepted':False}
    return {'type':'final', 'reply':reply.model_dump(mode='json'), 'artifact':artifact,'diagnostic_draft':draft,
            'events':events, 'prompt_version':agent.prompt_version,
            'scope':'one actual installed-agent step; supplied public sources; no autonomous search claim'}


def main():
    if os.environ.get('EVO_LLM_API_KEY') or os.environ.get('EVO_LLM_CREDENTIAL_PROVIDER'):
        raise ValueError('Worker must not receive provider credentials.')
    line = sys.stdin.readline(1024 * 1024 + 1)
    if not line or len(line) > 1024 * 1024:
        raise ValueError('Missing/oversized public phase input.')
    packet = json.loads(line)
    model = BridgeModel()
    result = run(packet, model)
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
