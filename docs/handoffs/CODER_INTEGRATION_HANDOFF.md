# Coder integration handoff

Branch: `feat/coder-tools`. This handoff targets FENG `feat/feng-integration` at or after `7d08938`.

## What changed after the first integrated Mid Test

The formal six-task run documented by FENG did not configure C's generated-code backend. `PhaseToolGateway` therefore correctly withheld `code.run` and `code.test`. `ApptainerSnapshotRunner` now implements the exact integrated interface:

- `isolation_verified is True`
- nonempty, image-bound `verification_id`
- `run_snapshot(request, files) -> ToolResult`

The runner cannot be constructed on Windows or from an incomplete/failed verification record. It accepts only an exact image hash and eight passing checks.

## SuperPOD deployment

Inside an allocated Slurm compute job, with the final Python/pytest image:

```bash
python scripts/superpod/verify_apptainer_runner.py \
  --image "$EVO_IMAGE_PATH" \
  --output "$EVO_DATA_DIR/apptainer-verification.json"
```

Then construct the final integration entry:

```python
from evo_ma.config import load_settings
from evo_ma.integration.engine import TeamEngine
from evo_ma.sandbox import ApptainerSnapshotRunner

settings = load_settings()
runner = ApptainerSnapshotRunner(
    image_path=EVO_IMAGE_PATH,
    verification_path=EVO_VERIFICATION_PATH,
    runtime_root=settings.data_dir / "code-snapshots",
)
engine = TeamEngine(settings, code_runner=runner)
```

Keep the verification JSON and image SHA-256 with the run manifest. A mock receipt or the Windows `LocalSandboxBackend` is not acceptable evidence.

## Shared booking acceptance

FENG's first software result used per-browser `localStorage`; a second browser could reserve the same room and time. For the official shared-workflow requirement, the integrated Coder prompt must treat the following as hard acceptance criteria unless the requester explicitly narrows scope:

1. records are shared across independent clients;
2. conflict detection is enforced atomically by the shared service;
3. two concurrent attempts for the same room/time yield exactly one success;
4. cancellation becomes visible to another client after refresh;
5. the dashboard reads the same shared records as booking operations.

Add this rule to `src/evo_ma/integration/coder.py` `_INSTRUCTIONS`; that integration file is owned by FENG and is absent from the standalone C branch. Do not silently reinterpret “team currently uses a shared spreadsheet” as a single-browser prototype.

## Merge/history requirement

FENG's integration branch contains identical C core blobs but is not a Git descendant of C commit `935abae`; it also omits C's official Harness and Mid Test report. The final integration owner should merge `feat/coder-tools` with history, then resolve only genuine integration conflicts. Verify with:

```bash
git merge-base --is-ancestor 935abae HEAD
```

An exit code of zero proves the final branch retains C's contribution history.
