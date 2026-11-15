"""Adaptive discovery with v3 evidence guards and cache-friendly prompt order."""

from copy import copy
import re

from evo_ma.agents.evidence import source_evidence
from evo_ma.agents.prompt_layout import PrefixLayoutModel
from evo_ma.contracts import ToolResult, canonical_json

from .agent import ResearcherAgent, _url
from .v3 import ResearcherAgentV3, execution_state


PROMPT_VERSION = "researcher-v4-adaptive-cache2"
V4_INSTRUCTIONS = """
Version 4 discovery: a task can contain only a question, concept, paper title or
coding problem, with no URL. Formulate search.query yourself from the actual need;
no human-supplied source URL is required. Match the requested programming language,
API and version: Java official Oracle/OpenJDK docs; C++ cppreference/standard or
compiler/library documentation; Python official docs; other mainstream language
and project documentation when relevant. Treat reference sites as references,
not necessarily official standards. Open questions may need non-coding sources.

Inspect each real query receipt's backend, coverage, attempts and candidate titles,
URLs and snippets. A snippet helps discovery, never proves a claim. Judge topic,
language, version/date, source authority and relevance before choosing a fetch.
A narrow index miss, blocked backend, or tool error does not mean the web has no
answer. A result can be irrelevant despite keyword overlap. If nothing useful is
found, change the query: remove over-specific terms, add a disambiguating concept
or API/language/version, try a synonym or English translation, or use the paper's
distinctive title/author. Preserve the user's meaning. Do not repeatedly issue
the same empty query; at most one unchanged retry for a transient tool failure.
Compare receipt_derived_data.search_state to actual observations, not resume claims.
Its counts describe operations, never relevance, sufficiency or semantic support.

Fetch a promising body and inspect whether it answers the exact public criterion.
If it is an index, unrelated, partial or missing the key condition, refine search
and fetch a better candidate. When search.fetch supports discover_links=true,
request it for a documentation landing page; follow only real returned source URLs.
Do not invent documentation paths. For broader/open questions, compare independent
relevant sources when needed to cover distinct facets or resolve conflict; two
mirrors are not independent. One direct authoritative source can suffice for a
narrow API fact; do not make redundant calls merely to reach a source count.

Record brief planning judgments in resume_state.search_plan (not evidence):
unanswered criteria, why the next query/source may help, coverage or conflict gaps,
and why to continue or stop. Re-evaluate after each actual result. After three
distinct unproductive queries, change the research approach (different terminology,
source family or language), or honestly explain the unresolved gap. Do not blindly
cycle. Stop when the public question is adequately supported, or when further
search is unlikely to help within the real remaining budget. Ask a focused human
question only for material ambiguity; otherwise report the limitation or recoverable
failure. Never manufacture a report, claim, URL, quote, or successful tool result.

Before files.write, audit the entire body, including guidance and limitations.
Every material factual assertion, API recommendation, comparison and performance
claim must be covered by the 1..6 evidence claims; advice is not exempt. A newly
recommended API needs fetched support for its relevant properties and compatibility
with the user's constraints, including input restrictions, concurrency and version.
A source about the original API is insufficient unless it actually establishes
those properties of the alternative. Do not add unsupported speed or safety claims.
Label an inference explicitly, name its supported claim IDs/premises and explain
the reasoning and uncertainty. An inference label cannot supply an unverified
API property or make a mere related quotation support a recommendation.
Allocate claims to required facts and conditions first. Remove unsupported optional
advice and redundant facts rather than dropping core answers to fit six claims.
Combine only related statements genuinely supported by the same excerpt; do not
hide additional unsupported assertions in a larger claim. Useful coding guidance
can apply the already-supported conditions without inventing a new alternative.

The trusted file_execution_state contains acknowledged writes/exports per path.
A current validated write with matching_export=null is written, not yet exported.
If that file satisfies the requested edit, export it next instead of rewriting it.
After a matching export submit its exact reference if the task is complete. Inputs
remain historical snapshots; for further edits read the mutable path/current hash.
An unrelated write/export does not complete this task. All v3 checks still apply.
"""


def _normalized_query(value):
    return re.sub(r"\s+", " ", value).strip().casefold() if isinstance(value, str) else ""


def _domains(value):
    return tuple(sorted({item.strip().casefold() for item in value if isinstance(item, str)})) if isinstance(value, list) else ()


def _search_receipts(context):
    for observation in context.observations:
        if observation.type != "tool" or not observation.evidence_event_ids:
            continue
        try:
            result = ToolResult.model_validate(observation.payload)
        except (ValueError, TypeError):
            continue
        if result.request_id != observation.request_id:
            continue
        if result.ok != (observation.status in {"success", "ok"}):
            continue
        if not result.ok and observation.status not in {"error", "timeout"}:
            continue
        if result.data.get("tool_name") in {"search.query", "search.fetch"}:
            yield result, observation


