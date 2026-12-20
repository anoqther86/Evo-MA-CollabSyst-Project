"""Resolve file actions against a single work order's pinned inputs and drafts."""
from .native_io import WorkspaceFileMissing


class StaleDraftBase(ValueError):
    def __init__(self, name, current):
        self.name = name
        self.current = current
        hint = f"Use the latest successful write hash for {name}: {current}." if current else (
            f"{name} has no current written draft. Start it with path and text.")
        super().__init__(f"Append did not modify the file. {hint} Recheck the fragment before retrying.")


def written_drafts(observations):
    drafts = {}
    for obs in observations:
        result = obs["result"]
        if obs["tool"] == "files.write" and result.get("ok"):
            drafts[result["name"]] = result["sha256"]
        elif obs["tool"] == "files.delete" and result.get("ok"):
            drafts.pop(result["name"], None)
        elif result.get("code") == "DRAFT_UNAVAILABLE":
            drafts.pop(result["path"], None)
    return drafts


def pin_drafts_for_execution(space, order, snapshot, observations, timeout):
    """Archive the order's own current writes, so tests see the exact new bytes."""
    if not {"files.write", "artifacts.export"}.issubset(order["tools"]):
        return []
    drafts = written_drafts(observations)
    pinned = []
    for name in order["outputs"]:
        digest = drafts.get(name)
        current = snapshot.get(name, {})
        if not digest or (current.get("owner") == order["actor_id"] and current.get("sha256") == digest):
            continue
        result = execute(space,order["actor_id"],"artifacts.export",{"path":name},
                         order["tools"],snapshot,observations,timeout)
        snapshot[name] = result
        pinned.append({"tool":"artifacts.export","result":result,"automatic":True})
    return pinned


def execute(space, actor, tool, arguments, grants, snapshot, observations, timeout, *, shared_check=None):
    if tool == "files.write" and "append_after_sha256" in arguments:
        args = dict(arguments)
        base = args.pop("append_after_sha256")
        name = args.get("path")
        current = written_drafts(observations).get(name)
        if not isinstance(base, str) or current != base:
            raise StaleDraftBase(name,current)
        if not isinstance(args.get("text"), str):
            raise ValueError("Append requires a UTF-8 text fragment.")
        previous = next(obs["result"] for obs in reversed(observations) if obs["tool"] == "files.write"
                        and obs["result"].get("name") == name and obs["result"].get("sha256") == base)
        args["text"] = previous["text"] + args["text"]
        arguments = args
    if tool == "files.delete":
        name = arguments.get("path")
        current = written_drafts(observations).get(name)
        if not current or current != arguments.get("sha256") or any(
                obs["tool"] == "artifacts.export" and obs["result"].get("name") == name
                and obs["result"].get("sha256") == current for obs in observations):
            raise ValueError("Delete only this order's own unexported draft at its exact current hash.")
    read_or_export = tool in {"files.read", "artifacts.export"}
    expected = None
    if read_or_export:
        path = arguments["path"]
        expected = written_drafts(observations).get(path)
        if expected:
            # A fresh local edit takes precedence over the input with the same name.
            snapshot.pop(path, None)
        elif tool == "artifacts.export" or path not in snapshot:
            raise WorkspaceFileMissing(f"{path} has no successful write on this order.")
    shared_options = {"shared_check": shared_check} if shared_check and tool == "code.test" else {}
    result = space.execute(actor, tool, arguments, grants=grants, inputs=list(snapshot.values()), timeout=timeout,
                           **shared_options)
    if expected and result["sha256"] != expected:
        raise WorkspaceFileMissing(f"The local bytes of {path} no longer match this order's last write.")
    return result


def unavailable(order, tool, path, cause):
    previous = next((obs["result"] for obs in reversed(order["observations"])
                     if obs["result"].get("path", obs["result"].get("name")) == path
                     and (obs["result"].get("code") == "DRAFT_UNAVAILABLE"
                          or (obs["tool"] == "files.write" and obs["result"].get("ok")))), {})
    repeated = previous.get("code") == "DRAFT_UNAVAILABLE"
    hint = (f"{cause} Use submit with the actual commissioned content, or files.write with "
            f"path {path!r} and its text before reading or exporting the draft. "
            "Use opened_files for supplied evidence. Ask the requester if necessary information is missing.")
    order["observations"].append({"tool":tool,"result":{"ok":False,"code":"DRAFT_UNAVAILABLE",
                                                      "path":path,"error":hint}})
    return hint, repeated
