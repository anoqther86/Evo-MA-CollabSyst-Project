"""Bounded posthoc Java phase appended to its ORIGINAL ten-attempt ledger."""
from datetime import datetime, timezone
from dataclasses import replace
import uuid

import closed_loop_controller as original

base=original.base
PHASE='review-posthoc-r2'
HTTP_LIMITS=base.CallLimits(max_calls=10,max_reserved_tokens=10*(base.INPUT_LIMIT+8192+512),max_input_bytes=base.INPUT_LIMIT)


def http_parameters():
    return {'model':base.MODEL,'response_format':{'type':'json_object'},'stream':False,
            'max_tokens':8192,'thinking':{'type':'enabled'},'reasoning_effort':'low'}


class ThinkingClient(base.FixedClient):
    """Explicit new-topic-only profile; Java/shared legacy configuration unchanged."""
    def __init__(self,key,ledger,*,transport=None):
        # Retain the established verified route/auth/no-retry transport startup.
        # The dedicated experiment explicitly raises its instance output ceiling
        # after legacy startup; shared Settings/constants/profiles are untouched.
        super().__init__(key,ledger,transport=transport)
        self.settings=replace(self.settings,max_output_tokens=8192)
        self.limits=HTTP_LIMITS

    def generation_parameters(self):return http_parameters()


class HTTPTopicLedger(base.TopicLedger):
    def __init__(self,path,binding,phase,phase_limit):
        if phase not in original.PHASES[:4] or not 1<=phase_limit<=(4 if phase in {'generate','revise'} else 2):
            raise ValueError('Invalid new HTTP phase.')
        base.BudgetLedger.__init__(self,path,HTTP_LIMITS,binding)
        self.arm,self.phase,self.phase_limit='candidate',phase,phase_limit
        self.last_request_id=None

    def reserve(self,reserved_tokens,provider,model,metadata=None):
        expected={'agent_version':'candidate','provider_route':'deepseek','generation_parameters':http_parameters()}
        if type(reserved_tokens) is not int or reserved_tokens<1 or provider!='deepseek' or model!=base.MODEL or metadata!=expected:
            raise ValueError('Invalid experimental HTTP identity.')
        with self._locked():
            data=self._read();calls=data['calls']
            for call in calls:
                meta=call.get('metadata',{})
                if call.get('provider')!='deepseek' or call.get('model')!=base.MODEL or meta.get('phase') not in original.PHASES[:4] or {key:meta.get(key) for key in expected}!=expected:
                    raise ValueError('Invalid retained HTTP experiment call.')
            future={'generate':6,'review-initial':4,'revise':2,'review-final':0}[self.phase]
            if (len(calls)+1+future>10 or sum(row['metadata']['phase']==self.phase for row in calls)>=self.phase_limit
                    or sum(self._charged_tokens(row) for row in calls)+reserved_tokens>self.limits.max_reserved_tokens):
                raise ValueError('New HTTP topic/phase/future quota exhausted.')
            request_id=uuid.uuid4().hex
            calls.append({'request_id':request_id,'provider':provider,'model':model,'reserved_tokens':reserved_tokens,
                'reserved_at_utc':datetime.now(timezone.utc).isoformat(),'status':'reserved','usage':None,
                'metadata':{**metadata,'phase':self.phase}})
            self._write(data);self.last_request_id=request_id
            return request_id


class JavaSupplementLedger(base.TopicLedger):
    def __init__(self,path,*,predecessor,image_sha,supplement_sha):
        if (predecessor.get('binding',{}).get('case_id')!='java_synchronized_iteration'
                or len(predecessor.get('calls',[]))!=7 or predecessor.get('max_calls')!=10):
            raise ValueError('Expected exact seven-call original Java predecessor.')
        base.BudgetLedger.__init__(self,path,base.LIMITS,predecessor['binding'])
        self.predecessor=predecessor;self.image_sha=image_sha;self.supplement_sha=supplement_sha
        self.arm='candidate';self.phase=PHASE;self.phase_limit=2;self.last_request_id=None

    def reserve(self,reserved_tokens,provider,model,metadata=None):
        expected={'agent_version':'candidate','provider_route':'deepseek','generation_parameters':base.parameters()}
        if type(reserved_tokens) is not int or reserved_tokens<1 or provider!='deepseek' or model!=base.MODEL or metadata!=expected:
            raise ValueError('Invalid supplementary reservation.')
        with self._locked():
            data=self._read();calls=data['calls'];prefix=self.predecessor['calls']
            if calls[:len(prefix)]!=prefix:raise ValueError('Original Java calls changed.')
            extra=calls[len(prefix):]
            for call in extra:
                wanted={**expected,'phase':PHASE,'execution_image_sha256':self.image_sha,
                        'supplement_plan_sha256':self.supplement_sha,'posthoc':True}
                if call.get('metadata')!=wanted:raise ValueError('Unknown supplementary Java call.')
            if len(calls)>=10 or len(extra)>=2 or sum(self._charged_tokens(row) for row in calls)+reserved_tokens>self.limits.max_reserved_tokens:
                raise ValueError('Original Java topic or supplementary phase quota exhausted.')
            request_id=uuid.uuid4().hex
            calls.append({'request_id':request_id,'provider':provider,'model':model,'reserved_tokens':reserved_tokens,
                'reserved_at_utc':datetime.now(timezone.utc).isoformat(),'status':'reserved','usage':None,
                'metadata':{**metadata,'phase':PHASE,'execution_image_sha256':self.image_sha,
                    'supplement_plan_sha256':self.supplement_sha,'posthoc':True}})
            self._write(data);self.last_request_id=request_id
            return request_id
