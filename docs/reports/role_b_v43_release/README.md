# Role B v4.3 publication verification

Release date: 2026-11-20 (Asia/Shanghai). Target: `feat/research-review`.
Commit message: `v4.3- researcher & reviewer`.

The staged Git export passed **2,232 offline tests in 23.85 seconds**. Tests ran
against the installed r2 package in Apptainer with networking disabled, a clean
environment and only the exported repository mounted read-only. Every exported
production source file matched its installed counterpart. Publication checks
made **zero paid API requests**.

The tested Git tree is `7d3d680fbb7d34326089c3b54d76d0646734cba0`. The installed
image SHA-256 is
`165897c6c2b15697ddfe5ae1e93153eedfe94e6c2657359791c12be8a4d57944`.
After this test, only release documentation, these verification records and their
byte-preservation Git attribute were added or updated.

Before testing, 977 staged code, fixture, script and evidence files were checked
against their working copies, with exact byte agreement. Git attributes preserve
the original evidence and image-definition bytes and the source bytes installed
in r2, including existing CRLF files. The 19 previously tracked production files
whose Git representation changes only in line endings retain identical Python
behavior and now match the verified installed bytes.

- [Full publication test log](verification/pytest-release.txt)
- [Per-file byte audit](verification/byte-audit.json)
- [Actual publication check script](verification/check_candidate.py)
- [Version scope and integration](../../modules/ROLE_B_V4_3_RELEASE.md)
- [Latest live experiment and remaining issues](../role_b_closed_loop_20261119d/README.md)

The release retains original failed experiments, local-run status statements and
separate campaign ledgers. Its publication check is distinct from the latest
42-request live campaign and its prior 2,212 + 20 recorded offline checks.
