"""Ground reader-facing time references and statements attributed to the requester."""
from datetime import date, datetime, timedelta
from heapq import nlargest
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
LINK = re.compile(r"https?://[^\s<>|]+", re.I)
CREDIT_SEPARATOR = re.compile(r"[\s)\]*.,|:—–(\-]*")
CREDIT_LINK_LABEL = re.compile(r"(?:open access|(?:full )?(?:text|article)|doi|url|link)\s*:\s*", re.I)
LOOKUP_DATE = re.compile(r"\b(?:accessed|fetched|retrieved|opened|(?:search )?(?:titles|listings|results) (?:seen )?on)\s*[:*( -]*$", re.I)
# A publication date in a source credit must be adjacent to its URL. The prefix
# ends with a source type or a quoted title, never with an event verb.
CREDIT = re.compile(r'\b(?:source|publication|published|posted|(?:press|news) release|article|'
                    r'bulletin|notice|report|paper|statement)\b(?:\s*[:—,-]?\s*["“][^"”\n]{1,240}["”])?'
                    r'[\s,:(*—-]*$', re.I)
EVENT = re.compile(r"\b(?:join|joined|host(?:s|ed)?|held|took place|land(?:s|ed)?|arriv(?:es|ed)|"
                   r"launch(?:es|ed)?|open(?:s|ed)?|clos(?:es|ed)|began|ended|deployed)\b", re.I)
PERMISSION = re.compile(r"\b(?:willing|agree(?:d)?|consent(?:ed)?|authori[zs]e[ds]?|"
                        r"(?:can|could|would|will) (?:accept|tolerate|allow|approve))\b", re.I)
CONDITIONAL = re.compile(r"\b(?:if|when|after|before|upon|unless|once|in (?:case|the event)|at that point)\b", re.I)
ASSENT = re.compile(r"\b(?:accept\w*|tolerat\w*|allow\w*|approv\w*|agree\w*|"
                    r"consent\w*|confirm\w*|authori[zs]\w*|willing|comfortable|fine with|okay with|ok with)\b", re.I)
NEGATED = re.compile(r"\b(?:not|never|no|\w+n['’]t)\b", re.I)
SOURCE_LIST = re.compile(r"\b(?:citing|sources? include|sources?\s*:|according to|"
                         r"told|(?:reported|published|quoted) (?:by|in))\s*", re.I)
SOURCE_NAME_PREFIX = re.compile(r"(?:[A-Z][\w’'&-]*|and|or|of|the|&|,|\s)+")
DIRECT_QUOTE = re.compile(r'"[^"\n]*"|“[^”\n]*”|‘[^’\n]*’')
NAMED_SPEAKER = re.compile(r"\b((?:[A-Z][\w’'-]+\s+){1,3}[A-Z][\w’'-]+)\s+"
                           r"(?:told|said|stated|wrote|recalled|declared|announced)\b")
SOURCE_NOUN = re.compile(r"\b(?:release|notice|bulletin|memo|letter|message|article|announcement|"
                         r"statement|transcript|interview|diary|dispatch|report)\b", re.I)
REPORTING = re.compile(r"\b(?:said|says|stated?|states|wrote|reads?|called?|calls|describ\w*|"
                       r"report(?:s|ed)|us(?:es|ed)|refer(?:s|red))\b", re.I)
SOURCE_DATE = re.compile(r"\b(?:dated|published|issued|posted|written|sent|recorded|released|"
                         r"(?:release|notice|bulletin|statement|letter|memo|report) of)"
                         r"\s*(?:on\s+|:\s*)?(" + DAY.pattern + r")", re.I)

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
    "claims by the same criteria. A publication_date in a source credit dates the cited document. "
    "Verify the cited URL and its publication date together in an opened source record. Check event "
    "timing separately even when the source reports an event on the same day. In a direct quotation, "
    "anchor words such as today to the dated original statement. If its date is implicit in the target, "
    "provide a frame_quote from the same opened source documenting when it was issued. A retrieval date "
    "cannot date the speaker's words."
)


