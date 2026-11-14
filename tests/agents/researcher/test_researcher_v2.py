"""Synthetic source provenance regressions, with no network or model spending."""

from copy import deepcopy
import hashlib
import json

import pytest

from evo_ma.agents.evidence import match_source_evidence, quote_matches, source_evidence
from evo_ma.agents.researcher import ResearcherAgent, ResearcherAgentV2
from evo_ma.contracts import AgentContext, AgentServices, ArtifactRef, ErrorInfo, Observation, TaskInput, ToolResult
from evo_ma.providers import MockModelClient

URL = "https://docs.example.org/export/v2"
OTHER = "https://docs.example.org/export/v1"
QUOTE = "The exporter supports 64 records only in batch mode."
STATEMENT = "Batch mode supports 64 records."
CATALOG = ["search.query", "search.fetch", "files.write", "artifacts.export"]


def task():
    return TaskInput(run_id="v2-run", task_id="v2-research", assigned_agent="researcher", scope_id="v2-group",
                     goal="Check the exporter's limit and its applicable conditions.")


def receipt(data, *, number=1, refs=None, ok=True, truncated=False):
    result = ToolResult(request_id=f"request-{number}", ok=ok, data=data, artifact_refs=refs or [], truncated=truncated,
                        error=None if ok else ErrorInfo(code="TOOL_ERROR", message="Synthetic source unavailable."))
    return Observation(request_id=result.request_id, type="tool", status="ok" if ok else "error",
                       payload=result.model_dump(mode="json"), evidence_event_ids=[f"event-{number}"])


def fetched(*, number=1, url=URL, text=QUOTE, truncated=False, **data):
    return receipt({"tool_name": "search.fetch", "source_id": f"source-{number}", "url": url,
                    "text": text, "status": "fetched", "source_origin": "synthetic_fixture_snapshot",
                    "cache_reused": True, **data}, number=number, truncated=truncated)


def claim(**changes):
    value = {"claim_id": "C1", "statement": STATEMENT, "source_url": URL, "quote": QUOTE,
             "evidence_event_id": "event-1", "limitations": "Batch mode only; no other mode was established."}
    value.update(changes)
    return value


def write(*, claims=None, content=None, **args):
    return {"kind": "tool", "payload": {"tool_name": "files.write", "arguments": {
        "path": "research.md", "mode": "create", "content": content or f"{STATEMENT}\n\nSource: {URL}", **args}},
        "resume_state": {"claims": [claim()] if claims is None else claims}}


def invoke(output, observations=None, *, repair=None, version=2, resume=None):
    model = MockModelClient([output, deepcopy(output) if repair is None else repair])
    context = AgentContext(observations=[fetched()] if observations is None else observations, resume_state=resume or {})
    agent = ResearcherAgentV2() if version == 2 else ResearcherAgent()
    reply = agent.step(task(), context, AgentServices(model=model, tool_catalog=CATALOG))
    return reply, model


def written_and_exported():
    action, _ = invoke(write())
    digest = hashlib.sha256(action.payload.arguments["content"].encode()).hexdigest()
    ref = ArtifactRef(artifact_id="report-v2", version=1, sha256=digest, media_type="text/markdown")
    wrote = receipt({"tool_name": "files.write", "path": "research.md", "sha256": digest,
                     "validated_claims": action.resume_state["claims"]}, number=2)
    exported = receipt({"tool_name": "artifacts.export", "paths": ["research.md"],
                        "file_sha256": {"research.md": digest}}, number=3, refs=[ref])
    return ref, wrote, exported


def submit(ref, events=None):
    return {"kind": "submit", "payload": {"result_type": "research", "summary": "Report with claim evidence.",
            "artifact_refs": [ref.model_dump(mode="json")], "evidence_event_ids": events or ["event-1", "event-3"]},
            "resume_state": {"stage": "done"}}


def test_v1_remains_a_separate_baseline_without_claim_requirement():
    raw = write()
    raw["resume_state"] = {}
    baseline, _ = invoke(raw, version=1)
    assert baseline.kind == "tool" and "来源获取记录" in baseline.payload.arguments["content"]
    v2, _ = invoke(raw)
    assert v2.kind == "fail"
    assert ResearcherAgent.prompt_version == "researcher-v1"
    assert ResearcherAgentV2.prompt_version == "researcher-v2-diagnostic-1"


def test_claim_is_anchored_to_report_and_source_with_whitespace_normalization():
    output = write(claims=[claim(quote="The exporter supports\n64 records only\t in batch mode.")])
    reply, model = invoke(output)
    content = reply.payload.arguments["content"]
    assert reply.kind == "tool" and model.calls == 1
    assert "## Claim evidence" in content
    assert "complete returned text" in content
    assert "event-1" in content and "Batch mode only" in content
    assert "semantic support still requires review" in content


