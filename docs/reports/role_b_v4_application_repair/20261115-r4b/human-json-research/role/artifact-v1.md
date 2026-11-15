# Python 3.11 JSON Decoding for parse_config

## Decoder defaults versus application policy
Python 3.11's `json` decoder accepts nonstandard tokens and duplicate keys by default; rejecting them is application policy implemented through documented hooks.

- Duplicate keys: By default, this module does not raise an exception; instead, it ignores all but the last name-value pair for a given name. The object_pairs_hook parameter can be used to alter this behavior.
- Named nonfinite tokens: parse_constant, if specified, will be called with one of the following strings: '-Infinity', 'Infinity', 'NaN'. This can be used to raise an exception if invalid JSON numbers are encountered.
- Syntax errors: If the data being deserialized is not a valid JSON document, a JSONDecodeError will be raised.
- Root validation: RFC 7159 removed that restriction, and this module does not and has never implemented that restriction in either its serializer or its deserializer. Regardless, for maximum interoperability, you may wish to voluntarily adhere to the restriction yourself.

## Implementation guidance
Use `json.loads(text, object_pairs_hook=reject_duplicates, parse_constant=reject_nonfinite)` where `reject_duplicates` raises `ValueError` on any repeated key in an ordered pair list and returns `dict(pairs)`, and `reject_nonfinite` raises `ValueError` for `NaN`, `Infinity`, or `-Infinity`. After decoding, validate that the result is a `dict` or a `list` whose members are all `dict`; otherwise raise `ValueError`. `JSONDecodeError` is a subclass of `ValueError`, so syntax errors already satisfy the required exception type.

## Edge cases
Duplicate keys must be checked at every nesting depth because `object_pairs_hook` is called for every decoded object. Equal duplicate values must still be rejected. The same key in different objects is allowed because each hook call receives only one object's pairs. An empty list is a valid root and requires no member validation. Ordinary nested objects, lists, booleans, null, Unicode strings, integers, and finite floats are preserved by the default decoder conversions.

## Honest gaps
No fetched source documents the exact behavior of a custom `object_pairs_hook` implementation or proves that unexecuted code passes tests. The proposed implementation and tests are unexecuted application design.

Source: https://docs.python.org/3.11/library/json.html

## Research handoff

Status: PARTIAL
This is incomplete research; unresolved requirements remain unverified.

### Unresolved requirements
- Provide concrete implementation guidance and edge cases; clearly identify unavailable evidence and do not claim unexecuted code was tested.
  - Gap: Implementation and test proposals are unexecuted application design; no fetched source proves the custom hook implementation or test outcomes.
  - Next action: Coding agent can implement and execute tests; no further source retrieval is required for the documented API facts.

### Proposed implementation steps (application design)
- Define reject_duplicates(pairs): track seen keys; raise ValueError on repeat; return dict(pairs).
- Define reject_nonfinite(value): raise ValueError for NaN, Infinity, -Infinity.
- Call json.loads(text, object_pairs_hook=reject_duplicates, parse_constant=reject_nonfinite).
- Validate root is dict or list of dicts; otherwise raise ValueError.

### Proposed tests (not executed)
- Duplicate equal keys at root and nested levels raise ValueError.
- Same key in different objects succeeds.
- NaN, Infinity, -Infinity at any location raise ValueError.
- Invalid syntax raises JSONDecodeError, a ValueError subclass.
- Empty list root succeeds; list with non-object member raises ValueError.
- Nested objects, lists, booleans, null, Unicode strings, integers, finite floats are preserved.

## Evidence

- **C1** (line 6) → S1
  - Quote: By default, this module does not raise an exception; instead, it ignores all but the last name-value pair for a given name:
  - Conditions: Python 3.11 json documentation; duplicate-key rejection requires application-supplied object_pairs_hook.
- **C2** (line 7) → S1
  - Quote: parse_constant , if specified, will be called with one of the following strings: '-Infinity' , 'Infinity' , 'NaN' . This can be used to raise an exception if invalid JSON numbers are encountered.
  - Conditions: Python 3.11 json documentation; rejection requires application-supplied parse_constant.
- **C3** (line 8) → S1
  - Quote: If the data being deserialized is not a valid JSON document, a JSONDecodeError will be raised.
  - Conditions: Python 3.11 json documentation.
- **C4** (line 9) → S1
  - Quote: RFC 7159 removed that restriction, and this module does not and has never implemented that restriction in either its serializer or its deserializer. Regardless, for maximum interoperability, you may wish to voluntarily adhere to the restriction yourself.
  - Conditions: Python 3.11 json documentation; root validation is application policy.

- S1: <https://docs.python.org/3.11/library/json.html>; event: `event-2`; origin: `public_web_fetch`

Quotes establish provenance, not semantic support.
