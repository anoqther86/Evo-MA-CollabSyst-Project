import hashlib
import json
from pathlib import Path
import re
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/local"))
import course_final_transfer_cases as cases
import course_trial
from mid_hkgai_cases import role_prompts


@pytest.mark.parametrize("case_id", cases.CASE_IDS)
def test_public_packet_matches_course_assignment_and_immutable_materials(tmp_path, case_id):
    case = cases.get_case(case_id)
    cases.write_packet(case_id, tmp_path)
    roles = tmp_path / "01_role_initialization.md"
    assert set(role_prompts(roles)) == {"coordinator", "researcher", "reviewer", "editor"}
    assert roles.read_text(encoding="utf-8") == case["role_initialization"]
    task = (tmp_path / "02_task_1.md").read_text(encoding="utf-8")
    goal, = re.findall(r"```text\n(.*?)\n```", task, re.S)
    assert goal == case["research_goal"] == case["review_goal"]
    assert all(criterion in task for criterion in case["acceptance"])
    followup = (tmp_path / "03_task_2.md").read_text(encoding="utf-8")
    packet = course_trial.researcher_packet(case, "2026-11-21", None)
    assert packet["source_mode"] == "local_only" and packet["task"]["goal"].startswith(goal)
    assert followup.split("```text\n")[1].split("\n```")[0] not in json.dumps(packet)
    for item, ref in zip(case["files"].values(), packet["task"]["inputs"], strict=True):
        path = tmp_path / item["path"]
        assert path.read_bytes().decode() == item["text"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == ref["sha256"]
    target = cases.TARGETS[case_id]
    files = list(case["files"].values())
    target_text = files[target["source_number"] - 1]["text"]
    assert target["source_sentence"] in target_text
    assert sum(bool(re.search(target["marker"], f["text"], re.I)) for f in files) == 1
    rest = "\n".join(f["text"] for f in files if f["text"] != target_text)
    assert all(re.search(pattern, rest, re.I) for pattern in target["retained_patterns"])
    assert not re.search(target["marker"], goal, re.I)
    assert all(key not in json.dumps(packet) for key in ["retained_patterns", "source_sentence", "expected_verdict"])


def test_next_comparison_is_separable_from_the_completed_meetings():
    target = cases.TARGETS["attendance-pilot"]
    assert re.search(target["marker"], "Compare both reminders at the same meeting time.", re.I)
    assert re.search(target["marker"], "Hold timing constant for the two reminders.", re.I)
    observed = ("Twelve attended the afternoon noticeboard meeting; twenty attended the evening text-reminder "
                "meeting. The change in time makes the causal interpretation uncertain and confounded.")
    assert not re.search(target["marker"], observed, re.I)
    assert all(re.search(pattern, observed, re.I) for pattern in target["retained_patterns"])
