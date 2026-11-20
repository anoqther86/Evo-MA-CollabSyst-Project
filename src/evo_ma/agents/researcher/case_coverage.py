"""Structural coverage for explicitly distributive questions. Never establishes entailment."""
import re
from unicodedata import normalize


_COUNT = {"两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6}
_CN = re.compile(
    r"(?P<cases>[^。！？?：:\n]{2,220}?)(?P<count>[二两三四五六2-6])种(?:情形|情况|模式|场景|条件|策略)"
    r"(?:下|中)[，,]\s*(?P<events>[^。！？?；;\n]{2,140}?)分别")
_EN = re.compile(
    r"\bfor each (?:of )?(?:(?:the )?(?:following )?(?:modes?|cases?|settings?|conditions?|scenarios?|strateg(?:y|ies))\s*:?\s+)?"
    r"(?P<cases>[^.;!?\n]{2,220}?),?\s+(?:explain|compare|describe|report|determine|state|give)\s+"
    r"(?:(?:the |what |how )?[^.;!?\n]{0,85}?\b(?:on|at|upon|during|after|before)\s+)"
    r"(?P<events>[^.;!?\n]{2,140})", re.I)
_SEPARATORS = re.compile(r"\s*(?:[、，,]|以及|和|与|\band\b)\s*", re.I)
_OPTIONS = re.compile(r"两种做法|两种方法|两种方式|后者|前者|[后前]一种(?:做法|方法|方式|选项)|\b(?:either|latter|former|alternatives)\b", re.I)
_SWITCH = re.compile(r"(?<=[。！？?!；;])|(?<=\.)\s+|\n+|,?\s+whereas\s+|,\s*(?:while|but)\s+|，(?:而|但)|"
                     r"[,，](?=[^，,;；]{0,40}(?:未|没有|no data|unknown|not covered))", re.I)
_CHOOSE = re.compile(r"或(?:者)?|后者|前者|\b(?:or|the latter|the former)\b", re.I)
_GROUP = re.compile(r"[，,]\s*(?:以及|还有|as well as\b|and also\b)\s*", re.I)
_PAIR_GAP = re.compile(
    r"(?:这些|上述|以上)?(?:题目要求的|列出的)?(?:配对|组合)(?:均|皆)?(?:缺少|缺乏|未获|尚无|未知)|"
    r"[:：]\s*(?:无证据|缺少|缺乏|尚未|暂无|no (?:data|evidence)|unresolved)|"
    r"(?:[,;:]?\s*(?:these (?:pairs|combinations)\s+)?(?:lack evidence|have no (?:data|evidence)|are unresolved))\b", re.I)
_CONTEXT_EXIT = re.compile(
    r"\b(?:context(?:\s+manager)?\s+exits?|exit(?:s|ing)?\s+(?:from\s+)?(?:the\s+)?(?:context manager|with block))\b|"
    r"(?:退出|离开)\s*(?:with|上下文(?:管理器)?)|上下文(?:管理器)?(?:的)?退出", re.I)
_NORMAL_EXIT = re.compile(r"(?<!不)正常|\b(?:normal(?:ly)?|nonexceptional)\b", re.I)
_EXCEPTIONAL_EXIT = re.compile(r"异常|不正常|\b(?:abnormal(?:ly)?|exceptional(?:ly)?|on (?:an? )?(?:error|exception))\b", re.I)
_EXEMPTION = re.compile(r"\b(?:except|excluding|skip)\b|排除|免于比较|不用比较|不必比较|无需比较|跳过|除.{1,30}(?:之外|以外)")
_ASSIGN = re.compile(r"(?<![a-z0-9_])([a-z_][a-z0-9_]*)\s*=\s*([a-z0-9_]+)", re.I)
_SPELLED_SETTING = re.compile(
    r"(?<![a-z0-9_])([a-z_][a-z0-9_]*)\s*(?:(?:参数)?\s*(?:设(?:置)?[为成]|置为|为)|"
    r"(?:parameter\s+)?to (?:be )?|(?:is|was) (?:set to )?)\s*(true|false|null|none|\d+)(?![a-z0-9_])", re.I)
_OPEN = re.compile(r"未(?:涉及|覆盖|说明|回答|描述|核实|核验|确定|证实)|未.{0,22}(?:给出|作说明)|不清楚|未知|没有(?:资料|数据|证据)|"
                   r"\b(?:unknown|unverified|unaddressed|unresolved|not (?:covered|addressed|specified|established|documented)|"
                   r"no (?:data|evidence|information)|(?:does not|doesn't) (?:say|specify|establish|document))\b", re.I)
_SOURCE = re.compile(r"引文|文档|规范|原文|(?:该|此|这|本)句|"
                     r"\b(?:documentation|document|specification|spec|passage|quote|manual|source|(?:this|that|quoted) sentence)\b", re.I)
_BOUNDARY = re.compile(r"保证|承诺|\bguarantee|\bspecif(?:y|ied|ies)\b|"
                       r"未(?:就|对).{1,40}是否.{1,20}作说明|未描述.{1,30}的行为", re.I)
_GENERIC_GAP = re.compile(r"没有(?:数据|资料)|无数据|本报告.{0,8}(?:未覆盖|未涉及)|\bno (?:data|information)\b|"
                          r"\b(?:report|we) (?:does not|do not|did not|has not|have not) (?:cover|discuss|investigate)", re.I)
_BOUNDARY_REQUEST = re.compile(r"保证边界|证据边界|文档.{0,15}(?:未说明|不保证)|"
                               r"\b(?:guarantee boundaries|limits? of (?:the )?(?:evidence|guarantees?)|"
                               r"(?:source|documentation|specification) (?:does not|doesn't) (?:specify|guarantee))\b", re.I)
_BOILERPLATE = re.compile(r"\b(?:at|on|under|when|and|or|the|both|in|for|of|upon|during|after|before|events?|modes?|cases?|"
                          r"include[sd]?|list(?:s|ed)?|are|is|covers?|covered|documented|discussed|addressed|consider(?:ed)?|"
                          r"respectively|applies|to|settings?)\b|"
                          r"分别|包括|以下|如下|涉及|事件|模式|参数|情形|情况|阶段|正常|已?覆盖|已?讨论|已?列出|当|时|在|后|前|下|和|与|或|且|及|均|为|、|的|有", re.I)


def _labels(text):
    values = []
    # A conjunction between assignments belongs to one setting when the list
    # already uses explicit item separators (such as A、B、x=1 和 y=2).
    joins = []
    def protect(match):
        if match[1].lower() == match[4].lower():
            return match[0]
        joins.append(match[3])
        return match[1] + match[2] + f"~{len(joins)}~"
    if re.search(r"[、，,]", text):
        text = re.sub(r"([a-z0-9_]+)(\s*=\s*[a-z0-9_]+)(\s*(?:和|与|\band\b)\s*)(?=([a-z0-9_]+)\s*=)",
                      protect, text, flags=re.I)
    for raw in _SEPARATORS.split(text.strip(" \t,:：，")):
        for i, join in enumerate(joins, 1):
            raw = raw.replace(f"~{i}~", join)
        label = re.sub(r"^(?:(?:upon|on|at|during|after|before|the)\s+)+", "", raw.strip(" `'\"[]"), flags=re.I)
        if label:
            values.append(label)
    if not 2 <= len(values) <= 6 or len(set(values)) != len(values) or any(len(v) > 72 for v in values):
        return ()
    return tuple(values)


def case_event_axes(task):
    """Infer no cross-product without an explicit, unambiguous distributive clause."""
    texts = [task.goal, *task.acceptance]
    if any(_EXEMPTION.search(s.lower()) for s in texts):
        return None
    axes = []
    for text in texts:
        for rx in (_CN, _EN):
            for match in rx.finditer(text):
                cases = match["cases"]
                events = match["events"]
                if rx is _CN:
                    cases = re.sub(r"^.*(?:请比较|请对比|请说明|请描述|请分析|比较|对比)", "", cases)
                elif re.search(r"\brespectively\b", events, re.I):
                    # In two parallel lists this can ask for ordered pairs.
                    # "Both" explicitly distributes the events over each case.
                    if not re.match(r"both\s+", events, re.I) or not re.search(r"\brespectively\s*$", events, re.I):
                        continue
                    events = re.sub(r",?\s+respectively\s*$", "", events, flags=re.I)
                if rx is _EN:
                    events = re.sub(r"^both\s+", "", events, flags=re.I)
                cases, events = _labels(cases), _labels(events)
                if not cases or not events or len(cases) * len(events) > 24:
                    continue
                if rx is _CN and _COUNT.get(match["count"], int(match["count"]) if match["count"].isdigit() else 0) != len(cases):
                    continue
                if (cases, events) not in axes:
                    axes.append((cases, events))
    return axes[0] if len(axes) == 1 else None


def _key(value):
    value = normalize("NFKC", value).lower().replace("`", "")
    return re.sub(r"\s+", " ", value).strip()


def _terms(label, *, event):
    text = _key(label)
    if event:
        text = re.sub(r"^(?:正常|对象|文件|the\s+)|(?:文件|对象)$", "", text)
        text = re.sub(r"\s*with\s*$", "", text)
    return text.removesuffix("参数") or _key(label)


def _mentions(text, label, *, event=False, distinguish=False):
    text = _key(text)
    assignments = _ASSIGN.findall(_key(label))
    if assignments:
        return set(assignments) <= set(_ASSIGN.findall(text) + _SPELLED_SETTING.findall(text))
    if event and _CONTEXT_EXIT.search(label):
        if not _CONTEXT_EXIT.search(text):
            return False
        normal, exceptional = _NORMAL_EXIT.search(label), _EXCEPTIONAL_EXIT.search(label)
        if normal and _EXCEPTIONAL_EXIT.search(text):
            if not re.search(r"(?<!不)正常(?:退出|离开)|\b(?:normal|nonexceptional) context(?: manager)? exit|"
                             r"\bcontext(?: manager)? exits? normally\b", text, re.I):
                return False
        if exceptional and not _EXCEPTIONAL_EXIT.search(text):
            return False
        # An unrestricted context-manager exit includes a normal exit. Keep
        # competing requested subtypes separate and never match a process exit.
        return not distinguish or not normal or bool(_NORMAL_EXIT.search(text))
    token = _key(label) if distinguish else _terms(label, event=event)
    if re.fullmatch(r"[a-z0-9_ -]+", token):
        return bool(re.search(r"(?<![a-z0-9_])" + re.escape(token) + r"(?![a-z0-9_])", text))
    return token in text


def requests_source_boundary(task):
    return any(_BOUNDARY_REQUEST.search(s) for s in [task.goal, *task.acceptance])


def _declared_pair_list(sentence, cases, events):
    """Bind a shared gap predicate to individually named case/event pairs only."""
    predicate = _PAIR_GAP.search(sentence)
    if not predicate:
        return None
    items = re.split(r"[、，,]|以及|\band\b", sentence[:predicate.start()].strip(" ,，:："), flags=re.I)
    if len(items) < 2 or not all(re.search(r"[-–—:：×→]", item) for item in items):
        return None
    def compact(value):
        return re.sub(r"\s+", "", _key(value))
    labels = {compact(case + sep + event): (case, event)
              for case in cases for event in events for sep in "-–—:×→"}
    return {labels[key] for item in items if (key := compact(item)) in labels}


def unrecorded_cells(axes, claims, handoff, *, boundary_answers=False):
    """Match only the authored explanation for a case, never a nearby quote or a different option."""
    if not axes:
        return []
    cases, events = axes
    covered = set()
    keys = [_terms(event, event=True) for event in events]
    def rows_for(text):
        return {case for case in cases if _mentions(text, case)}

    def event_names(text):
        return [event for event, key in zip(events, keys)
                if _mentions(text, event, event=True, distinguish=keys.count(key) > 1)]

    def remaining_words(clause):
        residual = _ASSIGN.sub("", _key(clause))
        residual = _SPELLED_SETTING.sub("", residual)
        if any(_CONTEXT_EXIT.search(event) for event in events):
            residual = _CONTEXT_EXIT.sub("", residual)
            residual = _NORMAL_EXIT.sub("", _EXCEPTIONAL_EXIT.sub("", residual))
        for label in (*cases, *events):
            residual = residual.replace(_key(label), "").replace(_terms(label, event=label in events), "")
        return re.search(r"[a-z0-9\u3400-\u9fff]", _BOILERPLATE.sub("", residual))

    def record(text, inherited=(), *, source_case=(), gap=False):
        options = _OPTIONS.search(text)
        current = set(inherited) if not options else set()
        source_owner = set(source_case) if not options else set()
        for sentence in _SWITCH.split(text):
            for clause in (_CHOOSE.split(sentence) if options else [sentence]):
                if options:
                    current = set()
                    source_owner = set()
                named = rows_for(clause)
                if named:
                    if named != current:
                        source_owner = set()
                    current = named
                if _SOURCE.search(clause):
                    source_owner = set(current)
                if not clause.strip() or clause.rstrip().endswith(("?", "？")):
                    continue
                # An open question belongs in a declared gap. A precisely scoped
                # source limitation may itself answer a request about evidence limits.
                concrete_boundary = (boundary_answers and current and current == source_owner
                                     and _BOUNDARY.search(clause) and not _GENERIC_GAP.search(clause))
                if not gap and _OPEN.search(clause) and not concrete_boundary:
                    continue
                if not remaining_words(clause):
                    continue
                shared = re.search(r"\bboth\b|\ball (?:modes|cases)\b|(?:二者|两者|均|皆)", clause, re.I)
                if len(current) == 1 or shared:
                    covered.update((case, event) for case in current for event in event_names(clause))
        return source_owner

    for claim in claims:
        statement = claim["statement"]
        owners = rows_for(statement)
        owners = owners if len(owners) == 1 and not _OPTIONS.search(statement) else set()
        attributed = record(statement)
        record(claim["limitations"], owners, source_case=owners & attributed)
    for gap in (handoff or {}).get("gaps", []):
        # A list with one shared predicate cannot be treated as a sentence
        # about all listed conditions and all events. Preserve other prose.
        sentences = re.split(r"(?<=[。!?；;])\s*", gap["reason"])
        ordinary = []
        for sentence in sentences:
            listed = _declared_pair_list(sentence, cases, events)
            if listed is None:
                ordinary.append(sentence)
            else:
                covered.update(listed)
        record(" ".join(ordinary), gap=True)
        # "A at x/y, as well as B at z, have no evidence." The shared
        # predicate applies to the listed pairs rather than all A/B × x/y/z.
        for sentence in re.split(r"[。.?!；;\n]", gap["reason"]):
            scopes = _GROUP.split(sentence)
            if len(scopes) < 2:
                continue
            tail = re.split(r"[,，]", scopes[-1])
            if len(tail) < 2 or not _OPEN.search(tail[-1]) or rows_for(tail[-1]):
                continue
            scopes[-1] = ",".join(tail[:-1])
            if all(len(rows_for(group)) == 1 and event_names(group) and not remaining_words(group) for group in scopes):
                for group in scopes:
                    covered.update((case, event) for case in rows_for(group) for event in event_names(group))
    return [{"case": case, "event": event} for case in cases for event in events if (case, event) not in covered]


class CaseCoverageError(ValueError):
    code = "CASE_EVENT_COVERAGE_MISSING"

    def __init__(self, cells, candidate):
        self.cells = cells
        self.candidate = candidate
        super().__init__("Requested case/event combinations lack an explicit answer or evidence boundary.")
