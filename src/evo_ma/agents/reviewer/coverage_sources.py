"""Identify supplied files which can substantiate a missing detail in a report."""
from collections import Counter
from hashlib import sha256

from evo_ma.agents.evidence import quote_matches, source_evidence
from evo_ma.agents.local_materials import material_assigned_here

from .evidence_screen import source_time_risk
from .report_registry import _SOURCE


def _assigned_files(task, context, sources, temporal_policy):
    request_counts = Counter(ob.request_id for ob in context.observations)
    observations = {ob.request_id: ob for ob in context.observations}
    event_counts = Counter(event for source in sources for event in source.evidence_event_ids)
    reviewed = {ref.sha256 for ref in task.inputs}
    available = []
    for source in sources:
        if (source.partial or request_counts[source.request_id] != 1
                or len(source.evidence_event_ids) != 1 or any(event_counts[e] != 1 for e in source.evidence_event_ids)):
            continue
        ob = observations[source.request_id]
        data = ob.payload["data"]
        if (data.get("tool_name") != "task.material" or data.get("material_kind") != "artifact"
                or not material_assigned_here(task, context, ob)
                or (data["run_id"], data["source_task_id"]) == (task.run_id, task.task_id)
                or data.get("sha256") in reviewed
                or source_time_risk([source], temporal_policy)):
            continue
        available.append((data, source))
    return sorted(available, key=lambda row: (row[0]["source_id"], row[1].request_id))


def extra_coverage_sources(task, context, sources, bindings, temporal_policy):
    """Index authenticated, uncited files; preserve historical within-packet IDs."""
    cited = {source.request_id for source in bindings.values()}
    available = [row for row in _assigned_files(task, context, sources, temporal_policy)
                 if row[1].request_id not in cited]
    # The slash is outside the report claim ID alphabet. Receipt ordering in a
    # controller packet cannot change the ID used in a correction.
    return {f"material/{index}": source for index, (_, source) in enumerate(available, 1)}


def coverage_source_catalog(task, context, bindings, extra_sources, report_texts, temporal_policy):
    """Describe eligible sources separately from the claims that happened to cite them.

    An appendix label is a usable alias only when the pinned candidate bytes
    bind that exact URL and event to a unique eligible source. A label in the
    document cannot mint a source or lend the document its own authority.
    """
    if (len(report_texts) != 1 or len(task.inputs) != 1
            or sha256(report_texts[0].encode()).hexdigest() != task.inputs[0].sha256):
        return {}, {}
    keys = {}
    for key, source in {**bindings, **extra_sources}.items():
        keys.setdefault(source.request_id, key)
    available = [(data, src) for data, src in _assigned_files(task, context, source_evidence(context), temporal_policy)
                 if src.request_id in keys]
    if len(available) > 16:
        # Excerpt-only selection must consider the complete eligible set. A
        # truncated catalog could hide a second source with an identical phrase.
        return {}, {}
    labels = {}
    lines = report_texts[0].splitlines()
    headings = [i for i, line in enumerate(lines) if line in {"## Evidence", "## 证据"}]
    if len(headings) == 1:
        for line in lines[headings[0]+1:]:
            match = _SOURCE.fullmatch(line)
            if match:
                labels.setdefault(match[1], []).append((match[2], match[3]))
    aliases = {}
    for label, refs in labels.items():
        matches = [keys[src.request_id] for _, src in available if len(refs) == 1
                   and refs[0][0] in src.urls and refs[0][1] in src.evidence_event_ids]
        aliases[label] = matches[0] if len(matches) == 1 else None

    catalog = {}
    for data, source in available:
        key = keys[source.request_id]
        # Source identity includes the immutable ref, author assignment and byte
        # hash. The short identifier fits the existing judgment schema.
        material_id = "material/" + data["source_id"].rsplit(":", 1)[-1][:48]
        if material_id in aliases:
            aliases[material_id] = None
            catalog.pop(material_id, None)
            continue
        aliases[material_id] = key
        catalog[material_id] = {"title": str(data.get("title") or "")[:120],
            "report_labels": [label for label in labels if aliases[label] == key][:16],
            "source_event": next(iter(source.evidence_event_ids)),
            "excerpt": source.text[:400]}
    return catalog, aliases


def resolve_coverage_id(source_id, excerpt, bindings, extra_sources, aliases):
    """Use a declared ID with matching bytes, or an independently unique literal excerpt."""
    sources = {**bindings, **extra_sources}
    if source_id is not None:
        key = aliases.get(source_id, source_id)
        if (source_id in sources and key != source_id and
                (key not in sources or sources[key].request_id != sources[source_id].request_id)):
            return None
        return key if key in sources and excerpt and quote_matches(excerpt, sources[key].text) else None
    if not excerpt or not excerpt.strip():
        return None
    # Only eligible, assigned source files receive a material ID in aliases.
    independent = {key for alias, key in aliases.items() if alias.startswith("material/") and key in sources}
    matches = {sources[key].request_id: key for key in independent if quote_matches(excerpt, sources[key].text)}
    return next(iter(matches.values())) if len(matches) == 1 else None
