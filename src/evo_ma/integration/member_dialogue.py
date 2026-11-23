"""One bounded, tool-free conversational turn of an existing roster member."""
from evo_ma.contracts import validate_reply


PRESENTATION_EDITS = {"sentence_case": "Use sentence case for headings.", "number_headings": "Number the headings.",
                      "bullet_list": "Use bullets for the list.", "trim_whitespace": "Trim trailing whitespace."}


class MemberDialogue:
    def private_turn(self, task, context, services):
        packet = context.scenario["member_dialogue"]
        if not task.scope_id.startswith("private:" + task.assigned_agent + ":"):
            raise ValueError("Conversation recipient mismatch")
        action = packet["action"]
        properties = {"answer": {"type": "string"}}
        if action == "classify":
            properties["decision"] = {"enum": ["direct", "escalate"]}
            properties["operation"] = {"enum": [*PRESENTATION_EDITS, "other"]}
            properties["single_local_edit"] = {"type": "boolean"}
        elif action == "decide":
            properties["decision"] = {"enum": ["approve", "decline"]}
        elif action != "answer":
            raise ValueError("Unknown conversation request")
        schema = {"type": "object", "properties": properties, "required": list(properties),
                  "additionalProperties": False}
        result = services.model.generate_json(packet["messages"], schema, context.remaining_budget)
        if not result.ok:
            raise RuntimeError("Member conversation provider failed")
        data = result.content or {}
        if set(data) != set(properties) or not isinstance(data["answer"], str) or not data["answer"].strip():
            raise ValueError("Missing conversation reply")
        if action != "answer" and data["decision"] not in properties["decision"]["enum"]:
            raise ValueError("Invalid conversation decision")
        if action == "classify" and (data["operation"] not in properties["operation"]["enum"]
                                     or type(data["single_local_edit"]) is not bool):
            raise ValueError("Invalid presentation change")
        return validate_reply({"task_id": task.task_id, "kind": "submit", "payload": {"result_type": "answer",
            "summary": data["answer"], "artifact_refs": [], "evidence_event_ids": []},
            "resume_state": {key: data[key] for key in data if key != "answer"}}, task, context)
