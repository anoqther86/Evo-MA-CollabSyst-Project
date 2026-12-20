"""Targeted correction of recoverable member actions, never of a permission or final signoff."""
import re


def instruction(stage, reason):
    if stage=="review":
        if re.search(r"recalculat|validation error[s]? for Calculation|numeric cell|[Uu]se a listed table|operand|disclosed choice|precision",reason,re.I):
            return ("Isolate a single numeric file. For pass include recalculations keyed by its filename, "
                    "with timing, inputs grounded by ref or choice, stages, all table columns or observations. "
                    "If the source or timing cannot be supported, identify the actual defective passage, "
                    "quote it verbatim and specify a correction with verdict revise. Do not claim unchecked math.")
        if re.search(r"blocking finding|failed_request_id|current_excerpt|quoted passage|per-file findings|targeted repair|independent item|exact version|on the current target versions",reason,re.I):
            return ("Re-open one outstanding version only. Resolve contradictions before voting. Check the "
                    "observed behavior against an acceptance criterion. For a defect use revise, give the fix "
                    "and quote current_excerpt from that file or cite a scoped failure ID. For persistence "
                    "use one shared-directory replay. Do not infer failure from two fresh directories. "
                    "A pass must match all evidence and cannot have an unresolved blocker.")
    if stage=="produce" and re.search(r"commissioned|ready_exports|submit precisely|validation error for Submit|draft path|files\.write section",reason,re.I):
        return ("Return one complete commissioned output with kind=submit, summary and files=[{name,text}]. "
                "Use files=[] and use_exports only for a current ready export. Never re-create an input, "
                "test fixture or another member's assignment. Preserve prior receipts.")
    return ""


def recover(run, message, remaining, transport):
    """One last scoped correction per work order. No time extension or re-dispatch."""
    if run.get("status")!="WORKING" or not run.get("decision_retry") or remaining<40 or transport:
        return ""
    order=next((o for o in run["orders"] if o["status"]!="done"),None)
    if (not order or order.get("focused_correction_used") or not run.get("pending_recovery")
            or run["pending_recovery"].get("order")!=order["id"]):
        return ""
    advice=instruction(order["capability"],message)
    if not advice:
        return ""
    order["focused_correction_used"]=True
    run["split_response"]=True
    run["decision_retry"]=advice+" Validation failure: "+message[:400]
    return order["id"]
