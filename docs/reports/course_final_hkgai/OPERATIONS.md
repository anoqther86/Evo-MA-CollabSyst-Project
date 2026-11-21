# Running Role B at the final presentation

The Windows launcher uses the course HKGAI credential saved for the current Windows user and requests `t2_hkgai-v3_fp8_1m_e10`. The controller makes the model call. Ubuntu and Apptainer run the Researcher and Reviewer without internet access. Start the live task when the presentation begins.

## Before receiving the task

From the Role B checkout, start Ubuntu and check the existing worker image. These checks require no model call.

```powershell
wsl.exe -d Ubuntu-24.04 --exec /usr/bin/apptainer --version
wsl.exe -d Ubuntu-24.04 --exec test -r /home/aurora/evocollab-sandbox/images/role-b-closed-loop-r2-python311.sif
```

The controller uses the Python environment at `../.venv/Scripts/python.exe`. To verify the course credential and e10 response, use the optional one-call preflight with a fresh output directory.

```powershell
.\scripts\local\Invoke-CourseRoleB.ps1 -Preflight -OutputDir .\runtime_data\preflight-01
```

## Reproducing the six rehearsal cases

The checkout includes the six instructor task briefs and the two assigned role prompts for each case. The evaluator combines these [packaged assignments](../mid_hkgai_v44/cases/role-b-assignments.json) with the archived evidence and controls. The offline tests and the six-case rehearsal runner load the same assignments. To prepare the case manifest and scoring records locally, run the following command from the checkout.

```powershell
python scripts/local/mid_hkgai_cases.py --out runtime_data/case-check
```

If you have the original instructor documents, pass their folder to regenerate the assignments, manifest and scoring records. Compare the generated files with the [archived assessment inputs](../mid_hkgai_v44/cases/).

```powershell
python scripts/local/mid_hkgai_cases.py --teacher "C:\course\Mid_Test" --out runtime_data/case-regeneration
```

## Passing work between roles

1. The coordinator creates a standard JSON packet with `task` and `context`. Provide the actual question in `task.goal`, public completion conditions in `task.acceptance`, and the run, scope and task IDs. For a text attachment, put its immutable `ArtifactRef` in `task.inputs`. Supply the complete UTF-8 text and matching ref in a successful `files.read` observation with its own evidence event. Optional upstream attribution and dates belong in receipt metadata. Prompt-only tasks need no attachment.
2. Execute one step. Use a fresh output directory for each step. This command returns a standard `AgentReply`. It also saves the source records for the downstream review. Use the coordinator's remaining step and wall-clock budget in each packet.

   ```powershell
   .\scripts\local\Invoke-CourseRoleB.ps1 -Packet .\task.json -OutputDir .\runtime_data\step-01 -MaxCalls 6
   ```

3. The coordinator executes a returned tool action, verifies the result and carries the actual receipt and resume state into the next step. For a written report, preserve its exact content hash, validated claims, handoff and independent audit stamp from the accepted write. For export, attach the exact exported artifact ref and event. A clarification request goes back to the requester. New information belongs in the same scope as an authenticated human update.
4. Pass the submitted report ref and its actual readback to Reviewer. Include the original Researcher source records from `source-materials.json` in the Reviewer's context, with the same run and scope IDs. The Reviewer can then check the report against the original file or prompt bytes. Forward actionable revision requests with the reviewed artifact version. A `blocked` result requires the missing material or another scheduled review.

For direct integration, instantiate `ResearcherAgentV4(source_mode="local_only", proposal_audit=True)` and `ReviewerAgentV4(source_mode="local_only", quote_preflight=True)`. Prepare the Researcher context using `evo_ma.agents.local_materials.local_material_context(task, context)` and carry the resulting `task.material` observations to the Reviewer. Supply the course client from `evo_ma.providers.course` through `AgentServices.model`. The public task and reply formats are unchanged.

## Timing and usage

Reserve time within the ten-minute group slot for the coordinator, Coder, any human answer, and presentation transitions. The rehearsal records cover Role B. The course controller gives a rehearsal case a shared 540-second model-call window and at most 100 seconds per HTTP request. For individually scheduled steps, the coordinator owns the overall clock and the call total across step directories.

Each provider receipt records the requested and reported model, input tokens, output tokens, elapsed time and any cache counters exposed by HKGAI. The input cache ratio is the sum of reported cached input tokens divided by the sum of corresponding prompt tokens. A missing counter is recorded as unknown. A cache hit reuses model input processing. Research and review decisions still depend on the current assignment, evidence and exact artifact bytes.