@pytest.mark.parametrize("changes", [
    {"quote": "The exporter supports 128 records only in batch mode."},
    {"evidence_event_id": "invented-event"},
    {"evidence_event_id": "event-2"},
    {"source_url": "https://unknown.example.org/source"},
    {"statement": "A statement that is not in the report."},
    {"limitations": "   "},
    {"semantic_supported": True},
])
def test_mismatched_claim_fields_are_rejected(changes):
    reply, _ = invoke(write(claims=[claim(**changes)]), [fetched(), fetched(number=2, url=OTHER)])
    assert reply.kind == "fail" and reply.payload.error_code == "INVALID_REPLY"


def test_query_snippet_cannot_impersonate_a_fetched_body():
    query = receipt({"tool_name": "search.query", "sources": [{"source_id": "source-1", "url": URL,
        "snippet": QUOTE, "status": "fetched", "text": QUOTE}]})
    assert source_evidence(AgentContext(observations=[query])) == []
    reply, _ = invoke(write(), [query])
    assert reply.kind == "fail"


@pytest.mark.parametrize("invalid", ["failed", "status", "request", "empty", "no_events", "wrong_tool"])
def test_failed_or_misbound_fetch_cannot_authorize_claims(invalid):
    source = fetched()
    if invalid == "failed":
        source = receipt(source.payload["data"], ok=False)
    elif invalid == "status":
        source.status = "error"
    elif invalid == "request":
        source.request_id = "another-request"
    elif invalid == "empty":
        source.payload["data"]["text"] = " "
    elif invalid == "no_events":
        source.evidence_event_ids = []
    else:
        source.payload["data"]["tool_name"] = "files.read"
    assert source_evidence(AgentContext(observations=[source])) == []
    reply, _ = invoke(write(), [source])
    assert reply.kind == "fail"


def test_requested_and_final_redirect_urls_share_the_bound_fetch():
    redirected = fetched(url=OTHER, requested_url=URL)
    reply, _ = invoke(write(), [redirected])
    assert reply.kind == "tool"
    final, _ = invoke(write(claims=[claim(source_url=OTHER)], content=f"{STATEMENT}\n{OTHER}"), [redirected])
    assert final.kind == "tool"
    assert source_evidence(AgentContext(observations=[redirected]))[0].urls == frozenset({URL, OTHER})


@pytest.mark.parametrize("claim_url,cited_urls", [
    (URL, OTHER), (OTHER, URL), (URL, f"{URL} {OTHER}"), (OTHER, f"{URL} {OTHER}"),
])
def test_report_can_cite_either_alias_of_its_claims_matching_fetch(claim_url, cited_urls):
    redirected = fetched(url=OTHER, requested_url=URL)
    output = write(claims=[claim(source_url=claim_url)], content=f"{STATEMENT}\nSources: {cited_urls}")
    reply, model = invoke(output, [redirected])
    assert reply.kind == "tool" and model.calls == 1
    assert reply.resume_state["claims"][0]["source_url"] == claim_url


def test_alias_from_another_fetch_event_cannot_authorize_a_claim_citation():
    different_destination = "https://docs.example.org/export/v3"
    first = fetched(url=OTHER, requested_url=URL)
    later = fetched(number=2, url=different_destination, requested_url=URL)
    # The requested URL and excerpt are identical, but event-1 proves only the
    # first redirect destination. The later event cannot silently widen it.
    output = write(content=f"{STATEMENT}\nSources: {URL} {different_destination}")
    reply, _ = invoke(output, [first, later])
    assert reply.kind == "fail"


def test_redirect_alias_cannot_expose_a_private_address():
    source = fetched(requested_url="http://127.0.0.1/private")
    sources = source_evidence(AgentContext(observations=[source]))
    assert sources[0].urls == frozenset({URL})


@pytest.mark.parametrize("top,data_flag", [(True, False), (False, True), (False, "false")])
def test_partial_source_is_explicit_even_when_quote_exists(top, data_flag):
    source = fetched(truncated=top)
    source.payload["data"]["truncated"] = data_flag
    reply, _ = invoke(write(), [source])
    assert reply.kind == "tool"
    assert "partial; full source not verified" in reply.payload.arguments["content"]
    assert "complete returned text" not in reply.payload.arguments["content"]


