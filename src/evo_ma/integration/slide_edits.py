"""Ground edits to HTML presentations in the slide containers of the opened version."""
from dataclasses import dataclass, field
from html.parser import HTMLParser
import re


def _text(value):
    return " ".join(value.split())


@dataclass
class _Slide:
    start_tag: str
    words: list = field(default_factory=list)
    heading: list = field(default_factory=list)
    nested: bool = False


class _Deck(HTMLParser):
    void = set("area base br col embed hr img input link meta param source track wbr".split())
    blocks = set("address article aside blockquote dd div dl dt figcaption h1 h2 h3 h4 h5 h6 header footer li p section td th tr".split())

    def __init__(self):
        super().__init__()
        self.stack = []
        self.slides = []
        self.dynamic = False

    def handle_starttag(self, tag, attrs):
        if self.stack and self.stack[-1][1] and not self.stack[-1][3] and (tag in self.blocks or tag == "br"):
            self.stack[-1][1].words.append(" ")
        if tag in self.void:
            return
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").lower().split()
        parent, page, in_heading, ignored, container = self.stack[-1] if self.stack else ("", None, False, False, False)
        nested_reveal = (parent == "section" and len(self.stack) > 1 and self.stack[-2][4] == "slides"
                         and page and not page.heading and not _text("".join(page.words)))
        section = tag == "section" and (container or nested_reveal or
                  parent == "section" and page is not None and page.nested)
        marked = ("slide" in classes or "swiper-slide" in classes or
                  (attrs.get("aria-roledescription") or "").lower() == "slide" or
                  bool(re.fullmatch(r"slide[-_]?\d+", attrs.get("id") or "", re.I)))
        if marked and re.search(r"(?:^|;)\s*order\s*:", attrs.get("style") or "", re.I):
            self.dynamic = True
        if not ignored and (marked or section):
            if page is not None:
                page.nested = True
            page = _Slide(self.get_starttag_text())
            self.slides.append(page)
            in_heading = False
        elif ("hidden" in attrs or attrs.get("aria-hidden") == "true" or
              re.search(r"(?:display\s*:\s*none|visibility\s*:\s*hidden)\b", attrs.get("style") or "", re.I)):
            ignored = True
        ignored |= tag in {"script", "style", "template", "nav", "noscript"} or "notes" in classes
        if page and tag in {"h1", "h2", "h3"} and not page.heading:
            in_heading = True
        container = next((c for c in ("slides", "deck") if c in classes or attrs.get("id") == c), "")
        self.stack.append((tag, page, in_heading, ignored, container))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                if tag in self.blocks and self.stack[i][1] and not self.stack[i][3]:
                    self.stack[i][1].words.append(" ")
                del self.stack[i:]
                return

    def handle_data(self, data):
        if self.stack:
            tag, page, in_heading, ignored, _ = self.stack[-1]
            if tag == "script" and re.search(r"\b(?:slides|pages)\s*\.\s*(?:reverse|sort|splice)\s*\(|"
                                              r"querySelectorAll\([^)]*(?:slide|page)[^)]*\)[^;\n]*\.(?:reverse|sort)\(", data, re.I):
                self.dynamic = True
            if tag == "style" and re.search(r"(?:slide|page)[^{]*\{(?:[^}]*;)?\s*order\s*:", data, re.I):
                self.dynamic = True
            if page and not ignored:
                page.words.append(data)
                if in_heading:
                    page.heading.append(data)


_QUOTED = re.compile(r'"([^"\n]+)"|“([^”\n]+)”|‘([^’\n]+)’|(?<!\w)\x27([^\x27\n]+)\x27(?!\w)|`([^`\n]+)`')
_ORDINALS = {"first":1, "opening":1, "second":2, "third":3, "fourth":4, "fifth":5,
             "sixth":6, "seventh":7, "eighth":8, "ninth":9, "tenth":10, "penultimate":-2,
             "second-to-last":-2, "second to last":-2, "last":-1, "final":-1}
_POSITIONS = re.compile(r"\b(" + "|".join(sorted(_ORDINALS, key=len, reverse=True))
                        + r"|\d+(?:st|nd|rd|th))\s+(?:slide|page)\b|\b(?:slide|page)\s+#?(\d+)\b", re.I)
_ADD = re.compile(r"\b(add|insert|include|put|place|display|write|move|relocate)\s+"
                  r"(?:(?:a|an|the|visible|exact|new|short|subtitle|title|note|sentence|line|"
                  r"wording|label|caption|heading|text|phrase|words|footer|message)\s+)*[\s:]*"
                  r"(?:@q(\d+)@|(that same|the same|this|that)\s+(?:text|note|line|sentence|phrase))", re.I)


