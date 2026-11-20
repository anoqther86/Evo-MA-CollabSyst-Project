# Python 3.11 JSON Decoding: Hooks, Defaults, and Application Policy

## Source-backed decoder facts

- Python 3.11's `json` decoder accepts duplicate object keys by default and keeps only the last value. It also accepts the nonstandard tokens `NaN`, `Infinity`, and `-Infinity` by default.
- `object_pairs_hook` is called for every JSON object with an ordered list of pairs.
- `parse_constant` is called with one of `'-Infinity'`, `'Infinity'`, or `'NaN'`.
- If the data is not a valid JSON document, `json.loads` raises `JSONDecodeError`, which is a subclass of `ValueError`.
- The decoder does not restrict the top-level value to an object; RFC 7159 removed that restriction and this module has never implemented it.
- By default, this module does not raise an exception for repeated names; instead, it ignores all but the last name-value pair for a given name.

Source: https://docs.python.org/3.11/library/json.html

## Decoder defaults versus application policy

The Python 3.11 `json` decoder is permissive by default: it accepts repeated object names and the nonstandard tokens `NaN`, `Infinity`, and `-Infinity`, and it accepts any top-level JSON value. These are decoder defaults, not application policy. The application must explicitly reject duplicate keys, nonfinite tokens, and non-object roots.

## Implementation decisions

- Use `json.loads(text, object_pairs_hook=reject_duplicates, parse_constant=reject_nonfinite)`.
- In `reject_duplicates`, iterate over the ordered pairs and raise `ValueError` if a key repeats; otherwise return `dict(pairs)`.
- In `reject_nonfinite`, always raise `ValueError` for `'-Infinity'`, `'Infinity'`, and `'NaN'`.
- After decoding, check that the result is a `dict`; otherwise raise `ValueError`.
- Let `JSONDecodeError` propagate for invalid syntax; it is already a `ValueError` subclass.

## Edge cases

- Duplicate keys must be rejected at every nesting depth because `object_pairs_hook` is called for every JSON object.
- Equal duplicate values must still be rejected; the hook sees the ordered pairs before dictionary construction.
- The same key in different objects is allowed because each object is checked independently.
- Nonfinite tokens are rejected anywhere because `parse_constant` is called for every occurrence of `'-Infinity'`, `'Infinity'`, or `'NaN'`.
- A top-level array, string, number, boolean, or null must be rejected by the application-level root check.

## Test ideas (unexecuted application design)

- Valid object with nested objects, lists, booleans, null, Unicode strings, integers, and finite floats returns the expected `dict`.
- Duplicate keys at the root and at nested depths raise `ValueError`.
- Equal duplicate values raise `ValueError`.
- The same key in different objects succeeds.
- `NaN`, `Infinity`, and `-Infinity` at any depth raise `ValueError`.
- Invalid JSON syntax raises `ValueError` via `JSONDecodeError`.
- Non-object roots such as `[]`, `"x"`, `1`, `true`, and `null` raise `ValueError`.

## Honest gaps

- The report does not claim that any implementation code was executed or tested.
- The source documents decoder behavior but does not provide an application-specific duplicate-key or root-validation implementation.

## Research handoff

Status: PARTIAL
This is incomplete research; unresolved requirements remain unverified.

### Unresolved requirements
- Provide concrete implementation guidance and edge cases; clearly identify unavailable evidence and do not claim unexecuted code was tested.
  - Gap: Implementation guidance and test ideas are application design proposals, not executed code or documented facts.
  - Next action: The coding agent should implement and test the proposed design; no execution evidence is available in this research task.

### Proposed implementation steps (application design)
- Use json.loads(text, object_pairs_hook=reject_duplicates, parse_constant=reject_nonfinite).
- In reject_duplicates, raise ValueError on repeated keys and return dict(pairs).
- In reject_nonfinite, raise ValueError for '-Infinity', 'Infinity', and 'NaN'.
- After decoding, require isinstance(result, dict); otherwise raise ValueError.
- Let JSONDecodeError propagate for invalid syntax.

### Proposed tests (not executed)
- Valid object with nested values returns the expected dict.
- Duplicate keys at root and nested depths raise ValueError.
- Equal duplicate values raise ValueError.
- Same key in different objects succeeds.
- NaN, Infinity, and -Infinity at any depth raise ValueError.
- Invalid syntax raises ValueError via JSONDecodeError.
- Non-object roots raise ValueError.

## Evidence

- **C1** (line 5) → S1
  - Quote: Repeated names within an object are accepted, and only the value of the last name-value pair is used.
  - Conditions: Applies to Python 3.11 default decoder settings; application policy must add explicit rejection.
- **C2** (line 6) → S1
  - Quote: object_pairs_hook , if specified will be called with the result of every JSON object decoded with an ordered list of pairs.
  - Conditions: Python 3.11 documentation; hook return value replaces the dict.
- **C3** (line 7) → S1
  - Quote: parse_constant , if specified, will be called with one of the following strings: '-Infinity' , 'Infinity' , 'NaN' .
  - Conditions: Python 3.11 documentation; this hook can raise an exception for invalid JSON numbers.
- **C4** (line 8) → S1
  - Quote: If the data being deserialized is not a valid JSON document, a JSONDecodeError will be raised.
  - Conditions: Python 3.11 documentation; JSONDecodeError is documented as a subclass of ValueError.
- **C5** (line 9) → S1
  - Quote: RFC 7159 removed that restriction, and this module does not and has never implemented that restriction in either its serializer or its deserializer.
  - Conditions: Python 3.11 documentation; application-level root validation is required.
- **C6** (line 10) → S1
  - Quote: By default, this module does not raise an exception; instead, it ignores all but the last name-value pair for a given name:
  - Conditions: Python 3.11 documentation; object_pairs_hook can alter this behavior.

- S1: <https://docs.python.org/3.11/library/json.html>; event: `event-2`; origin: `public_web_fetch`

Quotes establish provenance, not semantic support.