def _relative_context(text, match):
    start = text.rfind("\n",0,match.start()) + 1
    end = text.find("\n",match.end())
    line = text[start:end if end >= 0 else None]
    at = match.start() - start
    before = line[:at]
    after = line[at+len(match[0]):]
    cues = list(SOURCE_LIST.finditer(before))
    if (match[0].istitle() and re.fullmatch(r"(?:[A-Z][\w’'&-]*\s+){1,5}",before.lstrip(" >#*_"))
            and re.match(r"\s+(?:reported|published|wrote|quoted)\b",after,re.I)):
        return "source_name", {}
    if match[0].istitle() and cues:
        names = before[cues[-1].end():]
        # The date word must complete a multiword name inside the attribution list.
        # A later sentence or a lower-case reporting/event verb ends that list.
        if (SOURCE_NAME_PREFIX.fullmatch(names) and re.search(r"\b[A-Z][\w’'&-]*\s+$",names)
                and re.match(r"(?:\s*(?:[,;):.*]|$)|\s+(?:and|or)\b)",after)):
            return "source_name", {}
    for quote in DIRECT_QUOTE.finditer(line):
        if not quote.start() < at < quote.end():
            continue
        prefix = re.split(r"[.!?](?:\s|$)|;",line[:quote.start()])[-1]
        if person := _speech_details(line, quote):
            return "source_relative", person
        if SOURCE_NOUN.search(prefix) and REPORTING.search(prefix):
            dates = SOURCE_DATE.findall(prefix)
            return "source_relative", {"source_date":dates[-1]} if dates else {}
    return "date", {}


def _speech_details(line, quote):
    parts = re.split(r"[.!?](?:\s|$)|;",line[:quote.start()])
    prefix = parts[-1]
    speaker = NAMED_SPEAKER.search(prefix)
    if not speaker or not re.fullmatch(r"(?:\s+(?:to\s+)?(?:[A-Z][\w’'&-]*(?:\s+[A-Z][\w’'&-]*){0,5}"
                                      r"|the (?:audience|press)|reporters))?\s*[:,]?\s*",prefix[speaker.end():]):
        return {}
    # Only the date of this speech clause, or its explicit reference to the immediately
    # preceding sentence, can date an utterance. Unrelated dates elsewhere cannot.
    tied = re.findall(r"\bon\s+(" + DAY.pattern + r")",prefix, re.I)
    if not tied and len(parts) > 1 and re.search(r"\b(?:on )?(?:that|the same) (?:day|date)\b",prefix,re.I):
        tied = DAY.findall(parts[-2])
    days = {d for stamp in tied for d in _dates(stamp)}
    return {"speaker":" ".join(speaker[1].split()[-2:]), "utterance":quote[0][1:-1].strip(),
            **({"source_date":next(iter(days)).isoformat()} if len(days) == 1 else {})}


def confirm_speech(checks, sources):
    for case in checks.values():
        if not case.get("speaker"):
            continue
        records = {}
        for basis,body in sources.items():
            for line in body.splitlines():
                if case["speaker"] not in line:
                    continue
                for quote in DIRECT_QUOTE.finditer(line):
                    found = _speech_details(line, quote)
                    if (found.get("speaker") != case["speaker"] or not found.get("source_date") or
                            " ".join(found["utterance"].split()) != " ".join(case["utterance"].split())):
                        continue
                    records[found["source_date"]] = {"basis":basis,"quote":quote[0],
                                                     "speaking_date":found["source_date"]}
        if len(records) == 1:
            record = next(iter(records.values()))
            if case.get("source_date",record["speaking_date"]) == record["speaking_date"]:
                case["verified_speech"] = record


def _credit_url(line, day):
    credit = CREDIT.search(line[:day.start()])
    if not credit:
        return None
    gap = CREDIT_SEPARATOR.match(line, day.end())
    label = CREDIT_LINK_LABEL.match(line, gap.end())
    link = LINK.match(line, label.end() if label else gap.end())
    if not link and credit[0].strip(" :*").lower() == "published":
        preceding = list(LINK.finditer(line[:credit.start()]))
        if preceding and not line[preceding[-1].end():credit.start()].strip(" )]*.,|:—–(-"):
            link = preceding[-1]
    return link[0].rstrip(".,;:!?)\"]*'") if link else None


def _publication_record(sources, url, claimed_date):
    if not claimed_date:
        return None
    for name, body in sources.items():
        if url not in body:
            continue
        lines = body.splitlines()
        for index,line in enumerate(lines):
            for day in DAY.finditer(line):
                if _dates(day[0]) != claimed_date:
                    continue
                if url in line and _credit_url(line, day) == url:
                    # Store the actual credit, not neighbouring facts from a table row.
                    start = CREDIT.search(line[:day.start()]).start()
                    url_start = line.index(url)
                    return name, line[min(start,url_start):max(day.end(),url_start + len(url))]
                if re.search(r"\b(?:published|publication date|date published)[\s*(,:—-]*$",
                             line[:day.start()],re.I):
                    # Bibliographies often place the DOI and publication date on adjacent lines.
                    # A blank line starts a new record; a second URL makes this pairing ambiguous.
                    near = [line]
                    for step in (-1,1):
                        for offset in (1,2):
                            pos = index + step * offset
                            if not 0 <= pos < len(lines) or not lines[pos].strip():
                                break
                            near.append(lines[pos])
                    links = {m[0].rstrip(".,;:!?)\"]*'") for part in near for m in LINK.finditer(part)}
                    if links == {url}:
                        return name, line.strip()[:800] if day.end() <= 780 else line[max(0,day.start()-100):day.end()]
    return None


