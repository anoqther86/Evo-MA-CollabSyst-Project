"""Recognise explicitly limited document comparisons in a leader's commissioned work order."""
import re


_EDIT = r"(?:change|edit|amendment|revision|formatting|wording|requested modification)s?"
_LIMIT = re.compile(r"\b"+_EDIT+r"(?:[- ](?:compliance|check|verification|comparison|review))?\s+only\b|"
                    r"\b(?:only|solely|limited to|exclusively)\s+(?:(?:check|assess|verify|compare|the|requested|specific)\s+){0,5}"
                    +_EDIT+r"\b|(?:只|仅)(?:核对|检查|确认|限于|比较).{0,12}(?:修改|删改|改动|措辞|格式)",re.I)
_SEPARATE = re.compile(r"\b(?:source accuracy|fact[- ]checking|factual accuracy|publication readiness)\b.{0,45}"
                       r"\b(?:separately|outside (?:this|the) scope|out of scope)\b",re.I)
_FULL = re.compile(r"\b(?:also|and)\s+(?:independently\s+)?(?:check|verify|assess|audit)\s+(?:all\s+)?"
                   r"(?:the\s+)?(?:facts|factual accuracy|sources|publication readiness)\b|"
                   r"同时.{0,8}(?:核对事实|核查来源|核实准确性)",re.I)


_WIDE = re.compile(r"\b(?:review|recheck|revisit|reassess|audit|verify|fact[- ]?check)\s+"
                   r"(?:(?:the|this|its|all|entire|whole|complete|full|current|final|of)\s+){1,6}"
                   r"(?:report|package|delivery|product|document|sources?|facts?|claims?|requirements?)\b|"
                   r"\b(?:full|comprehensive|whole[- ]document)\s+(?:independent\s+)?(?:review|audit|reassessment)\b", re.I)


def requests_full_review(feedback):
    return bool(_WIDE.search(feedback) and not edits_only(feedback))


_RELEASE_REVIEW = re.compile(r"\b(?:full|complete|independent|whole[- ]document)\s+(?:factual\s+)?"
                             r"(?:review|audit|verification)\b.{0,65}\b(?:before (?:release|publication|delivery)|"
                             r"(?:each|every) (?:revision|version|release))\b|"
                             r"\b(?:each|every) (?:revision|version|release)\b.{0,55}\b(?:full|independent) review\b",
                             re.I)


def mandatory_release_review(criteria):
    return any(_RELEASE_REVIEW.search(text) for text in criteria)


def edits_only(goal):
    return bool(not _FULL.search(goal) and (_LIMIT.search(goal) or
                _SEPARATE.search(goal) and re.search(_EDIT+r"|原稿|改稿",goal,re.I)))


INSTRUCTIONS = """Check compliance with the specifically commissioned edits only. Compare each target with the
original of the same product. Identify the actual requested deletions/changes and preservation of unaffected
content. Use a literal excerpt from each current version. Cite unmatched requested wording or concrete remaining
material in a return. Treat originals as comparison baselines. A pass certifies only the requested changes.
Also check substantive regressions introduced by the revision (e.g. an omitted file, changed number,
lost risk disclosure or new unsupported claim). Keep the requested change distinct from its surrounding
unchanged text. Record optional improvements and pre-existing issues outside this edit in pass_with_notes
with the limitation and reason. A material regression or unmet requested edit requires changes_requested.
Do not certify or demand unrelated external facts within this work order."""
