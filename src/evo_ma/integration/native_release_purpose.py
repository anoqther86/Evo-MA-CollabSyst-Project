"""Check a team's proposed substitute against the requester's actual commission."""
import re
from pathlib import PurePosixPath

from .native_criteria import requester_sources


# These cues select editions for an additional proof within the existing final decision.
# They do not identify a course scenario, a role, or the user's required document type.
STATUS_HEADING = re.compile(r"(?im)^(?:\s{0,3}#{1,6}\s+|\s*<h[1-6][^>]*>)[^\n<]{0,130}\b"
                            r"(?:reporting status|(?:research|search|work|progress|implementation|delivery) "
                            r"(?:status|log|attempts?)|uncompleted work|failed attempts?)\b")
NO_RESULT = re.compile(r"\b(?:no (?:public |usable |verified |working |completed |publishable |actual )?"
                       r"(?:[\w-]+ ){0,4}(?:was|were|is|are|has been|could be) "
                       r"(?:reported|retrieved|produced|delivered|built|implemented|verified)|"
                       r"(?:could not|cannot|unable to|failed to|have not|did not) "
                       r"(?:verify|find|obtain|produce|create|build|implement|deliver|complete))\b",re.I)
WITHHELD = re.compile(r"\b(?:this (?:report|draft|document|package|submission|version|release) "
                      r"(?:does not|cannot|doesn't) (?:describe|deliver|provide|contain|include|implement) "
                      r"(?:one\b|(?:the|a|any) (?:requested|working|completed)\b)|"
                      r"no (?:[\w-]+ ){1,4}(?:is|was) (?:reported|delivered|provided|included) here\b|"
                      r"(?:the requested|the commissioned) (?:[\w-]+ ){1,5}(?:is|was|has been) "
                      r"(?:not |never )(?:completed|produced|delivered|implemented|included)|"
                      r"(?:only|instead)[,:]? (?:a |an |the )?(?:search log|progress report|work log) "
                      r"(?:is|was|has been) (?:provided|included|submitted))",re.I)
PROCESS = re.compile(r"\b(?:unverified leads?|failed fetch|next steps?|reporting status|"
                     r"progress (?:report|update)|(?:our team|we) (?:searched|tried|could not|couldn't)|"
                     r"(?:we (?:will|should|must|need to)|plan to|intend to|next we) "
                     r"(?:interview|search|investigate|verify|determine|produce|check|collect|contact|create))\b",re.I)
DIAGNOSTIC_REQUEST = re.compile(r"\b(?:search|research|investigation|retrieval|work|progress|implementation|"
                                r"verification|delivery|status)\s+(?:status|log|record|brief|memo|summary|"
                                r"update|report|findings|plan)|\b(?:status (?:update|report|brief)|"
                                r"action plan|plan (?:the|a|an|for|to))\b|\b(?:whether|"
                                r"if any|what (?:could|can) (?:be|you) (?:verify|find|establish)|"
                                r"(?:unsuccessful|failed) (?:attempts|searches)|negative results|"
                                r"(?:list|summary) of (?:the |your )?(?:attempts|searches|unresolved leads)|"
                                r"what (?:you|the team) (?:tried|found|checked))\b",re.I)
DENIES_AUTHORIZATION = re.compile(r"\b(?:(?:do not|don't|never|cannot|can't|will not) "
                                  r"(?:accept|send|submit|substitute|return|provide|replace)|"
                                  r"(?:insufficient|not enough)|(?:not|never) (?:a substitute|sufficient))\b",re.I)
RESEARCH_STEP = re.compile(r"^(?:[-*\d.)\s]+)?(?:(?:next[, :]*)?(?:we (?:will|should|could|must)|"
                           r"(?:the |our )?team (?:will|should)|we (?:plan|need|intend) to)\s+)?"
                           r"(?:find|seek|interview|query|search|verify|contact|confirm|investigate|"
                           r"look (?:up|into)|check|obtain|collect)\b",re.I)
NAMED_SUBJECT = re.compile(r"\b(?:about|cover(?:ing)?|on the (?:project|product|route|event) (?:named|called))"
                           r"\s+(?:the (?:project|product|route|event) )?[“\"]([^”\"\n]{2,80})[”\"]",re.I)