def candidates(files):
    checks = {}
    for f in files:
        if f["use"] != "target" or PurePosixPath(f["filename"]).suffix.lower() not in {
            ".txt", ".md", ".markdown", ".html", ".htm", ".rst", ".adoc", ""}:
            continue
        body = f["text"]
        visible = HIDDEN.sub(lambda m: " " * len(m[0]), body)
        for kind, pattern in (("date", TIMING), ("intent", ATTRIBUTION), ("occurrence_date", DAY)):
            seen = {}
            for match in pattern.finditer(visible):
                # Literal, version-bound excerpts; the reader also sees the complete target.
                left = max(0, match.start()-110)
                left += max((visible[left:match.start()].rfind(c) for c in ".!?\n"), default=-1) + 1
                right = re.search(r"[.!?](?:\s|$)|\n", visible[match.end():match.end()+130])
                end = match.end() + (right.end() if right else 130)
                excerpt = body[left:end].strip()
                frame = kind
                url = None
                context = {}
                # Conditional instructions express an option, not a claimed user preference.
                if (kind=="intent" and match[0].lower() in {"you want","you prefer"}
                        and re.search(r"\bif\s+$",visible[max(0,match.start()-15):match.start()],re.I)):
                    continue
                if kind == "date":
                    frame,context = _relative_context(visible, match)
                    if frame == "source_name":
                        continue
                if kind == "occurrence_date":
                    line_start = visible.rfind("\n", 0, match.start()) + 1
                    line_end = visible.find("\n", match.end())
                    line = visible[line_start:line_end if line_end >= 0 else None]
                    day = DAY.match(line, match.start()-line_start)
                    url = _credit_url(line, day)
                    if url:
                        frame = "publication_date"
                        url_start = line.index(url)
                        start = min(CREDIT.search(line[:day.start()]).start(), url_start)
                        excerpt = body[line_start + start:line_start + max(url_start + len(url), day.end())]
                    elif LOOKUP_DATE.search(line[:day.start()]):
                        frame = "lookup_date"
                    elif not OCCURRENCE.search(visible[left:end]):
                        continue
                selected = seen.setdefault(frame, set())
                if excerpt in selected or len(selected) >= (2 if kind == "occurrence_date" else 4):
                    continue
                selected.add(excerpt)
                checks[f"c{len(checks)+1}"] = {"file":f["filename"], "kind":frame, "expression":match[0],
                                                 "excerpt":excerpt, **({"url":url} if url else {}), **context}
    return checks


_IGNORED_WORDS = {"this","that","with","from","have","were","their","been","after","before",
                  "said","will","your","they","them","would","there","into","also"}


def evidence_options(checks, sources, requester_ids):
    """Offer short, indexed verbatim extracts. Ranking never determines a verdict."""
    options = {}
    lines = [(basis,part.strip()) for basis,body in sources.items() for line in body.splitlines()
             for start in range(0,len(line),450) if (part := line[start:start+480]).strip()]
    for key, case in checks.items():
        words = set(re.findall(r"[a-z]{4,}",case["excerpt"].lower())) - _IGNORED_WORDS
        ranks = []
        for i, (basis, line) in enumerate(lines):
            if case["kind"] == "intent" and basis not in requester_ids:
                continue
            overlap = len(words.intersection(re.findall(r"[a-z]{4,}",line.lower())))
            days = set(d.lower() for d in DAY.findall(line))
            day = case["expression"].lower()
            if days and day in days:
                overlap += 4
            if overlap:
                ranks.append((overlap,-i,basis,line))
        chosen = nlargest(3,ranks)
        options[key] = {f"{key}.{index}":{"basis":basis,"quote":line}
                        for index,(_,_,basis,line) in enumerate(chosen,1)}
    return options


def extract_results(raw, checks):
    """Accept a case map on the review or its owning item; reject disagreements."""
    raw = raw.copy()
    top = raw.pop("claim_checks", {})
    if not isinstance(top, dict) or not top.keys() <= checks.keys():
        raise ValueError("Return the claim checks keyed by the case IDs shown in the review packet.")
    results = dict(top)
    if isinstance(raw.get("items"), list):
        items = []
        for original in raw["items"]:
            if not isinstance(original, dict) or "claim_checks" not in original:
                items.append(original)
                continue
            item = original.copy()
            nested = item.pop("claim_checks")
            if not isinstance(nested, dict):
                raise ValueError("On a review item, return a map keyed by its own claim check IDs.")
            for case_id, row in nested.items():
                if checks.get(case_id, {}).get("file") != item.get("name") or case_id not in checks:
                    raise ValueError(f"Claim check {case_id} does not belong to review item {item.get('name')}.")
                if case_id in results and results[case_id] != row:
                    raise ValueError(f"Conflicting assessments for claim check {case_id}.")
                results[case_id] = row
            items.append(item)
        raw["items"] = items
    # Each case has its own audit entry, including verified metadata filled in by assess().
    return raw, {key:dict(row) if isinstance(row, dict) else row for key, row in results.items()}


