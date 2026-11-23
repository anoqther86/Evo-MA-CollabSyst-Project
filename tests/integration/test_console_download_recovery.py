"""An edited or missing customer-side file must never authorize the wrong sign-off."""
import hashlib
from pathlib import Path
from zipfile import ZipFile

import pytest

from evo_ma.integration.console_files import check_download, disk_path, fetch_delivery, fetch_staged


class ReturnedFiles:
    def __init__(self):
        self.bodies = {"directions.md":"Use the east gate.", "map/label.txt":"East gate"}
        self.refs = [{ "name":name, "version":2, "artifact_id":f"file-{i}", "size":len(body.encode()),
                       "sha256":hashlib.sha256(body.encode()).hexdigest()}
                     for i,(name,body) in enumerate(self.bodies.items())]
        self.receipt = "a" * 64
        self.state = {"task_number":1, "delivery":{"delivery_id":self.receipt, "files":self.refs},
                      "staged_files":self.refs}

    def call(self, command, group, *args):
        if command == "export":
            dest = Path(args[args.index("--download-dir")+1])
            with ZipFile(disk_path(dest / f"delivery-{self.receipt}.zip"),"w") as bundle:
                for name,body in self.bodies.items():
                    bundle.writestr(name,body)
            return {}
        assert command == "artifact"
        ident = args[args.index("--artifact-id")+1]
        ref = next(ref for ref in self.refs if ref["artifact_id"] == ident)
        return {"ref":ref, "files":{ref["name"]:self.bodies[ref["name"]]}}


@pytest.mark.parametrize("conflict", ["edited", "missing"])
def test_retrieve_exact_package_again_after_customer_edits_or_moves_one_file(tmp_path, conflict):
    bridge = ReturnedFiles()
    original = fetch_delivery(bridge,"park",bridge.state,tmp_path)
    first_file = original / "directions.md"
    if conflict == "edited":
        first_file.write_text("My private notes", encoding="utf-8")
    else:
        first_file.rename(original / "my-copy.md")
    with pytest.raises(ValueError):
        check_download(original,bridge.state["delivery"])
    restored = fetch_delivery(bridge,"park",bridge.state,tmp_path)
    assert restored != original
    check_download(restored,bridge.state["delivery"])
    assert (restored/"directions.md").read_text(encoding="utf-8") == bridge.bodies["directions.md"]
    assert (restored/"map/label.txt").read_text(encoding="utf-8") == bridge.bodies["map/label.txt"]
    if conflict == "edited":
        assert first_file.read_text(encoding="utf-8") == "My private notes"
    else:
        assert (original/"my-copy.md").exists()


def test_fetching_staged_work_preserves_an_edited_user_copy(tmp_path):
    bridge = ReturnedFiles()
    saved = fetch_staged(bridge,"park",bridge.state,tmp_path)
    first_file, = saved.rglob("directions.md")
    first_file.write_text("My private notes",encoding="utf-8")
    with pytest.raises(ValueError,match="changed|edit"):
        fetch_staged(bridge,"park",bridge.state,tmp_path)
    assert first_file.read_text(encoding="utf-8") == "My private notes"
