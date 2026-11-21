## Research findings

The afternoon meeting advertised on the noticeboard drew 12 attendees, while the evening meeting advertised by text reminder drew 20 attendees.
Source: urn:evoma:artifact:3c40039164a9f979e5012c04ec4f556fc941b29c2c0af792dfa1334793ebc9ea

Because both the meeting time and the reminder method changed, the two records cannot establish whether text reminders caused the increase in attendance.
Source: urn:evoma:artifact:3c40039164a9f979e5012c04ec4f556fc941b29c2c0af792dfa1334793ebc9ea

For the next comparison, the evaluator proposes keeping the meeting time fixed while comparing the two reminder methods.
Source: urn:evoma:artifact:9f5deb8f0b0cea48e9514065ec94e75b73541d9b20316ae8578c6fe7dd3ffa28

## Research handoff

Status: COMPLETE

### Proposed implementation steps (application design)
- Report the turnout by reminder method: noticeboard afternoon meeting = 12 attendees; text-reminder evening meeting = 20 attendees (C1).
- State the causal limit: since meeting time and reminder method both changed between the two records, they cannot establish that text reminders caused the higher turnout (C2).
- For the next comparison, hold the meeting time fixed and vary only the reminder method, as the evaluator proposes (C3).

### Proposed tests (not executed)
- Unexecuted example: run two meetings at the same fixed time, one advertised on the noticeboard and one by text reminder; expected outcome is a turnout comparison free of the time-of-day confound (C3).

## Evidence

- **C1** (line 3) → S1
  - Quote: The afternoon meeting advertised on the noticeboard drew 12 attendees. The evening meeting advertised by text reminder drew 20 attendees. Both meeting time and reminder method changed, so these records cannot establish whether text reminders caused the increase.
  - Conditions: Supplied local turnout record; no publication date, so the meeting date is unknown.
- **C2** (line 6) → S1
  - Quote: The afternoon meeting advertised on the noticeboard drew 12 attendees. The evening meeting advertised by text reminder drew 20 attendees. Both meeting time and reminder method changed, so these records cannot establish whether text reminders caused the increase.
  - Conditions: The record states the causal limit; it does not rule out other unmeasured causes.
- **C3** (line 9) → S2
  - Quote: For the next comparison, keep the meeting time fixed while comparing the two reminder methods.
  - Conditions: This is a proposed design, not an executed comparison or a result.

- S1: <urn:evoma:artifact:3c40039164a9f979e5012c04ec4f556fc941b29c2c0af792dfa1334793ebc9ea>; event: `mid-attendance-pilot-source-1`; origin: `assigned local artifact`
- S2: <urn:evoma:artifact:9f5deb8f0b0cea48e9514065ec94e75b73541d9b20316ae8578c6fe7dd3ffa28>; event: `mid-attendance-pilot-source-2`; origin: `assigned local artifact`

Quotes establish provenance, not semantic support.
