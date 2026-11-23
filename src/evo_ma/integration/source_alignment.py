"""Bind consequential date and part/whole comparisons to the exact documents under review."""
import re


PERIOD = re.compile(r"\b(?:beginning|begins?|starting|starts?|effective|from|starting as of|takes? effect|"
                    r"in force|enters? into force|launche[ds])\s+(?:(?:in|on|the|as of|January|February|March|April|"
                    r"May|June|July|August|September|October|November|December|\d{1,2})[, ]+){0,4}"
                    r"(?P<date>(?:19|20)\d{2}(?:-\d{2}-\d{2}|[/–-]\d{2,4})?)\b",re.I)
RELATIVE = re.compile(r"\b(?P<when>next|last|this)\s+(?:(?:calendar|academic|fiscal|school)\s+)?year\b",re.I)
COMPOSITE = re.compile(r"\b(?P<whole>[a-z][\w-]+)\s+(?:comprises|combines|consists of|is made up of|"
                       r"includes|contains|has|is divided into)\s+(?P<qual>at least\s+|exactly\s+)?(?P<num>[2-9]|\d{2,}|two|three|four|"
                       r"five|six|seven|eight|nine|ten|multiple|several)\s+(?P<parts>[a-z][\w-]*s)\b",re.I)
UNIT = re.compile(r"\b(course|module|session|phase|workshop|project|grant|contract|facility|unit|"
                  r"installation|service|site|test|track|shipment|payment|inspection|product|exhibit|"
                  r"route|event|application|permit)\b",re.I)
PART = re.compile(r"\b(?:part of|one of|one component|first|second|third|one such|one example|"
                  r"within|among|includes?|comprises?|contains?|one part|as part)\b",re.I)
PROMPT = """Resolve each requested source_alignment comparison in addition to the per-file votes.
Read the exact target wording including its headline and identify the same event, unit and population in an opened source.
For date, compare the reader's date to the source's effective period. A dateline on a cited release alone does
not re-anchor the writer's narration. A requester-specified historical publication frame or an explicitly dated
quotation can have its own year. For unit, decide whether the wording promises the whole, only a named member,
or an equivalent description. A correct body cannot repair an inaccurate headline. Do not object to abbreviations,
accurate generic summaries, an actual single item made of parts, or a clearly identified component.
Provide relation, source_alias and source_quote supporting the judgment, and explain it. You may enter
the corresponding passage ID (p1, p2, etc.) in source_quote instead of copying its text.
For separately_anchored or different_claim, copy the exact alternative date frame or distinct subject from the
target or requester instructions into frame_quote. For other relations leave frame_quote empty. For same_unit,
quote the clause identifying that single unit as the whole. Use equivalent_whole for a faithful paraphrase that
preserves the same level, count, and coverage. A component name used as the whole is whole_as_one.
Use different_claim for a genuinely different subject or a clearly qualified projection. Use unsupported when
the more specific claim cannot be substantiated. For count, identify the same collection and counting unit;
preserve the difference between a fixed total and a lower bound. A conflicted or unsupported claim requires a precise correction."""


def _count(match):
    raw = match["num"].lower()
    names = "zero one two three four five six seven eight nine ten".split()
    if raw.isdecimal():
        return int(raw)
    return names.index(raw) if raw in names else None


def _same_units(left,right):
    return all(left[key].lower()==right[key].lower() for key in ("whole","parts"))


def _count_conflict(source,draft):
    left,right = _count(source),_count(draft)
    if left is None or right is None:
        return False
    source_min = (source["qual"] or "").strip().lower()=="at least"
    draft_min = (draft["qual"] or "").strip().lower()=="at least"
    return left<right if draft_min else source_min or left!=right


