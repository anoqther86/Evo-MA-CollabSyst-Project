"""Exercise the public classroom CLI with deterministic model decisions and real file handoffs."""
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

from evo_ma.cli import main


ROLE_TEXT = {
    "wayfinder": ("Route Cartographer", "You compare trail records, collect facts and inspect written directions."),
    "signpainter": ("Waymark Painter", "You prepare readable signs from surveys and approved field reports."),
    "convener": ("Trail Steward", "You lead the whole team. Assign tasks across the group and decide final delivery."),
    "listener": ("Echo Mapper", "You verify reported observations and collect readings on later surveys."),
}


def output(name, body):
    return {"kind": "submit", "files": [{"name": name, "text": body}], "summary": "Submitted " + name}


def review(name, body, correction=""):
    verdict = "revise" if correction else "pass"
    return {"kind": "review", "verdict": verdict, "items": [
        {"name": name, "sha256": sha256(body.encode()).hexdigest(), "verdict": verdict,
         "reason": correction or "Compared the complete sign against the field record and requester changes.",
         "correction": correction}]}


def work(ident, actor, capability, activity, goal, acceptance, outputs, dependencies):
    tools = ["files.read"]
    if outputs:
        tools += ["files.write", "artifacts.export"]
    return {"id": ident, "actor_id": actor, "capability": capability, "activity": activity, "goal": goal,
            "acceptance": [acceptance], "outputs": outputs, "depends_on": dependencies, "tools": tools}


def sign_plan(source_actor, examining_actor, product):
    return {"deliverables": [product], "question": "", "orders": [
        work("survey", source_actor, "produce", "Field survey", "Extract the signed routing decision.",
             "Identify the authority and the fork.", ["survey.md"], []),
        work("paint", "signpainter", "produce", "Waymark lettering", "Write the sign.",
             "A hiker at this fork can identify the permitted route.", [product], ["survey"]),
        work("compare", examining_actor, "review", "Route inspection", "Check the sign against the route and requester changes.",
             "The permitted side and the destination are legible on this sign.", [], ["survey", "paint"])]}


def test_selected_folder_in_multi_scenario_zip_uses_its_actual_teacher_roles(tmp_path, capsys):
    packet = tmp_path / "course.zip"
    with ZipFile(packet, "w") as archive:
        for folder, marker in [("scenario_1_software_engineering", "selected"), ("scenario_2_newsroom", "other")]:
            roster = "\n".join(f"## {label} ({marker}_{ident})\n```text\n{prompt}\n```\n"
                               for ident, (label, prompt) in ROLE_TEXT.items())
            archive.writestr(f"outer/{folder}/01_role_initialization.md", roster)
            archive.writestr(f"outer/{folder}/02_task_1.md", f"Deliver the {marker} route map.")
    rc = main(["team","create","--data-dir",str(tmp_path / "data"),"--session","zipped",
               "--profile","software","--roster",str(packet),"--task-pack",str(packet),"--mode","offline"])
    result = json.loads(capsys.readouterr().out)
    assert rc == 0, result
    assert result["runtime"] == "prompt-native" and result["leader_id"] == "selected_convener"
    assert {a["actor_id"] for a in result["actors"]} == {f"selected_{ident}" for ident in ROLE_TEXT}
    assert result["task_count"] == 1


