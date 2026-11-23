"""Host receipts identifying the current review target and the baseline for an amendment."""


def identity(ref):
    return {k:ref[k] for k in ("artifact_id", "owner", "name", "version", "sha256")}


def record_request(run, files, message):
    # Keep the original requester-selected reference separate from the moving author baseline.
    requests = run.setdefault("review_revision_requests", {})
    for ref in files:
        requests[ref["name"]] = {"base":dict(ref), "request":message}


def _delta(before, after):
    """A bounded, literal difference for the reviewer, with explicit coverage and no guessed edits."""
    start = 0
    end = min(len(before), len(after))
    while start < end and before[start] == after[start]:
        start += 1
    left, right = len(before), len(after)
    while left > start and right > start and before[left-1] == after[right-1]:
        left -= 1
        right -= 1
    limit = 1200
    return {"start_character":start, "line":after.count("\n",0,start)+1,
            "removed":before[start:min(left,start+limit)], "added":after[start:min(right,start+limit)],
            "removed_characters":left-start, "added_characters":right-start,
            "complete":max(left,right)-start <= limit}


def context(run, order, targets, inputs, space):
    """Only submitted targets, their own earlier votes and authorized revision bases enter a review."""
    opened = {(r["artifact_id"],r["version"]):r for r in inputs}
    by_name_hash = {}
    for ref in opened.values():
        by_name_hash.setdefault((ref["name"],ref["sha256"]), set()).add((ref["artifact_id"],ref["version"]))
    reviewed = {event["ref"]["artifact_id"]:event["ref"] for event in run["events"]
                if event["event"] == "independent_review" and event["order_id"] == order["id"]}
    baselines = {r["artifact_id"]:r for producer in run["orders"] if producer["id"] in order["depends_on"]
                 for r in producer.get("baseline", [])}
    rows, previous = [], {}
    for ref in targets:
        actual = opened.get((ref["artifact_id"],ref["version"]))
        if not actual or identity(actual) != identity(ref) or actual.get("opened_by") != order["actor_id"]:
            raise ValueError(f"The reviewer must open the submitted {ref['name']} v{ref['version']} before deciding.")
        repeated = space.has_earlier_identical_version(ref)
        row = {"current":identity(ref), "relation":"initial", "requires_identity_echo":
               repeated or len(by_name_hash[ref["name"],ref["sha256"]]) > 1}
        rows.append(row)
        request = run.get("review_revision_requests", {}).get(ref["name"])
        prior_vote = reviewed.get(ref["artifact_id"])
        if request:
            base, row["source"], row["request"] = request["base"], "requester", request["request"]
        elif prior_vote:
            base, row["source"] = prior_vote, "previous_review"
        else:
            base = baselines.get(ref["artifact_id"])
            if base:
                row["source"] = "producer_revision"
        if not base:
            continue
        row["base"] = identity(base)
        if base["artifact_id"] != ref["artifact_id"]:
            row["relation"] = "different_artifact"
        elif base["version"] == ref["version"]:
            row["relation"] = "unchanged"
        elif base["version"] > ref["version"]:
            row["relation"] = "older_than_base"
        elif base["sha256"] == ref["sha256"]:
            row["relation"] = "reverted"
        else:
            row["relation"] = "revised"
        if row["relation"] != "unchanged":
            before = space.inspect(base)["text"]
            row["delta"] = _delta(before, actual["text"])
        if prior_vote and prior_vote["sha256"] != ref["sha256"]:
            previous[ref["name"]] = space.inspect(prior_vote)["text"]
    return rows, previous
