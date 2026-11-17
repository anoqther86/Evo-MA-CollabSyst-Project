# v4.2 research correctness / recovery development evaluation

Core public tasks are referenced unchanged from
`../role_b_v4_application_repair/public/cases.json` and `amendments.json`.
The manifest freezes those source files and the new protocol before live runs.
Do not project the entire amendments file to an agent: its clarification answer
is controller-only until an actual `ask_human` request has been observed.

`public/transfer_case.json` is an optional unrelated research-only task.
`private/semantic_rubric.json` and `private/counterexamples.py` belong exclusively
to the evaluator. They must not become model context, source-search hints, critic
instructions, or training answers. The script uses explicit illustrative patterns
and assertions to reproduce known failure mechanisms without paid API calls.

The campaign protocol is
`docs/reports/role_b_v42_research_recovery/PROTOCOL.md`.
