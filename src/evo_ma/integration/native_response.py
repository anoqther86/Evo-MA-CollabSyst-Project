"""Bounded response sizes for live classroom calls. The full work order still gates release."""
from copy import deepcopy


def shape(packet, schema, *, retry):
    """Constrain the next reply, never the list of actual obligations or its evidence."""
    if schema.get("title") != "ClassroomWorkAction":
        return schema
    branches = {b.get("title"):b for b in schema.get("oneOf", [])}
    if "Submit" in branches:
        names = packet.get("leader_order", {}).get("outputs", [])
        access = packet.get("file_access", {})
        ready = set(access.get("ready_exports", []))
        pending = [n for n in names if n not in ready]
        if not names:
            return schema
        from .native_strategy import writing_pair
        if not retry and pending==names and writing_pair(packet,names):
            packet["next_response"]=("Submit the two short assigned editions together if ready, as separate file "
                "bodies. Check each requested range separately. Preserve sources, qualifiers and disclosures "
                "in both editions. If unfinished, submit just the completed file.")
            return schema
        if not retry and len(pending)==1 and pending[0] in packet.get("table_output",{}).get("names",[]):
            packet["next_response"]={"focus":pending[0],"action":"Use submit_table with rows of text cells. "
                "Do not pre-escape cells for CSV. Include a summary and exact commissioned name."}
            return schema
        if not pending:
            packet["next_response"] = "Submit the ready exports by name now. Use files=[] and use_exports. Do not repeat their text."
        elif retry or len(names) > 1:
            note = ("Include kind=submit, summary and one complete file body in files. Prefer a short, directly usable implementation. "
                    "Submit unchanged ready_exports by name via use_exports. The host keeps partial submissions. "
                    "Preserve previous receipts and include no future file in this action.")
            if "Tool" in branches and "files.write" in packet["leader_order"].get("tools", []):
                note += (" For a large file write just one coherent section (under 3000 characters) via files.write. "
                         "Use the current draft hash for append_after_sha256 on continuation. "
                         "Finish and export the current file before starting another.")
            packet["next_response"] = {"focus":pending[0], "action":note}
        else:
            return schema
        # The native submit validator continues to validate names and hashes. Do not
        # remove any of the other actions (questions, revision, execution or lookup).
        schema = deepcopy(schema)
        branch = next(b for b in schema["oneOf"] if b.get("title") == "Submit")
        files = branch.get("properties", {}).get("files")
        if files is not None:
            files["maxItems"] = 1
    elif (retry or (packet.get("numeric_verification") and len(packet.get("review_targets",()))>1)) and "Review" in branches:
        packet["next_response"] = ("Produce one independent item for one outstanding review target. "
            "Include its required evidence and any calculations. Use exact target identifiers. "
            "Keep all prior valid votes. The remaining items can be checked on following turns. "
            "Only include recalculations for the single numeric file you are voting on, never another file.")
        schema = deepcopy(schema)
        branch = next(b for b in schema["oneOf"] if b.get("title") == "Review")
        items = branch.get("properties", {}).get("items")
        if items is not None:
            items["maxItems"] = 1
    return schema


def correction(schema):
    title = schema.get("title")
    stem = "Your previous JSON action reached the output-token limit. Return a smaller complete action. "
    if title == "WorkPlan":
        return stem + ("Return a minimal complete plan. Use short goals, acceptance tests and identifiers. "
                       "Delegate file content to the makers and keep an independent review.")
    if title == "ClassroomWorkAction":
        if any(b.get("title") == "Submit" for b in schema.get("oneOf", [])):
            return stem + ("Complete just one pending file or one files.write section. "
                           "Continue existing drafts using append_after_sha256. Keep received files and exports.")
        return stem + ("Review only one outstanding target at a time with its evidence. "
                       "Keep required execution and recalculation checks.")
    return stem + "Keep the requested evidence and reduce optional commentary."
