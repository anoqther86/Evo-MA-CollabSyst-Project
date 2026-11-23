"""Read a displayed, unsigned product only for an explicit dependent assignment."""
import json
import re
from pathlib import PurePosixPath

from evo_ma.runtime.store import safe_id


_DEPENDENCY = re.compile(
    r"\b(?:extend|enhance|expand|adapt|update|modify|revise|build (?:on|upon)|"
    r"start (?:with|from)|based on|using (?:the )?(?:prior|previous|existing))\s+"
    r"([^.;!?\n]{2,160})", re.I)
_NEGATIVE = re.compile(r"\b(?:from scratch|start fresh|do not reuse|don['’]t reuse|without using|"
                       r"do not (?:extend|modify|adapt|use)|ignore (?:the )?(?:old|previous|prior))\b",re.I)
_FILLER = {"the","our","its","your","this","that","existing","previous","prior","current","original",
           "with","from","for","and","one","file","output","final","customer","deliverable"}
_GENERIC = {"system","app","application","report","document","guide","summary","proposal","presentation","program"}


def select_inputs(session, goal, project, snapshot_for):
    runs = session["runs"]
    if not runs or _NEGATIVE.search(goal):
        return []
    auth = runs[-1].get("progression_decision") or {}
    intent = _DEPENDENCY.search(goal)
    if auth.get("status") != "CONTINUED_UNSIGNED" or auth.get("provenance") != "human" or not intent:
        return []
    obj = re.split(r"\s+(?:with|by|so that|to (?:add|include|show|support))\s+",intent[1],maxsplit=1,flags=re.I)[0]
    def terms(text):
        return {w.casefold() for w in re.findall(r"[\w-]+",text.replace("_"," ").replace("-"," ")) if len(w)>2} - _FILLER
    words = terms(obj)
    last = runs[-1].get("assignment_id",runs[-1]["run_id"])
    chain = [r for r in runs if r.get("assignment_id",r["run_id"]) == last]
    scope = session["scenario"]["scope_id"]
    declared = {}
    for run in chain:
        snap = snapshot_for(session,run)
        root = snap["tasks"][snap["root_task_id"]]
        for p in root.get("customer_products", []):
            declared[p["filename"]] = p
    matched = {}
    for run in reversed(chain):
        view = project(session,run)
        packet = view.get("delivery_review") or view.get("current_result") or {}
        receipts = (run.get("delivery_decision") or {}, run.get("progression_decision") or {})
        if not packet or not any(r.get("delivery_id")==packet["delivery_id"] for r in receipts):
            continue
        snap = snapshot_for(session,run)
        for name in {i["name"] for i in packet["documents"]}:
            if name in matched or name not in declared:
                continue
            p = declared[name]
            identifiers = terms(p["requested_item"]+" "+PurePosixPath(name).stem)
            shared = words.intersection(identifiers)
            if not (shared-_GENERIC or name.casefold() in obj.casefold()
                    or shared and words <= _GENERIC and re.search(r"\b(?:existing|previous|prior)\b",obj,re.I)):
                continue
            # Only the latest displayed version of each identifier. Competing latest
            # versions with different bytes are ambiguous; never fall back to an older one.
            latest = {}
            for item in packet["documents"]:
                if item["name"] != name:
                    continue
                ref = item["ref"]
                manifest = snap["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}",{})
                if (manifest.get("ref") != ref or manifest.get("artifact_io") != "gateway"
                        or manifest.get("owner_agent") != p["owner"] or scope not in manifest.get("scopes",[])):
                    continue
                old = latest.get(ref["artifact_id"])
                if old is None or ref["version"] > old["version"]:
                    latest[ref["artifact_id"]] = ref
            matched[name] = None
            if latest and len({r["sha256"] for r in latest.values()})==1:
                ref = next(iter(latest.values()))
                matched[name] = {"ref":ref,"source_run_id":run["run_id"],"unsigned_starting_point":packet["delivery_id"]}
    return [record for name,record in sorted(matched.items()) if record]


def manifest_for(store, target_run, record, scope):
    source = store.load(record["source_run_id"])
    scenario = source["scenario"]
    if scope != scenario["scope_id"] or not scope.startswith("group:"):
        raise ValueError("An unsigned starting point must belong to the same group.")
    directory = store.data_dir / "sessions" / safe_id(scenario["session_id"])
    session = json.loads((directory/"session.json").read_bytes())
    target = next((r for r in session["runs"] if r["run_id"] == target_run),{})
    if session["scenario"] != scenario or record not in target.get("unsigned_inputs",[]):
        raise ValueError("This assignment has no registered access to the unsigned starting version.")
    ref = record["ref"]
    manifest = source["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})
    if manifest.get("ref")!=ref or scope not in manifest.get("scopes",[]) or manifest.get("artifact_io")!="gateway":
        raise ValueError("The registered starting version no longer matches the exported file.")
    return dict(manifest)
