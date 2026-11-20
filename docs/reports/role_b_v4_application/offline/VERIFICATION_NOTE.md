# Offline verification: retained tool-output excerpt

This is a record of captured tool output, **not** a reconstructed complete pytest
log or JUnit file.

The installed image was:

`/home/aurora/evocollab-sandbox/images/role-b-application-v4-r1-python311.sif`

The full suite used its installed package, with the repository mounted read-only
for tests. No source `PYTHONPATH` override was set. All provider HTTP tests used
mock transports and no paid API call occurred.

The successful process returned exit code 0. A subsequent tool read of
`/tmp/application-full.txt` returned this final line:

```text
1189 passed in 78.33s (0:01:18)
```

The dedicated application-runner set also returned:

```text
25 passed in 0.99s
```

An earlier full run overlapped the runner's interface/path alignment with the new
test fixture. It returned exit code 1 and:

```text
FAILED tests/evaluation/test_application_v4_runner.py::test_research_begins_without_preloaded_answer_sources_or_private_labels
FAILED tests/evaluation/test_application_v4_runner.py::test_actual_test_receipt_binds_current_code_even_when_assertions_fail[True-0]
FAILED tests/evaluation/test_application_v4_runner.py::test_actual_test_receipt_binds_current_code_even_when_assertions_fail[False-1]
3 failed, 1186 passed in 74.11s (0:01:14)
```

The synthetic test fixture was corrected to include the required `interface`
field and dataset-relative `public/test_sample.py` path. No agent code or provider
profile was changed to make that run pass. The complete suite was then rerun once,
producing the successful result above.

Logs and JUnit files were initially stored at `/tmp/application-full*`, including
copies of the first failed run. They were confirmed readable at completion, but a
later Ubuntu check found no matching `/tmp` files and no copy under
`/home/aurora/evocollab-sandbox`. The precise cleanup cause was not established.
Therefore the full logs/JUnit could not be archived. This note preserves only the
already captured outcome and its limitation; it must not be presented as the
original raw test log.