def test_each_claim_keeps_its_own_source_and_event_in_a_conflict():
    old_quote = "The older exporter supports 32 records in batch mode."
    second = claim(claim_id="C2", statement="The older version supports 32 records.", source_url=OTHER,
                   quote=old_quote, evidence_event_id="event-2", limitations="Older version only; differs from v2.")
    body = f"{STATEMENT} {second['statement']}\nSources: {URL} {OTHER}"
    reply, _ = invoke(write(claims=[claim(), second], content=body), [fetched(), fetched(number=2, url=OTHER, text=old_quote)])
    assert reply.kind == "tool"
    table = reply.payload.arguments["content"]
    assert "event-1" in table and "event-2" in table and "Older version only" in table


def test_unused_source_url_cannot_be_added_as_a_report_citation():
    reply, _ = invoke(write(content=f"{STATEMENT}\n{URL} {OTHER}"), [fetched(), fetched(number=2, url=OTHER)])
    assert reply.kind == "fail"


def test_duplicate_claim_ids_and_model_verification_metadata_are_rejected():
    for output in [write(claims=[claim(), claim()]), write(validated_claims=[claim()])]:
        reply, _ = invoke(output)
        assert reply.kind == "fail"


def test_report_plus_table_has_a_fixed_byte_bound():
    reply, _ = invoke(write(content=f"{STATEMENT}\n{URL}\n" + "x" * 8100))
    assert reply.kind == "fail"


def test_evidence_table_escapes_source_markup_and_cell_separators():
    quote = "The documented mode is <batch|safe> only."
    reply, _ = invoke(write(claims=[claim(quote=quote)]), [fetched(text=quote)])
    assert reply.kind == "tool"
    assert "&lt;batch\\|safe&gt;" in reply.payload.arguments["content"]


def test_provenance_check_does_not_claim_to_prove_semantic_entailment():
    wrong_statement = "Every mode supports 64 records without restriction."
    reply, _ = invoke(write(claims=[claim(statement=wrong_statement)], content=f"{wrong_statement}\n{URL}"))
    # This intentionally contradictory sentence passes mechanical provenance.
    # Semantic review and independent evaluation must reject the overstatement.
    assert reply.kind == "tool"
    assert "semantic support still requires review" in reply.payload.arguments["content"]


def test_valid_submission_uses_write_and_export_receipts_without_resume_claims():
    ref, wrote, exported = written_and_exported()
    reply, _ = invoke(submit(ref), [fetched(), wrote, exported])
    assert reply.kind == "submit" and "claims" not in reply.resume_state


@pytest.mark.parametrize("problem", ["missing_write", "hash", "export_before_write", "unvalidated_claims",
                                      "wrong_claim_event", "failed_write", "partial_write", "partial_export",
                                      "missing_source_event", "missing_export_event"])
def test_submission_cannot_replace_real_write_export_binding_with_resume_state(problem):
    ref, wrote, exported = written_and_exported()
    observations = [fetched(), wrote, exported]
    output = submit(ref)
    if problem == "missing_write":
        observations.remove(wrote)
    elif problem == "hash":
        wrote.payload["data"]["sha256"] = "b" * 64
    elif problem == "export_before_write":
        observations = [fetched(), exported, wrote]
    elif problem == "unvalidated_claims":
        del wrote.payload["data"]["validated_claims"]
    elif problem == "wrong_claim_event":
        wrote.payload["data"]["validated_claims"][0]["evidence_event_id"] = "event-2"
    elif problem == "failed_write":
        wrote.status = "error"
    elif problem == "partial_write":
        wrote.payload["data"]["truncated"] = True
    elif problem == "partial_export":
        exported.payload["data"]["truncated"] = True
    elif problem == "missing_source_event":
        output = submit(ref, events=["event-3"])
    else:
        output = submit(ref, events=["event-1"])
    output["resume_state"] = {"claims": [claim()], "validated_claims": [claim()]}
    reply, _ = invoke(output, observations)
    assert reply.kind == "fail"


def test_one_repair_can_correct_a_quote_mismatch():
    reply, model = invoke(write(claims=[claim(quote="Fabricated quote.")]), repair=write())
    assert reply.kind == "tool" and model.calls == 2


@pytest.mark.parametrize("field,value", [("source_url", []), ("quote", {}), ("evidence_event_id", None)])
def test_shared_quote_helper_rejects_nontext_fields_with_value_error(field, value):
    arguments = {"source_url": URL, "quote": QUOTE, "evidence_event_id": "event-1", field: value}
    with pytest.raises(ValueError):
        match_source_evidence(source_evidence(AgentContext(observations=[fetched()])), **arguments)


def test_quote_matching_never_rewrites_numbers_negation_or_case():
    assert quote_matches("64 records\nonly", QUOTE)
    assert not quote_matches("128 records only", QUOTE)
    assert not quote_matches("64 records not only", QUOTE)
    assert not quote_matches("64 RECORDS only", QUOTE)


