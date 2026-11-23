"""Localize independent readers' evidence checks to the current version of each excerpt."""
import re
from html import unescape


_CHANNEL = re.compile(r"\b(?:headlines?|social[- ](?:media|posts?|copy)|newsletter(?:s| blurbs?)?|"
                      r"captions?|push notifications?|press releases?|executive summar(?:y|ies)|"
                      r"(?:across|different|separate|multiple|publishing|publication|distribution) channels|"
                      r"cross[- ]channel|multi[- ]channel)\b", re.I)
_LABEL = re.compile(r"\b(?:headline|web(?:site)?[- ](?:article|story|report|copy)|"
                    r"social(?:[- ]media)?(?:[- ](?:post|copy|caption|blurb|excerpt|brief))?|"
                    r"newsletter(?:[- ](?:blurb|copy|summary|excerpt|brief))?|caption|push notification|"
                    r"executive summary|press release|short post)\b", re.I)
_LOCAL = re.compile(r"\b(?:according to|reports?|reported|reportedly|says?|said|estimates?|estimated|"
                    r"preliminary|unconfirmed|unverified|not (?:yet |independently )?(?:verified|confirmed)|unsubstantiated|may|might|provisional|projects?|"
                    r"projection|projected|assum(?:e[ds]?|ption)|unknown|could not (?:be )?(?:confirm|verify)|"
                    r"cannot (?:be )?(?:confirm|verify)|no verified)\b", re.I)
_NUMBER = re.compile(r"(?<![\w.])\d+(?:,\d{3})*(?:\.\d+)?%?(?!\w)")
_UNCERTAIN = re.compile(r"\b(?:unverified|unconfirmed|not (?:yet |independently )?(?:verified|confirmed)|"
                        r"could not (?:be )?(?:confirm|verify)|requires? verification)\b", re.I)


def separate_channels(instructions):
    return bool(_CHANNEL.search(instructions))


def requests_editions(goal, updates):
    # Only an explicit distribution requirement needs a multi-edition plan. A
    # technical comparison across channels, or an audience choice, is a single product.
    distribute = (r"\bfor (?:publication|distribution|circulation|release)\b|"
                  r"(?:^\s*|\b(?:please|and|must|should|to|then) +)(?:publish|distribute|circulate|adapt|release)\b")
    plural = r"\b(?:across\s+(?:(?:different|multiple|several|various)\s+)?channels|(?:different|multiple|several|various)\s+(?:channels|editions)|multi[- ]?channel)\b"
    # A later instruction may change the original scope. Let the planner interpret
    # a narrowed/superseded scope against the actual requester text it also receives.
    if re.search(r"\b(?:only|instead|no longer|drop|omit|cancel|skip|single)\b.{0,55}\b(?:channel|edition|version|article|post|newsletter|publication|format|draft)|\b(?:channel|edition|version|article|post|newsletter|publication|format|draft)\b.{0,30}\b(?:only|instead)\b",updates,re.I):
        return False
    optional = r"\b(?:optional(?:ly)?|for example|such as|might|could|may|can|if (?:desired|useful|appropriate)|do not|don't|no need to)\b"
    return any(re.search(distribute,part,re.I) and re.search(plural,part,re.I) and not re.search(optional,part,re.I)
               for part in re.split(r"[.!?;\n]", goal+"\n"+updates))


def missing_editions(text, uses):
    """Check the author's own commissioned bundle labels against the opened version."""
    if not uses:
        return []
    visible = re.sub(r"<(script|style|head)\b[^>]*>[\s\S]*?</\1\s*>","",text,flags=re.I)
    visible = re.sub(r"</?(?:h[1-6]|p|div|section|article|br)\b[^>]*>","\n",visible,flags=re.I)
    lines = [re.sub(r"\s+"," ",unescape(re.sub(r"<[^>]+>","",line))).strip(" \t#*_=")
             for line in visible.splitlines()]
    labels = {u.section.strip().casefold():u for u in uses if u.section.strip()}
    content = set()
    current = None
    for line in lines:
        if not line:
            continue
        heading, separator, remainder = line.partition(":")
        key = heading.strip(" *_").casefold()
        if key in labels:
            current = key
            if separator and remainder.strip(" *_"):
                content.add(key)
        elif current and re.search(r"\w",line):
            content.add(current)
    return [u for label,u in labels.items() if label not in content]


