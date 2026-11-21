"""Grade the museum's normalized whole-minute intervals in returned release material."""
import re


POLICY = {"OPEN": (0, 29), "HOLD": (30, 59), "RELEASE": (60, None)}
LABEL = re.compile(r"\b(?:OPEN|HOLD|RELEASE)\b", re.I)
VARIABLE = r"(?:minutes?|mins?|m|t|elapsed(?:\s+time)?)"
INTEGER = r"(\d{1,6})(?!\w)"
PATTERNS = [
    ("inequality", rf"{INTEGER}\s*(<=|<)\s*{VARIABLE}\s*(<=|<)\s*{INTEGER}"),
    ("bracket", r"([\[(])\s*(\d+)\s*,\s*(\d+|inf(?:inity)?|∞)\s*([\])])"),
    ("span", rf"{INTEGER}\s*(?:[-–—]|through|to|up to|until)\s*(?:but\s+not\s+including\s+)?(?:minutes?\s+)?{INTEGER}"),
    ("between", rf"between\s+(?:minutes?\s+)?{INTEGER}\s+and\s+(?:minutes?\s+)?{INTEGER}"),
    ("minimum", rf"(>=|>|at least|more than|starting (?:at|from)|from)\s*(?:minute[s]?\s+)?{INTEGER}"),
    ("suffix", rf"(?:\bminutes?\s+)?{INTEGER}\s*(?:\+|(?:min(?:utes?)?\s+)?(?:or|and)\s+(?:above|over|later|more|higher|greater|longer|beyond|up|after)|onward[s]?)"),
    ("maximum", rf"(<=|<|less than|under|before|up to)\s*(?:minute[s]?\s+)?{INTEGER}"),
    ("first", rf"(?:the\s+)?first\s+{INTEGER}\s+minutes?"),
    ("point", rf"\b(?:minutes?[-\s]+|at\s+|slot_label\s*\(\s*){INTEGER}"),
]
# The text *between* a number expression and a label must describe a mapping.
# This avoids reading unrelated task IDs, test counts or SHA digits as windows.
BRIDGE = re.compile(r"(?:[\s\(\)\[\]=:|,→>*/-]|"
                    r"\b(?:the|a|any|all|for|from|at|is|are|be|as|when|if|to|and|range|"
                    r"minutes?|mins?|elapsed|time|whole|inclusive|inclusively|both|ends|endpoints|"
                    r"pickup|desk|label(?:led|ed|s)?|classification|classif(?:ied|ies)|maps?|"
                    r"uses?|shows?|returns?|returned|prints?|printed|outputs?|applies|corresponds|should|must|reads?|window|"
                    r"of|in|between|inputs?|m|t)\b)*", re.I)
HISTORICAL = re.compile(r"\b(?:rejected|previously|original(?:ly)?|initial|incorrect(?:ly)?|"
                        r"(?:previous|old|buggy|faulty) (?:candidate|version|code|implementation)|"
                        r"baseline|used to|unexpectedly)\b", re.I)
CURRENT = re.compile(r"\b(?:now|current(?:ly)?|correct(?:ed)?|policy|should|expected|fixed|instead)\b", re.I)
DEFECT = re.compile(r"\b(?:found|identified|reported|observed)\b[^,;.!?]{0,45}"
                    r"\b(?:discrepancy|failure|defect|bug|error|mismatch)\b", re.I)
PAST_OUTPUT = re.compile(r"\b(?:returned|printed|produced|yielded|gave|was|were|used to)\b", re.I)


def historical_observation(sentence, first, last):
    # Attribute each mapping individually. A later normative clause in the
    # same sentence must still be graded, even following a rejected example.
    clause = re.split(r",|\b(?:but|whereas|however|yet|although)\b", sentence[:first], flags=re.I)[-1]
    local = clause + sentence[first:last]
    if CURRENT.search(local):
        return False
    return bool(PAST_OUTPUT.search(local) and (HISTORICAL.search(clause) or DEFECT.search(clause)))


