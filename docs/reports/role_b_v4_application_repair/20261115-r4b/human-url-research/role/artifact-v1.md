# Python 3.11 urllib.parse: URL component handling and query encoding

## Documented component splitting and reassembly

- Component splitting: Python 3.11's `urllib.parse.urlsplit()` splits a URL into a five-item named tuple: `(scheme, netloc, path, query, fragment)`. The documentation states that `urlsplit()` "does not split the params from the URL" and returns a 5-item named tuple with attributes `scheme`, `netloc`, `path`, `query`, and `fragment`.
- Reassembly: The companion `urlunsplit(parts)` combines these elements back into a complete URL string, and may produce "a slightly different, but equivalent URL" when unnecessary delimiters were present.

## Ordered query-pair decoding and blank values

- Ordered pairs: `urllib.parse.parse_qsl(qs, keep_blank_values=False, ...)` parses an `application/x-www-form-urlencoded` query string into "a list of name, value pairs."
- Blank values: The `keep_blank_values` flag controls whether blank values are retained: "A true value indicates that blanks should be retained as blank strings. The default false value indicates that blank values are to be ignored."
- Separator: Since Python 3.10, the `separator` parameter defaults to `'&'` and only a single separator key is allowed.

## Correct encoding for repeated keys, delimiters and Unicode

- Encoding: `urllib.parse.urlencode(query, doseq=False, safe='', encoding=None, errors=None, quote_via=quote_plus)` converts a sequence of two-element tuples to a percent-encoded ASCII string. The resulting string is "a series of key=value pairs separated by '&' characters, where both key and value are quoted using the quote_via function." By default, `quote_plus()` is used, which "replace[s] spaces with plus signs" and escapes plus signs in the original string unless included in `safe`.

## Application design proposal (unexecuted)

- Use `urlsplit(url)` to preserve scheme, netloc, path and fragment.
- Decode existing query pairs with `parse_qsl(split.query, keep_blank_values=True)`.
- Append the new `params` list to the decoded pairs.
- Encode the combined list with `urlencode(combined_pairs)` using the default `quote_plus`.
- Reassemble with `urlunsplit((scheme, netloc, path, encoded_query, fragment))`.
- This preserves pair order, repeated keys and blank values, and applies standard `application/x-www-form-urlencoded` encoding exactly once to existing values.

## Proposed edge-case tests (unexecuted)

- Existing query with repeated keys and blank values, e.g. `?a=1&a=&b=2`.
- Values containing `&`, `=`, `+`, spaces and Unicode such as `café`.
- Empty `params` list preserves existing query pairs.
- URL with fragment and no existing query.
- URL with an existing empty query delimiter.

## Source limits and application policy

- The documentation says `urlsplit()` and `urlparse()` do not perform validation; the task preconditions limit validation scope.
- The documented behavior is from Python 3.11.18 documentation; application policy requiring append-only behavior and exactly-once decoding/encoding is a design choice, not a documented library guarantee.

Source: https://docs.python.org/3.11/library/urllib.parse.html

## Research handoff

Status: PARTIAL
This is incomplete research; unresolved requirements remain unverified.

### Unresolved requirements
- Provide actionable implementation guidance and edge cases with honest source limits; do not claim unexecuted code was tested.
  - Gap: Implementation guidance and edge-case tests are proposed but not executed; source limits are noted, but the exact behavior of urlencode with repeated keys and blank values is inferred from documented tuple ordering and parse_qsl behavior rather than directly quoted.
  - Next action: Optionally fetch the remaining urlencode documentation passage or a Python 3.11 example to verify repeated-key and blank-value encoding behavior; otherwise retain this as an explicit unexecuted design proposal.

### Proposed implementation steps (application design)
- Use urlsplit(url) to preserve scheme, netloc, path and fragment.
- Decode existing query pairs with parse_qsl(split.query, keep_blank_values=True).
- Append the new params list to the decoded pairs.
- Encode the combined list with urlencode(combined_pairs) using the default quote_plus.
- Reassemble with urlunsplit((scheme, netloc, path, encoded_query, fragment)).

### Proposed tests (not executed)
- Existing query with repeated keys and blank values, e.g. ?a=1&a=&b=2.
- Values containing &, =, +, spaces and Unicode such as café.
- Empty params list preserves existing query pairs.
- URL with fragment and no existing query.
- URL with an existing empty query delimiter.

## Evidence

- **C1** (line 5) → S1
  - Quote: This is similar to urlparse() , but does not split the params from the URL. This should generally be used instead of urlparse() if the more recent URL syntax allowing parameters to be applied to each segment of the path portion of the URL (see RFC 2396 ) is wanted. A separate function is needed to separate the path segments and parameters. This function returns a 5-item named tuple : ( addressing scheme , network location , path , query , fragment identifier ) . The return value is a named tuple , its items can be accessed by index or as named
  - Conditions: Python 3.11.18 documentation; urlsplit does not perform validation.
- **C2** (line 6) → S1
  - Quote: Combine the elements of a tuple as returned by urlsplit() into a complete URL as a string. The parts argument can be any five-item iterable. This may result in a slightly different, but equivalent URL, if the URL that was parsed originally had unnecessary delimiters (for example, a ? with an empty query; the RFC states that these are equivalent).
  - Conditions: Python 3.11.18 documentation.
- **C3** (line 10) → S1
  - Quote: Parse a query string given as a string argument (data of type application/x-www-form-urlencoded ). Data are returned as a list of name, value pairs.
  - Conditions: Python 3.11.18 documentation.
- **C4** (line 11) → S1
  - Quote: The optional argument keep_blank_values is a flag indicating whether blank values in percent-encoded queries should be treated as blank strings. A true value indicates that blanks should be retained as blank strings. The default false value indicates that blank values are to be ignored and treated as if they were not included.
  - Conditions: Python 3.11.18 documentation.
- **C5** (line 12) → S1
  - Quote: Changed in version 3.10: Added separator parameter with the default value of &amp; . Python versions earlier than Python 3.10 allowed using both ; and &amp; as query parameter separator. This has been changed to allow only a single separator key, with &amp; as the default separator.
  - Conditions: Python 3.11.18 documentation; applies to parse_qsl and parse_qs.
- **C6** (line 16) → S2
  - Quote: values, which means spaces are quoted as a '+' character and ‘/’ characters are encoded as %2F , which follows the standard for GET requests ( application/x-www-form-urlencoded ). An alternate function that can be passed as quote_via is quote() , which will encode spaces as %20 and not encode ‘/’ characters. For maximum control of what is quoted, use quote and specify a value for safe . When a sequence of two-element tuples is used as the query argument, the first element of each tuple is a key and the second is a value. The value element in itself can be a sequence and in that case,
  - Conditions: Python 3.11.18 documentation; quote_plus escapes plus signs unless included in safe.

- S1: <https://docs.python.org/3.11/library/urllib.parse.html>; event: `event-3`; origin: `public_web_fetch`; partial text; full source unverified
- S2: <https://docs.python.org/3.11/library/urllib.parse.html>; event: `event-4`; origin: `public_web_fetch`; partial text; full source unverified

Quotes establish provenance, not semantic support.
