"""Two-assignment classroom reproduction with contradictory QA, using the public CLI."""
from hashlib import sha256
import json
from zipfile import ZipFile

import pytest

from evo_ma.cli import main


BOOKING = {"booking.html": "<h1>Bookings</h1>", "README.md": "Open booking.html.",
           "release.md": "First booking release."}
RESEARCH = {"underlying-notes.md": "Internal scratchpad."}
DASHBOARD = {"dashboard.html": "<h1>Bookings by day</h1>"}


def order(key, member, outputs, deps):
    return {"id": key, "actor_id": member, "goal": "Produce the commissioned files." if outputs else "Check the exact files.",
            "acceptance": ["Use the agreed booking records."], "outputs": list(outputs), "depends_on": deps,
            "capability": "produce" if outputs else "review",
            "tools": ["files.read", "files.write", "artifacts.export"] if outputs else ["files.read"]}


def submit(files):
    return {"kind": "submit", "summary": "Submitted commissioned files.",
            "files": [{"name": name, "text": text} for name,text in files.items()]}


def review(files, overall="pass"):
    return {"kind": "review", "verdict": overall, "items": [
        {"name": name, "sha256": sha256(text.encode()).hexdigest(), "verdict": "pass",
         "reason": "Checked the supplied artifact.", "correction": ""} for name,text in files.items()]}


@pytest.fixture
def booking_room(tmp_path, capsys):
    roster = tmp_path / "01_role_initialization.md"
    roster.write_text(
        "## Technical Lead (lead)\n```text\nYou lead the whole team and decide final delivery.\n```\n"
        "## Software Developer (dev)\n```text\nYou build usable software.\n```\n"
        "## Test Engineer (qa)\n```text\nYou independently verify implemented behavior.\n```\n"
        "## Release Manager (release)\n```text\nYou prepare release materials.\n```\n", encoding="utf-8")
    (tmp_path/"02_task_1.md").write_text("Prepare a booking app, a README and a release note.")
    (tmp_path/"03_task_2.md").write_text("Extend the booking app with a dashboard.")

    def team(command, *options, expected=0):
        rc = main(["team", command, "--session", "booking", "--data-dir", str(tmp_path/"db"), *map(str,options)])
        row = json.loads(capsys.readouterr().out)
        assert rc == expected, row
        return row

    def start(decisions, expected=0):
        script = tmp_path / "next.json"
        script.write_text(json.dumps({"decisions": decisions}))
        return team("start","--case",script,expected=expected)

    team("create","--roster",roster,"--task-pack",tmp_path,"--mode","offline")
    plan = {"deliverables":list(BOOKING), "orders":[
        order("discovery","release",RESEARCH,[]), order("build","dev",BOOKING,["discovery"]),
        order("check","qa",[],["build"])]}
    stopped = start([plan,submit(RESEARCH),submit(BOOKING),review(BOOKING,"revise")],expected=1)
    assert stopped["status"] == "BLOCKED" and "disagrees with its per-file findings" in stopped["error"]
    assert not stopped["reviews"]
    return team,start,stopped


def sign_customer_files(team, state, tmp_path):
    offered = state["human_override_offer"]
    assert {r["name"] for r in offered["files"]} == set(BOOKING)
    assert offered["warnings"] and not offered["missing"]
    receipt = offered["delivery_id"]
    downloaded = team("export","--delivery-id",receipt,"--download-dir",tmp_path/"customer")
    with ZipFile(downloaded["saved_to"]) as archive:
        assert {key:archive.read(key).decode() for key in archive.namelist()} == BOOKING
    response = team("review-delivery","--run-id",state["run_id"],"--delivery-id",receipt,"--decision","accept-current")
    assert response["signoff"]["run_id"] == state["run_id"]
    assert response["signoff"]["delivery_id"] == receipt and response["signoff"]["status"] == "SIGNED"


def test_human_accepts_blocked_booking_delivery_then_next_task_opens_exact_files(tmp_path, booking_room):
    team,start,stopped = booking_room
    sign_customer_files(team,stopped,tmp_path)
    signed = team("status")
    assert signed["status"] == "SIGNED" and signed["delivery"]["acceptance_mode"] == "human_override"
    assert signed["reviews"] == []
    refs = signed["delivery"]["files"]
    assert {r["name"]:r["sha256"] for r in refs} == {
        name:sha256(body.encode()).hexdigest() for name,body in BOOKING.items()}
    next_plan = {"deliverables":list(DASHBOARD), "orders":[
        order("extend","dev",DASHBOARD,[]), order("check","qa",[],["extend"])]}
    second = start([next_plan,submit(DASHBOARD),review(DASHBOARD),
                    {"decision":"deliver","name":"","reason":"The checked dashboard is ready to show."}])
    production = next(e for e in second["events"] if e["event"]=="member_action" and e["actor"]=="dev")
    assert set(production["opened"]) == {r["sha256"] for r in refs}
    assert second["status"]=="AWAITING_HUMAN" and second["api_calls"]==0


def test_later_human_acceptance_keeps_existing_dashboard_run_unchanged(tmp_path, booking_room):
    team,start,stopped = booking_room
    team("review-delivery","--run-id",stopped["run_id"],"--delivery-id",stopped["partial_id"],
         "--decision","continue-unsigned")
    plan = {"deliverables":list(DASHBOARD), "orders":[
        order("extend","dev",DASHBOARD,[]), order("check","qa",[],["extend"])]}
    missing = {"kind":"tool","tool":"files.read","arguments":{"path":"dashboard.html"}}
    current = start([plan,missing],expected=1)
    assert current["status"] == "BLOCKED" and not current["staged_files"]
    history = team("export",expected=1)["runs"]
    assert not current.get("human_override_offer") and history[0]["status"] == "CONTINUED_UNSIGNED"
    session = tmp_path/"db/sessions/booking/session.json"
    previous_task2 = json.loads(session.read_bytes())["runs"][1]
    sign_customer_files(team,history[0],tmp_path)
    after = team("export",expected=1)["runs"]
    assert after[0]["status"] == "SIGNED" and after[0]["delivery"]["acceptance_mode"] == "human_override"
    assert after[0]["reviews"] == []
    assert after[1] == history[1]
    assert json.loads(session.read_bytes())["runs"][1] == previous_task2
