"""Fresh campaign quotas; old transport reused without changing old campaigns."""
from datetime import datetime, timezone
from pathlib import Path
import uuid

import support_rework_controller as base

CAMPAIGN = 'role_b_closed_loop_20261119c'
PHASES = ('generate','review-initial','revise','review-final','review-regression')
POLICY = {'topic_http_cap':10,'normal_calls_per_phase':2,'spare_calls':2,
          'generate_cap':4,'review_initial_cap':2,
          'revise_cap':'min(4, 10 - actual reservations - 2 final review reservations)',
          'review_final_cap':2,'no_retries_after_phase_completion':True,
          'historical_regression':'Python/Java only after main phases, exactly a cap of 2 if at least 2 attempts remain; no fresh-generation claim',
          'failures_and_reserved_inflight_count':True,'no_ledger_reset':True}


def binding(case_id, plan_sha, image_sha):
    return {'profile':CAMPAIGN,'revision':1,'case_id':case_id,'plan_sha256':plan_sha,
            'candidate_sha256':image_sha,'max_calls':10,'allocation':POLICY,
            'provider':'deepseek','base_url':'https://api.deepseek.com',
            'generation_parameters':base.parameters()}


class TopicLedger(base.TopicLedger):
    """One atomic 10-attempt ledger across generation, critics and both reviews."""
    def __init__(self,path,binding,phase,phase_limit):
        base.BudgetLedger.__init__(self,path,base.LIMITS,binding)
        maximum = 4 if phase in {'generate','revise'} else 2
        if phase not in PHASES or type(phase_limit) is not int or not 1<=phase_limit<=maximum:
            raise ValueError('Invalid closed-loop phase cap.')
        self.arm,self.phase,self.phase_limit = 'candidate',phase,phase_limit
        self.last_request_id = None

    def reserve(self,reserved_tokens,provider,model,metadata=None):
        expected = {'agent_version':'candidate','provider_route':'deepseek','generation_parameters':base.parameters()}
        if type(reserved_tokens) is not int or reserved_tokens<1 or provider!='deepseek' or model!=base.MODEL or metadata!=expected:
            raise ValueError('Invalid closed-loop reservation identity.')
        with self._locked():
            data = self._read(); calls = data['calls']
            for call in calls:
                meta = call.get('metadata',{})
                if (call.get('provider')!='deepseek' or call.get('model')!=base.MODEL or meta.get('phase') not in PHASES
                        or {k:meta.get(k) for k in expected}!=expected):
                    raise ValueError('Invalid retained campaign reservation.')
            phase_calls = sum(row['metadata']['phase']==self.phase for row in calls)
            charged = sum(self._charged_tokens(row) for row in calls)
            if len(calls)>=10 or phase_calls>=self.phase_limit or charged+reserved_tokens>self.limits.max_reserved_tokens:
                raise ValueError('Closed-loop topic/phase quota exhausted.')
            # Keep two attempts for each still-needed review/author phase.
            reserve_future = {'generate':6,'review-initial':4,'revise':2,'review-final':0,'review-regression':0}[self.phase]
            if len(calls)+1+reserve_future>10:
                raise ValueError('Would consume reserved later-phase capacity.')
            request_id = uuid.uuid4().hex
            calls.append({'request_id':request_id,'provider':provider,'model':model,'reserved_tokens':reserved_tokens,
                'reserved_at_utc':datetime.now(timezone.utc).isoformat(),'status':'reserved','usage':None,
                'metadata':{**metadata,'phase':self.phase}})
            self._write(data); self.last_request_id=request_id
            return request_id


def phase_cap(phase,used):
    if type(used) is not int or not 0<=used<=10 or phase not in PHASES:
        raise ValueError('Invalid actual reservation total.')
    reserve_future = {'generate':6,'review-initial':4,'revise':2,'review-final':0,'review-regression':0}[phase]
    cap = min(4 if phase in {'generate','revise'} else 2,10-used-reserve_future)
    if cap<1:
        raise ValueError('No capacity for requested phase.')
    return cap
