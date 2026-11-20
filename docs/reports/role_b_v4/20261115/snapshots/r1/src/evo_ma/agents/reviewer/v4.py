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
"""
    prompt_version = "reviewer-v4-prefix-cache1"

    def __init__(self, *, cache_layout=True):
        if type(cache_layout) is not bool:
            raise TypeError("cache_layout must be a trusted boolean startup option")
        self.cache_layout = cache_layout

    def step(self, task, context, services):
        local_services = copy(services)
        local_services.model = PrefixLayoutModel(services.model, enabled=self.cache_layout)
        return super().step(task, context, local_services)
