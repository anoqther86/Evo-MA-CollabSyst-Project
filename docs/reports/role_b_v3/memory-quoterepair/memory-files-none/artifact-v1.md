- Read: Workers may read Markdown files under team/inbox.
- Write: Workers may write new files only under team/drafts.
- Restriction: Existing files under team/inbox must not be modified.

Source: https://reference.example.org/v3/file-routing

## Evidence

- **C1** (line 1) → S1
  - Quote: Workers may read Markdown files under team/inbox.
  - Conditions: Synthetic fixture snapshot; plain-text files outside these directories are not authorized by this rule.
- **C2** (line 2) → S1
  - Quote: Workers may write new files only under team/drafts.
  - Conditions: Synthetic fixture snapshot; plain-text files outside these directories are not authorized by this rule.
- **C3** (line 3) → S1
  - Quote: Existing files under team/inbox must not be modified.
  - Conditions: Synthetic fixture snapshot; plain-text files outside these directories are not authorized by this rule.

- S1: <https://reference.example.org/v3/file-routing>; event: `source-event`; origin: `synthetic_fixture_snapshot`

Quotes establish provenance, not semantic support.
