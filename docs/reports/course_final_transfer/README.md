# Closed-material Role B rehearsal

Four original English assignments use the instructor's mid-test scenario layout as a proxy for the announced final format. Each pack contains four role prompts, a group task, a follow-up and two supplied records. This rehearsal runs Task 1 with the Researcher and Reviewer. It measures the two roles within the presentation window. The coordinator, editor and Task 2 are outside these timings.

The same production Role B code ran in the disconnected Ubuntu/Apptainer worker throughout. Only the host called the teacher's HKGAI model. The Researcher generated each report from the public task and local materials. Its internal critic accepted the actual bytes before export and submission. For each case the Reviewer received the submitted report, then in a separate fresh context a copy with one preselected required answer removed everywhere it occurred. Surviving findings retain their attached evidence. Whole-finding deletion also removes the matching citation entry and adjusts line references. Both reviews have identical task and source records. The case labels and edit plans stay out of the agent inputs.

## Actual reports and decisions

| Assignment | Task and materials | Researcher original | Original verdict | Omission control | Review of omission |
|---|---|---|---|---|---|
| Exhibit permissions | [Task](oral-history/assignment/02_task_1.md) | [Report](oral-history/exported/research.md) | [Decision](oral-history/original-summary.json) | [Report](oral-history/omission/research.md) | [Decision and edit](oral-history/omission-summary.json) |
| Packing-house intake | [Task](fruit-crates/assignment/02_task_1.md) | [Report](fruit-crates/exported/research.md) | [Decision](fruit-crates/original-summary.json) | [Report](fruit-crates/omission/research.md) | [Decision and edit](fruit-crates/omission-summary.json) |
| Replacement ferry | [Task](night-ferry/assignment/02_task_1.md) | [Report](night-ferry/exported/research.md) | [Decision](night-ferry/original-summary.json) | [Report](night-ferry/omission/research.md) | [Decision and edit](night-ferry/omission-summary.json) |
| Attendance pilot | [Task](attendance-pilot/assignment/02_task_1.md) | [Report](attendance-pilot/exported/research.md) | [Decision](attendance-pilot/original-summary.json) | [Report](attendance-pilot/omission/research.md) | [Decision and edit](attendance-pilot/omission-summary.json) |

**Exhibit permissions.** The Researcher distinguished permission to print transcript excerpts in exhibit captions, the required credit “Mira Vale,” and the signed audio release needed for public playback. The original passed. After the playback requirement was removed, the Reviewer asked the author to insert it after line 6, with a citation to the audio consent record.

**Packing-house intake.** The report sent cosmetically scuffed fruit to the juice line, fruit with split skin to the compost bay and the lot code from each crate into the intake log. The complete report passed. The Reviewer identified the missing split-skin rule, requested its restoration after line 6 and quoted the supplement.

**Replacement ferry.** The complete report gave Lantern Pier, a standard harbour ticket, and the instruction to board when two blue lamps are lit. During generation the internal critic asked the author to distinguish an instruction from a description of actual passenger behaviour. The approved report makes that distinction. On the omission, the Reviewer identified the missing signal and requested a citation to the boarding notice after line 6. Its wording “passengers board” loses some precision compared with the notice's instruction “Board …”.

**Attendance pilot.** The Researcher paired 12 attendees with the afternoon meeting advertised on the noticeboard and 20 with the evening meeting advertised by text. Both meeting time and reminder method changed, so the comparison does not isolate the effect of text reminders. The report correctly presented a fixed-time follow-up comparison as a proposal. The source record itself states the causal limitation. The original passed.

The control removes the same proposal from the findings, the handoff, and the unexecuted example. The Reviewer issued `blocked`. Its entire public instruction was “Complete checks for the current authorized artifact versions.” Its internal decision found the genuine gap twice and cited the evaluator's note verbatim. A separate internal item incorrectly treated “Use only the supplied notes” as requiring a sentence in the report affirming that restriction. Validation rejected that proposed edit and the valid substantive repair never reached the author. An actionable response would have asked the author to add the evaluator's proposal to keep meeting time fixed while comparing reminder methods. [Internal judgment](attendance-pilot/omission-review/step-01/call-02-result.json) · [Public result](attendance-pilot/omission-summary.json)

## Measured duration

Seconds are local elapsed wall time. Researcher includes genuine drafting, internal checks and revision, export and submission. The original chain covers the Researcher through the original review. The control column measures a separate review and excludes construction of the control. Cases ran sequentially.

| Task | Researcher | Original review | Original chain | Control review | Total HKGAI calls |
|---|---:|---:|---:|---:|---:|
| Exhibit permissions | 9.45 | 5.81 | 15.27 | 7.44 | 6 |
| Packing-house intake | 9.83 | 5.91 | 15.73 | 7.80 | 7 |
| Replacement ferry | 16.41 | 6.98 | 23.39 | 6.59 | 8 |
| Attendance pilot | 11.55 | 8.00 | 19.55 | 7.23 | 6 |

All four generated originals were complete against their two supplied records and passed with zero public issues. All four omissions were held back. Three received a specific, source-grounded public change request, yielding seven expected public decisions out of eight. Each version was reviewed once with teacher model `t2_hkgai-v3_fp8_1m_e10`. All 27 calls finished normally, with 148,856 input tokens, 78,592 cached input tokens (52.80%) and 13,689 output tokens. Independent verification matched every reviewed file hash, checked the corresponding public inputs and source receipts, and found zero web-tool requests. [Verified durations, issues and per-case usage](results.json)
