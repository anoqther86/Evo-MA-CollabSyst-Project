from copy import deepcopy
from hashlib import sha256

import pytest

from evo_ma.config import Settings
from evo_ma.integration import native_version_dispute
from evo_ma.integration.native_team import NativeTeam, log
from evo_ma.integration.roster_identity import recognize_roster
from test_native_team_sequence import ROLE_TEXT, output, review, work


def exercise(tmp_path, name, before, after, request, inspector, corrected):
    team = NativeTeam(Settings(tmp_path), "edition-dispute")
    actors = [{"actor_id":i, "name":n, "instructions":p} for i,(n,p) in ROLE_TEXT.items()]
    team.create(recognize_roster(actors), [], 1, 600, "offline", "local_only", 3, 2)
    writing = work("write","signpainter","produce","Write copy.",f"Produce {name}.",
                   "Apply requester changes to the selected release.",[name],[])
    reading = work("inspect","listener","review","Independently inspect.",f"Verify {name}.",
                   "Check the commissioned product's observable result.",[],["write"])
    plan = {"deliverables":[name], "orders":[writing,reading]}
    accept = {"decision":"deliver", "name":"", "reason":"The current delivery has an independent pass."}
    actions = [plan,output(name,before),review(name,before),accept,output(name,after),inspector,*corrected,accept]
    offer = team.start(goal="Prepare the deliverable.",script=actions)
    assert offer["status"] == "AWAITING_HUMAN"
    return team.review_delivery(offer["run_id"],offer["delivery"]["delivery_id"],"revise",request,
                                offer["delivery"]["documents"][0]["target_selector"])


@pytest.mark.parametrize("question",[True, False])
def test_leader_settles_version_then_reviewer_independently_votes_again(tmp_path, question):
    name = "entry.txt"
    before, after = "Entry hours", "Entry hours\nSaturday until noon."
    wrong = review(name,after,"Send the replacement instead.")
    wrong["items"][0].update(reason="The current snapshot is the pre-revision version.",
                             current_excerpt="Saturday until noon.")
    dispute = {"kind":"ask","need":"submitted_version","question":"Which submitted edition should I read?"} if question else wrong
    revised = exercise(tmp_path,name,before,after,"Add Saturday opening times.",dispute,[review(name,after)])
    assert revised["status"] == "AWAITING_HUMAN" and revised["delivery"]["files"][0]["version"] == 2
    ruling, = [e for e in revised["events"] if e["event"] == "leader_version_adjudication"]
    assert (ruling["decision"],ruling["actor"],ruling["reviewer"]) == ("reinspect_current","convener","listener")
    assert ruling["targets"][0]["base"]["version"] == 1 and ruling["targets"][0]["relation"] == "revised"
    assert [(e["ref"]["version"],e["verdict"]) for e in revised["events"] if e["event"] == "independent_review"] == [(1,"pass"),(2,"pass")]
    assert sum(e["event"] == "author_submitted" for e in revised["events"]) == 2
    assert not any(e["event"] == "ask_human" for e in revised["events"])


def test_persistent_dispute_preserves_bytes_and_does_not_consume_an_author_revision(tmp_path):
    name = "summary.md"
    before, after = "Summary", "Summary\nCosts include tax."
    disputed = review(name,after,"Give me the actual file.")
    disputed["items"][0].update(finding_kind="submitted_version",
                                reason="Cannot identify the submission being inspected.")
    state = exercise(tmp_path,name,before,after,"Include the tax basis.",disputed,[disputed])
    assert state["status"] == "BLOCKED" and "Independent review is unresolved" in state["error"]
    assert max(r["version"] for r in state["staged_files"]) == 2
    assert [e["decision"] for e in state["events"] if e["event"] == "leader_version_adjudication"] == ["reinspect_current","unresolved"]
    assert sum(e["event"] == "author_submitted" for e in state["events"]) == 2


def test_a_real_execution_failure_and_another_files_defect_survive_a_version_dispute():
    def make(name):
        ref = {"name":name,"version":2,"sha256":sha256(name.encode()).hexdigest()}
        return {"current":ref, "relation":"revised"}
    a,b = make("screen.html"), make("server.py")
    wrong = {**a["current"], "finding_kind":"submitted_version", "verdict":"revise", "reason":"Which file?"}
    broken = {**b["current"], "finding_kind":"submitted_version", "verdict":"revise",
              "reason":"The running app displays the old copy.", "failed_request_id":"current-behavior-probe"}
    vote = {"kind":"review","items":[wrong,broken]}
    refused = native_version_dispute.disputed_findings(vote,[a,b])
    assert refused == [wrong]
    run,order = {"events":[]},{"id":"review","actor_id":"examiner"}
    assert native_version_dispute.adjudicate(run,order,vote,[a,b],refused,"snapshot","lead",log) == [broken]
    assert run["events"][0]["decision"] == "repair_other_targets"
    suspect = deepcopy(a)
    passing = {"kind":"review","items":[{**wrong,"verdict":"pass"}, {**broken,"verdict":"pass"}]}
    for relation in ("older_than_base", "different_artifact"):
        suspect["relation"] = relation
        even_if_passed = native_version_dispute.disputed_findings(passing,[suspect,b])
        assert [r["name"] for r in even_if_passed] == ["screen.html"]
        with pytest.raises(ValueError, match="does not descend"):
            native_version_dispute.adjudicate(run,order,passing,[suspect,b],even_if_passed,"another","lead",log)
