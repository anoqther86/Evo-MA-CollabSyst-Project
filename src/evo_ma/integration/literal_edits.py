"""Apply independent literal edits to one immutable UTF-8 base."""


def apply_edits(original, edits):
    if not isinstance(edits, list) or not 1 <= len(edits) <= 24:
        raise ValueError("Supply between one and 24 literal edits.")
    spans = []
    for edit in edits:
        if (not isinstance(edit, dict) or set(edit) != {"old", "new"}
                or not isinstance(edit["old"], str) or not edit["old"]
                or not isinstance(edit["new"], str) or edit["old"] == edit["new"]):
            raise ValueError("Each edit needs a nonempty old string and a different new string.")
        start = original.find(edit["old"])
        if start < 0 or start != original.rfind(edit["old"]):
            raise ValueError(f"Use a unique literal anchor from the current file for {edit['old'][:95]!r}.")
        spans.append((start, start + len(edit["old"]), edit["new"]))
    pieces = []
    cursor = 0
    for start, end, replacement in sorted(spans):
        if start < cursor:
            raise ValueError("Overlapping edits must be combined into one replacement.")
        pieces.extend((original[cursor:start], replacement))
        cursor = end
    pieces.append(original[cursor:])
    return "".join(pieces)
