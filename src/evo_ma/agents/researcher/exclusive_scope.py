"""Check a narrow inference: an outcome on an event is not exclusive to a subtype.

The event, affected resource and outcome are deliberately not part of the vocabulary.
These English and Chinese constructions direct attention to explicit restrictions,
not every use of an adjective or every conditional claim.
"""
import re


_EVENT_PREFIX = r'(?:(?:on|upon|at|after|before|during|for|following|when|if|in|with|under)(?:\s+the\s+event\s+of)?\b|在|当)'
_EXCLUSIVE = r'(?:\b(?:only|solely|exclusively)\s+|仅(?:仅)?|只(?:有)?|唯有)'
_PREFIX = re.compile(_EXCLUSIVE + _EVENT_PREFIX, re.I)
_EVENT_LIST = re.compile(
    r'\b(?:the\s+)?only\s+(?:(?:possible|permitted|documented|valid)\s+)?'
    r'(?:events?|times?|triggers?|conditions?|circumstances)\s+(?:are|is)\s+|'
    r'(?:时点|时机|条件|场合|情形|事件)(?:仅为|仅有|只有|仅限于)|'
    r'(?<!不)(?<!非)只有(?=[^，。,;；]{1,50}或)', re.I)
_POSTFIX = re.compile(r'\b(?:on|upon|at|after|during|following)\s+[^,.;:!?]{1,85}?\s+only\b', re.I)
_BOUNDARY = re.compile(r'[,，;；。.!?！？:：]|\b(?:otherwise|but|whereas|or\s+else)\b|否则|但是', re.I)
_QUALIFIERS = (
    ('normal or nonexceptional', re.compile(
        r'\b(?:normal(?:ly)?|clean(?:ly)?|orderly|graceful(?:ly)?|non[- ]?exceptional(?:ly)?|'
        r'(?:exception|error)[- ]free|no\s+(?:exception|error)\s+(?:is|occurs?|was)\b|without\s+(?:(?:an?|any)\s+)?(?:exceptions?|errors?)|'
        r'without\s+(?:raising|throwing)(?:\s+(?:an?|any))?\s+(?:exceptions?|errors?))\b|'
        r'(?<!非)(?<!不)正常|无异常|无错误|未(?:抛出|发生)异常', re.I)),
    ('successful', re.compile(
        r'\b(?:successful(?:ly)?|succeeds?|succeeded|success|failure[- ]free|'
        r'(?:did|does)\s+not\s+fail|without\s+(?:a\s+)?failure)\b|成功', re.I)),
    ('failed or exceptional', re.compile(
        r'\b(?:fail(?:s|ed|ure)?|abnormal(?:ly)?|exceptional(?:ly)?|unsuccessful(?:ly)?)\b|失败|非正常|不正常|异常', re.I)),
)
_NECESSITY = re.compile(
    r'\b(?:only|solely|exclusively|unless|required|requires?|necessary|prerequisite|must|except)\b|'
    r'\b(?:otherwise|in\s+all\s+other\s+cases)\b.{0,60}\b(?:no|not|never|skip\w*)\b|'
    r'只有|仅(?:在|当|限)|只在|除非|必须|才(?:能|会)|否则[^。；]{0,20}(?:不|跳过)', re.I)
_NEGATIVE_ALTERNATIVE = re.compile(
    r'\b(?:otherwise|in\s+(?:all\s+)?other\s+cases)\b.{0,90}\b(?:no|not|never|skip\w*)\b|'
    r'否则[^。；]{0,30}(?:不|跳过)', re.I)
_DENIES_NECESSITY = re.compile(
    r'\bnot\s+(?:only|solely|exclusively|required|necessary|a\s+prerequisite|require[ds]?)\b|'
    r'\bnot\s+(?:on|after|during|upon|at)\s+[^,.;:!?]{1,85}?\s+only\b|'
    r'\bneed\s+not\b|不只|不仅|并非仅|不要求|不必', re.I)


