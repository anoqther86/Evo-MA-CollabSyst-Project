"""Bind source identity to one complete receipt. Event facts still need their own passage."""
from datetime import date
import re

from .evidence import _public_url
from .quote_entailment import statement_fragments
from .requirements import human_requirement_control
from .source_labels import DESCRIPTIONS, PRIMARY, SYNTHETIC, authenticated_source_origin, mislabeled_source


_PROVENANCE = re.compile(r"(?P<issuer>[^\r\n]{1,160}),\s*(?P<date>\d{4}-\d{2}-\d{2}),\s*(?P<url>https?://\S+)")
_CARD_HEADER = re.compile(r"Source metadata: (?P<issuer>.+?)\. Publication date (?P<date>\d{4}-\d{2}-\d{2})\.")
_SUBJECT = re.compile(r"(?i)(?:the|this|that) (?P<modifiers>(?:[\w-]+ ){0,6})(?:card|file|source|document|artifact|material|snapshot) (?:itself )?(?:is|was) (?P<label>.+)")
_PACKAGING = {"supplied", "assigned", "provided", "local", "study", "evidence", "source", "input", "attached", "upstream"}
_SYNTHETIC = r"(?:a |an )?(?:controlled |local )?(?:simulated|synthetic|fictional) (?:record|snapshot|fixture|card|dataset)"
_EXCERPT = (r"(?:(?:a |an )?(?:(?:bounded|local|evidence|study|source) )*(?:card|file|document) (?:with|containing) )?"
            r"(?:a |an )?(?:(?:bounded|local|primary|verbatim|publication) )*excerpt")
_ONLY_ORIGINAL = re.compile(r"(?i)(?:the |a |an )?(?:full|complete|entire|original)(?: original)? (?:publication|article|document|report)(?: from [^,;.]+)?")
_NEUTRAL = re.compile(r"(?P<issuer>[^,;:.!?\n]{1,160}?)\s+(?:reports?|reported|states?|stated|says?|said|notes?|noted)\s+(?:that\s+)?", re.I)
_ACCORDING = re.compile(r"according to\s+(?P<issuer>[^,;:.!?\n]{1,160}),\s*", re.I)
_QUOTE = r'(?:"(?P<straight>[^"\n]+)"|“(?P<curly>[^”\n]+)”|‘(?P<single>[^’\n]+)’)'
_SPEAKER = r"(?P<issuer>[^,;:.!?\n]{1,160}?)"
_SAID = r"(?:wrote|writes|said|says|stated|states|declared|reported|reports)(?:\s+verbatim)?"
_DIRECT_SPEECH = (
    re.compile(_SPEAKER + r"\s+" + _SAID + r"\s*[:,]?\s*" + _QUOTE + r"[.!?]?", re.I),
    re.compile(_QUOTE + r"\s*,?\s*" + _SPEAKER + r"\s+" + _SAID + r"[.!?]?", re.I),
)
_TITLE = re.compile(r"(?P<issuer>[^,;:.!?\n]{1,160}?)\s+identif(?:ies|ied)\s+(?:the|this)\s+(?:event|report|document|publication)\s+as\s+", re.I)
_PUBLISHER_IDENTITY = re.compile(
    r"(?:(?:the )?(?:upstream |original )?publisher(?: of the (?:upstream |original )?publication)? is |"
    r"(?:the |this )(?:(?:upstream|original|cited) )publication (?:is|was) published by |"
    r"(?:该|这份)(?:上游|原始)?出版物的(?:发行方|发布者|出版机构)是)(?P<issuer>[^.;:!?。；：！？\n]{1,160})", re.I)
_LITERAL_POLICY = re.compile(
    r"(?i)\b(?:no metadata|(?:do not|never|must not) (?:use|rely on|cite) (?:any |source |receipt )?metadata|"
    r"ignore (?:the |source |receipt )*metadata)\b|"
    r"\b(?:publisher|attribution|byline|source (?:type|identity|classification|origin)|all (?:claims|assertions))\s+"
    r"(?:itself\s+)?(?:must|shall|has to|needs? to)\s+(?:(?:be|appear|come|named|quoted|supported|stated|present|taken|directly|in)\s+){0,5}"
    r"(?:verbatim|literally|explicitly|from the quote alone|(?:the )?(?:quote|quotation|passage) itself)\b|"
    r"\b(?:verbatim|literal)\s+(?:identification|evidence|support)\s+(?:of|for)\s+(?:the )?(?:publisher|attribution|source (?:type|identity))\b|"
    r"\b(?:quotation|quote|passage)\s+(?:itself\s+)?must\s+(?:name|identify|explicitly state|literally include)\s+"
    r"(?:the\s+)?(?:publisher|source type|attribution|author)\b|"
    r"(?:不得|不要|禁止)(?:使用|引用|依赖)(?:来源)?元数据|(?:署名|出版者|发布者|来源类型)[^。；\n]{0,22}(?:引文中逐字|必须逐字|仅以引文)")


