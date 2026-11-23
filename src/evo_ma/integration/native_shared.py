"""Attach the verified two-client check to the actual shared application work order."""
from pathlib import PurePosixPath

from .shared_acceptance import MANIFEST, confirmed_failure, instructions


def bind(plan, mode, tools):
    if not mode or plan.get("question"):
        return plan
    if "code.test" not in tools:
        raise ValueError("Shared-state acceptance requires the verified two-client execution service.")
    orders = plan["orders"]
    candidates = [o for o in orders if any(n.endswith(".py") and not PurePosixPath(n).name.startswith("test_")
                                          for n in o["outputs"])]
    declared = [o for o in orders if MANIFEST in o["outputs"]]
    if len(declared or candidates) != 1 or (declared and declared[0] not in candidates):
        raise ValueError(f"Commission the runnable shared application and {MANIFEST} on one producing order. "
                         "A reviewer must receive its implementation and normal public interface together.")
    producer, = declared or candidates
    if MANIFEST not in producer["outputs"]:
        producer["outputs"].append(MANIFEST)
    producer["acceptance"].append(instructions(mode))
    readers = [o for o in orders if o["capability"] == "review" and producer["id"] in o["depends_on"]]
    if not readers:
        raise ValueError("Assign an independent review directly depending on the shared application producer.")
    for reader in readers:
        for field in ("tools", "required_checks"):
            if "code.test" not in reader[field]:
                reader[field].append("code.test")
        reader["shared_check"] = mode
        reader["shared_outputs"] = [n for n in producer["outputs"] if not n.lower().endswith((".md", ".txt", ".rst"))]
        reader["acceptance"].append("Check the actual two-client result on this version; name the operation "
                                    "that failed and what both users must observe after a repair.")
    return plan


def observation(observations, snapshot):
    """An earlier version or a different dependency set cannot clear this package."""
    for obs in reversed(observations):
        result = obs.get("result", {})
        if (obs.get("tool") == "code.test" and result.get("verification_id")
                and result.get("snapshot_hashes") == snapshot):
            return result
    return None


def unmet(mode, result):
    if result is None:
        return "The independent two-client run is still missing on this version."
    proof = result.get("shared_contention") or {}
    if (result.get("ok") and result.get("passed") and not result.get("truncated")
            and proof.get("mode") == mode and proof.get("status") == "passed" and proof.get("clients") == 2
            and proof.get("file_hashes") == result.get("snapshot_hashes")):
        return ""
    return str(proof.get("reason") or result.get("error") or
               "The assigned two-client behavior was not verified on the current files.")


def repair(mode, result):
    finding = confirmed_failure({**result, "tool_name":"code.test",
        "sandbox_verification_id":result["verification_id"]}, set(result["snapshot_hashes"].values()), mode)
    if finding:
        return f"Reproduce: {finding['reproduce']}. {finding['repair']}"
    return (f"Resolve the reported obstacle to the {mode} check on the application or its interface "
            "declaration. Rerun the same two-client operation on the exported snapshot.")
