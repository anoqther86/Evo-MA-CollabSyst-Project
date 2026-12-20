"""Local nearest-example routing for public methods. The work order stays on the host."""
from functools import lru_cache
from pathlib import Path


EXAMPLES = {
    "concurrent-use": (
        "Two people try to claim the one remaining place at the same time. Who succeeds and what does the other see?",
        "Race independent processes against a shared resource, check for duplicate allocation and observe both responses.",
        "Several customers attempt the same purchase simultaneously. Only one should get it."),
    "trace-state-changes": (
        "Follow a change from the original writer through storage and back into the displayed history.",
        "After restarting, count removed entries as well as ones still present. Check earlier saved records.",
        "Changes vanish when someone closes the app and opens it again. Recover what really happened."),
    "reconcile-records": (
        "Work out the amount outstanding after amendments, reversals and pending amounts.",
        "Recompute the final balance from the entries and compare it with the available allowance.",
        "Add the effective entries, replace revised quantities and find what remains after deductions."),
    "source-reconciliation": (
        "Compare what each original witness said with the later authoritative announcement. Distinguish a suggestion from a decision.",
        "Trace a claim to the exact original passage. Decide which account supersedes the earlier report and what is still unknown.",
        "What did the speaker actually promise? Separate the confirmed facts from rumors and tentative remarks."),
    "isolated-editions": (
        "Some readers will see only the headline, caption or short message. Read each on its own.",
        "Check the abbreviated versions for a different interpretation when separated from the full article.",
        "One audience reads the short sign but another reads the entire story. Each message should make sense by itself."),
    "targeted-reinspection": (
        "The author returned the corrected edition. Repeat the failing check on the updated item.",
        "Verify that the problem identified in the last review actually disappeared from the new draft.",
        "Try the steps that broke before the patch and compare what happens this time."),
}


@lru_cache(maxsize=2)
def _load(directory):
    path = Path(directory)
    if not (path/"model.safetensors").is_file() or not (path/"tokenizer.json").is_file():
        return None
    try:
        from model2vec import StaticModel
        model = StaticModel.from_pretrained(path, force_download=False)
        texts = [example for examples in EXAMPLES.values() for example in examples]
        return model, model.encode(texts, normalize=True)
    except (ImportError, OSError, ValueError, RuntimeError):
        return None


def matches(query, directory):
    backend = _load(directory)
    if backend is None:
        return None
    model, vectors = backend
    scores = (vectors @ model.encode([query[:4000]], normalize=True)[0]).reshape(len(EXAMPLES), -1).max(axis=1)
    ranked = sorted(zip(EXAMPLES, scores.tolist()), key=lambda item: -item[1])
    # Abstain on weak similarities. A second suggestion must also be close to the best one.
    if ranked[0][1] < .38 and ranked[0][1] - ranked[1][1] < .025:
        return []
    return [name for name, score in ranked[:2] if score >= .30 and score >= ranked[0][1] - .055]
