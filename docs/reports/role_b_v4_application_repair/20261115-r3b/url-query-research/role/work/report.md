# Python 3.11 urllib.parse research handoff

## Documented URL splitting and reassembly

`urllib.parse.urlsplit(url)` returns a five-item named tuple with `scheme`, `netloc`, `path`, `query`, and `fragment`; percent-encoded sequences are not decoded during splitting.

`urllib.parse.urlunsplit(parts)` constructs a URL from a five-item iterable such as a `SplitResult`; it may produce a slightly different but equivalent URL when unnecessary delimiters were present.

## Ordered query-pair decoding including blanks

`urllib.parse.parse_qsl(qs, keep_blank_values=True)` returns a list of name/value pairs in order; with `keep_blank_values=True`, blank values are retained as blank strings.

## Correct encoding of repeated keys, delimiters and Unicode

`urllib.parse.urlencode(query, doseq=False, quote_via=quote_plus)` converts a sequence of two-element tuples to a percent-encoded ASCII string of `key=value` pairs separated by `&`; the order of parameters in the encoded string matches the order of parameter tuples in the sequence.

By default `urlencode` uses `quote_plus`, which replaces spaces with `+` and encodes `/` as `%2F`, following `application/x-www-form-urlencoded` for GET requests.

`urllib.parse.unquote_plus(string)` replaces `%xx` escapes and plus signs with spaces, as required for unquoting HTML form values.

## Source limits and applicability

The fetched page is the current Python documentation at https://docs.python.org/3/library/urllib.parse.html. The observed page documents Python 3.15 additions such as `missing_as_none` and `keep_empty`; the core functions used here are documented as available in Python 3.11, but the fetched page itself is not a Python 3.11-specific snapshot. Application policy, such as the requirement to decode existing query values exactly once before re-encoding, is not documented behavior and must be implemented by the application.

## Proposed implementation sequence (unexecuted application design)

1. Split the input URL with `urllib.parse.urlsplit(url)`.
2. Decode the existing query with `urllib.parse.parse_qsl(parts.query, keep_blank_values=True)`.
3. Append the supplied `params` list to the decoded pairs.
4. Encode the combined ordered pairs with `urllib.parse.urlencode(combined, doseq=True)`.
5. Reassemble with `urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, new_query, parts.fragment))`.

This design is based on the documented facts above, not on executed code.

## Proposed edge-case tests (unexecuted)

- Existing query with repeated keys and blank values preserves order and blanks.
- Values containing `&`, `=`, `+`, spaces, `/`, and Unicode are encoded so they do not become URL structure.
- Empty `params` preserves existing query pairs.
- Fragment and authority are preserved.

Source: https://docs.python.org/3/library/urllib.parse.html

## Research handoff

Status: PARTIAL
This is incomplete research; unresolved requirements remain unverified.

### Unresolved requirements
- Use actually fetched documentation applicable to Python 3.11 and distinguish documented behavior from application policy.
  - Gap: The fetched page is the current Python documentation and includes Python 3.15 additions; it is not a Python 3.11-specific snapshot. Core functions are documented as available in Python 3.11, but version-specific applicability remains partly inferred.
  - Next action: Fetch a Python 3.11-specific documentation snapshot or changelog entry to verify the exact signatures and behavior.
- Provide actionable implementation guidance and edge cases with honest source limits; do not claim unexecuted code was tested.
  - Gap: Implementation and test proposals are provided but are unexecuted application design, not tested code.
  - Next action: No further research required for this criterion; coding agent must execute and test the proposed design.

### Proposed implementation steps (application design)
- Split the input URL with urllib.parse.urlsplit(url).
- Decode the existing query with urllib.parse.parse_qsl(parts.query, keep_blank_values=True).
- Append the supplied params list to the decoded pairs.
- Encode the combined ordered pairs with urllib.parse.urlencode(combined, doseq=True).
- Reassemble with urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, new_query, parts.fragment)).

### Proposed tests (not executed)
- Existing query with repeated keys and blank values preserves order and blanks.
- Values containing &, =, +, spaces, /, and Unicode are encoded so they do not become URL structure.
- Empty params preserves existing query pairs.
- Fragment and authority are preserved.

## Evidence

- **C1** (line 5) → S1
  - Quote: Parse a URL into five components, returning a 5-item named tuple SplitResult or SplitResultBytes . This corresponds to the general structure of a URL: scheme://netloc/path?query#fragment .
  - Conditions: Fetched page is current Python documentation, not a Python 3.11-specific snapshot.
- **C2** (line 7) → S1
  - Quote: Construct a URL from a tuple as returned by urlsplit() . The parts argument can be any five-item iterable. This may result in a slightly different, but equivalent URL, if the URL that was parsed originally had unnecessary delimiters
  - Conditions: Fetched page is current Python documentation, not a Python 3.11-specific snapshot.
- **C3** (line 11) → S1
  - Quote: Parse a query string given as a string argument (data of type application/x-www-form-urlencoded ). Data are returned as a list of name, value pairs. The optional argument keep_blank_values is a flag indicating whether blank values in percent-encoded queries should be treated as blank strings.
  - Conditions: Fetched page is current Python documentation, not a Python 3.11-specific snapshot.
- **C4** (line 15) → S2
  - Quote: The resulting string is a series of key=value pairs separated by '&amp;' characters, where both key and value are quoted using the quote_via function.
  - Conditions: Fetched page is current Python documentation, not a Python 3.11-specific snapshot.
- **C5** (line 17) → S2
  - Quote: By default, quote_plus() is used to quote the values, which means spaces are quoted as a '+' character and ‘/’ characters are encoded as %2F , which follows the standard for GET requests ( application/x-www-form-urlencoded ).
  - Conditions: Fetched page is current Python documentation, not a Python 3.11-specific snapshot.
- **C6** (line 19) → S2
  - Quote: Like unquote() , but also replace plus signs with spaces, as required for unquoting HTML form values.
  - Conditions: Fetched page is current Python documentation, not a Python 3.11-specific snapshot.

- S1: <https://docs.python.org/3/library/urllib.parse.html>; event: `event-2`; origin: `public_web_fetch`; partial text; full source unverified
- S2: <https://docs.python.org/3/library/urllib.parse.html>; event: `event-3`; origin: `public_web_fetch`; partial text; full source unverified

Quotes establish provenance, not semantic support.
