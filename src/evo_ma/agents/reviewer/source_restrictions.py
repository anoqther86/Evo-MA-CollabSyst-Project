"""Recognize evidence-use constraints whose observable basis is the cited source record."""
import re


_NOUN = r"(?:materials?|sources?|evidence|documents?|attachments?|notes?|records?|files?|readings?|data|information|texts?|instructions?|notices?|passages?)"
_ASSIGNED = r"(?:supplied|provided|given|assigned|attached|enclosed)"
_OBJECT = (rf"(?:(?:the )?(?:{_ASSIGNED} {_NOUN}|{_NOUN} {_ASSIGNED})|(?:these|those) {_NOUN})"
           r"(?: (?:in|with|for) (?:this|the) (?:assignment|task|brief))?")
_ONLY = r"(?:only|solely|exclusively)"
_VERB = r"(?:use|using|consult|rely on|draw on|base (?:your|the) (?:report|answer|analysis|findings) on)"
_SOURCE_SCOPE = re.compile(
    rf"(?:please )?(?:{_VERB} (?:{_ONLY} )?{_OBJECT}|{_ONLY} {_VERB} {_OBJECT}|{_VERB} {_OBJECT} {_ONLY}"
    rf"|(?:rely|draw) {_ONLY} on {_OBJECT}|base (?:your|the) (?:report|answer|analysis|findings) {_ONLY} on {_OBJECT}"
    rf"|{_ONLY} {_OBJECT} (?:may|can|should) be (?:used|consulted|cited)"
    rf"|(?:the |your )?(?:report|answer|analysis|findings) (?:must|should) (?:be based|rely) {_ONLY} on {_OBJECT}"
    rf"|no (?:external|outside) (?:sources?|materials?)(?: (?:are allowed|are permitted|may be used))?"
    rf"|(?:do not|don't|never) (?:use|consult|cite) (?:any )?(?:external|outside) (?:sources?|materials?))"
    rf"(?: for (?:this|the|your) (?:report|brief|task|assignment|answer|analysis))?", re.I)
_CN_SCOPE = re.compile(r"(?:请)?(?:只|仅|只能|仅可|仅限)(?:使用|依据|参考|利用)(?:本题|题目|任务|已|所)?"
                       r"(?:给定|给出|提供|附带|指定)(?:的)?(?:材料|资料|文档|文件|记录|数据|附件)")
_COUNT_WORDS = {"one":1, "two":2, "three":3, "four":4, "five":5, "six":6, "seven":7, "eight":8, "nine":9, "ten":10}
_COUNT = "(?:" + "|".join(_COUNT_WORDS) + r"|[1-9]\d*)"
_DECLARED_OBJECT = rf"(?:(?:the )?(?:{_COUNT} )?{_ASSIGNED} {_NOUN}|{_OBJECT})"
_PLACE = r"(?: in (?:the|your) (?:report|brief|answer|handoff))?"
_DECLARATION = re.compile(
    rf"(?:please )?(?:explicitly )?(?:(?:state|mention|confirm|declare|acknowledge|disclose){_PLACE}"
    rf"|(?:add|write|include|insert) (?:a|one) (?:sentence|statement|declaration|note|disclosure){_PLACE}"
    rf"(?: (?:explicitly )?(?:stating|confirming|declaring|acknowledging|disclosing|saying))?) (?:that )?"
    rf"(?:{_ONLY} {_DECLARED_OBJECT} (?:are|were|were to be) used"
    rf"|(?:you|we|the author|the report) (?:used?|uses) {_ONLY} {_DECLARED_OBJECT})", re.I)
_CN_DECLARATION = re.compile(r"(?:请)?(?:在(?:报告|简报|答复|正文)中)?(?:明确)?(?:声明|说明|注明|写明)"
                             r"(?:本(?:报告|简报|文))?(?:只|仅)(?:使用|依据|参考)(?:了)?(?:所|已)?"
                             r"(?:给定|提供|指定)(?:的)?(?:材料|资料|记录|文件|附件)")


def assigned_source_restriction(text):
    """Match a whole process clause. Named subsets and reporting obligations retain normal review."""
    normalized = " ".join(text.strip(" .!?。！？").split()).removeprefix("and ")
    return bool(_SOURCE_SCOPE.fullmatch(normalized) or _CN_SCOPE.fullmatch(normalized))


def explicit_source_declaration(text):
    value = " ".join(text.strip(" .!?。！？").split())
    return bool(_DECLARATION.fullmatch(value) or _CN_DECLARATION.fullmatch(value))


def _declared_count_matches(text, bindings):
    count = re.search(rf"\b({_COUNT}) {_ASSIGNED} {_NOUN}\b", text, re.I)
    if not count:
        return True
    value = count[1].casefold()
    required = _COUNT_WORDS[value] if value in _COUNT_WORDS else int(value)
    return len({s.request_id for s in bindings.values()}) == required