def comparisons(files,sources):
    result = {}
    if not sources:
        return result
    periods = any(PERIOD.search(body) for body in sources.values())
    collections = [match for body in sources.values() for match in COMPOSITE.finditer(body)]
    for f in files:
        if f["use"] != "target":
            continue
        lines = [line.strip() for line in f["text"].splitlines() if line.strip()]
        # The source and complete drafts remain available. Select a bounded, literal
        # example of each distinct reader-facing year expression from this version.
        if periods:
            seen = set()
            for sentence in re.split(r"(?<=[.!?])\s+|\n+", f["text"]):
                for found in RELATIVE.finditer(sentence):
                    key = found.group().lower()
                    if key not in seen and len(seen) < 4:
                        seen.add(key)
                        start = max(0,found.start()-95)
                        excerpt = sentence[start:found.end()+75].strip()
                        result[f"c{len(result)+1}"] = {"kind":"date","target":f["alias"],
                            "excerpt":excerpt,"expression":found.group()}
        if collections and lines:
            title = lines[0]
            if (title.startswith("#") or len(title) <= 160) and (unit := UNIT.search(title)):
                result[f"c{len(result)+1}"] = {"kind":"unit","target":f["alias"],
                    "excerpt":title[:280],"expression":unit.group()}
            seen_counts = set()
            for count in COMPOSITE.finditer(f["text"]):
                if (count.group() not in seen_counts and len(seen_counts)<3
                        and any(_same_units(src,count) and _count_conflict(src,count) for src in collections)):
                    seen_counts.add(count.group())
                    result[f"c{len(result)+1}"] = {"kind":"count","target":f["alias"],
                        "excerpt":count.group(),"expression":count["num"]+" "+count["parts"]}
    return result


def extend_schema(schema, cases, sources):
    props = {}
    for label,case in cases.items():
        options = (["same_event","separately_anchored","different_claim","unsupported"] if case["kind"]=="date"
                   else ["same_total","different_claim","unsupported"] if case["kind"]=="count"
                   else ["same_unit","equivalent_whole","one_member","whole_as_one","different_claim","unsupported"])
        fields = {"relation":{"enum":options}, "source_alias":{"enum":list(sources)},
                  "source_quote":{"type":"string","minLength":2,"maxLength":500},
                  "frame_quote":{"type":"string","maxLength":320},
                  "reason":{"type":"string","minLength":1,"maxLength":350}}
        props[label] = {"type":"object","properties":fields,"required":list(fields),"additionalProperties":False}
    return {**schema,"properties":{**schema["properties"],"source_alignment":{"type":"object","properties":props,
            "required":list(props),"additionalProperties":False}},"required":[*schema["required"],"source_alignment"]}


def passages(sources):
    result, seen = {}, set()
    # Prefer the exact fetched page when a commissioned, opened brief quotes the same clause.
    for alias,source in sorted(sources.items(),key=lambda item:not item[0].startswith("fetch")):
        for regex in (COMPOSITE,PERIOD):
            for match in regex.finditer(source):
                signature = (regex.pattern,match[0].lower())
                if signature in seen:
                    continue
                seen.add(signature)
                end = match.end()+(350 if regex is COMPOSITE else 140)
                text = source[match.start():end].strip()[:495]
                result[f"p{len(result)+1}"] = {"source_alias":alias,"quote":text}
                if len(result)==12:
                    return result
    return result


