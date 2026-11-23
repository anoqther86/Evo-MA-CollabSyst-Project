from pathlib import Path
from zipfile import ZipFile

import pytest

from evo_ma.cli import build_parser, dispatch
from evo_ma.integration.public_files import describe, public_name
from test_requester_rework import returned_package


def test_project_download_preserves_paths_and_single_file_matches_the_same_ref(tmp_path, monkeypatch):
    team, review, _ = returned_package(tmp_path, monkeypatch, primary_path="site/index.html")
    docs = review["documents"]
    target = next(d for d in docs if d["name"] == "site/index.html")
    ref = target["ref"]
    folder = tmp_path / "downloads"
    def run(command, *options):
        args = build_parser().parse_args(["team",command,"--session","catalogue",*options])
        result, code = dispatch(args,team.engine.settings)
        assert code == 0
        return result
    opts = ["--artifact-id",ref["artifact_id"],"--version",str(ref["version"]),"--download-dir",str(folder)]
    saved = Path(run("artifact", *opts)["saved_to"])
    assert saved.name == target["download_name"] and target["version_label"] in saved.name
    assert target["target_selector"] == f"{ref['artifact_id']}@{ref['version']}"
    assert saved.read_bytes() == team.artifact("catalogue",ref["artifact_id"],ref["version"])["files"]["site/index.html"].encode()
    assert run("artifact", *opts)["saved_to"] == str(saved)
    saved.write_text("local edits", encoding="utf8")
    with pytest.raises(ValueError, match="different file"):
        run("artifact", *opts)
    assert saved.read_text("utf8") == "local edits"
    package = run("export","--delivery-id",review["delivery_id"],"--download-dir",str(folder))
    assert package["status"] == "AWAITING_HUMAN"
    with ZipFile(package["saved_to"]) as z:
        assert set(z.namelist()) == {d["name"] for d in docs}
        assert all(z.read(d["name"]) == team.artifact("catalogue",d["ref"]["artifact_id"],
                   d["ref"]["version"])["files"][d["name"]].encode() for d in docs)
    with pytest.raises(ValueError, match="delivery ID"):
        run("export","--delivery-id","unknown-delivery","--download-dir",str(folder))
    receipt = run("review-delivery","--run-id",review["run_id"],"--delivery-id",review["delivery_id"],
                  "--decision","revise","--feedback","Update the heading.","--target-ref",target["download_name"])
    assert receipt["target"] == ref and receipt["status"] == "CHANGES_REQUESTED"


def test_same_version_different_sources_and_bytes_remain_distinct():
    ref = {"artifact_id":"first", "version":1, "sha256":"a"*64}
    names = {public_name("app.py", r)["download_name"] for r in (
        ref, {**ref,"version":2}, {**ref,"sha256":"b"*64}, {**ref,"artifact_id":"second"})}
    assert len(names) == 4 and all(n.startswith("app.v") and n.endswith(".py") for n in names)


def test_export_without_submission_and_unchanged_prior_file_have_distinct_status():
    from test_customer_products import run_state
    state, root, _, export = run_state()
    ref = export("hours.md","coordinator","Open at nine.")
    author = state["tasks"]["make-hours"]
    author.update(status="RUNNING",artifact_refs=[])
    doc = {"name":"hours.md", "ref":ref, "file_review":{"ref":ref,"verdict":"pass"}}
    scope = root["input"]["scope_id"]
    opened = describe([doc],state,scope)[0]
    assert opened["submission_state"] == "exported_draft"
    assert opened["file_review"]["download_name"] == opened["download_name"]
    state["revision_workflow"] = {"retained_documents":[{"name":"hours.md","ref":ref}]}
    assert describe([doc],state,scope)[0]["submission_state"] == "retained_prior_version"
