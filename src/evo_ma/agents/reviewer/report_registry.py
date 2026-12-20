"""Bind review checks to the current rendered report; never grade entailment."""
from copy import deepcopy
import hashlib
from html import unescape
import re

from evo_ma.agents.evidence import normalize_whitespace, source_evidence, quote_matches
from evo_ma.agents.local_materials import LOCAL_URI
from evo_ma.contracts import canonical_json
from .agent import _blocked, _ref_key, _refs_in_data
from .v2 import _read_evidence

CODE = 'REPORT_PAIR_REVIEW_REQUIRED'
PROMPT = """
For a renderer-backed research brief, trusted_operational_state.report_claim_registry
binds claim IDs to CURRENT report bytes, original statements, attached quotations
and source URLs. It verifies representation only, not semantic truth. Pass must
review EVERY declared pair using that original attached quote. Finding a better
quote elsewhere cannot repair the submitted report. You may use citation_checks
rows {report_claim_id, assessment, reason}, with an actual source_request_id only
when needed to disambiguate independent fetches. The controller expands omitted
statement/quote/URL/event from current report and actual receipts; conflicting
explicit fields are rejected. Assess every clause yourself. For a quote defect,
use insufficient on its original pair, a contradicted public evidence criterion,
and an issue giving a precise quote replacement or narrower claim. The issue's
observed may contain {{report_claim:C1}} to insert the exact CURRENT statement.
Do not use missing_support_checks to claim a full page lacks a fact when only the
report's own quotation is inadequate. Other documents use the original format.
"""
_ENTRY = re.compile(r'^- \*\*([A-Za-z0-9][A-Za-z0-9_.:-]{0,63})\*\* \((?:line|lines|行) ([0-9]{1,8})(?:–([0-9]{1,8}))?\) → (S\d+)$')
_SOURCE = re.compile(r'^- (S\d+): <(https?://[^>]+|' + LOCAL_URI + r')>; (?:event|事件): `([^`]+)`; (?:origin|来源类型): `[^`]*`(?:; .*)?$')
_TOKEN = re.compile(r'\{\{report_claim:([A-Za-z0-9][A-Za-z0-9_.:-]{0,63})\}\}')


def report_registry(task, context):
    refs={_ref_key(ref):ref for ref in task.inputs}
    reads,complete=_read_evidence(task.inputs,context)
    fetched=source_evidence(context)
    rows=[]; seen_reports=set()
    for receipt,events in reads:
        text=receipt.data['text']; lines=text.splitlines()
        if not lines or lines[0]!='## Research findings':
            continue
        headings=[i for i,line in enumerate(lines) if line in {'## Evidence','## 证据'}]
        if not headings:
            continue
        markers=any((line.startswith('- **') and '→ S' in line)
                    or re.match(r'^- S\d+: <',line)
                    or line in {'Quotes establish provenance, not semantic support.','原文匹配只核验出处，不证明语义支持。'}
                    for line in lines)
        if not markers:
            continue
        bound=[refs[key] for key in _refs_in_data(receipt.data) if key in refs]
        digest=hashlib.sha256(text.encode()).hexdigest()
        if (complete!=set(refs) or len(bound)!=1 or bound[0].sha256!=digest
            or bound[0].media_type not in {'text/markdown','text/plain'} or len(headings)!=1):
            return {'status':'invalid','reason':'Current complete report hash/appendix binding is ambiguous.','pairs':[]}
        identity=_ref_key(bound[0])
        if identity in seen_reports:
            continue
        seen_reports.add(identity)
        end=headings[0]; sources={}; entries=[]
        for index,line in enumerate(lines[end+1:],end+1):
            source=_SOURCE.fullmatch(line)
            if source:
                if source[1] in sources:
                    return {'status':'invalid','reason':'Duplicate source reference ID.','pairs':[]}
                sources[source[1]]=source[2]
            match=_ENTRY.fullmatch(line)
            if match:
                entries.append((index,match))
            elif line.startswith('- **') or re.match(r'^- S\d+:',line) and not source:
                return {'status':'invalid','reason':'Malformed declared claim/source reference.','pairs':[]}
        if not 0<len(entries)<=16:
            return {'status':'invalid','reason':'Missing or excessive declared report pairs.','pairs':[]}
        paired_source_lines=set()
        for index,entry in entries:
            start=int(entry[2])-1; last=int(entry[3] or entry[2])-1
            quote=re.fullmatch(r'  - (?:Quote|原文): (.+)',lines[index+1] if index+1<len(lines) else '')
            source_url=sources.get(entry[4])
            body_url=lines[last+1][8:] if 0<=last+1<len(lines) and lines[last+1].startswith('Source: ') else None
            aliases={source_url} if source_url else set()
            for source in fetched:
                if source_url in source.urls:
                    aliases.update(source.urls)
            if (not 2<=start<=last<end or quote is None or entry[4] not in sources
                or last+1>=end or body_url not in aliases):
                return {'status':'invalid','reason':'Claim line, attached quote and source reference do not form a canonical pair.','pairs':[]}
            if last+1 in paired_source_lines:
                return {'status':'invalid','reason':'Multiple claim IDs point to the same body declaration.','pairs':[]}
            paired_source_lines.add(last+1)
            statement='\n'.join(lines[start:last+1])
            if not statement.strip() or any(row['claim_id']==entry[1] for row in rows):
                return {'status':'invalid','reason':'Empty or ambiguous report claim ID.','pairs':[]}
            rows.append({'claim_id':entry[1],'statement':statement,'quote':unescape(quote[1]),
                'source_url':sources[entry[4]],'source_urls':sorted(aliases),'source_id':entry[4],'line_start':start+1,'line_end':last+1,
                'report_sha256':digest,'read_event_ids':sorted(events)})
            if len(rows)>16:
                return {'status':'invalid','reason':'Too many report pairs for one bounded review.','pairs':[]}
        body_declarations=sum(line.startswith('Source: ') for line in lines[:end])
        if body_declarations!=len(entries):
            return {'status':'invalid','reason':'Every rendered body declaration must have exactly one appendix pair.','pairs':[]}
    return {'status':'ready' if rows else 'not_applicable','pairs':rows}


