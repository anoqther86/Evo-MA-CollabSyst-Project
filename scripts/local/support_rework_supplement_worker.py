"""Post-hoc diagnostic only: exact draft audit or archived review replay/repair."""
import hashlib
import json
import os
import sys
import time

from evo_ma.contracts import AgentContext, AgentServices, ModelResult, TaskInput, validate_reply


class Bridge:
    def __init__(self,replay=None):
        self.replay=replay
        self.replays=0

    def generate_json(self,messages,schema,budget):
        if self.replay is not None:
            result=ModelResult.model_validate(self.replay)
            self.replay=None
            self.replays+=1
            return result
        print(json.dumps({'type':'model_request','messages':messages,'schema':schema,
                          'budget':budget.model_dump(mode='json')},ensure_ascii=False),flush=True)
        line=sys.stdin.readline(1024*1024+1)
        if not line or len(line)>1024*1024:
            raise ValueError('Missing or oversized controller reply.')
        return ModelResult.model_validate(json.loads(line))


def run(packet):
    task=TaskInput.model_validate(packet['task'])
    context=AgentContext.model_validate(packet['context'])
    logs=[]
    output={'type':'final','mode':packet['mode'],'post_hoc_diagnostic':True,
        'is_main_comparison':False,'report_regenerated':False,'artifact_written':False,
        'role_completed':False,'report_sha256':packet['report_sha256'],'events':logs}
    if packet['mode'] in ('java-audit','python-audit'):
        from evo_ma.agents.researcher.proposal_audit import audit_proposal, ProposalAuditRejected, ProposalAuditUnavailable
        model=Bridge()
        reply=validate_reply(packet['proposal'],task,context)
        if (task.assigned_agent!='researcher' or reply.kind!='tool' or reply.payload.tool_name!='files.write'
                or hashlib.sha256(reply.payload.arguments['content'].encode()).hexdigest()!=packet['report_sha256']):
            raise ValueError('Only the exact preserved research draft can be audited.')
        try:
            stamp=audit_proposal(reply,task,context,model=model,
                log=lambda event,data:logs.append({'event':event,'data':data}),started=time.monotonic(),
                rejected_cache={},max_attempts=2,evidence_policy=packet['evidence_policy'])
            output.update(status='accepted',stamp=stamp)
        except ProposalAuditRejected as error:
            output.update(status='rejected',judgment=error.judgment)
        except ProposalAuditUnavailable as error:
            output.update(status='unavailable',reason=error.reason)
    elif packet['mode'] in ('w3c-review-replay','python-review'):
        from evo_ma.agents.reviewer import ReviewerAgentV4
        from evo_ma.agents.temporal_evidence import TemporalPolicy
        if task.assigned_agent!='reviewer':
            raise ValueError('Review replay requires the original Reviewer task.')
        model=Bridge(packet.get('recorded_first_result'))
        agent=ReviewerAgentV4(cache_layout=True,temporal_policy=TemporalPolicy(packet['as_of']))
        services=AgentServices(model=model,tool_catalog=['files.read','search.fetch','code.test'],
            log=lambda event,data:logs.append({'event':event,'data':data}))
        reply=agent.step(task,context,services)
        output.update(status='review_step_completed',reply=reply.model_dump(mode='json'),
            original_model_results_replayed_without_http=model.replays,
            original_first_result_sha256=packet.get('original_first_result_sha256'),
            replay_note=('Original first result replayed into updated Reviewer; only subsequent bridge requests are new provider calls.'
                if packet['mode']=='w3c-review-replay' else 'Fresh independent Reviewer on the original report/source task; no audit conclusion or private assessment supplied.'))
    else:
        raise ValueError('Unknown diagnostic mode.')
    return output


def main():
    if os.environ.get('EVO_LLM_API_KEY') or os.environ.get('EVO_LLM_CREDENTIAL_PROVIDER'):
        raise ValueError('Diagnostic worker must not receive provider credentials.')
    line=sys.stdin.readline(1024*1024+1)
    if not line or len(line)>1024*1024:
        raise ValueError('Missing or oversized diagnostic input.')
    print(json.dumps(run(json.loads(line)),ensure_ascii=False),flush=True)


if __name__=='__main__':
    main()
