from evo_ma.integration.console_events import GroupFeed, debug_lines, status_lines


def snapshot(status="WORKING", **fields):
    return {
        "session_id": "trail", "run_id": "trail-t1", "task_number": 1, "task_count": 2,
        "status": status, "leader_id": "map", "waiting_for": "map", "remaining_seconds": 81.4,
        "elapsed_seconds": 22.5, "actors": [{"actor_id":"map", "name":"Trail Steward",
                                            "instructions":"internal instructions"}],
        **fields,
    }


def test_public_poll_announces_one_question_then_only_its_new_explanation():
    state = snapshot("WAITING_HUMAN", waiting_for="requester",
                     question={"request_id":"1", "actor":"map", "text":"Which entrance should we use?"})
    feed = GroupFeed()
    assert feed.observe(state) == ["Trail Steward: Which entrance should we use?", "Use /answer TEXT or /explain TEXT."]
    assert feed.observe(dict(state, remaining_seconds=80.0)) == []
    state["question"]["explanation"] = "North opens earlier than east."
    assert feed.observe(state) == ["Trail Steward: North opens earlier than east.", "Use /answer TEXT or /explain TEXT."]
    assert feed.observe(state) == []
    assert "waiting for your answer" in status_lines(state)[0]


def test_versioned_return_and_revised_offer_are_reported_once_with_the_actual_location():
    feed = GroupFeed()
    offer = snapshot("AWAITING_HUMAN", delivery={"delivery_id":"first","files":[{"name":"gate.md","version":1}]})
    assert "gate.md (v1)" in feed.observe(offer)[0]
    assert feed.observe(offer) == []
    location = r"E:\Class Project\deliveries\run-1"
    assert f"Saved to {location}" in feed.observe(offer, download=location)
    assert feed.observe(offer, download=location) == []
    event = {"event":"requester_decision","decision":"reject","feedback":"Correct the gate.", "delivery_id":"first"}
    lines = feed.observe(snapshot(events=[event]))
    assert any("returned to the team" in line for line in lines)
    assert feed.observe(offer) == []  # An older asynchronous poll.
    updated = snapshot("AWAITING_HUMAN", events=[event],
                       delivery={"delivery_id":"second", "files":[{"name":"gate.md","version":2}]})
    assert "gate.md (v2)" in feed.observe(updated)[0]
    assert "signed" in feed.observe(snapshot("SIGNED", events=[event]))[0]
    assert feed.observe(snapshot("SIGNED", events=[event])) == []


def test_signed_room_reopened_before_local_download_gets_the_actual_path():
    feed = GroupFeed()
    signed = snapshot("SIGNED", delivery={"delivery_id":"checked","files":[{"name":"gate.md","version":2}]})
    assert "signed" in feed.observe(signed)[0]
    assert feed.observe(signed, download="D:/Deliveries/task-1") == ["Saved to D:/Deliveries/task-1"]
    assert feed.observe(signed, download="D:/Deliveries/task-1") == []


def test_status_debug_and_feed_are_public_projections_of_the_snapshot():
    state = snapshot(orders=[{"id":"abc","actor_id":"map","status":"queued","activity":"Map the trail",
                              "instructions":"secret-order","observations":["internal trace"]}],
                     private="private-message", events=[{"event":"member_action","memory_sources":["private-memory"]}])
    feed = GroupFeed()
    assert feed.observe(state) == ["Task 1/2 is underway."]
    assert feed.observe(state) == []
    status = " ".join(status_lines(state))
    assert "Trail Steward" in status and "1:21 remaining" in status and "0:22 elapsed" in status
    blocked = dict(state, status="BLOCKED", error="Model unavailable\ninput_value=secret-order", staged_files=["x"])
    assert "/files" in feed.observe(blocked)[0]
    debug = "\n".join(debug_lines(blocked))
    assert "Map the trail" in debug and "Model unavailable" in debug
    assert not any(secret in debug for secret in ("private-message","internal trace","secret-order","private-memory"))


def test_debug_identifies_who_tried_recovery_and_what_is_retrievable():
    state = snapshot("BLOCKED", error="Evidence handoff incomplete.", plan_recovery="used",
        events=[{"event":"internal_recovery_scheduled","order":"produce","remedy":"retried the exact handoff"}],
        internal_blocker={"owner":"map","stage":"produce","order":"produce",
                          "missing_submissions":["notice.md"],"awaiting_review":["guide.md"],
                          "available_versions":[{"name":"guide.md","version":2}]})
    result = "\n".join(debug_lines(state))
    for visible in ("Trail Steward", "retried the exact handoff", "Missing submission: notice.md",
                    "Awaiting review: guide.md", "Retrievable: guide.md v2"):
        assert visible in result
    assert "/update" not in result


def test_group_chat_on_join_then_new_public_turns_without_leaking_old_or_private_messages():
    feed = GroupFeed()
    history = [{"id":str(i),"actor_id":"map","question":f"Question {i}?","answer":f"Answer {i}.","run_id":"trail-t1"}
               for i in range(8)]
    state = snapshot(chat=history, private_chat=[{"text":"personal diary"}])
    joined = feed.observe(state)
    assert [line for line in joined if line.startswith("You:")] == [f"You: Question {i}?" for i in range(3, 8)]
    assert "personal diary" not in " ".join(joined)
    assert feed.observe(state) == []
    history.append({"id":"8","actor_id":"map","question":"What changed?","answer":"Gate A.\x1b[2J","run_id":"trail-t1"})
    assert feed.observe(state) == ["You: What changed?", "Trail Steward: Gate A."]