def _diagnosed(output, *, repair=None, agent=None):
    logs = []
    model = MockModelClient([output, deepcopy(output) if repair is None else repair])
    reply = (agent or ResearcherAgentV2()).step(task(), AgentContext(observations=[fetched()]),
        AgentServices(model=model, tool_catalog=CATALOG,
                      log=lambda event, data: logs.append({"event": event, **data})))
    return reply, [item for item in logs if item["event"] == "researcher_validation_failure"], model


def test_markdown_statement_mismatch_has_safe_reason_and_can_be_repaired():
    content = f"**Limit:** {STATEMENT}\nSource: {URL}"
    bad = write(claims=[claim(statement=f"Limit: {STATEMENT}")], content=content)
    good = write(claims=[claim(statement=f"**Limit:** {STATEMENT}")], content=content)
    reply, failures, model = _diagnosed(bad, repair=good)
    assert reply.kind == "tool" and model.calls == 2
    assert len(failures) == 1 and failures[0]["code"] == "CLAIM_STATEMENT_NOT_IN_REPORT"
    assert "Markdown" in failures[0]["repair_hint"]


def test_source_id_used_as_event_id_remains_a_failure_with_recorded_classification():
    reply, failures, _ = _diagnosed(write(claims=[claim(evidence_event_id="source-1")]))
    assert reply.kind == "fail"
    assert [item["code"] for item in failures] == ["SOURCE_QUOTE_EVENT_MISMATCH"] * 2
    assert "attempt-1=SOURCE_QUOTE_EVENT_MISMATCH" in reply.payload.message
    assert "attempt-2=SOURCE_QUOTE_EVENT_MISMATCH" in reply.payload.message


def test_claim_schema_diagnostic_does_not_copy_input_or_pydantic_context():
    marker = "synthetic-sensitive-value"
    reply, failures, _ = _diagnosed(write(claims=[claim(quote=marker * 40)]))
    recorded = reply.model_dump_json() + json.dumps(failures)
    assert marker not in recorded
    assert failures[0]["code"] == "CLAIM_SCHEMA_INVALID"
    assert failures[0]["field"] == "quote" and failures[0]["violation"] == "string_too_long"
    assert "input" not in failures[0] and "context" not in failures[0]


def test_schema_diagnostic_does_not_echo_an_arbitrary_extra_field_name():
    marker = "synthetic-sensitive-field-name"
    output = write()
    output[marker] = "untrusted value"
    reply, failures, _ = _diagnosed(output)
    assert marker not in reply.model_dump_json() + json.dumps(failures)
    assert failures[0]["code"] == "REPLY_SCHEMA_INVALID" and failures[0]["field"] == "unlisted"


def test_unknown_guard_error_is_generic_and_never_logged_verbatim():
    marker = "synthetic-private-error-detail"
    class FailingGuard(ResearcherAgentV2):
        def guard(self, *args):
            raise ValueError(marker)
    reply, failures, _ = _diagnosed(write(), agent=FailingGuard())
    assert marker not in reply.model_dump_json() + json.dumps(failures)
    assert failures[0]["code"] == "ACTION_VALIDATION_FAILED"


def test_v1_invalid_reply_message_and_log_behavior_are_unchanged():
    output = write(content="Unsupported citation https://unobserved.example.org/")
    reply, failures, _ = _diagnosed(output, agent=ResearcherAgent())
    assert failures == []
    assert reply.payload.message == "Researcher action failed validation after one repair attempt."


def test_prompt_write_template_becomes_valid_when_only_public_placeholders_are_filled():
    prompt = ResearcherAgentV2.system_prompt
    start = prompt.index('{"schema_version":"1","task_id":"<bound task_id>"')
    template = json.loads(prompt[start:prompt.index("\nclaims is inside", start)])
    substitutions = {"<bound task_id>": task().task_id, "<exact statement>": STATEMENT,
        "<observed URL>": URL, "<exact source-body excerpt>": QUOTE,
        "<actual Observation event ID>": "event-1",
        "<source-supported conditions or explicitly unknown scope>": "Batch mode only."}
    def fill(value):
        if isinstance(value, dict):
            return {key: fill(item) for key, item in value.items()}
        if isinstance(value, list):
            return [fill(item) for item in value]
        if isinstance(value, str):
            for placeholder, actual in substitutions.items():
                value = value.replace(placeholder, actual)
        return value
    reply, failures, model = _diagnosed(fill(template))
    assert reply.kind == "tool" and not failures and model.calls == 1
    assert "Observation.evidence_event_ids" in prompt
