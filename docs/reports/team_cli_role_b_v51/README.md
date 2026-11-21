# Role B v5.1 in the team CLI

The local integration branch combines FENG's team CLI at `6bc25b5` with Role B v5.1 at `0615d8a`. A new newsroom assignment asked for the screening venue, the film start time and the step-free entry contact. The team received a programme bulletin and a visitor desk notice. Both professionals used the course HKGAI model `t2_hkgai-v3_fp8_1m_e10`. The session's `local_only` policy excluded web search throughout. [Assignment and source files](../../../fixtures/dev/team_roleb_final)

## What happened

| Operation | Public outcome | Model calls | CLI wall time |
| --- | --- | ---: | ---: |
| Researcher authored a report, its internal critic checked it, and the formal Reviewer inspected the released version | `pass` | 6 | 23.75 s |
| Initial review of the edited report | `blocked` without an actionable public issue | 3 | 14.63 s |
| Independent review of the frozen complete report after the source-binding fix | `pass`, zero issues | 3 | 14.10 s |
| Independent review of the frozen omission after the same fix | `changes_requested`, one error | 4 | 17.70 s |

The [complete report](complete.md) placed the screening in the Indigo Room, identified 18:40 as the film start and 18:10 as doors open, and directed readers to rampdesk@orchard.example for step-free entry. The venue and times cite the programme desk. The address cites the visitor desk. The Researcher submitted the same bytes that passed its internal review.

The [edited report](omission.md) removes the contact finding and its attached evidence. The venue and timing claims and their quotations remain byte-identical. The final Reviewer located the gap near line 6 and requested the exact email with the corresponding assigned passage. Both samples were presented with the same filename, goals, acceptance criteria and source receipts. The evaluator checked the file digests, retained claims and citations independently of the model's verdict. [Verdicts, issues, receipts and usage](results.json)

## Integration findings

The live trials caught a specialist trying to write while still negotiating an invitation, repeated attempts to use an unsupported write mode, and a formal review that lost a correct omission finding when the missing detail came from an uncited source. The CLI now separates the invitation from the assignment. It validates file creation and updates, releases the exact audited bytes, and passes the original sources to the Reviewer alongside the current report version. A source mentioned only in the appendix is accepted as evidence only after the controller checks it against the authorized file and receipt.

The new fixture passed 13 offline checks. After the fix, the paired review passed all 14 checks both offline and with HKGAI. The final offline regression passed 3,142 tests. Seven archived v4.3 tests were skipped because they require those published prompts and evidence IDs. The temporary local Git repository test ran separately on a host with Git. The final production code also reproduced the two live judgments from their saved replies, including the additional independent reading of the omission.

Across development, 34 calls were reserved. The gateway acknowledged 33 responses and reported 197,386 tokens, including 100,928 cached input tokens out of 178,751 input tokens. One interrupted reservation has no response or confirmed usage.

## Run the comparison

From the checkout in a configured Linux environment, use fresh directories outside the repository for state and evidence. The example below uses offline mode. For a course run, change the mode to `live`, choose a new session and directories, and supply the trusted HKGAI configuration to the process. The team's normal Coordinator remains available for unaddressed posts. This comparison selects the Researcher explicitly and requests a formal review.

```bash
python scripts/integration/roleb_final.py --mode offline --session arts-demo \
  --data-dir /tmp/arts-team-state --output /tmp/arts-first-pair
python scripts/integration/roleb_final_review.py --mode offline --session arts-demo \
  --label check1 --data-dir /tmp/arts-team-state --frozen /tmp/arts-first-pair \
  --output /tmp/arts-frozen-review
```

These timings cover one short, supplied-materials assignment. Autonomous routing by the Coordinator teammate and an entire four-agent final presentation remain separate integration checks. [Team CLI guide](../../modules/FENG_TEAM_CLI.md)
