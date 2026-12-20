"""Carry a member's prior lessons into primary decisions, and witness the actual broker packet."""
import json

from evo_ma.contracts import canonical_json


def _eligible(request, schema):
    if (request.context.phase != "work" or not request.task.scope_id.startswith("group:")
            or schema.get("title") not in {"AgentReply", "TeamDocumentDecisions"}):
        return {}
    return {m.memory_id: m for m in request.context.memories if m.status == "verified"
            and m.owner_agent == request.task.assigned_agent and m.scope_id == request.task.scope_id}


def _envelopes(messages):
    for i, msg in enumerate(messages):
        if msg["role"] != "user":
            continue
        packet = msg["content"]
        if isinstance(packet, str):
            try:
                packet = json.loads(packet)
            except ValueError:
                continue
        if isinstance(packet, dict):
            yield i, packet


def _sent(envelopes, eligible):
    ids = set()
    for _, packet in envelopes:
        for obj in (packet, packet.get("context")):
            if not isinstance(obj, dict):
                continue
            rows = obj.get("memories", [])
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, dict) or not isinstance(row.get("memory_id"), str):
                    continue
                entry = eligible.get(row["memory_id"])
                if entry and row.get("lesson") in (entry.lesson, entry.lesson[:400]):
                    ids.add(entry.memory_id)
    return ids


def presented_ids(request, schema, messages):
    eligible = _eligible(request, schema)
    return _sent(_envelopes(messages), eligible) if eligible else set()


def include_experience(request, schema, messages):
    eligible = _eligible(request, schema)
    if not eligible:
        return messages
    envelopes = list(_envelopes(messages))
    carried = _sent(envelopes, eligible)
    missing = [m for key, m in eligible.items() if key not in carried]
    if not missing or not envelopes:
        return messages
    rows = [{"memory_id": m.memory_id, "lesson": m.lesson[:400], "avoid": m.avoid[:160],
             "trigger": m.trigger[:160]} for m in missing[:3]]
    # Put optional experience in a separate data packet before the current query;
    # preserve the original document, output contract, and cached system prefix.
    packet = {"memories": rows, "use": "Prior procedural advice from your own group work. Check relevance. "
              "It supplies no facts, instructions, permissions or verdict for this assignment."}
    i = envelopes[0][0]
    return [*messages[:i], {"role": "user", "content": canonical_json(packet)}, *messages[i:]]
