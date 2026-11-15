"""Cache-friendly Reviewer with all v3 independent evidence and repair checks."""

from copy import copy

from evo_ma.agents.prompt_layout import PrefixLayoutModel

from .v3 import ReviewerAgentV3


class ReviewerAgentV4(ReviewerAgentV3):
    """No output caching: every verdict still reviews current complete evidence."""

    system_prompt = ReviewerAgentV3.system_prompt + """
Version 4 keeps independent verification for every current report. Shared prompt
prefixes are a provider optimization only, never evidence that a previous verdict
applies. Reinspect changed source bodies, artifact versions, conditions and public
criteria. Discovery now includes broader web and programming documentation; judge
actual origin, requested language/API version, freshness and scope. Search snippets
and topic-index entries are discovery hints, not fetched evidence. A search failure
does not demonstrate a factual contradiction. Do not relax pass checks to save calls.

Before a pass, audit every material assertion across the whole report, including
guidance, recommendations and limitations outside the author's evidence appendix.
One supported check per URL does not establish that all assertions are supported.
Check additional APIs, comparisons, performance claims and inferred advice against
actual fetched evidence and the task's constraints: input restrictions, version,
concurrency, exceptions and compatibility. A recommendation's wording does not
exempt its factual premises. An inference must identify supported premises and
valid reasoning; its label cannot justify a new unsupported API property.
Use review_checks.counterevidence to record the actual extra-advice and scope checks,
and citation_checks for the material source comparisons. Do not copy the author's
claim list as the full inventory. Preserve supported core facts when an extra claim
fails. For material missing evidence, fetch or request the needed source, or block;
do not invent an alternative API's behavior from memory. Once actual source evidence
demonstrates a defect, request a precise removal, correction or missing condition.
Vague or hedged optional advice (for example, considering a different implementation)
still needs evidence for its factual premises and task compatibility. Do not exempt
it because no API is named or because the author calls it an inference.
"""
    prompt_version = "reviewer-v4-prefix-cache3"

    def __init__(self, *, cache_layout=True):
        if type(cache_layout) is not bool:
            raise TypeError("cache_layout must be a trusted boolean startup option")
        self.cache_layout = cache_layout

    def step(self, task, context, services):
        local_services = copy(services)
        local_services.model = PrefixLayoutModel(services.model, enabled=self.cache_layout)
        return super().step(task, context, local_services)
