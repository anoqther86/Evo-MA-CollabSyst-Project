"""Exercise receipt-derived identity on the normal audit path and across adversarial edits."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from evo_ma.agents.evidence import source_evidence
from evo_ma.agents.quote_entailment import statement_fragments
from evo_ma.agents.source_metadata import metadata_part
from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.agents.researcher.audit_metadata import claim_metadata, normalized_metadata_witnesses
from evo_ma.agents.researcher.proposal_audit import require_audited_completion, validate_judgment
from evo_ma.agents.researcher.v4 import _EvidencePolicyError
from evo_ma.agents.source_metadata import metadata_scope
from evo_ma.agents.temporal_evidence import TemporalPolicy
from evo_ma.contracts import AgentContext, AgentServices, TaskInput
from test_proposal_audit import judgment
from test_researcher_v2 import receipt, task
from test_researcher_v4 import CapturingModel


ARCHIVE = Path(__file__).resolve().parents[3] / "docs/reports/course_internal_audit/verified/campus-good/researcher"
ENROLMENT = "More than 130 higher education leaders convene at HKUST to shape the future of higher education in the AI era"


def read(name):
    return json.loads((ARCHIVE / name).read_bytes())


def claim_and_context(statement):
    context = AgentContext.model_validate(read("public/input.json")["context"])
    receipt = context.observations[-1]
    claim = {"claim_id":"C1", "statement":statement, "quote":ENROLMENT,
             "source_url":receipt.payload["data"]["url"], "evidence_event_id":receipt.evidence_event_ids[0]}
    return claim, context


def project(claim, context):
    fragments = [{"claim_id":claim["claim_id"], "statement_parts":statement_fragments(claim["statement"])}]
    return claim_metadata([claim], fragments, source_evidence(context), context)


def inspect(claim, metadata, witnesses):
    reply = SimpleNamespace(payload=SimpleNamespace(arguments={"content":claim["statement"]}),
                            resume_state={"claims":[claim]})
    source = judgment(statement=claim["statement"], quote=claim["quote"])
    row = source["claim_checks"][0]
    row["support_excerpt"] = witnesses[0]
    for part, witness in zip(row["assertion_checks"], witnesses, strict=True):
        part["quote_excerpt"] = witness
    return validate_judgment(source, reply, task(), metadata=metadata)


def test_historical_control_can_write_with_bound_metadata_and_literal_factual_witnesses():
    packet = read("public/input.json")
    author = read("call-01-result.json")["content"]
    baseline = read("call-02-result.json")["content"]
    baseline["verdict"] = "pass"
    baseline["claim_checks"][2]["assertion_checks"][0]["quote_excerpt"] = "receipt:publisher"
    # The archived author's C1-C3, literal factual witnesses, criteria, and report stay exactly the same.
    model = CapturingModel([author, baseline])
    role = ResearcherAgentV4(proposal_audit=True, cache_layout=True, source_mode=packet["source_mode"],
                             temporal_policy=TemporalPolicy(packet["as_of"]))
    result = role.step(TaskInput.model_validate(packet["task"]), AgentContext.model_validate(packet["context"]),
                       AgentServices(model=model, tool_catalog=["files.write"]))
    assert result.kind == "tool" and result.payload.tool_name == "files.write" and model.calls == 2
    view = json.loads(model.prompts[-1][-1]["content"])["stage_contract"]["claim_metadata"]
    assert view["C1"]["relation"] == "publisher_title" and view["C1"]["parts"][0]["quote_required"]
    assert view["C2"]["relation"] == "attribution" and view["C2"]["parts"][0]["quote_required"]
    assert view["C3"]["parts"][0]["field"] == "publisher" and view["C3"]["parts"][1] is None
    stamp = result.resume_state["proposal_audit"]
    write_receipt = receipt({"tool_name":"files.write", "path":"research.md", "sha256":stamp["report_sha256"],
                             "validated_claims":deepcopy(result.resume_state["claims"]),
                             "validated_proposal_audit":deepcopy(stamp)})
    context = AgentContext.model_validate(packet["context"])
    context.observations.append(write_receipt)
    export = SimpleNamespace(kind="tool", payload=SimpleNamespace(tool_name="artifacts.export",
                                                                  arguments={"paths":["research.md"]}))
    bound = TaskInput.model_validate(packet["task"])
    require_audited_completion(export, bound, context)
    write_receipt.payload["data"]["validated_proposal_audit"]["critic_version"] = "research-proposal-audit-v49-checked-arithmetic"
    with pytest.raises(ValueError, match="accepted independent audit"):
        require_audited_completion(export, bound, context)


def test_source_type_has_its_own_witness_without_being_quoted_in_event_facts():
    claim, context = claim_and_context("The source card is a local evidence card with a primary excerpt from an HKUST publication, not a controlled synthetic snapshot.")
    metadata = project(claim, context)
    assert metadata["C1"]["metadata_only"]
    assert inspect(claim, metadata, ["receipt:source_origin"] * len(metadata["C1"]["parts"]))["verdict"] == "pass"
    with pytest.raises(ValueError):
        inspect(claim, {}, ["receipt:source_origin"] * len(metadata["C1"]["parts"]))


@pytest.mark.parametrize("witness", ["receipt:publisher", "receipt:source_origin", "HKUST"])
def test_identity_cannot_prove_the_attendance_clause_even_if_the_publisher_name_is_in_the_quote(witness):
    claim, context = claim_and_context("According to HKUST, more than 130 higher education leaders convened at HKUST.")
    metadata = project(claim, context)
    assert inspect(claim, metadata, ["receipt:publisher", ENROLMENT])["verdict"] == "pass"
    with pytest.raises(ValueError):
        inspect(claim, metadata, ["receipt:publisher", witness])


@pytest.mark.parametrize("statement", [
    "The source card is a local card containing an excerpt from a North Museum publication.",
    "The source card is a controlled synthetic snapshot.",
])
def test_wrong_declared_publisher_or_kind_can_never_pass_by_quoting_the_entire_body(statement):
    claim, context = claim_and_context(statement)
    metadata = project(claim, context)
    assert metadata["C1"]["relation"] in ("wrong_publisher", "wrong_kind")
    with pytest.raises(ValueError, match="authenticated source identity"):
        inspect(claim, metadata, [ENROLMENT] * len(statement_fragments(statement)))


@pytest.mark.parametrize("failure", ["wrong_url", "wrong_event", "changed_quote", "duplicate", "partial"])
def test_metadata_requires_one_complete_unmodified_receipt_with_the_attached_quotation(failure):
    claim, context = claim_and_context("According to HKUST, more than 130 higher education leaders convened at HKUST.")
    if failure == "wrong_url":
        claim["source_url"] += "/other"
    if failure == "wrong_event":
        claim["evidence_event_id"] += "-other"
    if failure == "changed_quote":
        claim["quote"] = "Unseen text from a different report."
    if failure == "duplicate":
        context.observations.append(deepcopy(context.observations[-1]))
    if failure == "partial":
        context.observations[-1].payload["data"]["source_partial"] = True
    assert not project(claim, context)


@pytest.mark.parametrize("sentence,wrong", [
    ('River Archive wrote, “admission was free for residents.”', True),
    ('“Admission was free for residents,” River Archive said.', True),
    ('River Archive declared: "Admission was free for residents."', True),
    ('Morgan said, “Admission was free for residents.”', False),
    ('According to River Archive, admission was free for residents.', False),
    ('River Archive wrote, “the archive has a gallery.”', False),
    ('River Archive wrote, “the gallery is closed on Fridays.”', False),
])
def test_only_the_bound_publishers_explicit_speech_in_exclusively_paraphrased_words_is_rejected(sentence, wrong):
    text = ("Source metadata: River Archive. Publication date 2025-06-03. Title: North Gallery.\n"
            "Curator's source context (paraphrased): Admission was free for residents. The archive has a gallery.\n"
            "Verbatim source excerpt: The archive has a gallery. The gallery is closed on Fridays.\n"
            "Upstream publication: https://archive.example.org/gallery")
    source = {"tool_name":"search.fetch", "status":"fetched", "url":"https://example.org/card", "text":text,
              "sha256":hashlib.sha256(text.encode()).hexdigest(), "source_origin":"local_evidence_card_with_primary_excerpt",
              "body_kind":"complete_local_card", "title":"North Gallery",
              "provenance":"River Archive, 2025-06-03, https://archive.example.org/gallery"}
    scope = metadata_scope(sentence, source)
    assert (scope["relation"] == "wrong_quotation") is wrong
    if wrong:
        ctx = AgentContext(observations=[receipt(source)])
        claim = {"claim_id":"C1", "statement":sentence, "quote":text, "evidence_event_id":"event-1",
                 "source_url":source["url"], "limitations":"Based on the supplied card."}
        assert scope["metadata_span"] in sentence and not scope["metadata_only"]
        with pytest.raises(ValueError, match="authenticated source identity"):
            inspect(claim, project(claim, ctx), [text] * len(statement_fragments(sentence)))
        role = ResearcherAgentV4(source_mode="local_only", proposal_audit=True)
        with pytest.raises(_EvidencePolicyError) as blocked:
            role._check_evidence_policy([claim], ctx)
        issue = next(row for row in blocked.value.issues if row["code"] == "CURATOR_QUOTED_AS_PUBLISHER")
        assert issue["observed"] == scope["metadata_span"] and "paraphrase" in issue["message"]


@pytest.mark.parametrize("decision,allowed", [
    ({"decision":"approve_after_recheck", "rationale":"The receipt names HKUST and the attached passages establish the event facts.",
      "blocking_criterion":None, "issue":None}, True),
    ({"decision":"withhold", "rationale":"The audit remains undecided.", "blocking_criterion":None, "issue":None}, False),
    (None, False),
])
def test_recorded_receipt_based_span_preserves_the_need_for_a_distinct_valid_verdict(decision, allowed):
    archive = Path(__file__).resolve().parents[3] / "docs/reports/course_source_metadata/verified/campus-research/researcher"
    packet = json.loads((archive / "public/input.json").read_bytes())
    author, first, wrong_literal_confirmation = [
        json.loads((archive / f"call-{index:02d}-result.json").read_bytes())["content"] for index in (1, 2, 3)]
    assert first["verdict"] == "revise" and first["issues"] == []
    assert first["claim_checks"][2]["assertion_checks"][0]["quote_excerpt"] == "According to HKUST,"
    model = CapturingModel([author, first, decision or wrong_literal_confirmation])
    events = []
    role = ResearcherAgentV4(proposal_audit=True, cache_layout=True, source_mode=packet["source_mode"],
                             temporal_policy=TemporalPolicy(packet["as_of"]))
    result = role.step(TaskInput.model_validate(packet["task"]), AgentContext.model_validate(packet["context"]),
                       AgentServices(model=model, tool_catalog=["files.write"],
                                     log=lambda event, data: events.append((event,data))))
    assert model.calls == 3
    assert (result.kind == "tool" and result.payload.tool_name == "files.write") is allowed
    audits = [data for event,data in events if event == "researcher_proposal_audit"]
    resolved = audits[0]["resolved_metadata_witnesses"][0]
    assert resolved["canonical_reference"] == "receipt:publisher" and resolved["verified_value"] == "HKUST"
    assert audits[0]["validation_diagnostic"]["reason"] == "REJECTION_NOT_ACTIONABLE"
    assert "binding_hints" not in audits[0]["validation_diagnostic"]
    assert '"canonical_reference":"receipt:publisher"' in model.prompts[2][-1]["content"]
    if allowed:
        assert audits[-1]["judgment"]["claim_checks"][2]["assertion_checks"][0]["quote_excerpt"] == "receipt:publisher"


def test_metadata_span_alias_needs_exact_pure_identity_and_explicit_receipt_basis():
    claim, context = claim_and_context("According to HKUST, more than 130 higher education leaders convened at HKUST.")
    metadata = project(claim, context)
    valid = judgment(statement=claim["statement"], quote=claim["quote"])
    parts = valid["claim_checks"][0]["assertion_checks"]
    parts[0].update(quote_excerpt="According to HKUST,", rationale="The receipt's publisher metadata identifies HKUST.")
    parts[1].update(quote_excerpt=parts[1]["statement_part"], rationale="The receipt metadata identifies the publisher.")
    checked, resolved = normalized_metadata_witnesses(valid, metadata)
    assert len(resolved) == 1 and resolved[0]["part_index"] == 0
    assert checked["claim_checks"][0]["assertion_checks"][1] == parts[1]
    for edit in ({"quote_excerpt":"According to Moor Library,"}, {"statement_part":"According to Moor Library,"},
                 {"rationale":"It appears verbatim in the quotation."},
                 {"rationale":"The metadata attribution is literally in the quoted passage."}):
        original = deepcopy(valid)
        original["claim_checks"][0]["assertion_checks"][0].update(edit)
        assert not normalized_metadata_witnesses(original, metadata)[1]


@pytest.mark.parametrize("phase", ["final", "confirmation"])
def test_fresh_library_author_and_original_positive_critic_complete_on_exact_archived_bytes(phase):
    archive = (Path(__file__).resolve().parents[3] / "docs/reports/course_source_metadata" / phase
               / "library-fresh/researcher/step-01")
    packet = json.loads((archive / "public/input.json").read_bytes())
    author, first = [json.loads((archive / f"call-{idx:02d}-result.json").read_bytes())["content"] for idx in (1, 2)]
    model = CapturingModel([author, first])
    role = ResearcherAgentV4(proposal_audit=True, cache_layout=True, source_mode=packet["source_mode"],
                             temporal_policy=TemporalPolicy(packet["as_of"]))
    result = role.step(TaskInput.model_validate(packet["task"]), AgentContext.model_validate(packet["context"]),
                       AgentServices(model=model, tool_catalog=["files.write"]))
    assert result.kind == "tool" and result.payload.tool_name == "files.write" and model.calls == 2
    original = json.loads((archive.parent / "final.json").read_bytes())
    audit = next(row["data"] for row in original["events"] if row["event"] == "researcher_proposal_audit")
    assert result.resume_state["proposal_audit"]["report_sha256"] == audit["report_sha256"]
    view = json.loads(model.prompts[-1][-1]["content"])["stage_contract"]["claim_metadata"]
    for claim_id, title, publisher, fact in (("C1", "East Reading Session", "Fern Library District", "begins at noon"),
                                            ("C2", "West Reading Session", "Moor Library District", "runs every Sunday")):
        verified = view[claim_id]
        if phase == "final":
            assert verified["source_title"] == title
            identity, fact_part = verified["parts"]
        else:
            assert verified["metadata_position"] == "suffix"
            fact_part, identity = verified["parts"]
        assert verified["publisher"] == publisher and identity["quote_required"] is False and fact_part is None
        assert fact in verified["proposition"] and not verified["metadata_only"]


def test_cross_checked_titled_passive_byline_cannot_establish_adjacent_fact_or_another_publication():
    archive = Path(__file__).resolve().parents[3] / "docs/reports/course_source_metadata/final/library-fresh/researcher/step-01"
    packet = json.loads((archive / "public/input.json").read_bytes())
    ctx = AgentContext.model_validate(packet["context"])
    source = ctx.observations[1].payload["data"]
    prefix = "The East Reading Session bulletin was published by Fern Library District"
    statement = prefix + "; admission is free."
    scope = metadata_scope(statement, source)
    assert scope["proposition"] == "admission is free." and scope["metadata_span"] == prefix + ";"
    assert metadata_scope(prefix + ".", source)["metadata_only"]
    for changes in ({"title":"A Different Title"}, {"publisher":"Another Library"}):
        assert metadata_scope(statement, {**source, **changes})["relation"] == "unscoped"
    for invalid in (statement.replace("East", "West"), statement.replace("Fern", "Moor"),
                    statement.replace("District;", "District South;"), statement.replace("published by", "endorsed by")):
        assert metadata_scope(invalid, source)["relation"] == "unscoped"


def test_trailing_byline_supports_just_the_whole_identity_clause_and_never_a_factual_or_advisory_prefix():
    _, ctx = claim_and_context("Placeholder.")
    source = ctx.observations[-1].payload["data"]
    fact = "Every reader must register or pay an admission fee"
    for byline in ("according to HKUST.", "as reported by HKUST.", "per HKUST.",
                   "per a supplied excerpt of the publication attributed to the HKUST."):
        statement = fact + ", " + byline
        view = metadata_scope(statement, source)
        assert view["proposition"] == fact and not view["metadata_only"]
        parts = statement_fragments(statement)
        assert all(metadata_part(view, part) is None for part in parts[:-1])
        assert metadata_part(view, parts[-1])["witness"] == "HKUST"
        assert metadata_part(view, statement) is None
    for suffix in ("according to Morgan.", "per a supplied excerpt of the publication attributed to Morgan.",
                   "as independently confirmed by HKUST.", "according to HKUST policy.",
                   "according to HKUST if the user registers.", "per a local simulation provided by HKUST.",
                   "according to HKUST and its advisory board.", "according to HKUST, which guarantees access."):
        assert metadata_scope(fact + ", " + suffix, source)["relation"] == "unscoped"