REQUEST_OBJECT = re.compile(r"\b(?:prepare|deliver|send|give|return|write|create|provide|accept|request|"
                            r"want|need|show|submit|publish|supply|prefer)\s+"
                            r"(?:(?:me|us|just|only|a|an|the|your|their|brief|current|updated|short|written|"
                            r"honest|failed|latest|bounded|partial)\s+)*$",re.I)
TOPIC_CHANGE = re.compile(r"\b(?:instead|replace|switch|change (?:the )?(?:topic|goal|subject)|"
                          r"no longer|rather than)\b",re.I)
SCOPED_EDIT = re.compile(r"\b(?:keep|retain|leave|preserve)\s+(?:all |the )?(?:other|rest|everything else|remainder)|"
                         r"\b(?:add|insert|append|remove|delete|correct|rename|change)\b[^.!?\n]{0,85}"
                         r"\b(?:byline|punctuation|heading|title|footer|spelling|(?:one |short |visible )?line|exact text)\b",re.I)


def authorizes_status(quote):
    for item in DIAGNOSTIC_REQUEST.finditer(quote):
        before = quote[:item.start()]
        if REQUEST_OBJECT.search(before):
            return True
        if re.match(r"\s+(?:alone\s+)?(?:is|would be|will be) (?:fine|acceptable|enough|sufficient)\b|"
                    r"\s+(?:suffices|will do)\b",quote[item.end():],re.I):
            return True
        if item[0].lower() in {"whether","if any"} and re.search(
                r"\b(?:investigate|assess|determine|establish|evaluate|report on|find out|check)\s*$",before,re.I):
            return True
    return False


def sources(run):
    return {"request":run["goal"], **requester_sources(run)}


def cases(files, editions):
    """Inspect every readable edition, with extra context when it admits an incomplete result."""
    flagged = {}
    for row in files:
        body = row.get("text","")
        if not isinstance(body,str) or not body.strip():
            continue
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n",body) if s.strip()]
        denials = [s for s in sentences if WITHHELD.search(s)]
        gaps = [s for s in sentences if NO_RESULT.search(s)]
        content = [s for s in sentences if not s.startswith("#")]
        only_steps = len(content) >= 2 and all(RESEARCH_STEP.search(s) for s in content)
        flagged[row["name"]] = {"target":editions[row["name"]],"explicit_absence":bool(denials or only_steps),
                                "format":PurePosixPath(row["name"]).suffix,
                                "passages":[s[:520] for s in (denials or (content if only_steps else [])
                                                            or (gaps if STATUS_HEADING.search(body) else []))[:2]]}
    return flagged


INSTRUCTIONS = (
    "Judge the customer's original goal, together with the current confirmed requester amendments. "
    "Identify what a recipient can actually read, do or decide from the submitted editions. A passed "
    "work order, supplied filename, status explanation, evidence memo, set of failed searches, or a "
    "later request for a minor edit cannot by itself fulfill or waive the main commission. An authentic "
    "finished product can disclose uncertainty. A log, negative finding or partial product is sufficient "
    "when the requester commissioned or expressly accepted that outcome. A plan, a teammate and a review "
    "cannot grant that waiver. Check every intended use against the edition the recipient will receive. "
    "If a core result is absent, revise only the affected current edition and state the physical change "
    "or evidence needed; return revise with the affected filename in name and its current_editions value in target_ref. "
    "Do not fabricate missing material. To deliver, return decision=deliver, name='', a reason, and checks. "
    "For EACH required_check_key F, checks[F] contains request_passage (a displayed R passage ID), "
    "product_passage (a displayed passage ID of this F), disposition (usable_result or requested_status_or_finding), "
    "and because (how that actual passage fulfills the commission). Select by ID; the runtime attaches the "
    "original text and edition. R entries are authenticated requester sources in chronological order. Use a core "
    "commission, or an expressly replaced goal, for request_passage. A line-only edit and its added marker cannot "
    "establish what the product does for the user. An overview "
    "samples long documents; use read_page with document and a one-based page if you need more context. "
    "A waiver must cover this actual "
    "outcome; ordinary delegation, requests for accurate uncertainty labels and narrow formatting edits "
    "leave the rest of the commission in force. Check the person, organisation, subject or system the "
    "user actually requested. A polished answer about another subject is still incomplete. Headings, "
    "promises to investigate, candidate leads, and other actors' assurances cannot evidence a completed "
    "outcome. If the actual subject of a requested article is a failed search, accurately reporting what "
    "the searchers did and what happened is itself a substantive outcome."
)