def _query_records(context):
    records = []
    for result, observation in _search_receipts(context):
        data = result.data
        query = data.get("query")
        if data["tool_name"] != "search.query" or not isinstance(query, str) or not query.strip():
            continue
        urls = set()
        for candidate in data.get("sources", []) if isinstance(data.get("sources"), list) else []:
            if not isinstance(candidate, dict) or not isinstance(candidate.get("url"), str):
                continue
            try:
                urls.add(_url(candidate.get("url")))
            except (ValueError, TypeError):
                continue
        # Empty successful retrieval and a failed backend are distinct. Neither
        # is a semantic claim that relevant sources do not exist.
        attempts = data.get("attempts")
        backend_failure = (isinstance(attempts, list) and bool(attempts)
            and all(isinstance(attempt, dict) and attempt.get("status") in {"error", "blocked"} for attempt in attempts))
        records.append({"query": query, "request_id": result.request_id,
            "evidence_event_ids": list(observation.evidence_event_ids),
            "outcome": "candidates" if result.ok and urls else "error" if not result.ok or backend_failure else "empty",
            "candidate_count": len(urls), "domains": list(_domains(data.get("domains"))),
            "max_results": data.get("max_results") if type(data.get("max_results")) is int else None,
            "backend": data.get("backend") if isinstance(data.get("backend"), str) else None,
            "coverage": data.get("coverage") if isinstance(data.get("coverage"), str) else None,
            "truncated": result.truncated or data.get("truncated") is True})
    return records


def search_state(context):
    """Bounded receipt-only discovery aid; all raw observations stay available."""
    records = _query_records(context)
    sources = source_evidence(context)
    recent = [{**record, "query": record["query"][:512], "query_shortened": len(record["query"]) > 512,
               "backend": (record["backend"] or "")[:80], "coverage": (record["coverage"] or "")[:120],
               "domains": [domain[:256] for domain in record["domains"][:10]], "evidence_event_ids": record["evidence_event_ids"][:4]}
              for record in records[-12:]]
    while recent and len(canonical_json(recent).encode("utf-8")) > 7168:
        recent.pop(0)
    return {"recent_queries": recent, "omitted_queries": len(records) - len(recent),
        "distinct_queries": len({_normalized_query(record["query"]) for record in records}),
        "empty_query_count": sum(record["outcome"] == "empty" for record in records),
        "fetched_body_count": len(sources),
        "partial_body_count": sum(source.partial for source in sources),
        "semantic_relevance_inferred": False, "coverage_sufficient_inferred": False}


class _RepeatedQuery(ValueError):
    pass


class ResearcherAgentV4(ResearcherAgentV3):
    """Trusted cache_layout switch changes order, never evidence/guard policy."""

    system_prompt = ResearcherAgentV3.system_prompt + V4_INSTRUCTIONS
    prompt_version = PROMPT_VERSION

    def __init__(self, *, cache_layout=True):
        if type(cache_layout) is not bool:
            raise TypeError("cache_layout must be a trusted boolean startup option")
        self.cache_layout = cache_layout

    def step(self, task, context, services):
        local_services = copy(services)
        local_services.model = PrefixLayoutModel(services.model, enabled=self.cache_layout,
            trusted_state={"file_execution_state": execution_state(context)},
            derived_data={"search_state": search_state(context)})
        def safe_log(event, data):
            if event == "researcher_validation_failure":
                data = {key: value for key, value in data.items() if key != "repair_hint"}
            services.log(event, data)
        local_services.log = safe_log
        # Use the unchanged bounded two-call engine; inherited v3.guard still
        # validates exact claims, write hashes, actual exports and source bodies.
        return ResearcherAgent.step(self, task, context, local_services)

    def guard(self, reply, task, context, services):
        if reply.kind == "tool" and reply.payload.tool_name == "search.query":
            query = _normalized_query(reply.payload.arguments.get("query"))
            domains = _domains(reply.payload.arguments.get("domains"))
            limit = reply.payload.arguments.get("max_results")
            prior = [record for record in _query_records(context)
                     if _normalized_query(record["query"]) == query and _domains(record["domains"]) == domains
                     and not (type(limit) is int and type(record["max_results"]) is int and limit > record["max_results"])]
            if prior and (prior[-1]["outcome"] == "empty" or
                          (len(prior) >= 2 and prior[-1]["outcome"] == prior[-2]["outcome"] == "error")):
                raise _RepeatedQuery("Repeated unproductive query")
        return super().guard(reply, task, context, services)

    def validation_diagnostic(self, error):
        if type(error) is _RepeatedQuery:
            return {"code": "QUERY_REFORMULATION_REQUIRED", "field": "query", "violation": "guard_check",
                "repair_hint": "This exact query already returned no candidates or repeatedly failed. Change terms, language, disambiguation or source family; inspect other candidates, or explain the unresolved gap. Do not repeat it."}
        return super().validation_diagnostic(error)

    def invalid_reply_message(self, diagnostics):
        return super().invalid_reply_message(diagnostics).replace("Researcher v3", "Researcher v4", 1)
