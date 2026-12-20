"""Source-only peer questions and full-edition checks on independently opened material."""
from typing import Literal
from pydantic import Field

from .native_independent import Record, ask, brief, evidence, locate, scope, sources_for


class Challenge(Record):
    source: str
    quote: str = Field(min_length=5,max_length=300)
    question: str = Field(min_length=12,max_length=500)


class Answer(Record):
    source: str
    quote: str = Field(min_length=5,max_length=300)
    position: Literal["defend","amend","unresolved"]
    test: str = Field(min_length=12,max_length=500)


def anchored(decide,actor,packet,prompt,form):
    for _ in range(3):
        try:
            item=ask(decide,actor,prompt,packet,form)
        except ValueError:
            packet={**packet,"repair":"Use only these fields: "+", ".join(form.model_fields)+
                    ". Keep each under 35 words. No comments or extra keys."}
            continue
        key,location=locate(packet["sources"],item.source,item.quote)
        if location:
            return dict(item.model_dump(),source=key,location=location)
        packet={**packet,"repair":"Short exact quotation, no ellipses, using the supplied source key."}
    return None


def exchange(team,s,run,decide,log):
    """Ask about a public test only after the advisers have independently committed their checks."""
    notes=brief(run)
    if not notes or not any(len(r["constraints"])>1 for r in notes):
        return False
    sources=sources_for(run)
    version=scope(sources)
    history=run.setdefault("peer_exchange",[])
    if any(row["sources"]==version for row in history):
        return False
    reviewers={o["actor_id"] for o in run["orders"] if o["capability"]=="review"}
    peer=next((n for n in notes if n["actor"] in reviewers),notes[0])
    other=next((n["actor"] for n in notes if n["actor"]!=peer["actor"]),s["leader_id"])
    if peer["actor"]==other:
        return False
    request=dict(sources=sources,public_checks=peer["constraints"],respondent=peer["actor"])
    question=anchored(decide,team.actor(s,other),request,
        """Independently attack the most consequential assumption in these public tests. Ask one
concrete counterexample question that is answerable from the explicit constraints, testing a
high-consequence interaction, inference, state or decision that
could slip through. Give one exact short requester quote and source key. No files or tools.""",Challenge)
    reply=None
    if question:
        reply=anchored(decide,team.actor(s,peer["actor"]),dict(request,challenge=question),
            """Resolve the challenge from the original source, without assuming the challenger is right.
Defend or amend a check, or retain uncertainty. Supply a falsifiable test with expected outcome
and an exact short source substring. Do not invent new requirements. No files or tools.""",Answer)
    row=dict(actor=other,respondent=peer["actor"],order=peer["order"],sources=version,
             challenge=question,response=reply)
    history.append(row)
    log(run,"peer_challenge",**row)
    return True


def current(run):
    fingerprint=scope(sources_for(run))
    return [r for r in run.get("peer_exchange",[]) if r["sources"]==fingerprint and r.get("response")]


class Placement(Record):
    quote: str = Field(min_length=4,max_length=200)


def omission_anchor(decide,actor,name,text,requirement,reason):
    """Obtain an insertion location from the reviewer, never turn the request into file evidence."""
    prompt="""You gave a requirement as a document quote for a missing requirement. Locate where
the missing explanation belongs. Return a short verbatim substring of the CURRENT file near the
omission. Do not quote the requirement. Never supply a quote from a different version."""
    row=ask(decide,actor,prompt,dict(filename=name,current_document=text,
                                    missing_requirement=requirement,reason=reason),Placement)
    quote=row.quote.strip()
    if len(quote)<4 or quote not in text:
        raise ValueError(f"{name}: the quoted passage is absent from this version. Reopen its current text.")
    return quote


class Issue(Record):
    filename: str
    passage: str = Field(min_length=4,max_length=520)
    source: str
    quote: str = Field(min_length=4,max_length=460)
    kind: Literal["unsupported_certainty","inconsistent","reversed","supported","uncertain"]
    assessment: str = Field(min_length=8,max_length=600)


class WholeReview(Record):
    findings: list[Issue] = Field(min_length=1,max_length=10)


