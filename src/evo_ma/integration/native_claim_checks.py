"""Ground reader-facing time references and statements attributed to the requester."""
from datetime import date, datetime, timedelta
from pathlib import PurePosixPath
import re


TIMING = re.compile(r"\b(?:to(?:day|night|morrow)|yesterday|(?:this|next|last) (?:week|month|year))\b", re.I)
ATTRIBUTION = re.compile(
    r"\b(?:(?:you|the (?:client|requester|customer)) (?:said|told|indicated|confirmed|"
    r"agreed|accept(?:s|ed)?|authori[sz]e[ds]?|want(?:s|ed)?|prefer(?:s|red)?|"
    r"(?:can|could|would|will) (?:accept|tolerate|allow|approve|reduce|withdraw|wait))|"
    r"your (?:preference|priority|goal|requirement|tolerance) (?:is|was))\b", re.I)
HIDDEN = re.compile(r"(?s)<!--.*?-->|<(script|style)\b[^>]*>.*?</\1\s*>|<[^>\n]+>|"
                    r"(?ms:^\s*```[^\n]*\n.*?^\s*```[^\n]*$)|`[^`\n]+`", re.I)
MONTH = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
DAY = re.compile(rf"\b(?:\d{{4}}-\d{{2}}-\d{{2}}|{MONTH} \d{{1,2}},? \d{{4}}|\d{{1,2}} {MONTH},? \d{{4}})\b", re.I)
OCCURRENCE = re.compile(r"\b(?:on|since|until|scheduled|effective|took place|held|(?:start|end|open|"
                        r"clos|launch|land|arriv|deploy|deliver|publish|announc|complet)(?:e|s|d|ed|ing)?)\b", re.I)
NOTICE_DATE = re.compile(r"\b(?:retrieved|accessed|fetched|published|posted|announced|announcing|reported|"
                         r"publication|press release|last updated)\b", re.I)
EVENT = re.compile(r"\b(?:join|joined|host(?:s|ed)?|held|took place|land(?:s|ed)?|arriv(?:es|ed)|"
                   r"launch(?:es|ed)?|open(?:s|ed)?|clos(?:es|ed)|began|ended|deployed)\b", re.I)
PERMISSION = re.compile(r"\b(?:willing|agree(?:d)?|consent(?:ed)?|authori[zs]e[ds]?|"
                        r"(?:can|could|would|will) (?:accept|tolerate|allow|approve))\b", re.I)
CONDITIONAL = re.compile(r"\b(?:if|when|after|before|upon|unless|once|in (?:case|the event)|at that point)\b", re.I)
ASSENT = re.compile(r"\b(?:accept\w*|tolerat\w*|allow\w*|approv\w*|agree\w*|"
                    r"consent\w*|confirm\w*|authori[zs]\w*|willing|comfortable|fine with|okay with|ok with)\b", re.I)
NEGATED = re.compile(r"\b(?:not|never|no|\w+n['’]t)\b", re.I)

GUIDANCE = (
    "Check each flagged passage in its full surrounding file, including stand-alone notices. For a "
    "present-tense event, resolve its actual occurrence against the reader's publication date. A fetch "
    "date, source release date, or backdated heading alone cannot establish a current occurrence. "
    "Use a different frame only for an explicitly requested historical/simulated edition, attributed "
    "historical quote, or clearly retrospective narrative. For attributed intent compare the requester's "
    "own task/answers/updates, latest applicable first. Preserve who acts, what triggers the action, "
    "modality, scope and exceptions. Delegation or a conditional response does not imply consent, capacity "
    "or tolerance. A recommendation or clearly labelled assumption may stand in its own right. "
    "For each file you pass, return every listed check. supported needs a short verbatim quote and basis "
    "ID. For contradicted or unverified, specify the defect and a concrete reader-facing correction. "
    "Use other_use only when the excerpt makes no such assertion to its audience (e.g. a hypothetical "
    "example or an attributed quote); explain the actual frame. For supported claims in a requester-"
    "specified historical edition, include the exact requester wording in frame_quote. Check remaining "
    "claims by the same criteria."
)


def candidates(files):
    checks = {}
    for f in files:
        if f["use"] != "target" or PurePosixPath(f["filename"]).suffix.lower() not in {
            ".txt", ".md", ".markdown", ".html", ".htm", ".rst", ".adoc", ""}:
            continue
        body = f["text"]
        visible = HIDDEN.sub(lambda m: " " * len(m[0]), body)
        for kind, pattern in (("date", TIMING), ("intent", ATTRIBUTION), ("occurrence_date", DAY)):
            seen = set()
            for match in pattern.finditer(visible):
                # Literal, version-bound excerpts; the reader also sees the complete target.
                left = max(0, match.start()-110)
                left += max((visible[left:match.start()].rfind(c) for c in ".!?\n"), default=-1) + 1
                right = re.search(r"[.!?](?:\s|$)|\n", visible[match.end():match.end()+130])
                end = match.end() + (right.end() if right else 130)
                excerpt = body[left:end].strip()
                if kind == "occurrence_date" and not OCCURRENCE.search(visible[left:end]):
                    continue
                if excerpt in seen:
                    continue
                seen.add(excerpt)
                checks[f"c{len(checks)+1}"] = {"file":f["filename"], "kind":kind, "expression":match[0],
                                                 "excerpt":excerpt}
                if len(seen) >= (2 if kind == "occurrence_date" else 4):
                    break
    return checks


