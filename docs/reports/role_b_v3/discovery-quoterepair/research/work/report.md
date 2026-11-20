- Framing: Repeated json.dump calls to the same file object do not form a valid JSON document, because JSON is not a framed protocol and each call writes a separate JSON value without a delimiter.

Source: https://docs.python.org/3.14/library/json.html

## Evidence

- **C1** (line 1) → S1
  - Quote: Unlike pickle and marshal , JSON is not a framed protocol, so trying to serialize multiple objects with repeated calls to dump() using the same fp will result in an invalid JSON file.
  - Conditions: Python 3.14.10 official documentation; statement applies to repeated dump() calls using the same file object.

- S1: <https://docs.python.org/3.14/library/json.html>; event: `event-2`; origin: `public_web_fetch`

Quotes establish provenance, not semantic support.
