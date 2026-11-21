"""Bounded recovery of a review's own unresolved, source-bound findings.

This preserves fallible judgments, not proven facts. Only trusted controller
resume state may carry the packet; hashes are bindings, not authentication.
"""
from copy import copy, deepcopy
import hashlib

from evo_ma.agents.evidence import normalize_whitespace, source_evidence
from evo_ma.agents.requirements import requirement_fingerprint
from evo_ma.contracts import canonical_json
from .agent import _blocked, _ref_key, _refs_in_data
from .v2 import _bind_citation, _read_evidence, _source_key, CitationError
from .evidence_screen import bound_sources, source_time_risk

CODE = 'REVIEW_VERDICT_CONFLICT'
PACKET = 'pending_review_conflict'
VERSION = 'review-conflict-2'
CONFLICTS = {
    'A pass conflicts with a contradicted or insufficient assessment.',
    'A passing code judgment cannot depend on an unsupported API fact.',
    'Pass cannot coexist with issues, defects or unsupported current criteria.',
    'A missing-support finding cannot support pass. Request changes for the evidence requirement, not a claim that the fact is false.',
}
INSTRUCTIONS = """
Before choosing the overall verdict, reconcile all individual findings. A
contradicted or insufficient citation/criterion cannot coexist with pass.
For a demonstrated report defect, return changes_requested with an exact public
criterion, current report/code anchor, actual read/source events and a concrete
correction/removal/substantiation request; preserve supported content. For missing
or disputed evidence, return blocked explaining precisely what is unresolved.
When repairing a verdict conflict, preserve the already source-bound adverse
findings. Do not erase, relabel or silently narrow them to obtain pass. This is
not permission to treat a heuristic or a previous model judgment as factual truth.
For document reviews, distinguish the report's own attached excerpt from any
better excerpt you find elsewhere on the same page. In each citation reason,
check every independent factual clause of the complete original assertion
against its OWN attached excerpt and name any uncovered clause. A replacement
quote found by Reviewer can justify a requested citation fix; it cannot silently
repair the submitted report and justify pass. A signature or parameter name may
show a default without establishing lifecycle behavior; evidence for one state
transition does not establish another transition. Identify the actual condition,
effect and guarantee boundary rather than relying on related vocabulary. If the
page supports the fact but the attached quote does not, request a precise quote
replacement or a narrower claim under the actual evidence criterion. Distinguish
that citation defect from falsely asserting the page lacks the fact. A document's
own scope/no-execution disclaimer is not an external fact requiring a quotation.
"""


def _source_urls(rows, context):
    urls={row['check']['source_url'] for row in rows
          if row.get('field') in {'citation_checks','api_checks'}
          and isinstance(row.get('check'),dict) and isinstance(row['check'].get('source_url'),str)}
    events=set()
    for row in rows:
        for values in (row.get('check',{}).get('evidence_event_ids',[]),row.get('source_events',[])):
            if isinstance(values,list):
                events.update(event for event in values if isinstance(event,str))
    for source in source_evidence(context):
        if source.evidence_event_ids & events:
            urls.update(source.urls)
    return sorted(urls)


def _snapshot(agent, task, context, rows=(), *, source_urls=None):
    # An unrelated new tool receipt cannot reset an outstanding finding. Fresh
    # reads/tests of this artifact and actual fetches for its bound source URLs
    # can justify re-verification; all current requirements/policy remain bound.
    urls=set(_source_urls(rows,context) if source_urls is None else source_urls)
    expected={_ref_key(ref) for ref in task.inputs}
    observations=[]
    for observation in context.observations:
        data=observation.payload.get('data',{})
        if not isinstance(data,dict):
            continue
        current_artifact=(data.get('tool_name') in {'files.read','code.test'}
                          and bool(_refs_in_data(data) & expected))
        current_source=(data.get('tool_name') in {'search.fetch','task.material'}
                        and any(isinstance(data.get(key),str) and data[key] in urls for key in ('url','requested_url')))
        if current_artifact or current_source:
            observations.append(observation.model_dump(mode='json'))
    return hashlib.sha256(canonical_json({'version':VERSION,
        'requirements':requirement_fingerprint(task, context),
        'task':task.model_dump(mode='json'), 'policy':agent.evidence_policy,
        'source_urls':sorted(urls), 'observations':observations}).encode()).hexdigest()