def metadata_permitted(task, context):
    texts = [task.goal, *task.acceptance]
    control = human_requirement_control(task, context)
    texts.extend(row["content"] for row in control.get("requests", []) if isinstance(row.get("content"), str))
    return not any(_LITERAL_POLICY.search(text) for text in texts)


def _publication(declaration):
    """Cross-check structured receipt fields and the immutable card header when present."""
    provenance = declaration.get("provenance")
    record = _PROVENANCE.fullmatch(provenance) if isinstance(provenance, str) else None
    if record:
        issuer, url, published = record["issuer"].strip(), record["url"], record["date"]
        for key, expected in (("publisher", issuer), ("upstream_url", url), ("published_at", published)):
            if key in declaration and declaration[key] != expected:
                return {}
    else:
        issuer, url, published = (declaration.get(key) for key in ("publisher", "upstream_url", "published_at"))
    if (not isinstance(issuer, str) or not issuer.strip() or len(issuer) > 160
            or any(char in issuer for char in "<>{}\r\n\t") or _public_url(url) is None):
        return {}
    if published is not None:
        try:
            date.fromisoformat(published)
        except (TypeError, ValueError):
            return {}
    lines = declaration["text"].splitlines()
    if lines and lines[0].startswith("Source metadata:"):
        header = _CARD_HEADER.match(lines[0])
        if not header or header["issuer"] != issuer or (published is not None and header["date"] != published):
            return {}
    urls = [line.removeprefix("Upstream publication: ") for line in lines if line.startswith("Upstream publication: ")]
    if urls and urls != [url]:
        return {}
    return {"publisher": issuer, "upstream_url": url}


def _issuer_matches(actual, expected):
    return bool(expected and actual.casefold().removeprefix("the ") == expected.casefold().removeprefix("the "))


def _trailing_attribution(statement, scope):
    """Recognize only an entire, independently delimited publisher attribution at the end."""
    publisher = scope.get("publisher")
    if not publisher or "," not in statement or len(statement) > 4000:
        return None
    fact, _, tail = statement.rpartition(",")
    tail = tail.strip()
    introducer = (r"(?:(?:according to|as reported by|per) |"
                  r"per (?:a|the) (?:supplied|assigned|provided) (?:bounded |primary )?excerpt "
                  r"(?:of|from) (?:the |an? )?(?:upstream |original )?publication (?:attributed to|published by|issued by) )")
    match = re.fullmatch(introducer + r"(?:the )?" + re.escape(publisher) + r"\.?", tail, re.I)
    if not match or not fact.strip() or statement_fragments(statement)[-1].strip() != tail:
        return None
    # An upstream publisher is present only on a verified primary-excerpt receipt.
    # Preserve the entire preceding predicate, including any recommendation or qualifier.
    return {**scope, "relation":"attribution", "metadata_span":tail,
            "metadata_position":"suffix", "proposition":fact.strip()}


def _titled_byline(statement, declaration, scope):
    """A passive byline names one verified title and publisher, sometimes followed by a separate fact."""
    title = declaration.get("title")
    publisher = scope.get("publisher")
    if not publisher or not isinstance(title, str) or not title or len(title) > 250 or "\n" in title:
        return None
    header = declaration["text"].splitlines()[0]
    if not header.startswith("Source metadata:") or not header.endswith(" Title: " + title + "."):
        return None
    intro = (r"(?:the )?" + re.escape(title) + r" (?:report|article|publication|document|bulletin) "
             r"(?:is|was) (?:attributed to|published by|issued by) ")
    byline = re.match(intro + r"(?:the )?" + re.escape(publisher), statement, re.I)
    if not byline:
        return None
    remainder = statement[byline.end():]
    if remainder in ("", "."):
        return {**scope, "relation":"publisher_identity", "metadata_only":True, "source_title":title,
                "metadata_span":statement, "proposition":""}
    join = re.match(r"(?:,?\s+(?:and|but)\s+|;\s*)", remainder, re.I)
    if join and remainder[join.end():].strip():
        end = byline.end() + join.end()
        return {**scope, "relation":"attribution", "source_title":title,
                "metadata_span":statement[:end].rstrip(), "proposition":statement[end:].strip()}
    return None


