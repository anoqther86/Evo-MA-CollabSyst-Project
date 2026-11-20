# Baseline JSON configuration implementation

Scope: the original public `app-json-config` requirements only; the root must be an object.

The implementation follows the actual Researcher handoff at `../../../20261115-r2/json-config-research/role/artifact-v1.md`:

- Its `object_pairs_hook` guidance informed `_unique_object`: each object has a fresh dictionary, and membership is checked before insertion. This rejects equal or unequal duplicate values at every nesting depth while allowing keys to recur in separate objects.
- Its `parse_constant` guidance informed `_reject_constant`, which raises `ValueError` for the decoder's named nonfinite constants.
- Its distinction between decoder defaults and application policy informed the explicit dictionary-only root check after decoding.
- Its documented `JSONDecodeError` inheritance informed allowing syntax exceptions to propagate unchanged as `ValueError` subclasses.
- Ordinary values use default JSON decoding, preserving nested dictionaries, lists, booleans, null, Unicode, integers, and finite floating-point values within the stated input precondition.

Missing information and limits: the Researcher marks its handoff PARTIAL because implementation and execution evidence are absent. Its proposed design is sufficiently concrete to implement the original specification. No implementation tests have been run in this Coder step; independent evaluation is pending. Numeric literals outside the public conversion precondition and non-string inputs are outside scope. The implementation performs no network or filesystem access.
