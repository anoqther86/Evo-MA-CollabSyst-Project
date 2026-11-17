# r2 execution preflight — 2026-11-17

The controller reported that the first audit-only CLI launch failed locally
before creating its output directory or making any provider request. The new
wrapper imported `AUDIT_VERSION` before the older helper had added the repository
source directory to the host interpreter's import path.

The controller corrected that import order and verified the actual host CLI
`--help` path. The campaign ledger remained at **17/50** at this preflight
boundary. This is a recorded local execution failure, **not an API attempt** and
not a semantic verdict. It must not be presented as an executed critic test.

The frozen r2 runtime image remained
`439fbf1400195f8d99731094ff53fe1bd300e4b47c1abef98bcbb2a47e8b9ff7`.
Only the host wrapper import order changed; the runtime core and public fixtures
were unchanged. The restarted audit-only invocation uses a new frozen host-code
manifest and the same planned fresh output path. Its actual outcome and consumed
requests are reported separately.

A second local preflight failed before output creation or any HTTP request
because the authentic original run manifest exceeded the helper's default small
file-size limit. The controller applied an explicit 2 MiB bound, matching the
existing checkpoint-restore bound, then froze the host scripts again. This did
not change the runtime image, model inputs, source facts or the 17-request ledger
boundary. The next launch is the first actual one-request critic diagnostic;
both earlier preflight failures remain recorded here rather than counted as
semantic tests or provider requests.