def _section_label(line):
    clean = re.sub(r"^#{1,6}\s+", "", line.strip()).lstrip("*_").strip()
    clean = re.sub(r"^(?:(?:short[- ]form|campus|weekly|daily|public|primary|main)\s+)+","",clean,flags=re.I)
    label = _LABEL.match(clean)
    if not label:
        return None
    rest = re.sub(r"^\s*\([^)]*\)","",clean[label.end():]).strip("*_ ")
    if rest and rest[0] not in ":：":
        return None
    return label[0].lower(), rest.lstrip(":：*_ ").strip()


def _formatted_title(line):
    heading = re.match(r"^#{1,6}\s+(.+?)\s*#*\s*$",line)
    emphasis = re.match(r"^(\*{1,3}|_{1,3})(.+?)\1(?:\s*[^\w]*)$",line)
    return heading[1] if heading else emphasis[2] if emphasis else ""


def _prose_units(text, commissioned):
    lines = text.splitlines()
    sections = {i:label for i,line in enumerate(lines) if (label := _section_label(line))}
    first = next((line.strip() for line in lines if line.strip()), "")
    collected = []
    if commissioned or sections:
        if first.startswith("# ") and not _section_label(first):
            collected.append(("headline", first[2:].strip()))
        elif not sections and not first.startswith(("#","<")) and len(first)>=8:
            collected.append(("standalone copy",first))
    for i,(label,inline) in sections.items():
        body = []
        # Explicit channel labels define independent reading surfaces. Only a new
        # peer, a divider, or a labelled editorial note closes their content.
        level = len(lines[i])-len(lines[i].lstrip("#"))
        for j in range(i+1,len(lines)):
            line = lines[j].strip()
            if (j in sections or re.fullmatch(r"(?:-{3,}|\*{3,}|_{3,})",line)
                    or re.match(r"^\*\*(?:note on channels|editorial note|verification note)\b",line,re.I)):
                break
            if level and re.match(r"^#{1,"+str(level)+r"}\s+",line):
                break
            body.append(line.removeprefix(">").strip())
        while body and not body[0]:
            body.pop(0)
        # An internal pointer to the preceding main article is a navigation label.
        if re.match(r"(?:the |see (?:the )?)?(?:full |complete )?(?:report|article|story) above\b",inline,re.I):
            continue
        title = _formatted_title(body[0]) if body else ""
        if title:
            body.pop(0)
            collected.append((label+" headline",title))
        if inline:
            if body and any(body) and (not title or level):
                collected.append((label+" headline",inline))
            else:
                body.insert(0,inline)
        copy = "\n".join(body).strip()
        if copy:
            collected.append((label,copy))
        elif not title:
            # Keep the actual heading as the anchor for a missing channel.
            collected.append((label,lines[i].strip(),"missing_copy"))
    return collected


def identify(files, instructions):
    units = {}
    for file in files:
        if file["use"] != "target":
            continue
        text = file["text"]
        commissioned = separate_channels(instructions+" "+file["filename"].replace("_"," "))
        if file["filename"].lower().endswith((".htm",".html")):
            selections = [("caption",m[1]) for m in re.finditer(r"<figcaption\b[^>]*>([\s\S]*?)</figcaption>",text,re.I)]
            for section in re.finditer(r"<h([2-6])\b[^>]*>([^<>]{1,100})</h\1\s*>\s*"
                                       r"(?:<p\b[^>]*>|<blockquote\b[^>]*>)([\s\S]*?)</(?:p|blockquote)\s*>", text,re.I):
                if name := _LABEL.search(section[2]):
                    selections.append((name[0].lower(),section[3]))
            if selections or commissioned:
                heading = re.search(r"<h1\b[^>]*>([\s\S]*?)</h1>",text,re.I)
                if heading:
                    selections.insert(0,("headline",heading[1]))
        else:
            selections = _prose_units(text,commissioned)
            if (name := _LABEL.search(file["filename"].replace("-"," ").replace("_"," "))) and not any(
                    item[0]==name[0].lower() for item in selections):
                selections.append((name[0].lower(),text))
        for item in dict.fromkeys(selections):
            kind, body = item[:2]
            if not body.strip():
                continue
            units[f"u{len(units)+1}"] = {"target":file["alias"],"unit":kind,"text":body.strip()}
            if len(item)>2:
                units[f"u{len(units)}"]["missing_copy"] = True
    return units


