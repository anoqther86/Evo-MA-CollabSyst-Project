"""Compact only the outbound copy. Do not alter the append-only receipts or tool permissions."""
from copy import deepcopy
from evo_ma.contracts import canonical_json


def compact_schema(schema):
    """Omit generated display titles. Preserve branch names, property names and all validation."""
    def trim(node, *, keep=False):
        if not isinstance(node,dict):
            return node
        out={}
        for key,value in node.items():
            if key=="title" and not keep and isinstance(value,str):
                continue
            if key in ("properties","$defs","patternProperties","dependentSchemas") and isinstance(value,dict):
                out[key]={k:trim(v) for k,v in value.items()}
            elif key in ("anyOf","allOf","oneOf","prefixItems") and isinstance(value,list):
                out[key]=[trim(v,keep=key=="oneOf") for v in value]
            elif key in ("items","if","then","else","not","additionalProperties","propertyNames"):
                out[key]=trim(value)
            else:
                out[key]=value
        return out
    return trim(schema,keep=True)


def compact(packet,schema,system):
    """Keep every receipt ID. Refer identical bodies to their newest full occurrence."""
    # For a complete task packet, the full role is already present in the system message.
    observations=packet.get("tool_observations",())
    if len(observations)<2 and not (packet.get("requester_task") and
            (packet.get("leader_order") or schema.get("title")=="WorkPlan")):
        return packet,schema,{}
    raw=canonical_json([packet,schema])
    data=deepcopy(packet)
    role=data.get("your_teacher_role",{})
    instructions=role.get("instructions")
    if instructions and system.startswith(instructions+"\n\n"):
        role.pop("instructions")
    if data.get("length_guidance",{}).get("method") and data.get("edition_guidance")==data["length_guidance"]["method"]:
        data.pop("edition_guidance")
    opened={(r.get("name"),r.get("sha256")):r.get("text") for r in data.get("opened_files",())
            if r.get("name") and r.get("sha256") and r.get("text")}
    for observation in data.get("tool_observations",()):
        result=observation.get("result") or {}
        if (observation.get("tool")=="files.read" and result.get("ok") and result.get("text")
                and opened.get((result.get("name"),result.get("sha256")))==result["text"]):
            result.pop("text")
            result["body_in"]="opened_files (same name and SHA-256)"
    verification=data.get("numeric_verification",{})
    preview=data.get("numeric_preview",{})
    if verification.get("literal_inputs") and preview.get("literal_inputs")==verification["literal_inputs"]:
        preview["literal_inputs"]="Same list as numeric_verification.literal_inputs"
    if data.get("length_guidance",{}).get("targets") and data.get("edition_limits"):
        targets=data["length_guidance"]["targets"]
        if all(any((r.get("filename"),r.get("section",""),r.get("minimum"),r.get("maximum"))==
                   (t["name"],t["section"],t["minimum"],t["maximum"]) for t in targets)
               for r in data["edition_limits"]):
            data.pop("edition_limits")
    # Keep one full snapshot for distinct process results sharing identical inputs.
    # IDs, outputs, argv and exit status stay on every receipt. Repeated-case
    # compaction below still operates on the original full snapshot identity.
    seen={}
    groups=0
    repeated=[]
    for obs in reversed(data.get("tool_observations",())):
        if obs.get("tool")!="code.run":
            continue
        r=obs.get("result") or {}
        if not (r.get("request_id") and r.get("snapshot_hashes") and obs.get("arguments")
                and type(r.get("exit_code")) is int and isinstance(r.get("output"),str)):
            continue
        body={k:v for k,v in r.items() if k not in ("request_id","verification_id")}
        signature=canonical_json([obs["arguments"],body])
        latest=seen.get(signature)
        if latest is None:
            seen[signature]=r["request_id"]
            continue
        groups+=1
        if latest not in repeated:
            repeated.append(latest)
        # Latest full receipt remains in order, including output and snapshot.
        obs["result"]={k:v for k,v in r.items() if k not in ("output","snapshot_hashes")}
        obs["result"]["same_snapshot_and_output_as"]=latest
    if groups:
        data["repeated_checks"]={"receipts":repeated,
            "next":"Act on these results now. Identical commands in fresh sandboxes cannot advance state. "
            "Use one script or one documented sequence for multiple steps. Submit or vote with concrete "
            "evidence. Repeat only for a changed input or a distinct required check."}
    if data.get("leader_order"):
        snapshots={}
        for obs in reversed(data.get("tool_observations",())):
            r=obs.get("result") or {}
            if (obs.get("tool") not in ("code.run","code.test") or not r.get("request_id")
                    or not r.get("verification_id") or not r.get("snapshot_hashes")):
                continue
            key=canonical_json([r["verification_id"],r["snapshot_hashes"]])
            if key in snapshots:
                r.pop("snapshot_hashes")
                r["same_snapshot_as"]=snapshots[key]
            else:
                snapshots[key]=r["request_id"]
    from .native_message_budget import shorten_draft_history
    shorten_draft_history(data)
    spec=compact_schema(schema)
    before=len(raw.encode())
    after=len(canonical_json([data,spec]).encode())
    if after>=before:
        if groups:
            # A short instruction must not cost more than the receipts it replaces.
            data["repeated_checks"]="Use existing evidence. Each code.run starts fresh."
            after=len(canonical_json([data,spec]).encode())
        if after>=before:
            return packet,schema,{}
    return data,spec,dict(before_bytes=before,after_bytes=after,duplicate_receipts=groups)