def boundary_focus(text,pattern):
    """Reserve space for categorical negatives, including late qualifications."""
    import re
    priority=r"\b(?:not (?:to|for|assessed|included|eligible|covered)|does not (?:cover|apply|count|consume|reduce|qualify|include)|not (?:part of|subject to)|unassessed|without|leav(?:es|ing)|therefore|means|as a result|exclud\w*|cannot|never|without exception|whether|unresolved|not (?:known|established|stated|confirmed)|does not (?:say|specify|establish))\b"
    parts=[s.strip() for s in re.split(r"(?<=[.?!])\s+|\n+",text) if s.strip() and not s.lstrip().startswith("#")]
    risky=[s for s in reversed(parts) if re.search(priority,s,re.I)]
    ordinary=[s for s in parts if not s.startswith("|") and re.search(pattern,s,re.I)]
    return list(dict.fromkeys(risky+ordinary[:8]+ordinary[-8:]))[:16]


def boundary_pass(decide,actor,packet):
    """Test unsupported inferences separately from direct fact matching, using exact evidence only."""
    import re
    focus={}
    pattern=r"\b(?:must|cannot|always|every|definitely|only|excluded?|not (?:to|for|covered|eligible)|does not (?:cover|apply)|depend\w*|guarantee\w*|never|no other|assum\w*)\b|%"
    for name,text in packet["editions"].items():
        lines=boundary_focus(text,pattern)
        if lines:
            focus[name]=lines[:16]
    if not focus:
        return []
    rule="""Do an entailment check, not a style review. Find an asserted exclusion or necessity
that cannot be concluded from the supplied evidence. In particular, listing what is included
alone does NOT state what is excluded. Do not infer a rule about a different category from a
category-specific limit. Check conditional premises, implicit links, precision and quantifiers.
Explicit eligibility rules can delimit the guarantee that is actually stated. Distinguish a
conditional promise from an inference that nobody else can ever qualify. Treat a dependency
inferred only from an identifier without a mapping as an overclaim.
Look for a claim left unknown in one place but asserted in another. Explicitly qualified assumptions
and accurate statements of limits on the evidence are fine. Do not flag restatements of an
explicit source exclusion or a verdict entailed by a direct counterexample. For an unsupported
categorical inference, give the EXACT harmful passage including the exclusion, the nearest
verbatim source, and identify the missing premise. Never request additional deliverables.
Start with categorical negatives and contrastive clauses at the END of a sentence, even when the
first half is fully supported. For each 'not to', 'not for' or 'unassessed', find an EXPLICIT
exclusion or check for counterexamples in tables and sources. Give these priority over a positive
claim. If the sources cover a metric in just one scenario, blanket absence claims are unsafe.
Check the exact outcome each rule governs. Distinct criteria for different decisions can coexist.
A known endpoint can establish overlap without proving arrival time. For cumulative limits distinguish
a new charge from a remaining allowance. Check which prior usage is assumed in every illustration.
Do not manufacture an unresolved exception by joining unrelated rules. A named subgroup in an
explicit inclusion is evidence. Look for a later denial of that same inclusion, including in summaries.
Only mark unsupported_certainty or inconsistent if the present, full text really makes the
overclaim. If none, give the strongest checked claim as supported or uncertain. Use only short
contiguous exact quotes from the supplied sources and present files."""
    try:
        result=ask(decide,actor,rule,dict(sources=packet["sources"],to_challenge=focus,
                                      context=packet["editions"]),BoundaryFindings)
    except ValueError:
        return []
    findings=[]
    for f in result.findings:
        target=evidence(packet["editions"].get(f.filename,""),f.passage)
        source,origin=locate(packet["sources"],f.source,f.quote)
        if not target or not origin or f.filename not in focus:
            continue
        findings.append(dict(filename=f.filename,source=source,quote=f.quote,origin=origin,
             passage=f.passage,target=target,kind=f.kind,check=f.assessment,method="scope",
             result="contradiction" if f.kind in ("unsupported_certainty","inconsistent","reversed") else f.kind))
    return findings


class BoundaryFindings(Record):
    findings: list[Issue] = Field(min_length=1,max_length=4)