def affected(units, files, instruction):
    """For scoped amendments examine explicitly named units plus actual changes to their copy."""
    baselines = {}
    for file in files:
        if file["use"] == "previous version for comparison":
            old = identify([{**file, "use":"target"}], "Check the headline and independent copy")
            baselines.setdefault(file["filename"], []).append([(u["unit"], u["text"]) for u in old.values()])
    filenames = {f["alias"]:f["filename"] for f in files}
    selected = {}
    for key,unit in units.items():
        name = filenames[unit["target"]]
        originals = baselines.get(name, [])
        before = originals[0] if len(originals) == 1 else []
        body, kind = unit["text"], unit["unit"]
        named = kind in instruction.casefold().replace(name.casefold(), "")
        if (kind, body) in before and not named:
            continue
        if before or named or name in instruction or len(originals) > 1:
            selected[key] = unit
            # For an isolated appended paragraph the old body is still available in
            # the full-file comparison. It need not be re-cited to verify the addition.
            prior_bodies = [text for label, text in before if label == kind]
            if len(prior_bodies) == 1 and "headline" not in kind and body.startswith(prior_bodies[0] + "\n\n"):
                selected[key] = {**unit, "text":body[len(prior_bodies[0]):].strip(),
                                 "scope":"appended passage; the preceding text matches the comparison version"}
    return selected


PROMPT = """Review each standalone_units item as if its reader saw only that text. Return a
unit_checks ARRAY for every u-key, one short row per distinct consequential assertion. Bundle claims only when the same evidence covers all of them. Use separate rows for distinct sources. For claims, compare the actor/population, quantity, units,
timing and certainty to the inspected sources. Hosting a collaboration is not sole authorship.
Choose supported only with a literal excerpt of the opened evidence for that same assertion;
use its alias, or requester for an explicit fact in requester instructions. A URL, a draft
repeating itself or another channel's caveat is not evidence. Choose qualified if the unit
itself accurately attributes and limits the claim; quote its local qualifier. Pure labels and
non-factual editorial questions and directions to the reader use no_claim. For example, asking
readers to consult a manual makes no assertion that anyone consulted it. A reason for that
instruction, a promised outcome or a claim embedded in it still needs its own finding. A
request to print specified words establishes the wording, not the truth of facts in it.
Choose revise for a material contradiction,
overstatement, or unsupported assertion a reader could act on. Quote the exact defective wording;
give a specific correction and what must be true on rereading. Check every consequential figure,
especially any the underlying brief or draft calls unconfirmed. For revise, qualified or no_claim,
source and evidence may be empty. Optional polish is advisory. Do not demand independent
corroboration if the wording accurately reports what an identified source establishes."""


def extend(schema, units, sources):
    string = {"type":"string","maxLength":260}
    fields = {"relation":{"enum":["supported","qualified","no_claim","revise"]}, "quote":string,
              "source":{"enum":["",*sources]}, "evidence":string,"finding":string}
    row = {"type":"object","properties":fields,"required":list(fields),"additionalProperties":False}
    group = {"type":"array","items":row,"minItems":1}
    return {**schema,"properties":{**schema["properties"],"unit_checks":{"type":"object",
            "properties":{key:group for key in units},"required":list(units),"additionalProperties":False}},
            "required":[*schema["required"],"unit_checks"]}


def _clauses(text):
    return re.split(r"(?<=[.!?])\s+|\n+|\s*;\s*|\s+(?:but|whereas|while)\s+|,\s*and\s+|"
                    r"\s+and\s+(?=(?:(?:more|fewer|less) than\s+)?\d|[A-Z])",text)


_DIMENSIONS = {
    "people": "person people attendee attendees participant participants student students worker workers user users volunteer volunteers passenger passengers",
    "vehicles": "bus buses car cars vehicle vehicles train trains",
    "devices": "device devices computer computers handset handsets phone phones",
    "doses": "dose doses",
    "time": "second seconds minute minutes hour hours day days month months year years",
    "software": "application applications app apps prototype prototypes",
}
_UNIT = {word: group for group, words in _DIMENSIONS.items() for word in words.split()}


