"""Requester-defined prose bounds, bound to each independently consumed edition."""
from pathlib import PurePosixPath
import re


_LIMIT = re.compile(
    r"(?<![\w.,])(?:(?P<upper>no more than|up to|at most|maximum(?: of)?|≤)|"
    r"(?P<lower>at least|minimum(?: of)?|≥)|(?P<exact>exactly)|(?P<between>between))?\s*"
    r"(?P<first>\d{1,5})(?:\s*(?:[-–—]|to|and)\s*(?P<last>\d{1,5}))?[-\s]+words?\b", re.I)
_MOCK = re.compile(r"\b(?:make clear|disclose|indicate|label|state|identify|mention|mark|clarify|say)\b"
                   r"[^.!?\n]{0,65}\b(?:mock|simulated|fictional|hypothetical)\b", re.I)
_DISCLOSURE = re.compile(r"\b(?:mock|simulat(?:ed|ion)|fictitious|fictional|hypothetical|invented|made-up)\b", re.I)
_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_METHOD = "Count whitespace tokens containing an English letter or digit. Exclude headings, tables, code and link destinations."
GUIDANCE = (_METHOD + " Map each requested length to its own delivery_uses purpose using the requester's "
            "wording. Prefer separate files or specify a distinct section heading per edition. "
            "Use peer headings of the same depth for each edition. Read each item in isolation. Check audience, evidence, units, eligibility, exceptions, "
            "unknowns and any required source disclosure against the original request.")


def disclosure_requested(text):
    """Require a reader-facing disclosure only for an explicit publication instruction."""
    return bool(_MOCK.search(text) and re.search(
        r"\b(?:readers?|audience|publishe?d?|all editions|every (?:file|edition)|each (?:file|edition)|"
        r"make clear|disclose|clearly state)\b", text, re.I))


def limits(text):
    """Extract explicit English bounds. Leave approximate, historical and optional lengths for human review."""
    found = []
    for match in _LIMIT.finditer(text):
        first = int(match["first"])
        last = int(match["last"]) if match["last"] else None
        head = text[:match.start()].rstrip()
        tail = text[match.end():]
        if re.search(r"\b(?:about|around|approximately|roughly|example|e\.g\.|optional)\b\s*$", head, re.I):
            continue
        if not (last or match["upper"] or match["lower"] or match["exact"] or "-" in match[0]):
            continue
        if last and " and " in match[0].lower() and not match["between"]:
            continue
        low = 0 if match["upper"] else first
        high = None if match["lower"] else last or first
        if high is not None and low > high:
            continue
        after = re.split(r"[,;.!?\n()]|\b(?:on|of|for|to|about|with|that|which|and|in|from|plus|using|"
                         r"covering|explaining|based|including|but|at|per)\b", tail.lstrip(), 1, flags=re.I)[0]
        before = re.split(r"[,;.!?\n()]|\b(?:a|an|the|write|produce|give|prepare|and|plus|make|keep|"
                          r"draft|create|include|supply)\b", head, flags=re.I)[-1]
        before = re.sub(r"\b(?:of|in|to|within|with|is|must be|should be|at|under|limit)\b\s*$", "", before, flags=re.I)
        label = (after.strip() if match[0].lower().endswith("word") else "") or before.strip()
        found.append({"constraint":match[0].strip(), "label":label[:100], "minimum":low, "maximum":high})
    return found


def _terms(text):
    return set(re.findall("[a-z0-9]+", text.lower())) - {"a", "the", "and", "to", "of", "in", "for"}


def bind(instructions, names, uses):
    """Match by requester phrase, file or declared use. Never infer a role from file order."""
    choices = []
    for name in names:
        if not name.lower().endswith((".txt", ".md", ".rst", ".markdown")):
            continue
        entries = [row for row in uses if row["filename"] == name] or [{}]
        # A bundle name describes the whole document and cannot distinguish its sections.
        stem = PurePosixPath(name).stem if len(entries) == 1 else ""
        if len(entries) > 1:
            sections = [row.get("section", "").strip("# *_").casefold() for row in entries]
            if not all(sections) or len(set(sections)) != len(entries):
                raise ValueError("Give each edition in a bundle a distinct section heading.")
        for use in entries:
            title = use.get("section", "")
            meanings = " ".join((stem, use.get("purpose", ""), title))
            choices.append((name, title, _terms(meanings)))
    assigned = {}
    for source in instructions:
        bounds = limits(source)
        seen = set()
        for rule in bounds:
            words = _terms(rule["label"])
            scores = [(len(words & terms), i) for i, (_, _, terms) in enumerate(choices)]
            best = max((score for score, _ in scores), default=0)
            hits = [i for score, i in scores if score and score == best]
            if len(choices) == 1 and len(bounds) == 1:
                hits = [0]
            if len(hits) != 1 or hits[0] in seen:
                raise ValueError(f"Map '{rule['constraint']} {rule['label']}' to one distinct text deliverable "
                                 "using delivery_uses with its requested purpose and section for a bundle.")
            seen.add(hits[0])
            name, title, _ = choices[hits[0]]
            assigned[name, title] = dict(rule, filename=name, section=title)
    return list(assigned.values())