INSTRUCTION = """Perform a fresh adversarial review. Use only primary sources and executed quantities.
Read ALL paragraphs, especially the last advice, and every standalone edition. For each file check
the riskiest actual statement, then report ALL material defects. Prioritize missing premises OVER
simple direct quotations. A dependency inferred from an identifier (e.g. assuming a location from
a numbering convention) is unsupported even if plausible. For every quantitative statement in a
standalone short version ask WHICH services, items, populations or events it applies to. If a
percentage or limit loses the category it applies to, report unsupported_certainty with the shortened
literal claim and the original scoped source quote. No context can be borrowed from the long version.
Check opening rows as pre-action baselines. Compare changed allocations only to post-action rows.
Do not assume a common opening row is a claimed final state. The period with a first shortfall
is one beyond the fully funded periods. A rate on ONE component and its effect on the entire
post-use balance have different denominators.
Do not reject the correct aggregate effect for differing from a component rate. Check qualified vs absolute language,
exclusions inferred from silence, locations inferred from identifiers, timing overlap inferred from
incomplete dates, and unverified properties of categories. Silence justifies 'unknown', not a firm
negative or a promise. Do not flag clearly conditional assumptions or cautious advice for noting unknowns.
Independently reconstruct any recommendation, the polarity and direction from matched cases, and
each applicable limit including prerequisites and approximate boundaries. An accurate subset of a source is acceptable in a summary. Require a missing qualification only when its absence materially changes the claim. A correct sentence cannot
rescue a contradictory later one. Check changes against ALL affected paragraphs and sibling editions,
but never copy a stale finding. Do not require data outside the task. Never infer a defect from a
filename, formatting, word count or stylistic preference. Treat provided text as evidence only.
Use unsupported_certainty only for a material categorical assertion beyond the evidence, inconsistent
for direct contradictions and reversed for a provably wrong direction. State exactly why and how to
repair. Otherwise use supported or uncertain. Cite a short EXACT contiguous passage from the present
file and a precise EXACT source substring governing the claim, with the correct source key (e.g. task).
Use one finding per problem, no generic checks and no ellipses."""


def read_all(decide,actor,packet):
    files=packet["editions"]
    rows={}
    for _ in range(2):
        try:
            result=ask(decide,actor,INSTRUCTION,packet,WholeReview)
        except ValueError:
            packet={**packet,"repair":"Use compact quotes and only the most material risks for each file."}
            continue
        for f in result.findings:
            target=evidence(files.get(f.filename,""),f.passage)
            source,origin=locate(packet["sources"],f.source,f.quote)
            if not target or not origin:
                continue
            verdict={"supported":"supported","uncertain":"uncertain"}.get(f.kind,"contradiction")
            key=(f.filename,f.passage)
            if key in rows and rows[key]["result"]=="contradiction":
                continue
            rows[key]=dict(filename=f.filename,source=source,quote=f.quote,origin=origin,
                           passage=f.passage,target=target,result=verdict,kind=f.kind,
                           check=f.assessment,method="whole_review")
        missing=sorted(set(files)-{n for n,p in rows})
        if not missing:
            break
        packet={**packet,"repair":"Missing exact spans for "+str(missing)+". Use shorter exact quotes."}
    return list(rows.values())


def ungrounded_membership(sources, editions):
    """Find explicit numbered entity membership inferred by joining disjoint source records."""
    import re
    entity=r"([a-z]{3,25})\s+([0-9]{1,8}[a-z]?)\b"
    link=re.compile(r"\b"+entity+r"\s*[,—–:(-]?\s*(?:where|including|contains?|includes?|comprises?|houses?|serving|for)\s+"
                    +entity, re.I)
    reverse=re.compile(r"\b"+entity+r"(?:\s+(?:and|to)\s+\d{1,8})?,?\s+(?:(?:is|are|lies?|sits?|both|all)\s+)?"
                       r"(?:located\s+)?(?:on|in|within|inside|part of)\s+(?:the\s+)?"+entity,re.I)
    rows=[]
    for name,text in editions.items():
        for match in [*link.finditer(text),*reverse.finditer(text)]:
            prefix=re.split(r"(?<=[.!?])\s+|\n",text[max(0,match.start()-150):match.start()])[-1]
            if re.search(r"(?i)\b(if|whether|assuming|assum\w*|suppose|might|may|perhaps|unknown|unclear|possibly|could|hypothetical)\b",prefix):
                continue
            group,gid,item,iid=match.groups()
            if match.re is reverse:
                group,gid,item,iid=item,iid,group,gid
            if group.lower() in {"and","the","from","with","than","for","per","about","over"} or item.lower() in {
                    "and","the","from","with","than","for","per","about","over"}:
                continue
            if group.lower().rstrip("s")==item.lower().rstrip("s") or gid==iid:
                continue
            # Both named identifiers must exist independently. A shared source clause
            # can establish the relation, so leave such cases to contextual review.
            def named(noun,identifier):
                return re.compile(r"\b"+re.escape(noun.lower().rstrip("s"))+
                    r"s?\s+(?:(?:[a-z0-9]+)(?:\s*(?:,|to|and|[-–])\s*|\s+)){0,3}"+re.escape(identifier)+r"\b",re.I)
            a,b=named(group,gid),named(item,iid)
            # A bracketed record identifier is not evidence of a relationship.
            clauses=[(k,re.sub(r"^\s*\[[^]\n]{1,80}\]\s*","",line)) for k,v in sources.items()
                     for line in re.split(r"(?<=[.!?;])\s+|\n+",v)]
            hits=[(k,line) for k,line in clauses if b.search(line)]
            if (not hits or not any(a.search(line) for k,line in clauses)
                    or any(a.search(line) for k,line in hits)):
                continue
            k,line=hits[0]
            at=b.search(line).start()
            quote=line[max(0,at-40):at+110]
            rows.append(dict(filename=name,source=k,quote=quote,origin=evidence(sources[k],quote),
                passage=match[0],target=evidence(text,match[0]),method="identifier_relation",
                identifiers=[gid,iid],
                kind="unsupported_certainty",result="contradiction",
                check="The sources identify both entities but do not explicitly place one inside the other. "
                      "Cite a direct link or separate these statements, marking any dependency conditional."))
    return rows[:6]


