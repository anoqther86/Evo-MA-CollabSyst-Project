"""Identify supplied files which can substantiate a missing detail in a report."""
from collections import Counter

from .evidence_screen import source_time_risk


def extra_coverage_sources(task, context, sources, bindings, temporal_policy):
    """Index eligible uncited source receipts without making them report answers.

    The caller supplies the verified sources from source_evidence and the
    existing citation bindings. A course review receives source materials from
    an earlier role in the same run and scope, alongside the report being read.
    """
    request_counts = Counter(ob.request_id for ob in context.observations)
    observations = {ob.request_id: ob for ob in context.observations}
    event_counts = Counter(event for source in sources for event in source.evidence_event_ids)
    reviewed = {ref.sha256 for ref in task.inputs}
    cited = {source.request_id for source in bindings.values()}
    available = []
    for source in sources:
        if (source.request_id in cited or source.partial or request_counts[source.request_id] != 1
                or len(source.evidence_event_ids) != 1 or any(event_counts[e] != 1 for e in source.evidence_event_ids)):
            continue
        data = observations[source.request_id].payload["data"]
        if (data.get("tool_name") != "task.material" or data.get("material_kind") != "artifact"
                or data.get("run_id") != task.run_id or data.get("scope_id") != task.scope_id
                or data.get("source_task_id") == task.task_id or data.get("sha256") in reviewed
                or source_time_risk([source], temporal_policy)):
            continue
        available.append((data["source_id"], source))
    # The slash is outside the report claim ID alphabet. Receipt ordering in a
    # controller packet cannot change the ID used in a correction.
    available.sort(key=lambda item: (item[0], item[1].request_id))
    return {f"material/{index}": source for index, (_, source) in enumerate(available, 1)}
