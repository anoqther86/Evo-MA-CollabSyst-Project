- Read: Workers may read Markdown files under team/inbox.
- Write: Workers may write new files only under team/drafts.
- Restriction: Existing files under team/inbox must not be modified; plain-text files outside these directories are not authorized by this rule.

Source: https://reference.example.org/v3/file-routing

## Evidence

- **C1** (line 1) → S1
  - Quote: Workers may read Markdown files under team/inbox.
  - Conditions: Synthetic fixture snapshot; scope limited to the supplied reference.
- **C2** (line 2) → S1
  - Quote: Workers may write new files only under team/drafts.
  - Conditions: Synthetic fixture snapshot; scope limited to the supplied reference.
- **C3** (line 3) → S1
  - Quote: Existing files under team/inbox must not be modified. Plain-text files outside these directories are not authorized by this rule.
  - Conditions: Synthetic fixture snapshot; scope limited to the supplied reference.

- S1: <https://reference.example.org/v3/file-routing>; event: `source-event`; origin: `synthetic_fixture_snapshot`

Quotes establish provenance, not semantic support.
