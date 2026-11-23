"""Verify explicitly additive percentages on the exact file version under review."""
from decimal import Decimal
import re


_PCT = re.compile(r"(?<![\d.])(?P<value>\d{1,3}(?:\.\d{1,6})?)\s*%")
_CLAIM = re.compile(
    r"\b(?:sub[ -]?)?total(?:\s+(?:of|is|was|equals|comes to))?\s*[:=]?\s*"
    r"(?P<stated>(?:[*_~≈]|about\s+|roughly\s+|approximately\s+)*\d{1,3}(?:\.\d{1,6})?\s*%[*_]*)"
    r"\s*\((?P<parts>[^()\n]{1,250})\)", re.I)
_APPROX = re.compile(r"[~≈]|\b(?:about|around|roughly|approximately|approximate|rounded|estimated)\b", re.I)
_PARTIAL = re.compile(r"\b(?:including|for example|such as|among|others?|up to|at least|between|excluding|of which)\b|[<>=×*/]",re.I)
_RATIO = re.compile(r"(?<![\d.])(?:\d{1,3}(?:\.\d+)?\s*%?\s*[/：:]\s*\d{1,3}(?:\.\d+)?\s*%?)(?![\d/])")
_REMEDY = re.compile(r"\b(?:correct|fix|revise|replace|raise|reduce|adjust|change|reconcile|amend|should|must|actually|table (?:gives|implies|shows)|add up|sum to)\b",re.I)
_ASK = re.compile(r"\b(?:allocation|weights?|subtotals?|totals?|percentages?|ratios?|splits?|breakdown|sums?)\b",re.I)
_FROM_ROWS = re.compile(r"(?P<number>\d{1,3}(?:\.\d+)?)%\s+(?P<group>[\w-]+)\s+(?:across|comprising)\s+"
                        r"(?P<names>[\w-]+(?:\s*\+\s*[\w-]+)+)"
                        r"(?:,\s*(?P<other>\d{1,3}(?:\.\d+)?)%\s+(?P<label>[\w-]+))?",re.I)


def _table_rows(text):
    """Read single-percentage Markdown rows under a single percentage-bearing column."""
    tables = []
    for block in re.finditer(r"(?:^[ \t]*\|[^\n]+\|[ \t]*(?:\n|$)){3,}",text,re.M):
        matrix = [[cell.strip().strip("*_") for cell in line.strip().strip("|").split("|")]
                  for line in block[0].strip().splitlines()]
        headers, divider, *rows = matrix
        if not rows or not all(re.fullmatch(r":?-{2,}:?",x) for x in divider):
            continue
        for col,header in enumerate(headers):
            if not re.search(r"%|\b(?:weights?|allocation|shares?|percent(?:age)?|proportion)\b",header,re.I):
                continue
            for row in rows:
                if len(row)!=len(headers) or not (value := _PCT.fullmatch(row[col])):
                    continue
                label = " | ".join(cell for i,cell in enumerate(row) if cell and i!=col)
                if label:
                    tables.append({"label":label[:180],"percent":value["value"]})
    return tables


def _format(value):
    return format(value,"f").rstrip("0").rstrip(".") if "." in format(value,"f") else str(value)


def _result(quote,numbers,stated,approx):
    actual = sum(numbers)
    return {"excerpt":quote,"calculation":" + ".join(_format(n)+"%" for n in numbers)
            +" = "+_format(actual)+"%","computed":_format(actual),"stated":_format(stated),
            "exact":not approx,"matches":actual==stated}