def _restricted_event(part):
    """Extract only the complement of an exclusive preposition, not a separate effect."""
    for clause in _BOUNDARY.split(part):
        if _DENIES_NECESSITY.search(clause) or re.search(r'\bwhether\b|是否', clause, re.I):
            continue
        for match in _EVENT_LIST.finditer(clause):
            yield clause[match.end():match.end() + 100]
        for match in _PREFIX.finditer(clause):
            if re.search(r'\bnot\s+$|(?:不|并非)$', clause[:match.start()], re.I):
                continue
            text = clause[match.end():].strip()
            # In Chinese a temporal complement ends at 时; adjectives describing
            # the outcome after that delimiter do not qualify the trigger.
            if re.search(r'[\u3400-\u9fff]', match.group()):
                text = text.split('时', 1)[0]
            else:
                text = re.split(r'\b(?:then|does|do|will|shall|may|can)\b', text, maxsplit=1, flags=re.I)[0]
            yield text[:100]
        if '只有' in clause and '才' in clause and '不只有' not in clause:
            yield clause.split('只有', 1)[1].split('才', 1)[0]
        for match in _POSTFIX.finditer(clause):
            yield match.group()


_FUNCTION_WORDS = frozenset("""
the during when with after before under upon only solely following which event
are were has have had that this any without an occurs case cases all not
""".split())
_ANTECEDENT = re.compile(r'\b(?:this|that|it|these|those|the (?:former|latter|above))\b|此|该', re.I)
_EXCLUSIVE_WORD = r'(?:only|solely|exclusively)\b'
_EXPLICIT_SUBJECT = re.compile(
    # A new restricted subject ("and only registered members..."), or another
    # short subject and finite verb ("and a refund applies only..."). Keep
    # compound names and shared restrictions ("and only when...") together.
    r'(?:' + _EXCLUSIVE_WORD + r'\s+(?!' + _EVENT_PREFIX + r')'
    + r'|(?:(?:a|an|the|each|another)\s+)?[a-z][\w-]*\s+'
    + r'(?:is|are|will|can|has|have|[a-z]{3,}s)\s+(?:[a-z-]+\s+){0,3}' + _EXCLUSIVE_WORD + r')', re.I)
_NEW_EXCLUSIVE_PREDICATE = re.compile(r'(?:,\s*(?:and\s+)?|\s+and\s+)(?=' + _EXPLICIT_SUBJECT.pattern + ')', re.I)


def _event_words(event):
    """Tokens for disambiguating repeated event names, never translating them."""
    for _, qualifier in _QUALIFIERS:
        event = qualifier.sub(' ', event)
    return {word.casefold().removesuffix('s') for word in re.findall(r'[a-zA-Z]{3,}', event)
            if word.casefold() not in _FUNCTION_WORDS}


def missing_exclusive_qualifier(part, quote, witness):
    """Identify a recognized necessary qualifier missing from this assertion's evidence.

    Read the whole attached quotation for a supporting restriction. Do not let
    an isolated mention of 'normally' elsewhere in the quote qualify the event.
    """
    sentences = [span.strip()
                 for sentence in re.split(r'(?<=[.!?。！？;；])\s*|\b(?:whereas|but)\b|而(?=仅|只)', quote, flags=re.I)
                 for span in _NEW_EXCLUSIVE_PREDICATE.split(sentence) if span.strip()]
    for event in _restricted_event(part):
        names = _event_words(event)
        english_pair = bool(names) and bool(re.search(r'\b[a-z]{3,}\b', quote, re.I))
        target_sentences = [s for s in sentences if names & _event_words(s)]
        if english_pair and not target_sentences:
            # The source may express the same trigger or its modifier via an
            # unfamiliar paraphrase. No lexical anchor for a deterministic veto.
            continue
        if not target_sentences:
            # The model already selected an exact own-quote witness. With a
            # translation, use its location to distinguish unrelated sentences.
            target_sentences = [s for s in sentences if witness.strip() in s or s in witness]
        for label, pattern in _QUALIFIERS:
            match = pattern.search(event)
            if not match:
                continue
            # A positive statement about a subtype still needs a basis for
            # excluding other cases. Explicit negative alternatives can express
            # the restriction without using the word 'only'.
            if not pattern.search(quote):
                return label, match.group()
            if any(pattern.search(s) and not _DENIES_NECESSITY.search(s)
                    and (s in target_sentences or (i and sentences[i - 1] in target_sentences
                         and not _EXPLICIT_SUBJECT.match(s) and _ANTECEDENT.search(s)))
                    and (_NECESSITY.search(s) or (i + 1 < len(sentences)
                         and _NEGATIVE_ALTERNATIVE.search(sentences[i + 1]))) for i, s in enumerate(sentences)):
                break
            return label, match.group()
    return None
