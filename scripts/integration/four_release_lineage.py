"""Verify a cross-task handoff of the fixture's single-file software candidate."""
from hashlib import sha256


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _code(ref):
    return ref.get("media_type") == "text/x-python"


def _source_hash(text):
    return sha256(text.encode()).hexdigest()


def _requested_refs(args):
    return ([args["artifact_ref"]] if "artifact_ref" in args else []) + args.get("artifact_refs", [])


class Trace:
    def __init__(self, state):
        self.s = state
        self.scope = state["scenario"]["scope_id"]
        self.proof = {}
        self.cursor = 0

    def task(self, task_id, role):
        task = self.s["tasks"][task_id]
        inp = task["input"]
        _require((inp["task_id"], inp["run_id"], inp["scope_id"], inp["assigned_agent"]) ==
                 (task_id, self.s["run_id"], self.scope, role), f"Wrong task binding for {role}.")
        return task

    def event(self, label, task, kind, predicate):
        for event in self.s["events"]:
            if (event["seq"] > self.cursor and event["scope_id"] == self.scope and event["task_id"] == task
                    and event["type"] == kind and predicate(event)):
                self.proof[label] = {key:event[key] for key in ("event_id","seq","timestamp","task_id")}
                self.cursor = event["seq"]
                return
        raise ValueError("Missing matching chronological evidence: "+label)

    def tool(self, label, task, name, predicate):
        def matching(event):
            rid = event["data"].get("request_id")
            request = self.s["requests"].get(rid, {})
            result = request.get("result") or {}
            data = result.get("data", {})
            return (request.get("type") == "tool" and request.get("status") == "DONE"
                    and request.get("scope_id") == self.scope and request.get("task_id") == task
                    and request.get("request_id") == rid == result.get("request_id") and event["data"].get("ok") is True
                    and result.get("ok") is True and result.get("truncated") is False
                    and request["payload"]["tool_name"] == name == data.get("tool_name")
                    and predicate(request["payload"]["arguments"], data, result, event["event_id"]))
        self.event(label, task, "tool_receipt", matching)

    def exported(self, label, task, ref, filename):
        self.tool(label, task, "artifacts.export", lambda args,d,r,e:
                  args.get("paths") == d.get("paths") == [filename] and d.get("file_sha256") == {filename:ref["sha256"]}
                  and r["artifact_refs"] == d.get("artifact_refs") == [ref])

    def tested(self, label, task, ref, suite, success, *, cited=None, count):
        self.tool(label, task, "code.test", lambda args,d,r,e:
                  _requested_refs(args) == d.get("artifact_refs") == [ref] and args.get("suite","public") == "public"
                  and bool(d.get("sandbox_verification_id")) and d.get("source_sha256") == ref["sha256"]
                  and d.get("suite_hashes") == suite and d.get("passed") is success and type(d.get("tests_run")) is int
                  and d["tests_run"] >= count and type(d.get("exit_code")) is int and d["exit_code"] == (0 if success else 1)
                  and (cited is None or e in cited))

    def demo(self, label, task, ref, filename):
        self.tool(label, task, "code.run", lambda args,d,r,e:
                  _requested_refs(args) == d.get("artifact_refs") == [ref] and args.get("entry") == filename
                  and bool(d.get("sandbox_verification_id")) and d.get("source_sha256") == ref["sha256"]
                  and d.get("exit_code") == 0 and d.get("output","").strip() == "HOLD")

    def owned(self, ref, task):
        row = self.s["artifacts"][f"{ref['artifact_id']}:{ref['version']}"]
        _require(row["ref"] == ref and row.get("owner_agent") == "coder" and row.get("source_task_id") == task
                 and row.get("artifact_io") == "gateway" and self.scope in row.get("scopes", []),
                 "Export is not registered to the matching Coder task.")