_ATTESTATION = re.compile(
    rf"(?:{_ONLY} {_DECLARED_OBJECT} (?:were|are|have been) (?:used|consulted)"
    rf"|(?:we|i|(?:this|the) (?:brief|report|answer|analysis|handoff)) "
    rf"(?:used?|uses|relies on|relied on|is based on|was based on) {_ONLY} {_DECLARED_OBJECT}"
    rf"|(?:we|i|(?:this|the) (?:brief|report|answer|analysis|handoff)) "
    rf"(?:rely|relies|relied) {_ONLY} on {_DECLARED_OBJECT})[.!]?", re.I)


def _declaration_line(wording, lines, bindings):
    count_requested = re.search(rf"\b{_COUNT} {_ASSIGNED} {_NOUN}\b", wording, re.I)
    for line in lines:
        text = line['text'].strip().removeprefix('- ').strip()
        if (len(text) <= 600 and _ATTESTATION.fullmatch(text) and _declared_count_matches(text, bindings)
                and (not count_requested or re.search(rf"\b{_COUNT} {_ASSIGNED} {_NOUN}\b", text, re.I))):
            from .document_coverage import CoverageWitness
            return CoverageWitness(line=line['line'], excerpt=text)
    return None


def resolve_source_restrictions(judgment, units, lines, bindings, envelopes):
    """Determine only the provenance of cited evidence. All substantive checks stay independent."""
    process = {u["id"]: u for u in units if u.get("review_basis") == "assigned_sources"}
    declarations = {u["id"]:u["text"] for u in units if u.get("review_basis") == "source_declaration"}
    if not process and not declarations:
        return judgment
    roles = {e["claim_id"]: e.get("material_role") for e in envelopes}
    # _bound_pairs authenticated each receipt, checked completeness and date policy, and
    # bound its actual quote to the claim. A declaration in the prose cannot replace that.
    cited_claims = {claim for line in lines for claim in line["claim_ids"]}
    verified = bool(bindings) and roles.keys() == bindings.keys() and cited_claims <= bindings.keys() and all(
        roles[claim] == "assigned_source" and len(source.evidence_event_ids) == 1 and not source.partial
        for claim, source in bindings.items())
    reason = ("The cited findings are bound to the assigned source records."
              if verified else "The cited findings do not all have verified assigned-source records.")
    checks = []
    witnessed_declarations = set()
    for row in judgment.unit_checks:
        unit = process.get(row.unit_id)
        if unit:
            row = row.model_copy(update={"assessment":"answered" if verified else "unresolved", "witnesses":[],
                "reason":reason, "criterion_index":unit.get("criterion_index", row.criterion_index),
                "correction":None, "source_claim_id":None, "source_excerpt":None})
        elif row.unit_id in declarations:
            wording = declarations[row.unit_id]
            if not verified or not _declared_count_matches(wording, bindings):
                row = row.model_copy(update={"assessment":"unresolved","reason":"The cited source records do not "
                    "establish the requested declaration.", "witnesses":[],"correction":None,
                    "source_claim_id":None,"source_excerpt":None})
            elif witness := _declaration_line(wording, lines, bindings):
                row = row.model_copy(update={"assessment":"answered", "witnesses":[witness],
                    "reason":"The report explicitly states the requested source declaration and the receipts support it.",
                    "correction":None, "source_claim_id":None, "source_excerpt":None})
                witnessed_declarations.add(row.unit_id)
            elif row.assessment == "missing":
                material = re.search(rf"\b{_ONLY} (?P<object>{_DECLARED_OBJECT})\b", wording, re.I)
                correction = (f'Add the source note “This report uses only {material["object"]}.”'
                              if material else "在正文补写来源说明，例如“本报告仅使用给定材料。”")
                row = row.model_copy(update={"correction":correction,
                                             "source_claim_id":None, "source_excerpt":None})
        checks.append(row)
    # Only an issue explicitly bound to the process clause is redundant. A separate
    # request to describe, quote, or declare sources remains a report requirement.
    constraints = {" ".join(u["text"].casefold().strip(" .!?。！？").split()) for u in process.values()}
    issues = [i for i in judgment.issues if not (verified and i.kind == "task_coverage" and i.claim_id is None
              and i.coverage_gap and i.coverage_gap.basis == "presentation"
              and " ".join(i.coverage_gap.required_words.casefold().strip(" .!?。！？").split()) in constraints)]
    declared_criteria = {u['criterion_index'] for u in units if u['id'] in witnessed_declarations and 'criterion_index' in u}
    issues = [i for i in issues if not (i.criterion_index in declared_criteria and i.kind == 'task_coverage'
              and i.claim_id is None and (i.coverage_gap is None or i.coverage_gap.basis == 'presentation'))]
    criteria = []
    pure = {u["criterion_index"] for u in process.values() if "criterion_index" in u} | declared_criteria
    for criterion in judgment.criteria:
        if criterion.criterion_index in pure and not any(i.criterion_index == criterion.criterion_index for i in issues):
            criterion = criterion.model_copy(update={"assessment":"supported" if verified else "insufficient",
                "rationale":reason, "counterevidence":"" if verified else reason})
        criteria.append(criterion)
    return judgment.model_copy(update={"unit_checks":checks, "criteria":criteria, "issues":issues})