def extend_schema(schema, checks):
    row = {"type":"object", "additionalProperties":False,
           "properties":{"assessment":{"enum":["supported","contradicted","unverified","other_use"]},
                         "basis":{"type":"string"}, "quote":{"type":"string","maxLength":800},
                         "evidence_option":{"type":"string"},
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


def _punctuation_equivalent(source, quote):
    # Keep words, case, negation, numbers and ordering exact. Only typographical
    # quotation marks and whitespace differ; save the original source slice.
    groups = {"'":"['‘’]", "‘":"['‘’]", "’":"['‘’]", '"':'["“”]', "“":'["“”]', "”":'["“”]'}
    parts = re.findall(r"\s+|[^\s]",quote.strip())
    pattern = "".join(r"\s+" if p.isspace() else groups.get(p,re.escape(p)) for p in parts)
    match = re.search(pattern,source) if pattern else None
    return match[0] if match else None


def assess(case, result, sources, requester_ids, *, as_of):
    if not isinstance(result, dict) or not (reason := str(result.get("reason") or "").strip()):
        raise ValueError("Return an assessment and concrete reason for this file's claim check: " + case["excerpt"])
    verdict = result.get("assessment")
    if verdict in {"contradicted", "unverified"}:
        return reason
    if case.get("speaker") and verdict in {"supported","other_use"}:
        record = case.get("verified_speech")
        if not record:
            return ("Verify the named speaker's exact quotation and date of speaking against an opened "
                    "record. Correct the attribution, date, or words if they differ.")
        result.update(assessment="supported",basis=record["basis"],quote=record["quote"],
                      reason=f'The opened record confirms the same speaker and quotation on {record["speaking_date"]}.')
        return ""
    if case["kind"] == "publication_date" and verdict in {"other_use", "supported"}:
        record = _publication_record(sources, case["url"], _dates(case["expression"]))
        if record:
            result.update(assessment="supported", basis=record[0], quote=record[1],
                          reason="The opened source credit identifies this URL and publication date.")
            return ""
        return (f'Confirm the cited document’s publication date ({case["expression"]}) for {case["url"]} '
                'in a source record, correct the date, or omit the unverified publication date in this credit.')
    if verdict == "other_use":
        return ""
    quote = result.get("quote")
    basis = result.get("basis")
    if (verdict == "supported" and isinstance(basis,str) and basis in sources
            and isinstance(quote,str) and 0 < len(quote.strip()) <= 800 and quote not in sources[basis]):
        if literal := _punctuation_equivalent(sources[basis], quote):
            result["quote"] = quote = literal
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
    elif case["kind"] == "lookup_date":
        if _dates(case["expression"]).isdisjoint(_dates(quote)):
            return (f'The cited passage does not establish the stated lookup date {case["expression"]}. '
                    'Use a dated search or retrieval record, correct that date or omit it; keep the scope of what was verified.')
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
        if case["kind"] == "source_relative":
            anchor = _dates(case.get("source_date", ""))
            if not anchor and isinstance(frame,str) and frame in sources[basis]:
                anchor = {d for stamp in SOURCE_DATE.findall(frame) for d in _dates(stamp)}
            if len(anchor) != 1:
                return ("Identify the date of the quoted source using a dated issue or publication record, "
                        "or replace the relative wording with a verified absolute occurrence date.")
            reference = next(iter(anchor))
            if (any(term[0].lower() == case["expression"].lower() for term in TIMING.finditer(quote))
                    and reference in {d for stamp in SOURCE_DATE.findall(quote) for d in _dates(stamp)}
                    and _dates(quote) <= {reference, reference + timedelta(days=offset)}):
                return ""
        elif (frame and re.search(r"\b(?:historical|simulate\w*|archive\w*|as of|backdat\w*|(?:19|20)\d{2})\b", frame, re.I)
                and any(frame in sources[key] for key in requester_ids)):
            return ""
        else:
            reference = date.fromisoformat(as_of)
        days = _dates(quote)
        if len(days) == 1 and next(iter(days)) != reference + timedelta(days=offset):
            return (f'The cited occurrence is dated {next(iter(days)).isoformat()}; the publication reference '
                    f'date is {reference.isoformat()}. Use the supported absolute date and appropriate tense, or substantiate '
                    'a separate occurrence in the requested publication frame.')
    return ""
