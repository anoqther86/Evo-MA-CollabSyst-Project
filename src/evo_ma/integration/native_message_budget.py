"""Skip re-sending derivable fields on the provider copy. Keep evidence and the schema unchanged locally."""
from copy import deepcopy
from evo_ma.contracts import canonical_json
from .native_compact import compact_schema

NUMERIC={"CaseAudit","ModelInputs","Proposal","ReportBody","Phase","FormulaFix","Interpretation",
         "PhaseCorrection","ModelLayout","TestRepair"}


def compact_numeric(packet,schema,system):
    kind=schema.get("title")
    if kind not in NUMERIC:return packet,schema,{}
    data=deepcopy(packet)
    role=data.get("your_teacher_role",{})
    if role.get("instructions") and system.startswith(role["instructions"]+"\n\n"):
        role.pop("instructions")
    if kind=="ReportBody":
        feedback=data.get("current_feedback")
        if isinstance(feedback,dict) and feedback.get("previous_prose")==data.get("previous_prose"):
            data.pop("previous_prose",None)
    if kind=="CaseAudit":
        # The triggering cell values, exact formulas, cited passages and ALL stages remain visible.
        for record in data.get("checkpoints",{}).values():
            if (record.get("table") and record.get("displayed")==record.get("repeat") and data.get("tables")
                    and all(str(v) in "\n".join(data["tables"]) for v in record.get("terminal",{}).values())):
                record.pop("terminal",None)
    spec=compact_schema(schema)
    before=len(canonical_json([packet,schema]).encode())
    after=len(canonical_json([data,spec]).encode())
    if after>=before:return packet,schema,{}
    return data,spec,dict(before_bytes=before,after_bytes=after,duplicate_receipts=0,component=kind)


def shorten_draft_history(data):
    """Only an author with a fresh, successful read of its own latest local bytes."""
    order=data.get("leader_order",{})
    if order.get("capability")!="produce" or "files.read" not in order.get("tools",()):return
    current=data.get("file_access",{}).get("draft_hashes",{})
    seen={}
    for observation in reversed(data.get("tool_observations",[])):
        if observation.get("tool")!="files.read":continue
        row=observation.get("result") or {}
        name=row.get("name")
        if (not row.get("ok") or not row.get("sha256") or not row.get("text") or row.get("truncated")
                or name not in order.get("outputs",()) or name not in current):continue
        if row["sha256"]==current[name] and name not in seen:
            seen[name]=row["sha256"]
        elif name in seen:
            # The earlier edition and receipts are still archived. Keep the current body in full.
            row.pop("text")
            row["newer_local_read_sha256"]=seen[name]