def _positions(instruction):
    """Only unambiguous verbatim additions/moves get machine-enforced positions."""
    quotes = []

    def token(match):
        quotes.append(next(x for x in match.groups() if x is not None))
        return f"@q{len(quotes)-1}@"

    masked = _QUOTED.sub(token, instruction)
    prior_quote = prior_position = None
    checks = []
    def number(position):
        word = (position[1] or position[2]).lower()
        return _ORDINALS.get(word) or int(re.match(r"\d+", word)[0])

    for clause in re.split(r"[;.!?\n]|\(\d+\)", masked):
        matches = list(_ADD.finditer(clause))
        places = list(_POSITIONS.finditer(clause))
        if len(matches) == 1 and places and not re.search(r"\b(?:not|never|avoid|if|unless|either)\b", clause, re.I):
            action = matches[0]
            # A page following "from" describes the old location, not the destination.
            dest = [p for p in places if not re.search(r"\bfrom\s+(?:the\s+)?$", clause[:p.start()], re.I)]
            ref = int(action[2]) if action[2] is not None else prior_quote
            if ref is not None and len(dest) == 1:
                source = None
                if action[1].lower() in {"move", "relocate"}:
                    source = next((number(p) for p in places if p not in dest),
                                  prior_position if action[2] is None else None)
                checks.append((quotes[ref], number(dest[0]), source))
        mentioned = re.findall(r"@q(\d+)@", clause)
        prior_quote = int(mentioned[-1]) if len(mentioned) == 1 else None
        prior_position = number(places[0]) if len(places) == 1 and not matches else None
    return quotes, checks


def inspect(files, amendment, preserved=None):
    """Return review context and demonstrable violations for the selected current file only."""
    if not preserved and not re.search(r"\b(?:slides?|pages?)\b", amendment, re.I):
        return {}, {}
    targets = [f for f in files if f["use"] == "target"]
    outlines, defects = {}, {}
    for f in targets:
        if not f["filename"].lower().endswith((".html", ".htm")):
            continue
        prior = (preserved or {}).get(f["filename"], [])
        quotes, checks = _positions(amendment)
        newer = amendment
        for earlier in reversed(prior):
            _, old_checks = _positions(earlier)
            for quote, ordinal, source in old_checks:
                if quote.casefold() not in newer.casefold():
                    checks.append((quote, ordinal, source))
                    quotes.append(quote)
            newer = earlier + "\n" + newer
        parser = _Deck()
        parser.feed(f["text"])
        parser.close()
        pages = [p for p in parser.slides if not p.nested]
        if not pages or parser.dynamic:
            outlines[f["alias"]] = {"order":"unverified", "reason":"No stable HTML slide sequence was established."}
            if checks and len(targets) == 1 and f["text"].strip():
                anchor = next((line.strip()[:180] for line in f["text"].splitlines() if len(line.strip()) >= 8),
                              f["text"][:180])
                defects[f["alias"]] = {"verdict":"changes_requested", "excerpt":anchor,
                    "reason":"The requested page position is unverified. Open the rendered deck and record the "
                             "slide number, total count and visible text for the requested edit before sign-off."}
            continue
        headings = [_text("".join(p.heading))[:96] for p in pages]
        bodies = [_text("".join(p.words)) for p in pages]
        matches = {q: [i for i, body in enumerate(bodies, 1) if _text(q) in body]
                   for q in quotes if 0 < len(q) <= 300}
        outlines[f["alias"]] = {"page_count":len(pages), "headings_in_order":headings[:80],
                                "pages_containing_quoted_text":matches}
        # Multi-product prose can assign different edits to different files; give the model
        # the per-file map but do not guess which product the requester meant.
        if len(targets) != 1:
            continue
        reasons, anchor = [], ""
        for quote, ordinal, source in checks:
            page = ordinal if ordinal > 0 else len(pages) + 1 + ordinal
            if quote not in matches:
                continue
            old = source if not source or source > 0 else len(pages) + 1 + source
            if not 1 <= page <= len(pages):
                reasons.append(f'The requested slide for “{quote}” is outside this {len(pages)}-slide deck. '
                               'Confirm the intended destination or supply the missing slide.')
                page = len(pages)
            elif page not in matches[quote]:
                found = ", ".join(map(str, matches[quote])) or "none"
                reasons.append(f'Place “{quote}” on slide {page} of {len(pages)} ({headings[page-1] or "untitled"}). '
                               f'Currently visible on slides: {found}.')
            elif old != page and old in matches[quote]:
                reasons.append(f'“{quote}” is on slide {page} of {len(pages)}, but remains on slide {old}. '
                               f'Remove the previous occurrence from slide {old} to complete the move.')
            else:
                continue
            if not anchor:
                anchor = next((s for s in (quote if matches[quote] else "", headings[page-1], pages[page-1].start_tag)
                               if 8 <= len(s) and s in f["text"]), "")
        if reasons and anchor:
            defects[f["alias"]] = {"verdict":"changes_requested", "excerpt":anchor[:220], "reason":" ".join(reasons)[:600]}
    return outlines, defects