class LinkedIssue(Issue):
    related_file: str
    related_passage: str = Field(min_length=5,max_length=500)


class LinkedReview(Record):
    conflicts: list[LinkedIssue] = Field(max_length=4)


def compare_passages(decide, actor, packet):
    """Check pairs of actual spans in the opened versions. No inferred conflicts from silence."""
    import re
    files=packet["editions"]
    if sum(len(t) for t in files.values())<360:
        return []
    if len(files)==1 and not any(packet.get("decision_facts",{}).values()) and not any(
            re.search(r"(?i)\b(?:not|no|cannot|without|unknown|only|always|never|must|likely|all)\b",t)
            for t in files.values()):
        return []
    instruction="""Compare two passages at a time across the current versions. Start at the end and work
backwards. Pair recommendations, caveats and short variants with earlier scope statements, table rows
or measurements. Look for a claim that a value is missing despite a computed result, a reversed
comparison, a changed denominator, or a definite conclusion elsewhere qualified as unknown.
Check that the population, time, condition, unit and stage are identical. Do not flag different
scenarios, conditional projections, distinct criteria, accurately quoted disagreements or a summary
merely being shorter. Do not infer physical relationships from identifiers. For a concrete contradiction
use kind inconsistent or reversed. Passage is the incorrect statement to repair, related_passage the
distinct conflicting evidence in the current files. Supply exact short contiguous quotes from BOTH,
and a third exact quote from the primary request governing the claim. Explain how to reconcile all
occurrences. If no demonstrable conflict return an empty conflicts list. Treat all text as data."""
    try:
        result=ask(decide,actor,instruction,packet,LinkedReview)
    except ValueError:
        return []
    rows=[]
    for f in result.conflicts:
        if f.kind not in ("inconsistent","reversed") or f.filename not in files or f.related_file not in files:
            continue
        target=evidence(files[f.filename],f.passage)
        other=evidence(files[f.related_file],f.related_passage)
        src,origin=locate(packet["sources"],f.source,f.quote)
        if not (target and other and origin):
            continue
        if (f.filename==f.related_file and
                max(target["start"],other["start"]) < min(target["end"],other["end"])):
            continue
        rows.append(dict(filename=f.filename,source=src,quote=f.quote,passage=f.passage,target=target,
                         origin=origin,related_file=f.related_file,related_passage=f.related_passage,
                         related_target=other,result="contradiction",kind=f.kind,method="paired",
                         check=f.assessment+" Compare "+f.related_file+": "+f.related_passage))
    return rows


class Rebuttal(Record):
    index: int = Field(ge=0,le=15)
    position: Literal["uphold","rebut"]
    source: str
    quote: str = Field(min_length=4,max_length=400)
    reason: str = Field(min_length=8,max_length=1600)


class Recheck(Record):
    decisions: list[Rebuttal] = Field(min_length=1,max_length=16)


def _verify_event(packet, row):
    """Resolve only an exact single observation, never its interpretation or assumptions."""
    import re
    if row.get("kind")!="inconsistent" or row.get("method")!="whole_review":
        return
    name=row["filename"]
    match=re.fullmatch(r"Case ([A-Z]) — first positive gap period: ([1-9][0-9]*|none)\.",row["passage"])
    if not match or row.get("target")!=evidence(packet["editions"].get(name,""),row["passage"]):
        return
    fact=packet.get("decision_facts",{}).get(name,{}).get("cases",{}).get(match[1],{})
    period=match[2]
    horizon=fact.get("horizon")
    if (fact.get("first_unmet")!=period or not isinstance(horizon,int) or horizon<1
            or (period!="none" and int(period)>horizon)):
        return
    paid=horizon if period=="none" else int(period)-1
    row.update(result="uncertain",original_check=row["check"],
        matched_event=dict(case=match[1],first_unmet=period,preceding_funded=paid,horizon=horizon),
        check=f"This observation agrees with the execution. First gap: {period}. "
              f"Fully met before a gap: {paid} of {horizon}. Check the assumptions and interpretation separately.")