def _visible(text):
    text = re.sub(r"<!--.*?-->|<(script|style|head)\b[^>]*>.*?</\1\s*>", "", text, flags=re.I | re.S)
    text = re.sub(r"!?\[([^\]]*)\]\([^)\n]+\)", r"\1", text)
    text = re.sub(r"</?[a-zA-Z][^>\n]*>", "", text)
    rows, fence = [], ""
    for line in text.splitlines():
        marker = re.match(r"^\s*(" + chr(96) + r"{3,}|~{3,})", line)
        if marker:
            if not fence:
                fence = marker[1]
            elif marker[1].startswith(fence):
                fence = ""
        elif not fence:
            rows.append(line)
    return rows


def measure(text, section="", siblings=()):
    rows = _visible(text)
    if section:
        found = [(i, len(m[1])) for i, row in enumerate(rows)
                 if (m := _HEADING.match(row)) and m[2].strip("*_ ").casefold() == section.strip("# *_").casefold()]
        if len(found) != 1:
            return {"error":"Use one visible Markdown heading for " + section + "."}
        start, depth = found[0]
        names = {s.strip("# *_").casefold() for s in siblings}
        end = next((i for i in range(start+1, len(rows))
                    if (m := _HEADING.match(rows[i])) and (len(m[1]) <= depth or
                        m[2].strip("*_ ").casefold() in names)), len(rows))
        rows = rows[start:end]
    parts = {"heading":[], "table":[], "body":[]}
    for i, line in enumerate(rows):
        if (_HEADING.match(line) or (i+1 < len(rows) and line.strip() and
                                     re.fullmatch(r"\s*(?:={3,}|-{3,})\s*", rows[i+1]))):
            kind = "heading"
        elif line.count("|") >= 2 or "\t" in line or (re.search(r"\S {2,}\S", line) and any(
                re.search(r"\S {2,}\S", other) for other in rows[max(0, i-1):i] + rows[i+1:i+2])) or (0 < line.count("|") and any(
                "|" in other for other in rows[max(0, i-1):i] + rows[i+1:i+2])):
            kind = "table"
        else:
            kind = "body"
        parts[kind].append(line)
    visible = re.sub(r"\b(?:not|no|isn['\u2019]t|aren['\u2019]t)\s+(?:a\s+)?(?:mock|simulated|fictional|hypothetical)\b",
                     "", "\n".join(rows), flags=re.I)
    table_rows = sum(bool(re.search(r"[a-zA-Z0-9]", line)) for line in parts["table"])
    return {"table_rows":table_rows, **{k+"_words":sum(bool(re.search("[a-zA-Z0-9]", token)) for line in lines for token in line.split())
               for k, lines in parts.items()}, "disclosure":bool(_DISCLOSURE.search(visible))}


def _headings(text):
    """Raw offsets are safe to splice only for plain, unfenced Markdown."""
    if re.search(r"(?m)^\s*(?:~{3,}|\x60{3,})|<!--|<(?:script|style|head)\b", text, re.I):
        return None
    pos, headings = 0, []
    for line in text.splitlines(keepends=True):
        if m := _HEADING.match(line):
            headings.append((pos, pos+len(line), len(m[1]), m[2].strip("*_ ").casefold()))
        pos += len(line)
    return headings


def section_body(text, title, siblings):
    headings = _headings(text)
    if not headings:
        return None
    matches = [h for h in headings if h[3] == title.strip("# *_").casefold()]
    if len(matches) != 1:
        return None
    start, body, depth, label = matches[0]
    # A separately commissioned edition is a boundary even under a deeper heading.
    names = {s.strip("# *_").casefold() for s in siblings}
    end = next((i for i, _, level, name in headings if i > start and
                (level <= depth or name in names)),len(text))
    return body, end