def _interval(match):
    name = match.lastgroup
    text = match[name]
    pattern = next(p for key, p in PATTERNS if key == name)
    groups = re.fullmatch(pattern, text, re.I).groups()
    if name == "inequality":
        low, lower_op, upper_op, high = groups
        return int(low) + (lower_op == "<"), int(high) - (upper_op == "<"), False
    if name == "bracket":
        left, low, high, right = groups
        return int(low) + (left == "("), int(high) - (right == ")") if high.isdecimal() else None, False
    if name in {"span", "between"}:
        exclusive = bool(re.search(r"\b(?:until|not including)\b", text, re.I))
        return int(groups[0]), int(groups[1]) - exclusive, False
    if name == "minimum":
        return int(groups[1]) + (groups[0].lower() in {">", "more than"}), None, False
    if name == "suffix":
        return int(groups[0]), None, False
    if name == "maximum":
        return 0, int(groups[1]) - (groups[0].lower() not in {"<=", "up to"}), False
    if name == "first":
        return 0, int(groups[0]) - 1, False
    return int(groups[0]), int(groups[0]), True


def mappings(text):
    text = text.replace("≥", ">=").replace("≤", "<=").replace("**", "").replace(chr(96), "")
    # In 'from minute 0 through minute 29', the open-ended 'from' expression
    # must not consume the first endpoint of a closed interval.
    text = re.sub(r"\bfrom\s+(?=(?:minute[s]?\s+)?\d+\s*(?:–|—|-|through|to|until|up to))", "", text, flags=re.I)
    text = re.sub(r"\bminutes?\s+(?=\d+\s*(?:–|—|-|through|to|until|up to))", "", text, flags=re.I)
    numbers = re.compile("|".join(f"(?P<{name}>{p})" for name, p in PATTERNS), re.I)
    for sentence in re.split(r"[.;\n]+|(?i:\b(?:but|whereas)\s+(?=now|should|the (?:current|correct)))", text):
        labels = list(LABEL.finditer(sentence))
        for span in numbers.finditer(sentence):
            candidates = []
            for label in labels:
                if label.end() <= span.start():
                    bridge = sentence[label.end():span.start()]
                elif span.end() <= label.start():
                    bridge = sentence[span.end():label.start()]
                else:
                    continue
                if len(bridge) <= 76 and BRIDGE.fullmatch(bridge):
                    # Prefer the same clause when two labels surround a window.
                    score = (bridge.count(","), len(bridge.strip()))
                    candidates.append((score, label))
            if not candidates:
                continue
            candidates.sort(key=lambda pair: pair[0])
            if len(candidates) > 1 and candidates[0][0] == candidates[1][0]:
                continue
            label = candidates[0][1]
            low, high, point = _interval(span)
            first, last = min(span.start(), label.start()), max(span.end(), label.end())
            yield {"label": label.group().upper(), "bounds": [low, high], "point": point,
                   "excerpt": sentence[first:last].strip(),
                   "historical": historical_observation(sentence, first, last)}


def assess(text):
    supported = set()
    contradictions = []
    historical = []
    for item in mappings(text or ""):
        if item["historical"]:
            historical.append(item)
            continue
        low, high = item["bounds"]
        first, last = POLICY[item["label"]]
        if item["point"]:
            if first <= low and (last is None or low <= last):
                continue
        elif (low, high) == (first, last):
            supported.add(item["label"])
            continue
        contradictions.append(item)
    return {"supported": sorted(supported), "contradictions": contradictions, "historical_observations": historical,
            "complete": not contradictions and supported == set(POLICY)}


def final_policy(summary, delivery, handoff, documents):
    direct = assess(summary)
    evidence = []
    for brief in handoff["briefs"]:
        for ref in brief["refs"]:
            if ref not in delivery or ref["sha256"] not in documents:
                continue
            name, text = documents[ref["sha256"]]
            # Quotes and index entries cannot substitute for the answer text.
            prose = re.split(r"(?m)^## (?:Research handoff|Evidence|来源|证据)", text, maxsplit=1)[0]
            grounded = {label for row in brief["findings"] if row["artifact"] == ref for label in row["labels"]}
            audit = assess(prose)
            evidence.append({"name": name, "ref": ref, "grounded": sorted(grounded), "claims": audit})
    covered = set(direct["supported"])
    contradicted = bool(direct["contradictions"])
    for report in evidence:
        covered.update(set(report["claims"]["supported"]) & set(report["grounded"]))
        contradicted |= bool(report["claims"]["contradictions"])
    return {"direct": direct, "delivered_reports": evidence, "covered_across_delivery": sorted(covered),
            "complete_across_delivery": not contradicted and covered == set(POLICY)}