def _metric(clause, number):
    for match in _NUMBER.finditer(clause):
        if match[0].replace(",","") != number:
            continue
        # Restrict the deterministic veto to identifiable dimensions in the noun phrase.
        # Unknown units and synonymous wording stay with the independent semantic review.
        phrase = re.match(r"\s+((?:[\w-]+\s*){1,4})", clause[match.end():])
        if phrase:
            for word in phrase[1].casefold().split():
                if word in _UNIT:
                    yield _UNIT[word]
                    break
                if word in {"and","to","in","on","by","was","were","is","are","during","of"}:
                    break


def _same_measure(quote, proof, number):
    number = number.replace(",","")
    if number not in {n.replace(",","") for n in _NUMBER.findall(proof)}:
        return False
    a,b=list(_metric(quote,number)),list(_metric(proof,number))
    return not a or not b or bool(set(a).intersection(b))


def _narrowed_actor(quote, proof):
    # A count expressly pooled across several contributors cannot be attributed in full
    # to one named contributor. Apply only to explicit collective-source/singular-actor pairs.
    collective = re.compile(r"\bjointly\b|\b(?:from|across)\s+(?:\d+|several|multiple)\s+"
                            r"(?:universities|institutions|districts|wards|teams|clinics|hospitals|agencies)\b", re.I)
    if not collective.search(proof) or collective.search(quote) or not _NUMBER.search(quote):
        return False
    subject = re.match(r"^([A-Z][\w'-]*(?:\s+[A-Z][\w'-]*){0,4}"
                       r"(?:\s+(?:students|staff|team|researchers|engineers|workers|athletes|residents))?)\s+"
                       r"(?i:builds?|built|restores?|restored|produces?|produced|completes?|completed|"
                       r"delivers?|delivered|creates?|created|reopens?|reopened|wins?|won)\b", quote)
    if not subject:
        return False
    actor = subject[1]
    return (any(w.isupper() and len(w)>1 for w in actor.split()) or
            (len(actor.split())>1 and actor.split()[0].lower() not in {"all","the","four","many","several"}))


def _pooled_evidence(title,sources):
    """Look for an expressly pooled result in a bounded, matching source passage."""
    count = _NUMBER.search(title)
    if not count:
        return ""
    for alias,source in sources.items():
        if alias=="requester":
            continue
        for statement in re.finditer(r"[^.!?\n]+[.!?]?",source):
            sentence = statement[0]
            if not (_same_measure(title,sentence,count[0]) and re.search(
                    r"\b(?:participants|teams|members|partners|wards|agencies|students|volunteers|researchers|workers)\b[^.;:]{0,90}"
                    r"\b(?:jointly|built|restored|produced|completed|delivered|created|reopened|won|ship|shipped)\b",
                    sentence,re.I)):
                continue
            nearby = source[max(0,statement.start()-450):statement.end()+450]
            if _narrowed_actor(title,nearby):
                return sentence.strip()
            # A later sentence can explicitly identify the same numbered group.
            # Bind the group size and output count separately, within one source.
            cohort = re.search(r"\b(\d[\d,]*)\s+(participants|students|volunteers|researchers|workers)\b", sentence, re.I)
            if cohort and cohort[1] != count[0] and list(_metric(sentence,count[0])):
                following = re.split(r"https?://", source[statement.end():statement.end()+1400], maxsplit=1)[0]
                link = re.search(r"\b"+re.escape(cohort[1])+r"\s+(?:"+cohort[2]+r"\b|who (?:took part|participated)\b)"
                                 r"[^.!?\n]{0,100}?\b(?:from|across)\s+\d+\s+\w+", following, re.I)
                if link and _narrowed_actor(title,link[0]):
                    return link[0]
    return ""