def verify(result, flags, authority, files, *, require_proofs=True):
    """Return a specific unresolved target. Existing rework limits and independent checks apply."""
    if result.get("decision") != "deliver" or not flags:
        return None
    supplied = result.get("purpose_proofs",[])
    proofs = supplied if isinstance(supplied,list) else []
    bodies = {f["name"]:f.get("text","") for f in files}
    for name,case in flags.items():
        rows = [p for p in proofs if isinstance(p,dict) and p.get("target") == case["target"]]
        if not require_proofs and not rows and not case["passages"]:
            continue
        if len(rows) != 1 and not case["passages"]:
            raise ValueError(f"Supply one purpose_proofs entry for {name} {case['target']}. "
                             "Inspect the current bytes and original, amended task before deciding.")
        if len(rows) == 1:
            row = rows[0]
            basis = authority.get(row.get("basis")) if isinstance(row.get("basis"),str) else None
            requested,current = row.get("requirement_quote"),row.get("product_quote")
            if not (basis and isinstance(requested,str) and requested.strip() and requested in basis
                    and isinstance(current,str) and current.strip() and current in bodies[name]
                    and str(row.get("why_it_fulfils_the_request","")).strip()):
                raise ValueError(f"For {name}, quote the controlling requester source and current file "
                                 "literally, and explain the fulfilled function for this recipient.")
            if row.get("disposition") == "requested_status_or_finding":
                position = list(authority).index(row["basis"])
                later = list(authority.values())[position+1:]
                if (authorizes_status(requested) and not DENIES_AUTHORIZATION.search(basis)
                        and not any(DENIES_AUTHORIZATION.search(text) and DIAGNOSTIC_REQUEST.search(text)
                                    for text in later)):
                    continue
            elif row.get("disposition") == "usable_result":
                narrow = [t for k,t in authority.items() if k!="request" and SCOPED_EDIT.search(t)]
                quoted = current.strip(" #*_“”`\t\n\r.").casefold()
                core_gap = case["explicit_absence"]
                if not core_gap and (basis in narrow or (len(quoted)>=5 and
                        any(quoted in t.casefold() for t in narrow) and quoted not in authority["request"].casefold())):
                    raise ValueError(f"For {name} select the core requester instruction and a substantive outcome. "
                                     "The narrow edit and its marker establish only the amendment.")
                # A single stand-alone product with an explicitly named subject must at least identify it.
                # A later amendment may replace the subject or use a different way to identify it.
                # A narrow amendment does not displace a named subject from the original commission.
                focus = NAMED_SUBJECT.search(basis) or NAMED_SUBJECT.search(authority["request"])
                terms = re.findall(r"\w+",focus[1].casefold()) if focus else []
                if (len(flags) == 1 and terms and not all(word in bodies[name].casefold() for word in terms)
                        and not any(TOPIC_CHANGE.search(text) for ident,text in authority.items()
                                    if ident != "request")):
                    return name, (f'The request identifies “{focus[1]}” as the subject. The submitted {name} '
                                  'does not identify that subject. Produce the requested result about it, '
                                  'with evidence from this edition, or identify the authorized change of subject.')
                if not case["explicit_absence"] and not PROCESS.search(current):
                    continue
                if not case["passages"]:
                    raise ValueError(f"The cited line for {name} only establishes work or intent. Cite "
                                     "a substantive recipient outcome from this edition, or return revise.")
        sample = case["passages"][0] if case["passages"] else str(rows[0].get("product_quote",""))[:300]
        return name, (f"The current {name} does not establish the commissioned outcome: “{sample}”. "
                      "Deliver the substantive result requested in the original task and current amendments. "
                      "Use the team's evidence workflow for any missing basis, preserve verified material, "
                      "and keep the status record available as staged work if the result cannot be completed.")
    return None
