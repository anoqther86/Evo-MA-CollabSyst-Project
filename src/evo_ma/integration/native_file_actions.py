"""Resolve file actions against a single work order's pinned inputs and drafts."""
from .native_io import WorkspaceFileMissing


def written_drafts(observations):
    drafts = {}
    for obs in observations:
        result = obs["result"]
        if obs["tool"] == "files.write" and result.get("ok"):
            drafts[result["name"]] = result["sha256"]
        elif result.get("code") == "DRAFT_UNAVAILABLE":
            drafts.pop(result["path"], None)
    return drafts


def execute(space, actor, tool, arguments, grants, snapshot, observations, timeout):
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
    result = space.execute(actor, tool, arguments, grants=grants, inputs=list(snapshot.values()), timeout=timeout)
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
