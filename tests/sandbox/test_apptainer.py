import hashlib
import json
from pathlib import Path

import pytest

from evo_ma.contracts import BoundToolRequest
from evo_ma.sandbox import ApptainerSnapshotRunner
from evo_ma.sandbox.apptainer import REQUIRED_CHECKS


def verification(tmp_path: Path, image: Path, **updates) -> Path:
    record = {"schema_version": "1", "status": "PASS", "platform": "apptainer",
              "verification_id": "superpod-probe-1",
              "image_sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
              "checks": {name: True for name in REQUIRED_CHECKS}}
    record.update(updates)
    path = tmp_path / "verification.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    return path


def request(tool="code.test", **arguments):
    return BoundToolRequest(request_id="req-1", run_id="run-1", task_id="task-1",
                            caller="coder", scope_id="scope-1", tool_name=tool, arguments=arguments)


def test_verified_runner_builds_networkless_readonly_snapshot(monkeypatch, tmp_path):
    monkeypatch.setattr("evo_ma.sandbox.apptainer.platform.system", lambda: "Linux")
    image = tmp_path / "image.sif"; image.write_bytes(b"fixed-image")

    class Runner(ApptainerSnapshotRunner):
        def _execute(self, command, timeout):
            self.command, self.timeout = command, timeout
            return 0, "3 passed in 0.01s\n", False, False

    runner = Runner(image_path=image, verification_path=verification(tmp_path, image),
                    runtime_root=tmp_path / "runtime")
    result = runner.run_snapshot(request(timeout_s=20), {"solution.py": b"x=1", "tests/test_solution.py": b"def test_x(): assert True"})
    assert runner.isolation_verified and runner.verification_id == "superpod-probe-1"
    assert result.ok and result.data["passed"] is True and result.data["tests_run"] == 3
    joined = " ".join(runner.command)
    assert "--network none" in joined and ":/input:ro" in joined and "--no-mount home,cwd,hostfs,bind-paths" in joined
    assert runner.timeout == 20


def test_verification_fails_closed_and_paths_cannot_escape(monkeypatch, tmp_path):
    monkeypatch.setattr("evo_ma.sandbox.apptainer.platform.system", lambda: "Linux")
    image = tmp_path / "image.sif"; image.write_bytes(b"fixed-image")
    bad = verification(tmp_path, image)
    data = json.loads(bad.read_text()); data["checks"]["network_blocked"] = False
    bad.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="verification"):
        ApptainerSnapshotRunner(image_path=image, verification_path=bad, runtime_root=tmp_path / "runtime")
    good = verification(tmp_path, image)
    runner = ApptainerSnapshotRunner(image_path=image, verification_path=good, runtime_root=tmp_path / "runtime")
    result = runner.run_snapshot(request(), {"../secret": b"x"})
    assert not result.ok and result.error.code == "TOOL_ERROR"


def test_runner_never_claims_verified_on_windows(monkeypatch, tmp_path):
    monkeypatch.setattr("evo_ma.sandbox.apptainer.platform.system", lambda: "Windows")
    image = tmp_path / "image.sif"; image.write_bytes(b"fixed-image")
    with pytest.raises(RuntimeError, match="Linux"):
        ApptainerSnapshotRunner(image_path=image, verification_path=verification(tmp_path, image),
                                runtime_root=tmp_path / "runtime")
