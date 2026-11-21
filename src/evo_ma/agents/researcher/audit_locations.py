"""Locate literal assertion parts within their own quotations for the model's review."""

import re

from evo_ma.contracts import canonical_json


def literal_part_locations(claims, catalog):
    quotes = {claim["claim_id"]: claim["quote"] for claim in claims}
    locations = []
    for row in catalog:
        identifier = row["claim_id"]
        quote = quotes[identifier]
        for index, part in enumerate(row["statement_parts"]):
            words = part.strip().rstrip(".,;:!?，。；：！？").split()
            if sum(map(len, words)) < 12:
                continue
            # Retain internal punctuation and word boundaries. Match raw source
            # characters so every displayed excerpt can be traced to the quote.
            pattern = r"(?<![\w-])" + r"\s+".join(map(re.escape, words)) + r"(?![\w-])"
            matches = list(re.finditer(pattern, quote, re.IGNORECASE))
            if len(matches) != 1:
                continue
            match = matches[0]
            line_start = quote.rfind("\n", 0, match.start()) + 1
            start = quote.rfind("\n", 0, max(0, line_start - 1)) + 1
            end = quote.find("\n", match.end())
            if end >= 0:
                end = quote.find("\n", end + 1)
            context = quote[start:end if end >= 0 else len(quote)]
            # Keep the full containing line and its neighboring lines or omit
            # the hint; clipping a qualifier could invert a quoted rule.
            if len(context.encode("utf-8")) > 1200:
                continue
            location = {"claim_id": identifier, "part_index": index,
                        "matched_text": match.group(), "source_context": context}
            if len(canonical_json([*locations, location]).encode("utf-8")) <= 4096:
                locations.append(location)
            if len(locations) >= 12:
                return locations
    return locations
