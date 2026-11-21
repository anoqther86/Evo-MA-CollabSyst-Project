# Four-role release and human intervention rehearsal

On 21 November 2026 the local integration branch incorporated Coordinator commit `49d9dbc` from `feat/feng-integration`. The exercise used the standard team CLI, the supplied-materials software profile, and the course HKGAI model `t2_hkgai-v3_fp8_1m_e10`. All role assignment in the live release came from the Coordinator. The exercise used a supplied Python candidate with a known boundary defect and two operator-controlled test suites. No web search or human help was used to complete the software assignment. [Assignment and materials](../../../fixtures/dev/team_four_release)

## Software release

| Trial | Post to return | Observed outcome |
|---|---:|---|
| Final offline rehearsal | 10.894 s | Fixed role actions, actual isolated execution. The same Coder task revised the candidate and obtained formal approval. |
| HKGAI 1 | 108.405 s | Coordinator marked the work done after static inspection. It omitted the Coder and accepted the wrong boundary. |
| HKGAI 2 | 156.131 s | QA ran the independent suite. Formatting of the negative review blocked the return to the author. |
| HKGAI 3 | 205.131 s | The operator stopped repeated imports of an unresolved artifact ID and retained the trace. |
| HKGAI 4 | 102.197 s | The baseline was rejected. A duplicate Coder task produced passing bytes while the leader submitted prematurely. The group failed. |
| HKGAI 5 | 174.836 s | The original Coder fixed the returned version. Its demonstration and all eight independent checks passed. The formal positive decision failed validation. |
| HKGAI 6 | 156.635 s | Formal acceptance and delivery of the exact approved file. Coordinator recovered a blocked re-review by reassigning the corrected file to the same classroom Coder. |

Trial 6 took another 3.719 s to create the group before posting. Researcher supplied and cited all three pickup windows. Coder received the report in a scoped file-read receipt. The original candidate passed five Coder checks. Independent QA caught two failures among eight tests. The function and the direct-run demonstration both returned `OPEN` at minute 30, where the policy requires `HOLD`. Reviewer requested a change from `minutes <= 30` to `minutes < 30` and a regression check for the boundary and the demonstration.

Coder task `task-000015` received the rejection, changed the file, passed its five tests, and ran the demonstration, which printed `HOLD`. QA's eight tests then passed on v2. Its first formal re-review blocked because it could not connect every criterion in its response to admissible evidence. Coordinator retried the handoff. Coder task `task-000168` re-exported the corrected bytes, and Reviewer formally approved that export after all eight checks passed. The final group delivery contains this exact approved file and the research report. The original Coder task stayed blocked. The published reference and the original corrected reference have different identities and the same SHA-256 digest.

| Snapshot | Artifact | SHA-256 |
|---|---|---|
| Rejected baseline | `file-847e5d58b93cd0174ff3f7c3ed78cb9e@v1` | `b61206c2d45b159b77e4020fa34fcd5e1fcaab29dda1173cc1ce4c25b4874eba` |
| Original Coder revision | `file-847e5d58b93cd0174ff3f7c3ed78cb9e@v2` | `56b35d8eb0ad81ee08e9d73ae9f0c5508159a9857145afe4c01f44761aa565e4` |
| Approved delivery | `file-530cce7321e0dce5ac696038dd9bf4b9@v1` | `56b35d8eb0ad81ee08e9d73ae9f0c5508159a9857145afe4c01f44761aa565e4` |

The independent trace check linked 19 ordered events and receipts across the rejected baseline, the original revision, the later Coder's read and import of that exact revision, final QA and group delivery. Three stricter checks require both author submissions and their final approval to remain on a single task. All three evaluate to false for this live trace. Regrading also confirmed that the final response stated all current pickup windows correctly and separately described the old error. The original live result and transcript were retained. [Evaluation entry point](../../../scripts/integration/four_release.py)

## Human intervention

| Scenario | Evidence |
|---|---|
| Recoverable dispatch failure | An offline replay repeatedly failed to obtain the signed manifest. The controller asked for a hint, accepted `BAY-74` on the pending request, and the same Coordinator completed the original run. |
| A late public requirement and a requested answer | During an HKGAI run the requester added the literal footer `FOOT-2a058595`. The Coordinator asked which dispatch label to use. It accepted `LABEL-2a058595` and included both values in the final response. The rehearsal took 39.004 s. The response also included explanatory text beyond the requested two lines. |
| Answering one waiting member while another works | An offline concurrency test delivered a Researcher's answer from another client while Coder was mid-step. Both roles saw the confirmed display unit. The original post finished, and an identical repeated reply reused its receipt. |
| Separate conversations during the software task | Two clients asked the actual Coder and Reviewer unrelated questions in parallel during trial 5. They replied `3` for the length of a three-element tuple and `5` for the median of 2, 5 and 11. The group was still running at both returns. |
| Private history and isolation | In the HKGAI intervention exercise the private provider calls overlapped by 0.307 s. Reviewer identified a missing footer and recalled its private marker on its second turn. Coder correctly returned 12 for 7 + 5 with its own marker. Neither conversation appeared in the group transcript. |

The intervention exercises used automated requester input to reproduce timing. Interactive use supports public updates, replies to a specific question, and per-actor private conversations. Started model calls can consume quota while an update is queued. The dispatcher incorporates the update at a safe boundary and can discard a superseded action before executing it. The same deadline continues to apply when the group is waiting for a human. A private chat uses the selected classroom identity for conversation. Operational source and code reviews remain part of the group assignment. [Team CLI usage](../../modules/FENG_TEAM_CLI.md)

Across all development trials and the live intervention checks, the course ledger retained 229 call reservations. It recorded 228 completed responses and one interrupted reservation. The final release trial accounted for 49 reservations. Recorded provider usage was 1,943,062 input tokens, including 1,058,880 cached tokens, and 109,654 output tokens. The ledger does not report a monetary charge.
