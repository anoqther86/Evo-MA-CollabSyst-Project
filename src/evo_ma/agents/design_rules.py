"""Find a prescribed reservation explicitly reopened in a proposed decision branch."""
import re


_CLAUSE = re.compile(r"[;:.!?\n]")
_RULE = re.compile(r"^(?:a |an |the )?(?P<item>[\w-]+(?: +[\w-]+){0,5}) +(is|are) +"
                   r"(?:(?:reserved|set aside) (?:exclusively )?for|restricted to|"
                   r"(?:available|allocated|assigned|open) only (?:for|to)) +(?P<group>[^,]+)$", re.I)
_STOP = {"a", "an", "the", "for", "with", "who", "that", "have", "has", "are", "is", "of", "to", "and"}
_EXCEPTION = re.compile(r"\b(?:unless|except|override|waiver|otherwise permitted)\b|"
                        r"\b(?:released?|made available|opened) to (?:other|all|any)", re.I)
_UNCERTAIN = re.compile(r"\b(?:assum\w*|unspecified|undefined|unknown|unclear|unresolved|"
                        r"open question|to be confirmed|not (?:defined|specified|settled))\b", re.I)
_ACTION = r"(?:use[ds]?|us(?:ing|e)|assign(?:ed|ing)?|allocat(?:e|ed|ing)|access(?:ed)?|book(?:ed)?|issu(?:e|ed)|receiv(?:e|ed)|offer(?:ed)?|occup(?:y|ied))"
_MODAL_ACTION = re.compile(r"\b(?:may|can|could|should|permitted to|allowed to)\s+(?:be\s+)?" + _ACTION + r"\b", re.I)
_NEGATED = re.compile(r"\b(?:must not|may not|cannot|can not|never|do not|must never)\s+(?:be\s+)?" + _ACTION
                      + r"\b|\b(?:not permitted|not allowed|not an? (?:assumption|open question))\b", re.I)
_OUTSIDE = re.compile(r"\b(?:non[- ]?|un)([a-z]+)\b|\b(?:does not|do not|without|lacks?)\s+"
                      r"((?:[a-z-]+\s+){0,2}[a-z-]+)", re.I)


def _words(text):
    return {word.removesuffix("s") for word in re.findall(r"[a-z]+", text.lower()) if word not in _STOP}


def reservation_conflict(premise, step):
    """Return the exact governing clause for a narrow, demonstrable permission conflict.

    The statement must name the restricted resource and either reopen its use for
    an excluded recipient or grant it to everyone. Other uncertainties (ordering,
    quantity, implementation) do not qualify. Leave qualified policies to review.
    """
    if not isinstance(step, str) or _EXCEPTION.search(premise):
        return None
    for raw in _CLAUSE.split(premise):
        clause = raw.strip()
        rule = _RULE.fullmatch(clause)
        if not rule:
            continue
        item = r"\b" + r"\s+".join(re.escape(s.removesuffix("s")) + "s?" for s in rule["item"].lower().split()) + r"\b"
        group = _words(rule["group"])
        for sentence in re.split(r"[.!?\n]", step.lower()):
            if not re.search(item, sentence) or _NEGATED.search(sentence):
                continue
            outside = any(_words(match[1] or match[2]) & group for match in _OUTSIDE.finditer(sentence))
            # Bind uncertainty specifically to whether this resource may be used,
            # not an unrelated detail described as optional later in the step.
            for query in re.findall(r"\bwhether\b[^;:.!?]+", sentence):
                explicitly_qualified = re.search(r"\b(?:if|when|provided|only|by (?:an? )?(?:eligible|qualified|authorized))\b", query)
                uncertainty = _UNCERTAIN.search(query) or _UNCERTAIN.search(sentence[:sentence.index(query)].split(";")[-1])
                if (outside and re.search(item, query) and _MODAL_ACTION.search(query)
                        and uncertainty and not explicitly_qualified):
                    return clause
            for part in sentence.split(";"):
                if (not re.search(item, part) or not _MODAL_ACTION.search(part) or
                        re.search(r"\b(?:whether|if|when|only|who|whose|provided|unless|but|except)\b", part)):
                    continue
                universal = re.search(r"\b(?:anyone|everyone)\s+(?:may|can|could)\b", part)
                excluded = any(_words(m[1] or m[2]) & group for m in _OUTSIDE.finditer(part))
                if (universal and not group & {"anyone", "everyone", "public"}) or excluded:
                    return clause
    return None


def design_conflict(task, steps):
    for step in steps:
        for premise in (task.goal, *task.acceptance):
            rule = reservation_conflict(premise, step)
            if rule:
                return step, rule
    return None


def rendered_design_steps(text):
    """Consume only the renderer's proposed procedure, excluding quotes and tests."""
    section = False
    for line in text.splitlines():
        if line.startswith("#"):
            section = line == "### Proposed implementation steps (application design)"
        elif section and line.startswith("- "):
            yield line[2:]