def test_new_roster_signed_rework_then_roles_switch_in_next_queued_task(tmp_path, capsys):
    packet = tmp_path / "trail_packet"
    packet.mkdir()
    (packet / "01_role_initialization.md").write_text("\n".join(
        f"## {name} ({ident})\n\n```text\n{prompt}\n```\n" for ident, (name, prompt) in ROLE_TEXT.items()),
        encoding="utf-8")
    goals = ["Write an east gate walking sign using the ranger's record.",
             "Write the return sign with the ranger's new route and the signed walking sign."]
    for index, goal in enumerate(goals, 1):
        (packet / f"0{index+1}_task_{index}.md").write_text(
            f"# Task {index}\n\n```text\n{goal}\n```\n", encoding="utf-8")

    def team(command, *args, expected=0):
        code = main(["team", command, "--data-dir", str(tmp_path / "data"), "--session", "trail",
                     *map(str, args)])
        result = json.loads(capsys.readouterr().out)
        assert code == expected, result
        return result

    def case(number, decisions):
        path = tmp_path / f"decisions-{number}.json"
        path.write_text(json.dumps({"decisions": decisions}), encoding="utf-8")
        return path

    def requester_reply(offer, choice, *extra, expected=0):
        return team("review-delivery", "--run-id", offer["run_id"], "--delivery-id",
                    offer["delivery"]["delivery_id"], "--decision", choice, *extra, expected=expected)

    initial = team("create", "--roster", packet, "--task-pack", packet, "--mode", "offline")
    assert initial["runtime"] == "prompt-native" and initial["leader_id"] == "convener"
    assert {a["actor_id"]: a["instructions"] for a in initial["actors"]} == {
        ident: values[1] for ident, values in ROLE_TEXT.items()}
    assert initial["task_count"] == 2 and initial["tasks_started"] == 0

    record = tmp_path / "ranger.txt"
    record.write_text("At the East Gate fork: bear left to the lookout. Signed: Ranger Ada.", encoding="utf-8")
    sign = "east-sign.md"
    wrong = "East Gate: turn right to the lookout."
    repaired = "East Gate: bear left to the lookout."
    final = "East Gate: bear left to the lookout. Survey by Ranger Ada."
    correction = "The sign directs hikers right. Change it to left to match the ranger's record."
    acceptance = {"decision": "deliver", "name": "", "reason": "The commissioned sign is present and independently cleared."}
    task1 = case(1, [sign_plan("wayfinder", "listener", sign),
                     output("survey.md", "Ranger Ada's East Gate record specifies the left fork to the lookout."),
                     output(sign, wrong), review(sign, wrong, correction), output(sign, repaired),
                     review(sign, repaired), acceptance, output(sign, final), review(sign, final), acceptance])
    offer = team("start", "--case", task1, "--material", record)
    assert offer["status"] == "AWAITING_HUMAN" and offer["goal"] == goals[0]
    assert offer["delivery"]["files"][0]["version"] == 2
    assert [(e["ref"]["version"], e["verdict"]) for e in offer["events"] if e["event"] == "independent_review"] == [
        (1, "revise"), (2, "pass")]
    assert team("start", "--case", task1, expected=2)["ok"] is False

    revised = requester_reply(offer, "reject", "--target-ref", offer["delivery"]["documents"][0]["target_selector"],
                              "--feedback", "Add the surveyor's credit to the East Gate sign.")
    ref = revised["delivery"]["files"][0]
    assert revised["status"] == "AWAITING_HUMAN" and ref["version"] == 3
    assert revised["reviews"][0]["actor_id"] == "listener" and revised["reviews"][0]["ref"] == ref
    assert team("artifact", "--artifact-id", ref["artifact_id"], "--version", 3)["files"] == {sign: final}
    assert requester_reply(offer, "approve", expected=2)["ok"] is False
    signed = requester_reply(revised, "approve")
    receipt = signed["delivery"]["delivery_id"]
    assert signed["status"] == "SIGNED"
    archive = team("export", "--delivery-id", receipt, "--download-dir", tmp_path / "download")
    with ZipFile(Path(archive["saved_to"])) as package:
        assert package.read(sign).decode() == final

    record.write_text("Return via the south fork to East Gate. Signed: Ranger Ada.", encoding="utf-8")
    sign2 = "return.md"
    returning = "South fork leads back to East Gate. Survey by Ranger Ada."
    task2 = case(2, [sign_plan("listener", "wayfinder", sign2),
                     output("survey.md", "Ranger Ada's return record specifies the south fork to East Gate."),
                     output(sign2, returning), review(sign2, returning), acceptance])
    next_offer = team("start", "--case", task2, "--material", record)
    assert next_offer["status"] == "AWAITING_HUMAN" and next_offer["goal"] == goals[1]
    actions = {e["actor"]: e for e in next_offer["events"] if e["event"] == "member_action"}
    assert (actions["listener"]["order"], actions["wayfinder"]["order"]) == ("survey", "compare")
    assert {o["activity"] for o in next_offer["orders"]} == {"Field survey","Waymark lettering","Route inspection"}
    assert all(receipt in e["memory_sources"] and ref["sha256"] in e["opened"] for e in actions.values())
    final_state = requester_reply(next_offer, "approve")
    assert final_state["status"] == "SIGNED" and final_state["actors"] == initial["actors"]
    history = team("export")["runs"]
    assert [r["status"] for r in history] == ["SIGNED", "SIGNED"]
    assert [r["delivery"]["files"][0]["name"] for r in history] == [sign, sign2]


def test_leader_authors_two_files_and_returns_only_the_named_version(tmp_path):
    from evo_ma.config import Settings
    from evo_ma.integration.native_team import NativeTeam
    from evo_ma.integration.roster_identity import recognize_roster

    actors = [{"actor_id":key, "name":name, "instructions":prompt} for key,(name,prompt) in ROLE_TEXT.items()]
    team = NativeTeam(Settings(tmp_path), "two-products")
    team.create(recognize_roster(actors), [], 1, 600, "offline", "local_only", 2, 2)
    a, b = "board.md", "label.md"
    before, after, unchanged = "Walk east.", "Walk east to the gate.", "East entrance"
    writing = work("write", "convener", "produce", "Waymark lettering", "Make two distinct signs.", "Each sign is readable.", [a,b], [])
    writing["tools"].remove("files.read")  # No source or prior version exists on the first order.
    checking = work("check", "listener", "review", "Route inspection", "Read the two signs.", "Each sign is clear.", [], ["write"])
    plan = {"deliverables":[a,b], "orders":[writing,checking]}
    def vote(body):
        result = review(a,body)
        result["items"].extend(review(b,unchanged)["items"])
        return result
    first = output(a,before)
    first["files"].extend(output(b,unchanged)["files"])
    accept = {"decision":"deliver", "name":"", "reason":"Both independently cleared files are present."}
    offered = team.start(goal="Make a board and label.", script=[plan,first,vote(before),accept,
                                                              output(a,after),vote(after),accept])
    original = offered["delivery"]["files"]
    returned = team.review_delivery(offered["run_id"], offered["delivery"]["delivery_id"], "revise",
                                    "Name the destination in the board.", offered["delivery"]["documents"][0]["target_selector"])
    changed, same = returned["delivery"]["files"]
    assert changed["owner"] == "convener" and changed["version"] == 2
    assert original[1] == same
    assert any(e["event"] == "revision_input_granted" and e["actor"] == "convener" for e in returned["events"])
    assert [r["ref"] for r in returned["reviews"]] == [changed,same]
    review_action = next(e for e in reversed(returned["events"]) if e.get("action") == "review")
    checked = {row["current"]["name"]:row for row in review_action["version_context"]}
    assert checked[a]["relation"] == "revised"
    assert checked[a]["base"]["version"] == 1 and checked[a]["current"]["version"] == 2
    assert checked[a]["request"] == "Name the destination in the board."
    assert checked[a]["delta"]["added"] == " to the gate"
    assert checked[b]["relation"] == "unchanged" and "request" not in checked[b]