def split_duplicate(name, text, rules):
    """Separate an explicitly titled trailing sibling from a standalone prose product.

    Ordinary mentions, single-word titles, quotations, code, and ambiguous spans stay intact.
    """
    own = [r for r in rules if r["filename"] == name]
    if len(own) != 1 or own[0].get("section") or len(rules) < 2:
        return text, None
    def normalize(value):
        return " ".join(re.findall("[a-z0-9]+", value.casefold()))
    labels = {}
    for r in rules:
        label = normalize(r.get("label", ""))
        if len(label.split()) >= 2:
            labels.setdefault(label, []).append(r["filename"])
    headings = _headings(text)
    if not labels or headings is None:
        return text, None
    pos, matches = 0, []
    for line in text.splitlines(keepends=True):
        heading = _HEADING.match(line)
        bold = re.match(r"^ {0,3}(\*\*|__)(.{3,120}?)\1(?:\s|$)",line)
        if heading or bold:
            title = (heading or bold)[2].strip(" *_:.")
            label = normalize(re.sub(r"\s*\([^()]*\)$", "", title))
            owners = labels.get(label, [])
            if len(owners) == 1 and owners[0] != name and text[:pos].strip():
                matches.append((pos, owners[0]))
        pos += len(line)
    if len(matches) == 1:
        i, owner = matches[0]
        tail = text[i:]
        if (not any(j>i for j, *_ in headings) and measure(tail)["body_words"]
                and not measure(tail)["table_rows"] and measure(text[:i])["body_words"]):
            return text[:i], owner
    return text, None


def inspect(run, name, text):
    from .native_criteria import requester_sources

    if name not in run["deliverables"] or not name.lower().endswith((".txt", ".md", ".rst", ".markdown")):
        return None
    instructions = [run["goal"], *requester_sources(run).values()]
    if not any(_LIMIT.search(t) or _MOCK.search(t) for t in instructions):
        return None
    uses = [u for order in run["orders"] if order["capability"] != "review"
            for u in order.get("delivery_uses", [])]
    all_rules = bind(instructions, run["deliverables"], uses)
    text, duplicate = split_duplicate(name, text, all_rules)
    rules = [r for r in all_rules if r["filename"] == name]
    mock = any(disclosure_requested(t) for t in instructions)
    contexts = [u for u in uses if u["filename"] == name]
    sections = {r["section"] for r in rules}
    rules.extend({"section":u["section"]} for u in contexts if u.get("section") and u["section"] not in sections)
    if not rules and PurePosixPath(name).name.casefold() in {"requirements.txt", "license.txt"}:
        return None
    table_requested = any(re.search(r"\b(?:a|the|plus|include|provide|supply)(?: +[\w-]+){0,3} +tables?\b", t, re.I)
                          for t in instructions)
    rows, issues = [], []
    if duplicate:
        issues.append(f"Keep the separate edition for {duplicate} out of {name}. Its words do not count here.")
    for rule in rules or [{"section":""}]:
        stats = measure(text, rule["section"], [r["section"] for r in rules])
        rows.append({**rule, **stats})
        if "error" in stats:
            issues.append(stats["error"])
            continue
        if "minimum" in rule:
            count = stats["body_words"]
            if not count or count < rule["minimum"] or (rule["maximum"] is not None and count > rule["maximum"]):
                issues.append(f"{rule['label'] or name} has {count} body words. Required {rule['constraint']}.")
        label = rule["section"] or PurePosixPath(name).stem
        if table_requested and _terms(label) & {"table", "tables"} and stats["table_rows"] < 2:
            issues.append("Provide the requested table with column labels and data rows.")
        if mock and not stats["disclosure"]:
            issues.append("Disclose the requested mock or simulated nature in this edition itself.")
    return {"method":_METHOD, "editions":rows, "issues":issues}


def check_vote(run, ref, text, item):
    audit = inspect(run, ref["name"], text)
    if audit:
        item["edition_check"] = audit
        if audit["issues"]:
            reason = " ".join(audit["issues"])
            if item["verdict"] == "revise":
                reason += " " + item["correction"]
            item.update(verdict="revise", reason=reason, correction=reason + " " + _METHOD)