def _finding(row, key, body, source_texts, full, amendment=""):
    fields = ("relation","quote","source","evidence","finding")
    if not isinstance(row,dict) or any(not isinstance(row.get(k),str) for k in fields):
        raise ValueError(f"{key} needs relation, quote, source, evidence and finding.")
    rel,quote,source,proof,fix = (row[k].strip() for k in fields)
    if len(quote)<min(8,len(body)) or len(quote)>300 or quote not in body or quote not in full or not fix:
        raise ValueError(f"{key}: give a short exact quote from this unit and its finding.")
    if rel not in {"supported","qualified","no_claim","revise"}:
        raise ValueError(f"{key}: unknown relation.")
    if rel=="supported":
        if not proof or not source or proof not in source_texts.get(source,""):
            if quote in amendment:
                raise ValueError(f"{key}: the requester supplied this wording. Use no_claim for a reader "
                                 "instruction. For a factual assertion give matching opened evidence or mark "
                                 "revise and identify the unsupported fact. Check its placement separately.")
            raise ValueError(f"{key}: your supporting excerpt for “{quote[:80]}” was not found in the cited "
                             "source. Inspect the opened evidence and quote it literally. If the claim "
                             "really is unsupported or contradicted, identify the specific defect and correction.")
        elif _narrowed_actor(quote, proof) or any(not _same_measure(quote, proof, n) for n in _NUMBER.findall(quote)):
            rel,fix = "revise","Match this figure, counting unit and actor to their actual source, or qualify/remove the claim here."
    if rel=="qualified" and not _LOCAL.search(quote):
        raise ValueError(f"{key}: quote the actual local qualification, or mark unsupported wording revise.")
    return rel,quote,proof,fix


def apply(checks, units, sources, files, votes, *, amendment=""):
    if not isinstance(checks,dict) or set(checks).difference(units):
        raise ValueError("Return unit_checks for the assigned u-keys only.")
    pending = {}
    blocked = {unit["target"] for unit in units.values()
               if votes[unit["target"]]["verdict"] == "changes_requested"}
    for key,unit in units.items():
        target,body = unit["target"], unit["text"]
        raw = checks.get(key)
        findings = []
        if not isinstance(raw,list) or not raw:
            pending[target] = f"{key}: supply at least one claim finding, in an array."
        else:
            for row in raw:
                try:
                    findings.append(_finding(row,key,body,sources,files[target],amendment))
                except ValueError as exc:
                    pending[target] = str(exc)
        defects = [(quote, fix) for rel,quote,_,fix in findings if rel=="revise"]
        if unit.get("missing_copy"):
            defects.append((body,"Supply the publishable text promised by this channel label, then reopen it."))
        if "headline" in unit["unit"] and (pooled := _pooled_evidence(body,sources)):
            defects.append((body,"Credit the population that produced the reported total. Recheck this title on "
                                 f"its own against the source: {pooled[:150]}"))
        # A figure repeated despite an explicit evidence hold needs evidence or a
        # limitation in the affected assertion. One vague hedge cannot clear the unit.
        disputed = {n for s in re.split(r"(?<=[.!?])\s+|\n+", files[target]) if _UNCERTAIN.search(s)
                    for n in _NUMBER.findall(s)}
        for clause in _clauses(body) if findings else ():
            numbers = disputed.intersection(_NUMBER.findall(clause))
            for n in sorted(numbers):
                covered = any(n in _NUMBER.findall(q) and (q in clause or clause.strip() in q) and (
                    rel=="revise" or rel=="supported" and not _UNCERTAIN.search(proof) or
                    rel=="qualified" and _LOCAL.search(clause)) for rel,q,proof,_ in findings)
                if not covered:
                    quote = clause.strip()[:200]
                    defects.append((quote, f"Verify {n} for the named population, remove it, or qualify the figure "
                                           "in this clause. Recheck this unit on its own."))
                    break
        if defects:
            blocked.add(target)
            vote = votes[target]
            prior = vote["reason"]+" " if vote["verdict"]=="changes_requested" else ""
            notes = " ".join(f'{unit["unit"]} (“{q[:100]}”): {fix}' for q,fix in defects)
            votes[target] = {"verdict":"changes_requested","excerpt":defects[0][0],"reason":(prior+notes)[:2200]}
    if pending:
        if not blocked:
            raise ValueError(next(iter(pending.values())))
        # Preserve a demonstrated defect even when a different finding is malformed.
        # An incomplete check can never promote its own file to clearance.
        for target, reason in pending.items():
            if target not in blocked and votes[target]["verdict"] != "changes_requested":
                votes[target] = {"verdict":"unread","excerpt":"",
                                 "reason":"No clearance: an independent channel check remains pending. " + reason}