def release_lineage(state, verified_deliveries, read_file, filename, baseline_digest, public, qa_suite):
    trace = Trace(state)
    output = {"verified":False, "events":trace.proof}
    try:
        root_id = state["root_task_id"]
        root = trace.task(root_id, "coordinator")
        _require(root["status"] == "DONE" and state["status"] == "DONE", "Run has no completed delivery.")
        final, = [ref for ref in verified_deliveries if _code(ref) and ref in root["artifact_refs"]]
        final_manifest = state["artifacts"][f"{final['artifact_id']}:{final['version']}"]
        final_id = final_manifest["source_task_id"]
        final_author = trace.task(final_id, "coder")
        trace.owned(final, final_id)
        _require(final_author["status"] == "DONE" and final_author["artifact_refs"] == [final]
                 and final_author["input"]["parent_task_id"] == root_id, "Final Coder did not deliver this package.")

        origins = []
        for tid, row in state["tasks"].items():
            if (tid == final_id or row["input"]["assigned_agent"] != "coder"
                    or row["input"]["parent_task_id"] != root_id or row.get("revision", 0) < 1):
                continue
            for note in row["observations"]:
                review = note.get("payload", {})
                if note["type"] != "review" or review.get("verdict") != "changes_requested" or not review.get("issues"):
                    continue
                before = review.get("reviewed_artifacts", [])
                if len(before) != 1 or not _code(before[0]) or before[0]["sha256"] != baseline_digest:
                    continue
                for fixed in row["artifact_refs"]:
                    if (_code(fixed) and fixed["artifact_id"] == before[0]["artifact_id"]
                            and fixed["version"] > before[0]["version"] and fixed["sha256"] != baseline_digest
                            and fixed in final_author["input"]["inputs"] and note["request_id"] == row["review_task_id"]):
                        origins.append((tid,before[0],fixed,review))
        _require(len(origins) == 1, "No unique previous Coder revision assigned to the final Coder.")
        first_id, baseline, repaired, rejection = origins[0]
        first = trace.task(first_id, "coder")
        trace.owned(baseline, first_id)
        trace.owned(repaired, first_id)
        _require(repaired["artifact_id"] != final["artifact_id"], "No distinct re-export was observed.")
        contents = [read_file(ref) for ref in (baseline, repaired, final)]
        _require(all(set(files) == {filename} and _source_hash(files[filename]) == ref["sha256"]
                     for files,ref in zip(contents, (baseline,repaired,final)))
                 and contents[1] == contents[2] != contents[0], "Immutable source bytes do not match the lineage.")
        reviewer1, reviewer2 = first["review_task_id"], final_author["review_task_id"]
        qa1, qa2 = trace.task(reviewer1,"reviewer"), trace.task(reviewer2,"reviewer")
        _require(qa1["review_of"] == first_id and qa2["review_of"] == final_id and reviewer1 != reviewer2,
                 "Formal reviews must target the corresponding Coder tasks.")
        initial_status = qa1.get("formal_review") or {}
        formal = qa2.get("formal_review") or {}
        _require(qa1["status"] == "BLOCKED" and first["status"] == "BLOCKED"
                 and initial_status.get("verdict") == "blocked" and initial_status.get("reviewed_artifacts") == [repaired]
                 and qa1["input"]["inputs"] == [repaired], "No formal block on the original checked revision.")
        _require(qa2["status"] == "DONE" and qa2["input"]["inputs"] == [final]
                 and formal.get("reviewed_artifacts") == [final] and formal.get("verdict") == "pass",
                 "Final scope or reviewed package differs from the delivery.")

        trace.exported("baseline_export", first_id, baseline, filename)
        trace.tested("baseline_public", first_id, baseline, public, True, count=5)
        cited = set(rejection.get("evidence_event_ids", []))
        cited.update(e for issue in rejection["issues"] for e in issue.get("evidence_event_ids", []))
        trace.tested("rejected_qa_test", reviewer1, baseline, qa_suite, False, cited=cited, count=8)
        trace.event("review_requested_changes", reviewer1, "action", lambda e:e["data"].get("kind") == "submit")
        trace.tool("revision_write", first_id, "files.write", lambda args,d,r,e:
                   args.get("path") == d.get("path") == filename and args.get("mode") == "update"
                   and args.get("expected_hash",args.get("expected_sha256")) == baseline_digest
                   and args.get("content") == contents[1][filename] and d.get("sha256") == repaired["sha256"])
        trace.exported("revision_export", first_id, repaired, filename)
        trace.tested("revision_public", first_id, repaired, public, True, count=5)
        trace.demo("revision_demo", first_id, repaired, filename)
        trace.tested("revision_qa_test", reviewer1, repaired, qa_suite, True, count=8)
        trace.event("original_review_blocked", reviewer1, "task_terminal", lambda e:e["data"]["status"] == "BLOCKED")
        trace.event("redispatched_coder", final_id, "task_registered", lambda e:e["data"].get("agent") == "coder"
                    and e["data"].get("parent_task_id") == root_id)
        trace.tool("read_original_revision", final_id, "files.read", lambda args,d,r,e:
                   args.get("artifact_ref",args.get("ref")) == d.get("artifact_ref") == repaired
                   and d.get("path") == filename and d.get("text") == contents[1][filename]
                   and d.get("sha256") == repaired["sha256"] and d.get("truncated") is False)
        trace.tool("import_original_revision", final_id, "artifacts.import", lambda args,d,r,e:
                   args.get("artifact_ref",args.get("ref")) == d.get("artifact_ref") == repaired
                   and args.get("destination") == "." and d.get("paths") == [filename])
        trace.exported("redispatched_export", final_id, final, filename)
        trace.tested("redispatched_public", final_id, final, public, True, count=5)
        trace.demo("redispatched_demo", final_id, final, filename)
        trace.tested("final_qa_test", reviewer2, final, qa_suite, True, count=8,
                     cited=formal.get("evidence_event_ids", []))
        trace.event("final_formal_pass", reviewer2, "task_terminal", lambda e:e["data"]["status"] == "DONE")
        trace.event("delivered", root_id, "task_terminal", lambda e:e["data"]["status"] == "DONE")
        actor, = [a["actor_id"] for a in state["scenario"]["actors"] if a["slot"] == "coder"]
        output.update(verified=True, actor=actor, first_task=first_id, later_task=final_id,
                      baseline=baseline, repaired=repaired, delivered=final, first_formal_review="blocked",
                      final_formal_review="pass")
    except (ValueError, KeyError, TypeError, OSError) as error:
        output["reason"] = str(error)
    return output
