"""Replay one actual old review, then exercise new report-quote binding repair."""
import json
import os
import sys

from evo_ma.agents.reviewer import ReviewerAgentV4
from evo_ma.agents.temporal_evidence import TemporalPolicy
from evo_ma.contracts import AgentContext, AgentServices, ModelResult, TaskInput


class Bridge:
    def __init__(self,replay):
        self.replay=replay
        self.replayed=0

    def generate_json(self,messages,schema,budget):
        if self.replay is not None:
            result=ModelResult.model_validate(self.replay)
            self.replay=None;self.replayed+=1
            return result
        print(json.dumps({'type':'model_request','messages':messages,'schema':schema,
            'budget':budget.model_dump(mode='json')},ensure_ascii=False),flush=True)
        line=sys.stdin.readline(1024*1024+1)
        if not line or len(line)>1024*1024:
            raise ValueError('Missing or oversized model result.')
        return ModelResult.model_validate(json.loads(line))


def main():
    if os.environ.get('EVO_LLM_API_KEY') or os.environ.get('EVO_LLM_CREDENTIAL_PROVIDER'):
        raise ValueError('Worker must not receive credentials.')
    line=sys.stdin.readline(1024*1024+1)
    if not line or len(line)>1024*1024:
        raise ValueError('Missing or oversized public replay input.')
    packet=json.loads(line)
    task=TaskInput.model_validate(packet['task']);context=AgentContext.model_validate(packet['context'])
    if task.assigned_agent!='reviewer':
        raise ValueError('Expected original Reviewer task.')
    model=Bridge(packet['recorded_first_result']);events=[]
    agent=ReviewerAgentV4(cache_layout=True,temporal_policy=TemporalPolicy(packet['as_of']))
    reply=agent.step(task,context,AgentServices(model=model,tool_catalog=['files.read','search.fetch','code.test'],
        log=lambda event,data:events.append({'event':event,'data':data})))
    print(json.dumps({'type':'final','mode':packet['mode'],'post_hoc_diagnostic':True,
        'is_main_comparison':False,'report_regenerated':False,'artifact_written':False,
        'report_sha256':packet['report_sha256'],'prior_result_sha256':packet['prior_result_sha256'],
        'original_model_results_replayed_without_http':model.replayed,
        'reply':reply.model_dump(mode='json'),'events':events,
        'scope':'Latest actual review replayed locally; only subsequent bridge requests are new HTTP.'},ensure_ascii=False),flush=True)


if __name__=='__main__':main()
