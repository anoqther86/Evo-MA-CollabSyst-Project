"""Use a temporary bare Git repository; no external remote or credentials."""
import hashlib
import os
import subprocess

import pytest

from evo_ma.config import Settings
from evo_ma.integration import engine as engine_module
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.publication import GitReleaseTarget
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions
from evo_ma.runtime.registry import default_registry
from evo_ma.tools.git_publish import GitPublisher


def git(directory, *args):
    return subprocess.check_output(["git", "-c", "user.name=Test Fixture", "-c",
        "user.email=fixture@example.invalid", "-c", f"core.hooksPath={os.devnull}", *args],
        cwd=directory, text=True, stderr=subprocess.DEVNULL,
        env={"PATH": os.defpath, "GIT_TERMINAL_PROMPT": "0"}).strip()


@pytest.fixture
def local_release(tmp_path, monkeypatch):
    repo, seed = tmp_path / "remote.git", tmp_path / "seed"
    git(tmp_path, "init", "--bare", "--initial-branch=main", str(repo))
    git(tmp_path, "init", "--initial-branch=main", str(seed))
    (seed / "result.txt").write_text("old")
    git(seed, "add", "result.txt")
    git(seed, "commit", "-m", "Seed fixture")
    git(seed, "push", str(repo), "main")
    base = git(repo, "rev-parse", "main")
    publisher = GitPublisher(tmp_path / "staging", author_name="Release Fixture", author_email="release@example.invalid")
    target = GitReleaseTarget(publisher, str(repo), "main", base, repo,
                              {"result.txt": "result.txt", "new.txt": "new.txt"}, "Update fixture report")
    settings = Settings(data_dir=tmp_path / "data", provider="hkgai", model="fixture",
                        base_url="https://api1.hkgai.net", api_key="synthetic-test-key")
    registry_scripts = {}
    monkeypatch.setattr(engine_module, "build_team_registry", lambda *a, **kw: default_registry(registry_scripts))
    def forbid_model(*args, **kwargs):
        pytest.fail("No provider call is allowed in the local Git acceptance fixture")
    monkeypatch.setattr(engine_module.TrustedModelClient, "generate_json", forbid_model)
    engine = TeamEngine(settings, publication_target=target)
    sessions = Sessions(settings.data_dir, engine)
    sessions.create(build_scenario("publish"), "live", private_agent="coder")
    return sessions, target, repo, registry_scripts


def tool(name, **args):
    return {"kind": "tool", "payload": {"tool_name": name, "arguments": args}}


def script(filename="result.txt"):
    return {"scripts": {"coder": [
        tool("git.publish", decision="approve"),
        tool("files.write", path=filename, content="approved contents"),
        tool("artifacts.export", paths=[filename]),
        tool("git.prepare", artifact_refs="$OBSERVATION_ARTIFACTS", repository="ignored"),
        tool("git.prepare", artifact_refs="$OBSERVATION_ARTIFACTS"),
        tool("git.publish"),
        tool("git.publish"),
        {"kind": "submit", "payload": {"result_type": "answer", "summary": "Recorded tool receipts.",
                                      "artifact_refs": [], "evidence_event_ids": []}},
    ]}}