def _curator_only_quotation(statement, declaration, publisher):
    """Identify explicit publisher speech whose wording appears only in the card's labeled paraphrase."""
    if not publisher:
        return None
    for pattern in _DIRECT_SPEECH:
        match = pattern.fullmatch(statement)
        if match and _issuer_matches(match["issuer"].strip(), publisher):
            break
    else:
        return None
    words = next(match[key] for key in ("straight", "curly", "single") if match[key])
    # Handle punctuation moved inside a quotation by the report's house style.
    quotation = " ".join(words.strip(" .,;:!?").split()).casefold()
    if len(quotation.split()) < 3:
        return None
    curator, elsewhere = [], []
    has_verbatim = False
    for line in declaration["text"].splitlines():
        lower = " ".join(line.split()).casefold()
        if lower.replace("’", "'").startswith("curator's source context (paraphrased):"):
            curator.append(lower.partition(":")[2].strip())
        else:
            has_verbatim |= lower.startswith("verbatim source excerpt:")
            elsewhere.append(lower)
    if (has_verbatim and any(quotation in line for line in curator)
            and not any(quotation in line for line in elsewhere)
            and not any(quotation in line and any(mark in line for mark in ('"', '“', '‘'))
                        for line in curator)):
        return words
    return None


def _source_label(statement, declaration, scope):
    match = _SUBJECT.fullmatch(statement.strip().rstrip("."))
    if not match:
        return None
    # A named file can only inherit this receipt's kind if its qualifier belongs
    # to this file. Reject modifiers that carry a new relationship or a negation.
    title_words = set(re.findall(r"[\w-]+", str(declaration.get("title", "")).casefold()))
    adjectives = set(match["modifiers"].casefold().split()) - _PACKAGING
    if "upstream" in match["modifiers"].casefold().split() or len(adjectives) > 1 or not adjectives <= title_words:
        return None
    label = match["label"]
    origin = scope["source_origin"]
    if _ONLY_ORIGINAL.fullmatch(label) or mislabeled_source(statement, declaration):
        return "wrong_kind"
    # A report can spell out its source_origin and then explain that value.
    # Require each apposition to stand on its own, including any named publisher.
    clauses = [part.strip() for part in label.split(",")]
    if _ENUM_LABEL.fullmatch(clauses[0]):
        for clause in clauses:
            typed = _ENUM_LABEL.fullmatch(clause)
            if typed:
                if (typed["origin"] == origin) == bool(typed["negative"]):
                    return "wrong_kind"
            else:
                result = _plain_kind(clause, scope)
                if result != "source_kind":
                    return result
        return "source_kind"
    return _plain_kind(label, scope)


_ENUM_LABEL = re.compile(r"(?P<negative>not )?(?:an? )?(?P<origin>" +
                         "|".join(re.escape(value) for value in DESCRIPTIONS) + r")")
_EXCERPTING = re.compile(r"(?:an? )?(?:(?:bounded|local|study|source|evidence) )*(?:card|file|document) "
                         r"excerpting (?:an? |the )?(?:attributed )?(?:(?P<issuer>[^,;:.!?\n]{1,160}?) )?publication", re.I)