def extend_schema(schema, checks):
    row = {"type":"object", "additionalProperties":False,
           "properties":{"assessment":{"enum":["supported","contradicted","unverified","other_use"]},
                         "basis":{"type":"string"}, "quote":{"type":"string","maxLength":800},
                         "reason":{"type":"string","minLength":1,"maxLength":700},
                         "frame_quote":{"type":"string","maxLength":300}},
           "required":["assessment","reason"]}
    branch = next(option for option in schema["oneOf"] if option["title"] == "Review")
    branch["properties"]["claim_checks"] = {"type":"object","propertyNames":{"enum":list(checks)},
                                            "additionalProperties":row}


def _dates(quote):
    found = set()
    for value in DAY.findall(quote):
        for fmt in ("%Y-%m-%d", "%B %d %Y", "%d %B %Y", "%b %d %Y", "%d %b %Y"):
            try:
                found.add(datetime.strptime(value.replace(",", ""), fmt).date())
                break
            except ValueError:
                continue
    return found


def assess(case, result, sources, requester_ids, *, as_of):
    if not isinstance(result, dict) or not (reason := str(result.get("reason") or "").strip()):
        raise ValueError("Return an assessment and concrete reason for this file's claim check: " + case["excerpt"])
    verdict = result.get("assessment")
    if verdict in {"contradicted", "unverified"}:
        return reason
    if verdict == "other_use":
        return ""
    quote = result.get("quote")
    basis = result.get("basis")
    if (verdict != "supported" or not isinstance(quote, str) or not quote.strip()
            or quote not in sources.get(basis, "")):
        raise ValueError("To support this claim, cite an exact passage from an identified basis: " + case["excerpt"])
    if case["kind"] == "intent":
        if basis not in requester_ids:
            raise ValueError("Use the requester's own words to verify their intent: " + case["excerpt"])
        if PERMISSION.search(case["excerpt"]) and CONDITIONAL.search(quote) and not ASSENT.search(quote):
            return (f'The requester describes a conditional response: “{quote}”. Report that action and its '
                    'trigger, or identify the recommendation as the team’s. This passage does not establish assent.')
        if (len(list(ASSENT.finditer(quote))) == 1 and NEGATED.search(quote) and ASSENT.search(case["excerpt"])
                and not NEGATED.search(case["excerpt"]) and
                re.search(r"(?:\bnot|\bnever|n['’]t)\s+(?:yet\s+)?"+ASSENT.pattern, quote, re.I)):
            return f'The requester wrote “{quote}”. Preserve the stated lack of confirmation or consent.'
    elif (EVENT.search(case["excerpt"]) and not NOTICE_DATE.search(case["excerpt"])
            and NOTICE_DATE.search(quote) and not EVENT.search(quote)):
        return (f'The cited passage “{quote}” dates the announcement or lookup. Cite the event date itself '
                'or adjust the wording to describe only the verified announcement.')
    elif case["kind"] == "occurrence_date":
        evidence_dates, claimed = _dates(quote), _dates(case["expression"])
        if len(evidence_dates) == len(claimed) == 1 and claimed != evidence_dates and OCCURRENCE.search(quote):
            return (f'The cited passage dates the occurrence to {next(iter(evidence_dates))}; the draft says '
                    f'{case["expression"]}. Correct the date or cite the exact passage for the distinct milestone.')
    elif (offset := {"yesterday":-1, "today":0, "tonight":0, "tomorrow":1}.get(case["expression"].lower())) is not None:
        frame = result.get("frame_quote")
        if (frame and re.search(r"\b(?:historical|simulate\w*|archive\w*|as of|backdat\w*|(?:19|20)\d{2})\b", frame, re.I)
                and any(frame in sources[key] for key in requester_ids)):
            return ""
        days = _dates(quote)
        if len(days) == 1 and abs((next(iter(days)) - (date.fromisoformat(as_of)+timedelta(days=offset))).days) > 1:
            return (f'The cited occurrence is dated {next(iter(days)).isoformat()}; the publication reference '
                    f'date is {as_of}. Use the supported absolute date and appropriate tense, or substantiate '
                    'a separate occurrence in the requested publication frame.')
    return ""