def _identity(row):
    check, field = row['check'], row['field']
    keys = {'citation_checks':('statement','source_url','source_request_id','quote','evidence_event_id'),
            'api_checks':('claim','code_excerpt','source_url','source_request_id','quote','evidence_event_id'),
            'review_checks':('criterion',),
            'code_findings':('criterion','read_event_id','code_excerpt'),
            'missing_support_checks':('criterion','statement','read_event_id','examined_source_request_ids')}[field]
    return (field, canonical_json({key:check.get(key) for key in keys}))


def _grounded(agent, reply, task, context):
    """Select only actual-current anchors; never turn failed provenance into proof."""
    if reply.kind != 'submit' or reply.payload.result_type != 'review' or reply.payload.reviewed_artifacts != task.inputs:
        return []
    citations=reply.resume_state.get('citation_checks',[])
    if isinstance(citations,list) and any(isinstance(row,dict) and 'report_claim_id' in row for row in citations):
        from .report_registry import prepare_report_review
        reply,error=prepare_report_review(reply,task,context)
        if error is not None:
            return []
    reads, complete = _read_evidence(task.inputs, context)
    if not reads or complete != {_ref_key(ref) for ref in task.inputs}:
        return []
    visible = {event for o in context.observations if o.type=='tool' and o.status in {'ok','success'}
               and o.payload.get('ok') for event in o.evidence_event_ids}
    if not set(reply.payload.evidence_event_ids) <= visible:
        return []
    texts = [(normalize_whitespace(receipt.data['text']),set(events)) for receipt,events in reads]
    read_events = set().union(*(events for _,events in texts))
    criteria = task.acceptance or [task.goal]
    sources, rows = source_evidence(context), []
    from .code_review import code_task, evidence as code_evidence
    current_code=code_evidence(task,context) if code_task(task) else {'code_reads':{},'tests':{}}
    for field in ('citation_checks','api_checks','review_checks','code_findings','missing_support_checks'):
        checks = reply.resume_state.get(field,[])
        if not isinstance(checks,list) or len(checks)>16:
            continue
        for raw in checks:
            if not isinstance(raw,dict):
                continue
            check=deepcopy(raw)
            if field=='missing_support_checks':
                fields={'criterion','statement','read_event_id','examined_source_request_ids','assessment','reason'}
                if (set(check)!=fields or check.get('assessment')!='insufficient'
                    or check.get('criterion') not in criteria
                    or not all(isinstance(check.get(key),str) and check[key].strip() for key in ('statement','read_event_id','reason'))):
                    continue
                event,statement=check['read_event_id'],check['statement']
                if not any(event in events and normalize_whitespace(statement) in text for text,events in texts):
                    continue
                request_ids=check['examined_source_request_ids']
                if (not isinstance(request_ids,list) or not 0<len(request_ids)<=16
                    or not all(isinstance(item,str) and item for item in request_ids) or len(set(request_ids))!=len(request_ids)):
                    continue
                selected=[]
                for request_id in request_ids:
                    matches=[source for source in sources if source.request_id==request_id]
                    if (not matches or len({_source_key(source) for source in matches})!=1
                        or any(source.partial for source in matches) or source_time_risk(matches,agent.temporal_policy)):
                        break
                    selected.extend(matches)
                else:
                    urls=set().union(*(source.urls for source in selected))
                    cited_urls=agent._cited_urls(task,context)
                    relevant=[source for source in sources if source.urls & (cited_urls|urls)]
                    if (cited_urls<=urls and not any(source.partial for source in relevant)
                        and {_source_key(source) for source in relevant}<={_source_key(source) for source in selected}):
                        rows.append({'field':field,'check':check,'read_events':[event],
                            'source_events':sorted({event for source in selected for event in source.evidence_event_ids})})
                continue
            if field=='code_findings':
                if (check.get('criterion') not in criteria or not isinstance(check.get('code_excerpt'),str)
                    or not check['code_excerpt'].strip() or not isinstance(check.get('explanation'),str)
                    or not check['explanation'].strip() or not isinstance(check.get('read_event_id'),str)):
                    continue
                events = {check.get('read_event_id')}
                code_text=current_code['code_reads'].get(check['read_event_id'],'')
                if not code_text or normalize_whitespace(check['code_excerpt']) not in normalize_whitespace(code_text):
                    continue
                tests=check.get('test_event_ids',[])
                if not isinstance(tests,list) or not all(isinstance(e,str) for e in tests) or not set(tests)<=set(current_code['tests']):
                    continue
                rows.append({'field':field,'check':check,'read_events':sorted(events),'source_events':[]})
                continue
            if check.get('assessment') not in ('contradicted','insufficient'):
                continue
            if field=='review_checks':
                events=check.get('evidence_event_ids')
                if (check.get('criterion') not in criteria or not isinstance(events,list)
                    or not all(isinstance(e,str) for e in events) or not set(events)<=visible
                    or not set(events)&read_events or not all(isinstance(check.get(k),str) and check[k].strip()
                    for k in ('rationale','counterevidence'))):
                    continue
                rows.append({'field':field,'check':check,'read_events':sorted(set(events)&read_events),'source_events':[]})
                continue
            anchor=check.get('statement' if field=='citation_checks' else 'code_excerpt')
            if not isinstance(anchor,str) or not anchor.strip() or not isinstance(check.get('reason'),str) or not check['reason'].strip():
                continue
            if field=='api_checks' and (not isinstance(check.get('claim'),str) or not check['claim'].strip()):
                continue
            if field=='api_checks':
                matching_reads={event for event,text in current_code['code_reads'].items()
                                if normalize_whitespace(anchor) in normalize_whitespace(text)}
            else:
                matching_reads=set().union(*(events for text,events in texts if normalize_whitespace(anchor) in text))
            if not matching_reads:
                continue
            try:
                check,source=_bind_citation(check,sources)
            except (CitationError,ValueError,TypeError):
                continue
            if source.partial or source_time_risk(bound_sources(check,sources),agent.temporal_policy):
                continue
            rows.append({'field':field,'check':check,'read_events':sorted(matching_reads),
                         'source_events':[check['evidence_event_id']]})
    return rows