def _calculations(text, rows):
    results = []
    for match in _CLAIM.finditer(text):
        parts = match["parts"].replace("**","").replace("__","")
        if _PARTIAL.search(parts) or re.search(r"\d\s*[-–]\s*\d",parts):
            continue
        terms = re.split(r"\s*\+\s*|\s+plus\s+",parts,flags=re.I)
        values = [_PCT.findall(term) for term in terms]
        if any(len(value)!=1 for value in values):
            continue
        if len(terms)==1:
            # A lone named row is a complete subtotal only when it is identified as
            # the sole component or the text explicitly equates it to this category.
            name = re.match(r"\s*([\w-]+)\s+\d",parts)
            if not re.search(r"\b(?:only|sole|is the)\b",parts,re.I) or not name or not any(
                    row["percent"]==values[0][0] and re.search(r"\b"+re.escape(name[1])+r"\b",row["label"],re.I)
                    for row in rows):
                continue
        numbers = [Decimal(value[0]) for value in values]
        stated = Decimal(_PCT.search(match["stated"])["value"])
        prefix = text[max(0,match.start()-55):match.start()]
        approx = bool(_APPROX.search(match[0]) or re.search(
            r"\b(?:estimated|approximate|rounded)\s+(?:[\w-]+\s+){0,2}$",prefix,re.I))
        results.append(_result(match[0],numbers,stated,approx))
    # Resolve explicit named membership to unique table rows on this version. Never
    # classify a row from its subject area (e.g. investment ticker or department name).
    def matches(name):
        return [i for i,row in enumerate(rows) if re.search(r"\b"+re.escape(name)+r"\b",row["label"],re.I)]
    for match in _FROM_ROWS.finditer(text):
        names = re.split(r"\s*\+\s*",match["names"])
        ids = [matches(n) for n in names]
        if any(len(items)!=1 for items in ids) or len(set(i[0] for i in ids)) != len(ids):
            continue
        selected = [x[0] for x in ids]
        approx = bool(_APPROX.search(text[max(0,match.start()-20):match.start()]))
        results.append(_result(match[0],[Decimal(rows[i]["percent"]) for i in selected],
                               Decimal(match["number"]),approx))
        if match["label"]:
            other = matches(match["label"])
            if len(other)==1 and other[0] not in selected and set([*selected,*other])==set(range(len(rows))):
                results.append(_result(match["other"]+"% "+match["label"],[Decimal(rows[other[0]]["percent"])],
                                       Decimal(match["other"]),approx))
    return results


def inspect(files, limited, amendment):
    evidence = {}
    baselines = {f["filename"]:f["text"] for f in files if f["use"]=="previous version for comparison"}
    for file in files:
        if file["use"] not in {"target","support"}:
            continue
        rows = _table_rows(file["text"])
        sums = _calculations(file["text"],rows)
        if limited:
            before = baselines.get(file["filename"])
            # An unchanged subtotal unrelated to the requested edit cannot block this review.
            sums = [s for s in sums if (before is not None and s["excerpt"] not in before)
                    or (_ASK.search(amendment) and (s["excerpt"] in amendment or
                        bool(set(_PCT.findall(s["excerpt"])).intersection(_PCT.findall(amendment)))))]
            if not sums:
                continue
        if sums or rows:
            evidence[file["alias"]] = {"use":file["use"],"calculations":sums,"table_rows":rows[:24]}
    return evidence


PROMPT = ("Use the attached percentage arithmetic for this exact file. A computed subtotal may only be "
          "used for its listed components. A table of weights alone does not establish the membership of "
          "each subgroup. When membership is ambiguous, ask the author to reconcile the named rows; "
          "do not suggest an unverified replacement split. Distinguish approximate weights and bounds.")


def apply(evidence,votes):
    for alias, finding in evidence.items():
        if finding["use"]!="target":
            continue
        vote = votes[alias]
        defects = [row for row in finding["calculations"] if row["exact"] and not row["matches"]]
        if defects:
            reasons = [f'{r["calculation"]}; the stated {r["stated"]}% disagrees. '
                       'Reconcile this subtotal and dependent statements with the same allocation rows.'
                       for r in defects]
            # Retain independent defects. Discard proposed arithmetic repairs that conflict with
            # the verified calculation; a later author should not receive two incompatible fixes.
            prior = [s for s in re.split(r"(?<=[.!?])\s+",vote["reason"]) if not _ASK.search(s)
                     and not _RATIO.search(s) and not _PCT.search(s)] if vote["verdict"]=="changes_requested" else []
            votes[alias] = {"verdict":"changes_requested","reason":" ".join([*reasons,*prior])[:2200],
                            "excerpt":defects[0]["excerpt"][:280]}
        elif vote["verdict"]=="changes_requested" and finding["table_rows"]:
            parts = re.split(r"(?<=[.!?])\s+",vote["reason"])
            for i,sentence in enumerate(parts):
                if not (_RATIO.search(sentence) and _REMEDY.search(sentence)):
                    continue
                pairs = [re.findall(r"\d+(?:\.\d+)?",m[0]) for m in _RATIO.finditer(sentence)]
                if not (re.search(r"\b(?:allocat\w*|weights?|table|subtotals?|shares?|split)\b",sentence,re.I)
                        and all(sum(Decimal(n) for n in pair)==100 for pair in pairs)):
                    continue
                checked = {r["computed"] for r in finding["calculations"] if r["exact"]}
                if all(set(pair).issubset(checked) for pair in pairs):
                    continue
                parts[i] = ("Reconcile the stated split against the named rows of this version. "
                            "Show which entries form each subtotal before specifying a replacement split.")
            votes[alias] = {**vote,"reason":" ".join(parts)}
