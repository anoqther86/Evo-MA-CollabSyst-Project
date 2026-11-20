"""One real agent step in the new report loop; no credential/network access."""
import hashlib
import json
import os
from pathlib import Path
import sys

from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.agents.reviewer import ReviewerAgentV4
from evo_ma.agents.temporal_evidence import TemporalPolicy
from evo_ma.contracts import AgentContext, AgentServices, ModelResult, TaskInput


class BridgeModel:
    def generate_json(self, messages, schema, budget):
        print(json.dumps({'type':'model_request','messages':messages,'schema':schema,
                          'budget':budget.model_dump(mode='json')}, ensure_ascii=False), flush=True)
        line = sys.stdin.readline(1024*1024+1)
        if not line or len(line)>1024*1024:
            raise ValueError('Missing/oversized controller response.')
        return ModelResult.model_validate(json.loads(line))


def run(packet, model):
    task = TaskInput.model_validate(packet['task'])
    context = AgentContext.model_validate(packet['context'])
    role = 'researcher' if packet['phase'] in {'generate','revise'} else 'reviewer'
    if packet['phase'] not in {'generate','revise','review-initial','review-final','review-regression'} or task.assigned_agent != role:
        raise ValueError('Untrusted phase/role.')
    options = {'cache_layout':True,'temporal_policy':TemporalPolicy(packet['as_of'])}
    agent = (ResearcherAgentV4(proposal_audit=True, **options) if role == 'researcher'
             else ReviewerAgentV4(quote_preflight=True, **options))
    events = []
    services = AgentServices(model=model, tool_catalog=(
        ['search.query','search.fetch','files.read','files.write','artifacts.export'] if role=='researcher'
        else ['files.read','search.fetch','code.test']),
        log=lambda event,data:events.append({'event':event,'data':data}))
    reply = agent.step(task,context,services)
    artifact = None
    if role=='researcher' and reply.kind=='tool' and reply.payload.tool_name=='files.write':
        text = reply.payload.arguments['content']
        target = Path('/tmp/current-research.md'); target.write_text(text,encoding='utf-8')
        raw = target.read_bytes()
        artifact = {'text':raw.decode(),'sha256':hashlib.sha256(raw).hexdigest(),
                    'stage':'accepted_write_only','exported':False,'submitted':False}
    audits = [event['data'] for event in events if event['event']=='researcher_proposal_audit']
    draft = None
    if role=='researcher' and artifact is None and audits:
        proposal = audits[-1].get('audit_input',{}).get('proposed_report',{})
        if isinstance(proposal.get('content'),str):
            text = proposal['content']
            draft = {'text':text,'sha256':hashlib.sha256(text.encode()).hexdigest(),
                     'stage':'rejected_diagnostic_draft','accepted':False}
    return {'type':'final','reply':reply.model_dump(mode='json'),'artifact':artifact,'diagnostic_draft':draft,
            'events':events,'prompt_version':agent.prompt_version,
            'scope':'real installed agent step; source-conditioned research-report loop; no autonomous search/code implementation/export claim'}


def main():
    if os.environ.get('EVO_LLM_API_KEY') or os.environ.get('EVO_LLM_CREDENTIAL_PROVIDER'):
        raise ValueError('Worker must not receive credentials.')
    line = sys.stdin.readline(1024*1024+1)
    if not line or len(line)>1024*1024:
        raise ValueError('Missing/oversized packet.')
    print(json.dumps(run(json.loads(line),BridgeModel()),ensure_ascii=False),flush=True)


if __name__=='__main__':
    main()