def verify(checks, cases, sources, votes, as_of, targets, instructions):
    if not isinstance(checks,dict) or set(checks) != set(cases):
        raise ValueError("Provide one source_alignment comparison for every listed c-alias.")
    corrections = {}
    for label,case in cases.items():
        row = checks[label]
        if (not isinstance(row,dict) or set(row) != {"relation","source_alias","source_quote","frame_quote","reason"}
                or not all(isinstance(value,str) for value in row.values())):
            raise ValueError(f"{label} needs relation, source_alias, source_quote, frame_quote and reason.")
        quote = row["source_quote"]
        body = sources.get(row["source_alias"], "")
        if (not isinstance(quote,str) or not 8 <= len(quote.strip()) <= 500 or quote not in body
                or not isinstance(row["reason"],str) or not row["reason"].strip()):
            raise ValueError(f"{label}: supply an exact excerpt from the selected supporting file and explain the comparison.")
        relation = row["relation"]
        if relation in {"separately_anchored","different_claim"}:
            frame = row["frame_quote"]
            if (not isinstance(frame,str) or len(frame.strip()) < 8 or
                    not any(frame in text for text in [targets[case["target"]], *instructions])):
                raise ValueError(f"{label}: copy the target's distinct subject or the explicitly applicable alternative time frame.")
            if relation=="separately_anchored" and not re.search(r"\b(?:19|20)\d{2}\b",frame):
                raise ValueError(f"{label}: show the actual year of the alternative editorial or quoted frame.")
        fix = None
        if case["kind"]=="date":
            if relation in {"same_event","separately_anchored"}:
                period = PERIOD.search(quote)
                if not period:
                    raise ValueError(f"{label}: quote the effective period for the same event, including its start wording.")
                anchor = as_of if relation=="same_event" else re.search(r"\b(?:19|20)\d{2}\b",frame)[0]
                offset = {"next":1,"this":0,"last":-1}[RELATIVE.search(case["expression"])["when"].lower()]
                # A fiscal or academic year's label may use a different boundary.
                qualified = bool(re.search(r"academic|fiscal|school",case["expression"],re.I))
                distance = abs(int(period["date"][:4]) - (int(anchor[:4])+offset))
                if distance > (1 if qualified else 0):
                    fix = f"Replace “{case['expression']}” with the source’s fixed start, “{period['date']}” (date frame {anchor})."
            elif relation not in {"separately_anchored","different_claim","unsupported"}:
                raise ValueError(f"{label}: use a date relation.")
        elif case["kind"]=="count":
            if relation=="same_total":
                draft = COMPOSITE.search(case["excerpt"])
                source = next((m for m in COMPOSITE.finditer(quote) if _same_units(m,draft)),None)
                if not source:
                    raise ValueError(f"{label}: quote the total for the same object and counting unit.")
                if _count_conflict(source,draft):
                    fix = f"Correct “{draft.group()}” to match the supported count: “{source.group()}”."
            elif relation not in {"different_claim","unsupported"}:
                raise ValueError(f"{label}: use a count relation.")
        else:
            unit = re.escape(case["expression"])
            structure = COMPOSITE.search(quote)
            if (relation in {"same_unit","equivalent_whole"} and structure
                    and structure["whole"].lower()!=unit.lower() and not PART.search(case["excerpt"])
                    and (structure["parts"].lower()==unit.lower()+"s" or
                         re.search(r"\b(?:first|second|third|other|one)\b[^.;\n]{0,130}\b"+unit+r"s\b",
                                   quote[structure.end():],re.I))):
                relation = "whole_as_one"
            if relation=="same_unit" and not re.search(r"\b"+unit+r"\b",quote,re.I):
                raise ValueError(f"{label}: quote evidence for that singular unit as the whole, or use whole_as_one or unsupported.")
            if relation=="one_member" and not PART.search(case["excerpt"]) and not re.search(r"\b"+unit+r"\b",quote,re.I):
                raise ValueError(f"{label}: quote the named member referred to in the headline, or correct its scope.")
            if relation=="whole_as_one":
                match = structure
                if not match:
                    raise ValueError(f"{label}: quote the source's composition statement.")
                beginning = max(quote.rfind(mark,0,match.start()) for mark in ".!?\n")+1
                subject = quote[max(beginning,match.start()-65):match.end()].strip()
                fix = f"Describe the complete {match['whole']} in the headline and related wording. The source says “{subject}”."
            elif relation not in {"same_unit","equivalent_whole","one_member","different_claim","unsupported"}:
                raise ValueError(f"{label}: use a unit relation.")
        if relation=="unsupported":
            fix = f"Remove or qualify “{case['expression']}”. {row['reason'][:250]}"
        if fix:
            corrections.setdefault(case["target"],[]).append((case["excerpt"],fix))
    for alias, findings in corrections.items():
        previous = votes[alias]
        details = [fix for _,fix in findings]
        if previous["verdict"]=="changes_requested":
            details.append(previous["reason"])
        votes[alias] = {"verdict":"changes_requested","excerpt":findings[0][0],"reason":" ".join(details)[:600]}


_STOP = set("the and with for then from this that they which theirs these those into will would should required "
            "require begins starting effective year next after toward before around every such must says said students".split())


def _terms(text):
    return {w.rstrip("s") for w in re.findall(r"[a-z][a-z-]+",text.casefold()) if len(w)>2 and w not in _STOP}