def _plain_kind(label, scope):
    origin = scope["source_origin"]
    # A primary card can combine a verbatim excerpt with editorial context.
    # Its kind alone cannot establish that the complete file is verbatim.
    if re.match(r"(?i)(?:an? )?(?:(?:bounded|local|primary|publication) )*verbatim\b", label):
        return None
    gloss = _EXCERPTING.fullmatch(label)
    if gloss:
        issuer = gloss["issuer"]
        label = "an excerpt" + (" from a " + issuer + " publication" if issuer else "")
    if re.fullmatch(_SYNTHETIC, label, re.I):
        return "source_kind" if origin == SYNTHETIC else "wrong_kind"
    parsed = re.fullmatch(_EXCERPT +
        r"(?:(?: from| of) (?:(?:a|an|the) )?(?P<issuer>[^,;:.!?\n]{1,160}?) publication)?"
        r"(?P<contrast>,? (?:and )?not " + _SYNTHETIC + r")?", label, re.I)
    if not parsed:
        return None
    if origin != PRIMARY:
        return "wrong_kind"
    issuer = parsed["issuer"]
    if issuer and issuer.casefold() not in {"attributed", "upstream", "original", "cited"}:
        if not scope.get("publisher"):
            return None
        if not _issuer_matches(issuer, scope["publisher"]):
            # Preserve mixed or argumentative language for the full quote audit.
            if re.search(r"\b(?:and|if|because|which|with|where|that|not)\b", issuer, re.I):
                return None
            return "wrong_publisher"
    return "source_kind"


def metadata_scope(statement, declaration):
    """Describe only the metadata portion of a claim on its caller-bound receipt."""
    if not isinstance(statement, str) or not statement.strip() or not isinstance(declaration, dict):
        return None
    origin = authenticated_source_origin(declaration)
    if origin is None:
        return None
    statement = statement.strip()
    scope = {"source_origin": origin, "kind_description": DESCRIPTIONS[origin],
             "relation": "unscoped", "metadata_span": "", "proposition": statement, "metadata_only": False}
    if origin == PRIMARY:
        scope.update(_publication(declaration))
        byline = _titled_byline(statement, declaration, scope)
        if byline:
            return byline
        quoted = _curator_only_quotation(statement, declaration, scope.get("publisher"))
        if quoted:
            scope.update(relation="wrong_quotation", metadata_span=quoted)
            return scope
        suffix = _trailing_attribution(statement, scope)
        if suffix:
            return suffix
    named = _PUBLISHER_IDENTITY.fullmatch(statement.rstrip(".。"))
    if named and scope.get("publisher"):
        if _issuer_matches(named["issuer"].strip(), scope["publisher"]):
            scope.update(relation="publisher_identity", metadata_span=statement, metadata_only=True,
                         proposition="")
        elif not re.search(r"\b(?:and|who|which|because|but|when|if|that)\b|[,，]", named["issuer"], re.I):
            scope["relation"] = "wrong_publisher"
        return scope
    relation = _source_label(statement, declaration, scope)
    if relation:
        scope["relation"] = relation
        if relation == "source_kind":
            scope.update(metadata_only=True, metadata_span=statement, proposition="")
        return scope
    for pattern, relation in ((_ACCORDING, "attribution"), (_NEUTRAL, "attribution"), (_TITLE, "publisher_title")):
        match = pattern.match(statement)
        if match and _issuer_matches(match["issuer"].strip(), scope.get("publisher")):
            tail = statement[match.end():].strip()
            if tail and tail not in {".", ",", ";"}:
                scope.update(relation=relation, metadata_span=match.group().rstrip(), proposition=tail)
            break
    return scope


def metadata_part(scope, part):
    """Locate a verified identity in a specific part of the already-classified statement."""
    if not scope or not isinstance(part, str) or not part.strip():
        return None
    part = part.strip()
    prefix = scope["metadata_span"]
    if not prefix:
        return None
    if scope["metadata_only"] and part in prefix:
        field = "publisher" if scope["relation"] == "publisher_identity" else "source_origin"
        return {"field":field, "witness":scope[field], "metadata_span":part,
                "quote_required":False, "proposition":""}
    if scope["relation"] not in {"attribution", "publisher_title"}:
        return None
    if scope.get("metadata_position") == "suffix":
        if part != prefix:
            return None
        return {"field":"publisher", "witness":scope["publisher"], "metadata_span":part,
                "quote_required":False, "proposition":""}
    if part.rstrip(", ") == prefix.rstrip(", "):
        residual = ""
    elif part.startswith(prefix) and (prefix.endswith(",") or part[len(prefix):].startswith(" ")):
        residual = part[len(prefix):].strip()
    else:
        return None
    return {"field":"publisher", "witness":scope["publisher"], "metadata_span":prefix,
            "quote_required":bool(residual), "proposition":residual}
