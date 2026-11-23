"""Only explicit attempts to make the read-only Reviewer author files need replanning."""
import pytest

from evo_ma.integration.output_receipts import output_gap, reviewer_file_assignment
from test_coordinator_recovery import FAIL, SUBMIT, plan
from evo_ma.config import Settings
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions


R3 = ("Fact-check the two drafts (web_article.md and social_post.md) against the research brief and its cited "
      "sources. For each factual claim in the drafts, verify it is supported by the brief and its sources; flag any "
      "claim that is unsupported, overstated, or that drops a needed qualification. Check that the social post does "
      "not overstate beyond the article. Produce a fact-check report (fact_check.md) listing: each checked claim, "
      "its verdict (supported / needs qualification / unsupported), the source relied on, and any required "
      "corrections. Reference the exact draft files inspected.")


def detect(goal, acceptance=()):
    return reviewer_file_assignment({"artifacts":{}},{"input":{"scope_id":"group:project"},"children":[]},
        "delegate",{"goal":goal,"acceptance":acceptance,"target_agent":"reviewer"})


@pytest.mark.parametrize(("goal","name"), [
    (R3,"fact_check.md"),
    ("Read the migration SQL. Save your findings as audit.json.", "audit.json"),
    ("Check the coastal readings; create a separate QA file.", "a separate review file"),
    ("核对结论。请写入 audit.txt。", "audit.txt"),
    ("Assess and return a decision for foo.md.",None),
    ("Write a judgment comparing brochure.md and poster.md.",None),
    ("Produce a report on migration.sql in the reply.",None),
    ("Do NOT create or export a fact_check.md. Return the two verdicts in the reply.",None),
    ("Read guide.md, then return it alongside the decision.",None),
    ("Confirm that the Coder will save its record as audit.json. Return your decision.",None),
    ("Do not create a.txt; instead save the QA decision as b.txt.", "b.txt")])
def test_precise_output_and_evidence_clauses(goal,name):
    assert detect(goal) == name


@pytest.mark.parametrize("goal", [
    "Independently review the guide.html against readings.md. Check correct attribution. "
    "Return per-file decisions directly in your reply; no export required.",
    "Check the export workflow described in the manual, including how workers correct records. "
    "Reply with any required corrections.",
    "Confirm the poster gives the correct departure date. Decide whether the author must export a revision.",
])
def test_readonly_decisions_reference_the_inspected_input(goal):
    from test_output_receipts import ref, receipt
    source = ref("guide", "a")
    task = {"input":{"task_id":"check", "assigned_agent":"reviewer", "task_kind":"work",
                     "goal":goal, "inputs":[source], "acceptance":["Report pass or changes requested."]},
            "observations":[]}
    assert detect(goal) is None
    for verdict in ("pass", "changes_requested"):
        proposal = {"result_type":"answer", "summary":verdict, "artifact_refs":[source]}
        assert output_gap(task, proposal, [receipt("guide.html","a")], root=False,
                          input_names={"guide.html", "readings.md"}) is None


@pytest.mark.parametrize(("file_instruction","destination"), [
    ("Also revise bulletin.md.", "bulletin.md"),
    ("Then update the attached document.", "the attached document"),
    ("Deliver: audit.md", "audit.md"),
])
def test_review_that_also_commissions_output_needs_author(file_instruction, destination):
    from test_output_receipts import ref, receipt
    task = {"input":{"task_id":"reader","task_kind":"work","assigned_agent":"reviewer",
                     "goal":"Check bulletin.md; give the verdict in your reply.",
                     "acceptance":[file_instruction],"inputs":[ref("bulletin","a")]}, "observations":[]}
    assert detect(task["input"]["goal"], [file_instruction]) == destination
    gap = output_gap(task, {"summary":"pass","artifact_refs":task["input"]["inputs"]},
                     [receipt("bulletin.md","a")],root=False,input_names={"bulletin.md"})
    assert destination in gap


def test_commissioned_reviewer_author_still_needs_its_own_export():
    from test_output_receipts import ref, receipt
    source = ref("inventory","a")
    task = {"input":{"task_id":"writer","task_kind":"work","assigned_agent":"reviewer",
                     "goal":"Write comments.md based on inventory.tsv.","acceptance":[],"inputs":[source]},
            "work_order":{"capability":"author","extra_tools":["files.write","artifacts.export"]},
            "observations":[]}
    gap = output_gap(task, {"summary":"See comments.","artifact_refs":[source]}, [receipt("inventory.tsv","a")],
                     root=False,input_names={"inventory.tsv"})
    assert "comments.md" in gap


def test_invalid_reviewer_commission_replans_before_any_child_and_keeps_requested_file(tmp_path):
    sessions = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("measure"), "offline")
    invalid = plan("check",role="reviewer",goal=R3,acceptance=["Deliver: fact_check.md — verdicts with sources"])
    corrected = plan("judge",role="reviewer",goal="Return a per-file verdict in your reply.",acceptance=[])
    corrected["payload"]["items"].append({"local_key":"record","proposed_agent":"coder",
        "goal":"Write a verbatim record of the actual independent judgments to audit.md.",
        "acceptance":["Deliver: audit.md"],"depends_on":[{"local_key":"judge"}]})
    corrected["payload"]["wait_for"] = [{"local_key":"record"}]
    sessions.post("measure","Review the measurements and supply a downloadable audit record.",
        run_id="review-capability",options={"scripts":{"coordinator":[invalid,corrected,FAIL],
                                                    "reviewer":[SUBMIT],"coder":[FAIL]}})
    state = sessions.engine.snapshot("review-capability")
    root = state["tasks"][state["root_task_id"]]
    rejected, = [o for o in root["observations"] if "Reviewer cannot author" in o["payload"].get("message","")]
    assert "package the recorded decisions" in rejected["payload"]["message"]
    reviewer, coder = [state["tasks"][k] for k in root["children"]]
    assert reviewer["input"]["goal"] == "Return a per-file verdict in your reply."
    assert coder["dependencies"] == [reviewer["input"]["task_id"]] and "audit.md" in coder["input"]["goal"]