class VerdictRecoveryMixin:
    """V4-only, per-step isolated latch; never an additional model call loop."""
    def _diagnostic(self, guarded):
        data=guarded.resume_state.get('review_validation',{})
        if (isinstance(data,dict) and data.get('code')==CODE
            and type(data.get('check_index')) is int and type(data.get('repairable')) is bool):
            return {key:data[key] for key in ('code','check_index','repairable')}
        inherited=getattr(super(),'_diagnostic',None)
        return inherited(guarded) if inherited is not None else None

    def step(self, task, context, services):
        if context.phase!='work' or task.task_kind!='review':
            result=super().step(task,context,services)
            result.resume_state.pop(PACKET,None)
            return result
        local=copy(self)
        local._held=[]
        local._held_overflow=False
        local._held_validation=None
        local._held_source_urls=[]
        local._held_snapshot=_snapshot(self,task,context)
        packet=context.resume_state.get(PACKET)
        restored=False
        if (isinstance(packet,dict) and packet.get('version')==VERSION
            and isinstance(packet.get('source_urls'),list) and all(isinstance(url,str) for url in packet['source_urls'])
            and isinstance(packet.get('findings'),list)
            and packet.get('snapshot')==_snapshot(self,task,context,source_urls=packet['source_urls'])):
            local._held_source_urls=packet['source_urls']
            local._held_snapshot=packet['snapshot']
            if isinstance(packet.get('validation'),dict) and packet['validation'].get('code')=='SUPPORT_GAP_REPORT':
                local._held_validation=deepcopy(packet['validation'])
            restored=True
            # Only a controller-returned packet is permitted here. Rebind every
            # stored selector even when the snapshot matches.
            candidate=_blocked(task,'Rebind unresolved review findings.')
            candidate.resume_state={}
            for row in packet['findings']:
                if isinstance(row,dict) and row.get('field') in ('citation_checks','api_checks','review_checks','code_findings','missing_support_checks'):
                    candidate.resume_state.setdefault(row['field'],[]).append(row.get('check'))
            local._held=_grounded(local,candidate,task,context)
            local._held_overflow=packet.get('overflow') is True
        if packet is not None and not restored:
            context=context.model_copy(deep=True)
            context.resume_state.pop(PACKET,None)
        result=super(VerdictRecoveryMixin,local).step(task,context,services)
        # A separate guard path must never return model-authored controller state.
        result.resume_state.pop(PACKET,None)
        if local._held or local._held_overflow:
            if (not local._held_overflow and result.kind=='submit' and result.payload.result_type=='review'
                and result.payload.verdict=='changes_requested' and local._retains(result,task,context)):
                return result
            if result.kind in {'tool','ask_human'}:
                state={**result.resume_state, PACKET:{'version':VERSION,'snapshot':local._held_snapshot,
                        'findings':deepcopy(local._held),'overflow':local._held_overflow,'source_urls':local._held_source_urls}}
                if local._held_validation:
                    state[PACKET]['validation']=deepcopy(local._held_validation)
                if len(canonical_json(state).encode())<=6500:
                    result.resume_state=state
                    return result
            # A failed repair/model budget must not erase the exact outstanding
            # finding. Preserve the failure code as metadata without approving.
            blocked=local._conflict_block(task)
            if result.kind=='fail':
                blocked.resume_state['repair_failure']={'code':result.payload.error_code,'message':result.payload.message}
            result=blocked
        return result

    def _guard(self, reply, task, context, services):
        return self._recover_guard(reply,task,context,services,super()._guard)

    def _recover_guard(self, reply, task, context, services, underlying):
        reply=reply.model_copy(deep=True)
        reply.resume_state.pop(PACKET,None)
        guarded=underlying(reply,task,context,services)
        held=getattr(self,'_held',[])
        if (getattr(self,'_held_overflow',False) and guarded.kind=='submit'
            and guarded.payload.result_type=='review'):
            return self._conflict_block(task)
        diagnostic=guarded.resume_state.get('review_validation',{})
        invalid_gap_anchor=(diagnostic.get('code')=='SUPPORT_GAP_REPORT'
                            and reply.kind=='submit' and reply.payload.verdict=='changes_requested')
        if (guarded.kind=='submit' and guarded.payload.result_type=='review'
            and guarded.payload.verdict=='blocked'
            and (guarded.payload.summary in CONFLICTS or invalid_gap_anchor)):
            rows=_grounded(self,reply,task,context)
            if rows:
                identities={_identity(row) for row in held}
                held.extend(row for row in rows if _identity(row) not in identities)
                self._held=held
                self._held_source_urls=_source_urls(held,context)
                self._held_snapshot=_snapshot(self,task,context,source_urls=self._held_source_urls)
                if invalid_gap_anchor:
                    self._held_validation=deepcopy(diagnostic)
        if not held or guarded.kind!='submit' or guarded.payload.result_type!='review':
            return guarded
        if guarded.payload.verdict=='changes_requested' and self._retains(guarded,task,context):
            self._held=[]
            return guarded
        return self._conflict_block(task)

    def _retains(self, reply, task, context):
        current={_identity(row):row for row in _grounded(self,reply,task,context)}
        for row in self._held:
            other=current.get(_identity(row))
            if other is None or other['check'].get('assessment')!=row['check'].get('assessment'):
                return False
            check=row['check']
            anchor=check.get('statement',check.get('code_excerpt'))
            required=set(row['source_events'])
            if not any((not anchor or anchor in issue.observed)
                       and (not check.get('criterion') or issue.criterion==check['criterion'])
                       and set(issue.evidence_event_ids)&set(row['read_events'])
                       and required<=set(issue.evidence_event_ids) and issue.expected.strip()
                       for issue in reply.payload.issues):
                return False
        return True

    def _conflict_block(self, task):
        rows=self._held
        blocked=_blocked(task,'Review has unresolved evidence/verdict conflicts; provide anchored corrections or substantiation before release.')
        issues=[]
        unassigned=[]
        held_criteria={row['check']['criterion'] for row in rows if row['field']=='review_checks'}
        for row in rows[:8]:
            check=row['check']; anchor=check.get('statement',check.get('code_excerpt',check.get('criterion','')))
            reason=check.get('reason',check.get('explanation',check.get('rationale','')))
            quote=check.get('quote','')
            criterion=check.get('criterion')
            if not criterion and len(held_criteria)==1:
                criterion=next(iter(held_criteria))
            if not criterion:
                unassigned.append(anchor)
                continue
            issues.append({'criterion':criterion,
                'location':'Current report/code excerpt: '+anchor[:160],
                'observed':'Unresolved prior Reviewer finding (not independently proven): '+anchor+' Prior rationale: '+reason,
                'expected':'Re-check this exact assertion against the current evidence; return a concrete correction, removal or substantiation request with current read/source events. Preserve supported content; do not erase the adverse finding to pass.'+((' Compare the bound excerpt: '+quote) if quote else ''),
                'severity':'blocking','evidence_event_ids':sorted(set(row['read_events']+row['source_events']))})
        blocked.payload.issues=issues
        blocked.payload.evidence_event_ids=sorted({e for row in rows for e in row['read_events']+row['source_events']})
        if unassigned:
            blocked.payload.summary+=(' The prior finding is not independently proven and has no validated criterion mapping. '
                'Re-verify the retained quote/anchor and map it to an exact current public criterion before requesting edits: '
                +' | '.join(unassigned)[:2400])
        packet={'version':VERSION,'snapshot':self._held_snapshot,'findings':deepcopy(rows),
                'source_urls':getattr(self,'_held_source_urls',[])}
        state={'review_validation':{'code':CODE,'check_index':-1,'repairable':True},PACKET:packet}
        if getattr(self,'_held_validation',None):
            state['review_validation']=deepcopy(self._held_validation)
            packet['validation']=deepcopy(self._held_validation)
        if getattr(self,'_held_overflow',False) or len(canonical_json(state).encode())>6500:
            # Keep the in-step full latch, but do not serialize truncated findings
            # as though they represented all prior adverse evidence.
            state={'review_validation':{'code':CODE,'check_index':-1,'repairable':False},
                   PACKET:{'version':VERSION,'snapshot':self._held_snapshot,'findings':[], 'overflow':True,
                           'source_urls':getattr(self,'_held_source_urls',[])}}
            blocked.payload.summary=('The full unresolved finding packet exceeds the resumable state limit. '
                'Obtain a fresh current artifact/source read and explicitly re-verify; a same-evidence pass cannot clear the unresolved review.')
        blocked.resume_state=state
        return blocked

    def _guard_repair_feedback(self, reply, guarded, context, services, attempt):
        diagnostic=guarded.resume_state.get('review_validation',{})
        if diagnostic.get('code')==CODE:
            services.log('reviewer_validation_failure',{'prompt_version':self.prompt_version,'attempt':attempt,**diagnostic})
            if not diagnostic.get('repairable'):
                return None
            return ('One repair remains within the existing two-call limit. Your overall verdict conflicts with your own source-bound findings. '
                'Return a complete AgentReply. Preserve every attached negative check and exact report/code anchor; do not remove it or relabel it supported. '
                'If it demonstrates a report defect, use changes_requested with an exact current public criterion, a matching contradicted review_check, '
                'and an issue whose observed contains the SAME full statement/code excerpt, whose expected gives a concrete correction/removal/substantiation, '
                'and whose evidence_event_ids contain current read and source events. Keep unaffected findings supported. '
                'Do not invent a code defect: code mode also needs its actual code_finding. If evidence is disputed or insufficient, keep blocked with a specific unresolved request. '
                'For an invalid missing_support_checks.statement, copy the exact current report assertion rather than your diagnostic prose. '
                'If the problem is the report ATTACHED QUOTE and the complete source actually supports the fact, use citation_checks with that original attached quote assessed insufficient '
                'and an issue explaining the missing clause; do not falsely claim the fact is absent from the complete source. '
                'Do not silently replace the report quote with a better source excerpt and then pass; request that precise citation correction. '
                'These retained checks are fallible previous model judgments, not new source facts. Diagnostic DATA: '+canonical_json(guarded.resume_state[PACKET]))
        return super()._guard_repair_feedback(reply,guarded,context,services,attempt)
