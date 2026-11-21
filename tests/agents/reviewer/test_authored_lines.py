import hashlib
import json
from pathlib import Path

from evo_ma.agents.reviewer.authored_lines import authored_lines
from evo_ma.agents.reviewer.report_registry import report_registry
from evo_ma.contracts import AgentContext, TaskInput


def test_same_campus_report_only_indexes_the_four_authored_claims():
    archive = Path(__file__).resolve().parents[3] / "docs/reports/course_source_metadata/boundary/campus/step/public/input.json"
    original = json.loads(archive.read_bytes())
    task = TaskInput.model_validate(original["task"])
    context = AgentContext.model_validate(original["context"])
    pairs = report_registry(task, context)["pairs"]
    report = context.observations[0].payload["data"]["text"]
    lines = authored_lines(report, pairs, {})
    assert [row["line"] for row in lines] == [3, 6, 9, 12]
    assert [row["text"] for row in lines] == [pair["statement"] for pair in pairs]
    assert [row["claim_ids"] for row in lines] == [["C1"], ["C2"], ["C3"], ["C4"]]


def test_report_content_is_distinct_from_task_recaps_metadata_and_quoted_answers():
    lines = ["## Research findings", "", "The assigned brief asks for the return deadline",
             "and the escalation procedure.", "Source: urn:example", "",
             "The requester gives the fallback desk as the library.", "Source: urn:example", "",
             "## Research handoff", "", "Status: PARTIAL", "### Unresolved requirements",
             "- Identify the return deadline.", "  - Gap: The bulletin omits a time of day.",
             "### Proposed implementation steps (application design)", "- Return the loan by Friday (C2).",
             "## Evidence", "  - Quote: Return the loan by noon on Friday."]
    report = "\n".join(lines)
    digest = hashlib.sha256(report.encode()).hexdigest()
    pairs = [{"claim_id": cid, "line_start": start, "line_end": end,
              "statement": "\n".join(lines[start-1:end]), "report_sha256": sha}
             for cid, start, end, sha in [("C1", 3, 4, digest), ("C2", 7, 7, digest), ("X", 17, 17, "x"*64)]]
    received = authored_lines(report, pairs, [{"claim_id": x, "material_role": "instructions"} for x in ("C1", "C2")])
    assert received == [{"line": 7, "text": lines[6], "claim_ids": ["C2"]},
                        {"line": 15, "text": lines[14], "claim_ids": []},
                        {"line": 17, "text": lines[16], "claim_ids": []}]