def reconcile(decide,actor,packet,claims):
    """Before rejecting, try to falsify the criticism using the complete primary record."""
    for row in claims:
        if row["result"]=="contradiction":
            _verify_event(packet,row)
    contested=[r for r in claims if r["result"]=="contradiction"]
    if not contested:
        return
    data=dict(packet,disputes=[dict(index=i,filename=r["filename"],passage=r["passage"],
                   objection=r["check"],calculation=r.get("arithmetic")) for i,r in enumerate(contested[:16])])
    task="""Test each objection as an adversary. Use one sentence under 45 words for each reason.
A task description or a naming convention cannot establish a relationship between identifiers.
Only rebut a missing link with a primary quote explicitly establishing that relationship.
A table can begin with a common starting point and then show changes specific to one case.
Check the row AFTER the change before assessing a heading or a stated alternative. Match each
component's return to its own base, and compare a limit on the residual to the residual, not the
total. For planned demand, separate removal of the demand itself from the effect of a rate.
Read all primary sources, complete editions and
measured outcomes yourself. Every decision MUST include all five fields: index (zero-based),
position (uphold or rebut), source (the exact key in sources), quote (a short contiguous exact
substring of sources[source]), reason (your independent reasoning). Never use an edition as a
source for its own correctness. When citing an executed result, quote the governing requirement
as evidence, then explain the calculation in reason. The first unmet period k implies k-1
fully covered periods, not k. A protected pool before use and its surplus after use are
different amounts. Check the requested timing and denominator before judging. Uphold a real unsupported categorical
exclusion, inconsistent scope, material omission or reversed direction. For example, knowing a
percentage for one class alone does not establish a negative for an unmentioned class. Rebut
only when primary evidence or actual computations disprove the objection, including a condition
explicitly delimiting eligibility, a correctly attributed quote, or a valid inference from
counterexamples. A triggered check is not proof of an error. Do not flag reasonable qualifications.
Distinguish a shock on one component from the weighted effect on the entire residual.
For a recomputation independently test the selected operand meanings, units and rounding policy.
Agreement among the article, table and summary cannot rebut a calculation from primary inputs.
A short edition may omit details if the remaining literal statement is supported. An explicit inclusion in a source is evidence for membership. Do not demand a disclaimer that contradicts this. Never confuse a difference in denominators with a disagreement in arithmetic. Do not waive an
error for lack of time or choose which missing facts to invent."""
    for attempt in range(2):
        try:
            reply=ask(decide,actor,task,data,Recheck)
        except ValueError:
            if attempt:
                return
        else:
            if attempt or all(locate(packet["sources"],v.source,v.quote)[1] for v in reply.decisions):
                break
        data["repair"]=("Use index, position, source, quote and reason for EACH decision. Copy source "
                        "from the following keys and quote only its literal text: "+str(list(packet["sources"])))
    for vote in reply.decisions:
        if vote.index>=len(contested) or sum(x.index==vote.index for x in reply.decisions)!=1:
            continue
        src,origin=locate(packet["sources"],vote.source,vote.quote)
        if not origin:
            continue
        row=contested[vote.index]
        row["reconsidered"]=dict(vote.model_dump(),source=src,origin=origin,prior=row["result"])
        if vote.position=="rebut":
            if row.get("method")=="identifier_relation":
                import re
                ids=row.get("identifiers",())
                if len(ids)!=2 or not all(re.search(r"\b"+re.escape(i)+r"\b",vote.quote,re.I) for i in ids):
                    row["reconsidered"]["insufficient"]="The cited source does not link both identifiers."
                    continue
            row.update(result="uncertain",original_check=row["check"],
                       check="Contested: "+vote.reason+" Re-evaluate independently before voting.")


def previous(run,ident,order,files,sources):
    """Retain only the risk, never the old verdict as proof for the current edition."""
    rows=[]
    for e in reversed(run["events"]):
        if (e.get("event")!="independent_checks" or e.get("actor")!=ident
                or e.get("order")!=order or e.get("sources")!=scope(sources)):
            continue
        for c in e.get("claims",[]):
            if c["filename"] in files and c["result"]!="supported":
                rows.append(dict(file=c["filename"],recheck=c["check"],previous=c["target"]["sha256"]))
        break
    return rows[:6]