def _verified_comparison(case, sources, target, as_of):
    """Resolve only a directly linked, unambiguous contradiction when the model did not establish a relation."""
    claim = case["excerpt"]
    if (case["kind"]=="unit" and not PART.search(claim) and
            re.search(r"\b(?:all|every|mandatory|mandates?|requires?|required|one|single|sole|must|only|[\w-]+-credit)\b",claim,re.I)):
        unit = re.escape(case["expression"])
        for body in sources.values():
            for match in COMPOSITE.finditer(body):
                context = body[max(0,match.start()-420):match.end()+550]
                if (match["whole"].lower()==unit.lower() or
                        len(_terms(target[:800]) & _terms(context))<3):
                    continue
                member = (match["parts"].lower()==unit.lower()+"s" or
                          re.search(r"\b(?:first|second|third|one)\b[^.!?\n]{0,140}\b"+unit+r"s\b",
                                    body[match.end():match.end()+540],re.I))
                if member and re.search(r"\b"+re.escape(match["whole"])+r"\b",target[:1100],re.I):
                    return (f"Change the headline’s “{case['expression']}” to the whole {match['whole']}, "
                            f"and align repeated wording. The source says “{match.group()}”; "
                            f"{case['expression']}s are components of that offering.")
    if case["kind"]=="count":
        count = COMPOSITE.search(claim)
        supports = [m for body in sources.values() for m in COMPOSITE.finditer(body)
                    if _same_units(m,count) and _count(m) is not None]
        distinct = {(_count(m), (m["qual"] or "").lower().strip()) for m in supports}
        if len(distinct)==1 and _count_conflict(supports[0],count):
            return f"Correct “{count.group()}” to match the supplied count: “{supports[0].group()}”."
    quoted = any(case["expression"].lower() in m[0].lower() for m in re.finditer(r'“[^”]+”|"[^"]+"|‘[^’]+’',claim))
    if case["kind"]=="date" and not quoted and not re.search(r"\b(?:may|could|if|might)\b",claim,re.I):
        # A later occurrence of an ongoing policy is compatible with an earlier start.
        # Require explicit onset in the target claim, a unique effective year, and
        # a corroborating fixed-period statement about the same subject in this draft.
        if not re.search(r"\b(?:from|begin(?:s|ning)?|start(?:s|ing)?|effective)\s+"
                         +re.escape(case["expression"])+r"\b",claim,re.I):
            return None
        evidence = {}
        for body in sources.values():
            for match in PERIOD.finditer(body):
                span = body[match.start():match.end()+220]
                if (len(_terms(span)&_terms(target[:1200]))>=3 and
                        re.search(r"\b"+re.escape(match["date"])+r"\b",target[:1250])):
                    evidence[match["date"]] = span
        if len(evidence)==1:
            period = next(iter(evidence))
            offset = {"this":0,"next":1,"last":-1}[RELATIVE.search(case["expression"])["when"].lower()]
            if int(period[:4]) != int(as_of[:4])+offset and not re.search("academic|fiscal|school",case["expression"],re.I):
                return (f"Use the fixed start “{period}” for this requirement instead of “{case['expression']}”. "
                        f"The source and the draft identify that start; the review date is {as_of}.")
    return None


def finish_comparisons(checks, cases, sources, votes, as_of, targets, instructions, *, final_attempt, excerpts=None):
    """An unsupported assessment of one clause must not erase a separately verified return on another."""
    unresolved = {}
    for key,case in cases.items():
        alias = case["target"]
        try:
            comparison = checks.get(key) if isinstance(checks,dict) else None
            if isinstance(comparison,dict) and isinstance(comparison.get("source_quote"),str):
                cited = (excerpts or {}).get(comparison["source_quote"])
                if cited and comparison.get("source_alias")==cited["source_alias"]:
                    comparison = {**comparison,"source_quote":cited["quote"]}
            verify({key:comparison},{key:case},sources,votes,as_of,
                   targets,instructions)
            if votes[alias]["verdict"]=="pass" and comparison["relation"] in {"same_event","same_unit","equivalent_whole"}:
                fix = _verified_comparison(case,sources,targets[alias],as_of)
                if fix:
                    votes[alias] = {"verdict":"changes_requested","excerpt":case["excerpt"],"reason":fix[:600]}
        except ValueError as error:
            fix = _verified_comparison(case,sources,targets[alias],as_of)
            if fix:
                previous = votes[alias]
                details = fix + (" "+previous["reason"] if previous["verdict"]=="changes_requested" else "")
                votes[alias] = {"verdict":"changes_requested","excerpt":case["excerpt"],"reason":details[:600]}
            else:
                unresolved.setdefault(alias,[]).append((case,str(error)))
    for alias, problems in unresolved.items():
        if votes[alias]["verdict"]=="changes_requested":
            continue
        case,error = problems[0]
        if not final_attempt:
            raise ValueError(error)
        votes[alias] = {"verdict":"unread","excerpt":case["excerpt"],
            "reason":f"Reviewer follow-up required for “{case['expression']}”. {error} "
                     "The supplied comparison did not establish whether this clause is correct."}
