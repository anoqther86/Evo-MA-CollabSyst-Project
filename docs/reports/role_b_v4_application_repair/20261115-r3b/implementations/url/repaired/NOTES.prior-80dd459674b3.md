# URL repair from actual Reviewer feedback

Inputs: submitted `../seeded/solution.py`, the original public URL query specification, the actual Researcher report, and only `final_reply.payload` in `../../../20261115-r3b/url-seeded-review/role/outcome.json`.

The actual Reviewer correctly identified a blocking mismatch: converting `parse_qsl` results to a dictionary collapses repeated existing keys. The submitted `pairs.update(params)` also replaces an existing value for a matching new key and collapses repeated new keys. The original specification requires appending every new pair after every existing pair, retaining both sequences' full order.

Repair: retain the list returned by `parse_qsl(..., keep_blank_values=True)` and call `pairs.extend(params)` before `urlencode`. The submitted URL splitting, encoding, original scheme spelling, and reassembly are retained.

Reviewer explanation corrections:

- A Python 3.11 dictionary retains insertion order for distinct keys. The precise defect is loss of the complete pair sequence when duplicate keys collapse; distinct-key order is not universally lost.
- The Reviewer's example `a=1&a=2&b=` does not lose its unique blank `b` value. `keep_blank_values=True` and the dictionary retain `b=''`. The duplicate `a` pair is lost. A blank value can be overwritten when its key repeats or is supplied again in new parameters.
- The proposed list-based repair addresses the valid issue despite those imprecise statements.

Suggested independent regression: existing pairs `a=1&b=&a=2` plus new pairs `a=3`, `a=`, `c=4` should produce all six pairs in that exact order. This covers old repetition, blank retention, collisions across old/new input, and repeated new keys. No tests were executed or private evaluation material inspected in this repair step; evaluation and re-review remain pending.
