import pytest

from evo_ma.integration.native_space import NativeSpace
from evo_ma.contracts import ToolResult


ACTORS = ["keeper", "curator", "registrar", "publisher"]
WRITE = ["files.write", "artifacts.export"]


def test_native_exact_handoff_does_not_share_workspace_or_overwrite_draft(tmp_path):
    s = NativeSpace(tmp_path, "exhibit", ACTORS, offline=True)
    old = s.publish("curator","out/card.txt","earlier",grants=WRITE)
    latest = s.publish("curator","out/card.txt","corrected",grants=WRITE)
    assert (old["version"],latest["version"]) == (1,2)
    assert s.publish("curator","out/card.txt","corrected",grants=WRITE) == latest
    s.publish("registrar","out/card.txt","my own draft",grants=WRITE)
    reviewed, = s.open_files("registrar",[latest],grants=["files.read"])
    assert reviewed["text"] == "corrected" and reviewed["opened_by"] == "registrar"
    assert s.execute("registrar","files.read",{"path":"out/card.txt"},grants=["files.read"])["text"] == "my own draft"
    assert s.inspect(old)["text"] == "earlier"
    with pytest.raises(ValueError, match="exact version"):
        s.inspect({**latest,"version":1})
    other = NativeSpace(tmp_path, "other", ACTORS, offline=True)
    with pytest.raises(ValueError, match="exact version"):
        other.inspect(latest)
    with pytest.raises(ValueError):
        s.execute("publisher","files.read",{"path":"out/card.txt"},grants=["files.read"])


def test_native_scope_and_tools_are_checked_per_order(tmp_path):
    s = NativeSpace(tmp_path, "one", ACTORS, offline=True)
    r = s.supply("rules.md","Official requirements")
    assert s.open_files("publisher",[r],grants=["files.read"])[0]["owner"] == "requester"
    with pytest.raises(PermissionError):
        s.publish("publisher","accepted.md","text",grants=["files.read"])
    with pytest.raises(PermissionError):
        s.open_files("stranger",[r],grants=["files.read"])
    with pytest.raises(PermissionError):
        s.execute("publisher","search.query",{"query":"public"},grants=["search.query"])
    with pytest.raises(ValueError):
        s.publish("publisher","../secret","text",grants=WRITE)
    old = s.publish("publisher","note.md","private",grants=WRITE)
    reopened = NativeSpace(tmp_path, "one", ACTORS, offline=True)
    assert reopened.inspect(old)["text"] == "private"
    assert reopened.execute("publisher","files.read",{"path":"note.md"},grants=["files.read"])["text"] == "private"
    with pytest.raises(ValueError, match="verified"):
        NativeSpace(tmp_path,"two",ACTORS,offline=True,code_runner=object())


def test_code_test_executes_pinned_input_for_any_named_member(tmp_path):
    class Runner:
        isolation_verified = work_order_execution = True
        verification_id = "deployment-test"

        def run_snapshot(self, invocation, files):
            assert invocation.caller == "member:registrar"
            assert invocation.arguments == {"timeout_s":10,"entry":"main.py"}
            assert files == {"main.py":b"print(7)"}
            return ToolResult(request_id=invocation.request_id, ok=True, data={"exit_code":0,"output":"7"})

    s = NativeSpace(tmp_path,"one",ACTORS,offline=True,code_runner=Runner())
    first = s.publish("publisher","main.py","print(7)",grants=WRITE)
    s.publish("publisher","main.py","print(9)",grants=WRITE)
    result = s.execute("registrar","code.run",{"entry":"main.py","timeout_s":10},grants=["code.run"],inputs=[first])
    assert result["snapshot_hashes"] == {"main.py":first["sha256"]}
    assert result["exit_code"] == 0 and result["verification_id"] == "deployment-test"
    with pytest.raises(PermissionError):
        s.execute("registrar","code.run",{"entry":"main.py"},grants=["files.read"],inputs=[first])