def registry_view(registry):
    view=deepcopy(registry)
    if len(canonical_json(view).encode())>6000:
        view['pairs']=[]
        view['pair_count']=len(registry['pairs'])
        view['reason']='Full registry exceeds compact view; inspect the complete current report. No pair is waived.'
    return view


def _error(task, registry, reason, index=-1):
    blocked=_blocked(task,'Review the actual current report claim/quote pairs before release: '+reason)
    blocked.resume_state={'review_validation':{'code':CODE,'check_index':index,'repairable':registry['status']=='ready',
        'reason':reason,'registry':registry_view(registry)}}
    return blocked


def prepare_report_review(reply, task, context):
    """Expand explicit IDs, and gate pass on original pairs, never new quotes."""
    if reply.kind!='submit' or reply.payload.result_type!='review':
        return reply,None
    registry=report_registry(task,context)
    raw_checks=reply.resume_state.get('citation_checks',[])
    has_refs=isinstance(raw_checks,list) and any(isinstance(row,dict) and 'report_claim_id' in row for row in raw_checks)
    if registry['status']=='not_applicable':
        return reply,(_error(task,registry,'No current renderer-backed registry exists for report_claim_id.') if has_refs else None)
    if registry['status']!='ready':
        return reply,_error(task,registry,registry['reason'])
    result=reply.model_copy(deep=True); pairs={row['claim_id']:row for row in registry['pairs']}
    checks=result.resume_state.get('citation_checks',[])
    if not isinstance(checks,list):
        return reply,_error(task,registry,'citation_checks must be a list.')
    sources=source_evidence(context)
    for index,check in enumerate(checks):
        if not isinstance(check,dict):
            return reply,_error(task,registry,'Each citation check must be an object.',index)
        if 'report_claim_id' not in check:
            continue
        identifier=check.get('report_claim_id')
        if not isinstance(identifier,str) or identifier not in pairs:
            return reply,_error(task,registry,'Unknown or ambiguous report_claim_id.',index)
        pair=pairs[identifier]
        for key in ('statement','quote','source_url'):
            if key in check and (check[key] not in pair['source_urls'] if key=='source_url' else check[key]!=pair[key]):
                return reply,_error(task,registry,'Explicit '+key+' conflicts with the current declared pair.',index)
            check.setdefault(key,pair[key])
        candidates=[s for s in sources if pair['source_url'] in s.urls and quote_matches(pair['quote'],s.text)
                    and ('source_request_id' not in check or s.request_id==check['source_request_id'])]
        identities={(s.request_id,s.text,s.partial,tuple(sorted(s.evidence_event_ids))) for s in candidates}
        if len(identities)==1:
            source=candidates[0]
            check.setdefault('source_request_id',source.request_id)
            if len(source.evidence_event_ids)==1:
                check.setdefault('evidence_event_id',next(iter(source.evidence_event_ids)))
        elif 'source_request_id' not in check:
            return reply,_error(task,registry,'Select an actual unambiguous fetched source_request_id for this pair.',index)
        check.pop('report_claim_id')
    for issue in result.payload.issues or []:
        if '{{report_claim' not in issue.observed:
            continue
        matches=_TOKEN.findall(issue.observed)
        if not matches or any(identifier not in pairs for identifier in matches) or '{{report_claim' in _TOKEN.sub('',issue.observed):
            return reply,_error(task,registry,'Unknown or malformed current-report issue placeholder.')
        issue.observed=_TOKEN.sub(lambda match:pairs[match[1]]['statement'],issue.observed)
    if result.payload.verdict=='pass':
        for index,pair in enumerate(registry['pairs']):
            matching=[check for check in checks if normalize_whitespace(str(check.get('statement','')))==normalize_whitespace(pair['statement'])
                      and normalize_whitespace(str(check.get('quote','')))==normalize_whitespace(pair['quote'])
                      and (check.get('source_url') in pair['source_urls'] or 'source_url' not in check)]
            if not matching:
                return reply,_error(task,registry,'A declared claim was omitted, narrowed, or checked against a replacement quote.',index)
            for check in matching:
                check.setdefault('source_url',pair['source_url'])
    return result,None
