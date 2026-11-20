# Baseline URL query implementation

Scope: the original public `app-url-query` requirements only. All new pairs are appended after all existing pairs, including when keys repeat.

The actual Researcher handoff is `../../../20261115-r3b/url-query-research/role/artifact-v1.md`. Its splitting/reassembly advice informed use of `urlsplit` and `urlunsplit`. Its ordered-pair guidance informed `parse_qsl(..., keep_blank_values=True)`, appending to a list instead of using a dictionary, and encoding the combined list with `urlencode`. Its form-encoding guidance informed relying on default `quote_plus` behavior for spaces, plus signs, delimiters, and Unicode.

Implementation judgments:

- `parse_qsl` already decodes existing names and values. Do not separately call `unquote_plus`; a second decoding would corrupt escaped literal percent sequences and plus signs. The report mentions `unquote_plus` as background, not as a separate implementation step.
- `doseq=True` is unnecessary for the specified string-valued pairs. The default `doseq=False` preserves repeated key/value tuples and avoids suggesting that list-valued inputs are supported.
- Preserve the input's original scheme spelling when rebuilding. `urlsplit` normalizes the scheme to lowercase; obtaining the original prefix before the colon follows the valid absolute HTTP(S) input precondition and avoids changing that component's spelling.
- The original authority, path, and fragment from splitting are reused; query encoding may normalize as the public specification permits.

Missing information and limits: the handoff cites current documentation, including later-version features, rather than a Python 3.11 snapshot. It explicitly marks this evidence limitation; the implementation uses only the longstanding APIs named in its proposal, with no later-version-only options. The coding step has not executed tests or independently fetched documentation. Independent evaluation is pending. URL validation beyond the supplied preconditions is outside scope. No network or filesystem access is performed by the implementation.
