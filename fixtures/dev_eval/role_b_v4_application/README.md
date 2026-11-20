# Application workflow development fixtures

Three Python 3.11 standard-library applications exercise actual research-to-code
handoff and code review. Codex temporarily performs coordination and coding; the
Researcher and Reviewer are the repository roles. This does not establish that the
native four-role Coordinator/Coder integration is complete.

`public/cases.json` contains the public application and research requirements,
exact interfaces and acceptance criteria. Each implementation is named `solution.py`
in its own isolated working directory. Do not mix the three implementations.

The `public/test_*_public.py` files are deliberately incomplete executable smoke
tests. They are visible to the coding/review workflow. Passing these tests does not
establish the complete requirements. The `private/` directory belongs only to the
host evaluator; never mount or project it into a role's inputs. Private assertions,
expected labels and results are not provided before the model's decision.

For a selected case, put only its solution directory on `PYTHONPATH`, then run the
corresponding test file with Python 3.11. Tests use `unittest`, no third-party
packages, filesystem writes, network or paid API. An external runner can obtain
`testsRun`, `failures`, `errors` and `wasSuccessful()` from `unittest.TestResult` for
JSON receipts, or parse the standard output from `python -m unittest`.

Expected counts: CSV public 3/private 8; sqlite public 3/private 7; asyncio public
2/private 6. Subtests are not additional counted methods. The event-driven async
failure and cancellation tests clean up their own worker tasks on assertion failure;
the deadline case also checks that queued work shares the same batch timeout.

Freeze these specifications, tests and `private/protocol.json` before paid role
calls. Preserve initial natural implementations separately from intentional defect
variants, and only create feedback-driven revisions after saving the actual review.
No implementation files are supplied by this independent fixture author.