@pytest.mark.parametrize("decision", ["approve", "deny", "changed_file", "unknown_push"])
def test_publication_is_bound_to_human_bytes_identity_and_first_attempt(local_release, decision, monkeypatch):
    sessions, target, repo, registry_scripts = local_release
    registry_scripts.update(script()["scripts"])
    status = sessions.post("publish", "Prepare the fixed version.", run_id="one", options={"web_search": False})
    assert status["status"] == "WAITING_HUMAN"
    approval, = status["pending_requests"]
    prepared = approval["prepared_action"]
    detail = prepared["details"]["prepared"]
    assert detail["file_sha256"] == {"result.txt": hashlib.sha256(b"approved contents").hexdigest()}
    assert "+approved contents" in detail["diff"] and prepared["details"]["target"]["author_name"] == "Release Fixture"
    assert git(repo, "rev-parse", "main") == target.base_sha
    with pytest.raises(ValueError, match="proxy"):
        sessions.reply("publish", approval["request_id"], decision="approve", action_hash=prepared["action_hash"],
                       provenance="proxy-rehearsal")
    with pytest.raises(ValueError, match="hash"):
        sessions.reply("publish", approval["request_id"], decision="approve", action_hash="0" * 64)
    if decision == "changed_file":
        path = target.publisher.publish_root / detail["publication_id"] / "worktree" / "result.txt"
        path.write_text("changed after preparation")
    if decision == "unknown_push":
        monkeypatch.setattr(target.publisher, "publish", lambda pub_id: {"publication_id": pub_id, "status": "UNKNOWN"})
    grant = decision != "deny"
    sessions.reply("publish", approval["request_id"], decision="approve" if grant else "deny",
                   action_hash=prepared["action_hash"] if grant else None)
    # Reconstruct the controller in the way the CLI does after human interaction.
    restarted = TeamEngine(sessions.engine.settings, publication_target=target)
    sessions = Sessions(restarted.settings.data_dir, restarted)
    final = sessions.resume("publish")
    assert final["status"] == "DONE"
    state = restarted.snapshot("one")
    receipts = [r["result"] for r in state["requests"].values() if r["type"] == "tool"]
    publish = [r for r in receipts if r["data"]["tool_name"] == "git.publish"]
    prepares = [r for r in receipts if r["data"]["tool_name"] == "git.prepare"]
    assert [r["ok"] for r in prepares] == [False, True]
    assert [r["ok"] for r in publish] == [False, decision == "approve", False]
    record = state["actions"][prepared["action_ref"]]
    if decision == "approve":
        assert record["status"] == "VERIFIED"
        assert git(repo, "rev-parse", "main") == publish[1]["data"]["commit_sha"]
        assert git(repo, "show", "main:result.txt") == "approved contents"
        assert git(repo, "log", "-1", "--format=%an <%ae>", "main") == "Release Fixture <release@example.invalid>"
    else:
        assert git(repo, "rev-parse", "main") == target.base_sha
        assert record["status"] == ("DENIED" if decision == "deny" else "UNKNOWN")
        if decision == "unknown_push":
            assert publish[1]["error"]["code"] == "PUBLICATION_UNKNOWN"
            assert len(list(target.publisher.publish_root.glob("pub-*"))) == 1
            another = sessions.post("publish", "Prepare the fixed version again.", options={"web_search": False})
            pending, = another["pending_requests"]
            sessions.reply("publish", pending["request_id"], decision="approve",
                           action_hash=pending["prepared_action"]["action_hash"])
            second = sessions.resume("publish")
            another_state = restarted.snapshot(second["run_id"])
            assert another_state["actions"][pending["prepared_action"]["action_ref"]]["status"] == "UNKNOWN"
            assert git(repo, "rev-parse", "main") == target.base_sha


def test_untracked_destination_cannot_be_published_without_a_complete_diff(local_release):
    sessions, target, repo, registry_scripts = local_release
    registry_scripts.update(script("new.txt")["scripts"])
    final = sessions.post("publish", "Prepare a new file.", options={"web_search": False})
    assert not final["pending_requests"]
    assert not sessions.engine.snapshot(final["run_id"])["actions"]
    assert git(repo, "rev-parse", "main") == target.base_sha


def test_offline_mode_has_no_publication_capability_even_with_a_deployment_target(local_release):
    sessions, target, repo, _ = local_release
    offline = sessions.engine._dispatcher(build_scenario("offline"), "offline", {})
    assert not {"git.prepare", "git.publish"}.intersection(offline.tools.catalog("coder"))
    assert offline.tools.publication_target is None
    assert git(repo, "rev-parse", "main") == target.base_sha
