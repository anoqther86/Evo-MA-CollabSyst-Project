import json

from evo_ma.config import Settings
from evo_ma.integration.native_team import NativeTeam, read
from evo_ma.integration.room_conversation import ask
from evo_ma.integration.roster_identity import read_roster, recognize_roster
from pathlib import Path


def test_public_questions_are_free_of_private_threads_and_do_not_change_work(tmp_path,monkeypatch):
    team = NativeTeam(Settings(tmp_path),"group-chat")
    roster = read_roster(Path(__file__).resolve().parents[2]/"fixtures/dev/reading_room")
    team.create(recognize_roster(roster),["Task One"],1,600,"offline","local_only",2,2)
    private = team.directory/"private"/"lens"/"private-thread"
    private.mkdir(parents=True)
    (private/"conversation.json").write_text('["only the floor observer saw this"]')
    before = read(team.path)
    def decide(_state,_run,*,private=False):
        assert private  # A side conversation has its own call deadline.
        def response(messages,schema):
            assert before["leader_id"]=="bell" and messages[0]["content"].startswith(before["actors"][0]["instructions"])
            assert "only the floor observer saw this" not in json.dumps(messages)
            return {"answer":"I assign and check work."}
        return response
    monkeypatch.setattr(team,"decision",decide)
    original = ask(team,"What do you do?")
    view = team.view(read(team.path))
    assert view["chat"] == [original] and view["status"]=="CREATED"
    assert read(team.path) == before
