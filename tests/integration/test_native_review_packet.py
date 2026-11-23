from hashlib import sha256

import pytest

from evo_ma.integration import native_review_packet as review


def file(name, text):
    return {"name":name, "sha256":sha256(text.encode()).hexdigest(), "text":text}


def packet(target, *sources):
    return {"your_teacher_role":{"instructions":"Check the interpretation."}, "requester_task":"Issue a notice.",
            "current_feedback":"", "leader_order":{"acceptance":["Use the exact reading."]},
            "review_targets":[{"name":target["name"],"sha256":target["sha256"]}],
            "tool_observations":[], "opened_files":[target,*sources]}


def test_exact_read_duplicates_do_not_crowd_out_source_body(monkeypatch):
    source = file("record.txt", "Rain ☂." * 200)
    data = packet(file("notice.md","Rain expected."), source)
    data["tool_observations"] = [{"tool":"files.read","result":{**source,"ok":True}}]
    monkeypatch.setattr(review, "_LIMIT", review._size("review",data,{}) - 10)
    output = review.prepare(data,"review",{},lambda *args: pytest.fail("unnecessary additional call"))
    assert output["opened_files"] == data["opened_files"]
    assert "text" not in output["tool_observations"][0]["result"]
    assert data["tool_observations"][0]["result"]["text"] == source["text"]


def test_large_review_reads_even_contrary_final_source_and_retains_exact_target(monkeypatch):
    files = [file("early.md","First estimate 20.\n" * 500),
             file("late.md","Correction.\n" * 550 + "Only 12 were observed.")]
    target = file("bulletin.md","20 were observed.")
    data = packet(target, *files)
    monkeypatch.setattr(review, "_LIMIT", 5500)
    opened = {}
    def decide(instruction, part, schema):
        assert part["review_targets"] == [target]
        assert review._size(instruction, part, schema) <= review._LIMIT
        chunks = opened.setdefault(part["source"]["sha256"],[])
        assert part["start_character"] == sum(len(text) for text in chunks)
        chunks.append(part["text"])
        quote = "Only 12 were observed."
        return {"quotes":[quote] if quote in part["text"] else [], "note":""}
    result = review.prepare(data,"review",{},decide)
    assert review._size("review",result,{}) <= review._LIMIT
    assert [r for r in result["opened_files"] if "text" in r] == [target]
    for source in files:
        assert "".join(opened[source["sha256"]]) == source["text"]
    assert result["support_readings"][-1]["quotes"] == ["Only 12 were observed."]


def test_large_review_refuses_invented_excerpt_and_never_shortens_target(monkeypatch):
    data = packet(file("decision.txt","Approved"), file("record.txt","Unconfirmed. " * 1000))
    monkeypatch.setattr(review,"_LIMIT",4000)
    with pytest.raises(ValueError,match="verbatim source"):
        review.prepare(data,"review",{},lambda *args: {"quotes":["Confirmed."],"note":""})
    oversized = packet(file("decision.txt","Target content. " * 1000))
    with pytest.raises(ValueError,match="decision.txt"):
        review.prepare(oversized,"review",{},lambda *args: pytest.fail("incomplete target"))


def test_current_executable_target_wins_over_ancestral_version_with_the_same_name():
    old, new = file("solver.py","old logic"), file("solver.py","correct implementation")
    older, newer = file("settings.ini","small"), file("settings.ini","large")
    shared = file("usage.md","Instructions")
    opened = [new,shared,old,older,newer]
    assert review.workspace_files(opened,[new,shared],[new]) == {"solver.py":new,"usage.md":shared}
    assert review.workspace_files(opened,[new,newer],[new])["settings.ini"] == newer
