"""Versioned generic critic schema and bounded repair; no provider calls.

Frozen responses are historical failure evidence, never new teacher-task answers.
These tests validate schema/repair behavior, not the correctness of model opinions.
"""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from evo_ma.agents.researcher.proposal_audit import (
    AUDIT_VERSION, JUDGMENT_SCHEMA_VERSION, ProposalJudgment, _judgment_diagnostic,
    _legacy_criterion_compatibility, _schema_enum_at_path, validate_judgment,
)
from evo_ma.contracts import AgentReply, TaskInput, canonical_json
from test_proposal_audit import audits, judgment, run
from test_researcher_v2 import task, write


def proposed():
    raw = write()
    raw['task_id'] = task().task_id
    return AgentReply.model_validate(raw)


def test_wire_schema_uses_one_assessment_vocabulary_and_separate_required_coverage():
    schema = ProposalJudgment.model_json_schema()
    assert schema['title'] == 'ResearchProposalAuditV5' and JUDGMENT_SCHEMA_VERSION == '5'
    for name in ('ClaimCheck', 'CriterionCheck', 'StepCheck', 'ReportCheck'):
        assert schema['$defs'][name]['properties']['assessment']['enum'] == ['supported', 'revise', 'insufficient']
    criterion = schema['$defs']['CriterionCheck']
    assert 'coverage' in criterion['required']
    assert criterion['properties']['coverage']['enum'] == ['addressed', 'explicit_gap', 'unresolved']
    result, model, logs = run([write(), judgment()])
    assert result.kind == 'tool' and model.calls == 2
    assert audits(logs)[0]['audit_input']['judgment_schema_version'] == '5'
    assert result.resume_state['proposal_audit']['critic_version'] == AUDIT_VERSION


@pytest.mark.parametrize('label', ['addressed', 'explicit_gap', 'revise', 'insufficient'])
def test_legacy_reader_preserves_meaning_without_changing_verdict_or_input(label):
    raw = judgment(verdict='pass' if label in ('addressed', 'explicit_gap') else label)
    row = raw['criterion_checks'][0]
    row.pop('coverage')
    row['assessment'] = label
    before = deepcopy(raw)
    adapted = _legacy_criterion_compatibility(raw)
    assert raw == before
    assert adapted['verdict'] == raw['verdict']
    assert adapted['criterion_checks'][0]['assessment'] == ('supported' if label in ('addressed', 'explicit_gap') else label)
    assert adapted['criterion_checks'][0]['coverage'] == (label if label in ('addressed', 'explicit_gap') else 'unresolved')


def test_legacy_supported_without_coverage_remains_invalid_and_never_auto_passes():
    raw = judgment()
    raw['criterion_checks'][0].pop('coverage')
    with pytest.raises(ValidationError) as captured:
        validate_judgment(raw, proposed(), task())
    diagnostic = _judgment_diagnostic(captured.value)
    assert diagnostic['errors'] == [{'path': ['criterion_checks', 0, 'coverage'], 'error_type': 'missing',
        'allowed_values': ['addressed', 'explicit_gap', 'unresolved']}]
    result, model, logs = run([write(), raw, deepcopy(raw)])
    assert result.kind == 'fail' and model.calls == 3
    assert 'proposal_audit' not in result.resume_state
    assert len(audits(logs)) == 2 and all(audit['verdict'] == 'unavailable' for audit in audits(logs))


def test_explicit_coverage_cannot_repair_adverse_assessment_into_pass():
    raw = judgment()
    raw['criterion_checks'][0].update(assessment='insufficient', coverage='addressed')
    with pytest.raises(ValueError, match='pass contradicts'):
        validate_judgment(raw, proposed(), task())


def test_unresolved_coverage_is_not_a_complete_or_safe_partial_approval():
    raw = judgment()
    raw['criterion_checks'][0]['coverage'] = 'unresolved'
    with pytest.raises(ValueError, match='pass contradicts'):
        validate_judgment(raw, proposed(), task())
    result, model, logs = run([write(), raw, judgment()])
    assert result.kind == 'fail' and model.calls == 3
    assert audits(logs)[1]['validation_diagnostic']['reason'] == 'REPAIR_ERASED_ADVERSE_SIGNALS'


@pytest.mark.parametrize('path,expected', [
    (['criterion_checks', 0, 'assessment'], ['supported', 'revise', 'insufficient']),
    (['criterion_checks', 15, 'coverage'], ['addressed', 'explicit_gap', 'unresolved']),
    (['step_checks', 0, 'preconditions', 0, 'status'], ['guaranteed', 'handled', 'unhandled']),
    (['verdict'], ['pass', 'revise', 'insufficient']),
    (['criterion_checks', 999, 'assessment'], []),
    (['criterion_checks', 0, 'untrusted_property'], []),
])
def test_allowed_values_are_derived_from_exact_trusted_schema_path(path, expected):
    assert _schema_enum_at_path(ProposalJudgment.model_json_schema(), path) == expected


def test_diagnostic_does_not_echo_rejected_values_or_unknown_field_names():
    raw = judgment()
    raw['criterion_checks'][0]['assessment'] = 'private rejected phrase'
    raw['criterion_checks'][0]['private unexpected key'] = 'private body'
    with pytest.raises(ValidationError) as captured:
        validate_judgment(raw, proposed(), task())
    diagnostic = _judgment_diagnostic(captured.value)
    serialized = canonical_json(diagnostic)
    assert 'private' not in serialized
    assert diagnostic['errors'][0]['allowed_values'] == ['supported', 'revise', 'insufficient']
    assert diagnostic['errors'][1]['path'] == ['criterion_checks', 0, '<field>']
    assert 'allowed_values' not in diagnostic['errors'][1]


def test_one_bounded_coverage_repair_uses_new_model_judgment_and_same_input():
    invalid = judgment()
    invalid['criterion_checks'][0].pop('coverage')
    result, model, logs = run([write(), invalid, judgment()])
    assert result.kind == 'tool' and model.calls == 3
    records = audits(logs)
    assert records[0]['verdict'] == 'unavailable' and records[1]['verdict'] == 'pass'
    assert records[0]['audit_input'] == records[1]['audit_input']
    assert records[1]['repair_input']['previous_judgment'] == invalid
    assert records[1]['repair_input']['diagnostic']['errors'][0]['allowed_values'] == ['addressed', 'explicit_gap', 'unresolved']


def test_actual_frozen_v42_invalid_critics_are_not_promoted_by_compatibility_reader():
    repo = Path(__file__).resolve().parents[3]
    path = repo / 'docs/reports/role_b_v42_research_recovery/20261117-r6/app-url-human-audit-resumed/role/step-06-result.json'
    envelope = json.loads(path.read_text(encoding='utf-8-sig'))
    records = [json.loads(line) for line in envelope['stderr'].splitlines() if line.startswith('{')]
    records = [record for record in records if record.get('event') == 'researcher_proposal_audit']
    assert len(records) == 2
    for record in records:
        original = record['raw_judgment']
        audit_input = record['audit_input']
        proposal = audit_input['proposed_report']
        reply = SimpleNamespace(payload=SimpleNamespace(arguments={'content': proposal['content']}),
            resume_state={'claims': proposal['claims'], 'handoff': proposal['handoff']})
        bound = TaskInput.model_validate(audit_input['task'])
        assert original['criterion_checks'][2]['assessment'] == 'supported'
        assert 'coverage' not in original['criterion_checks'][2]
        with pytest.raises(ValidationError) as captured:
            validate_judgment(original, reply, bound)
        # Schema v3 adds claim-level gaps before criterion errors; the bounded
        # model diagnostic intentionally returns only the first six errors.
        errors = captured.value.errors(include_input=False)
        assert any(row['loc'] == ('criterion_checks', 2, 'coverage') and
                   row['type'] == 'missing' for row in errors)
        diagnostic = _judgment_diagnostic(captured.value)
        assert diagnostic['code'] == 'AUDIT_SCHEMA_INVALID'
        assert len(diagnostic['errors']) <= 6
        assert original['verdict'] == 'revise'  # Genuine adverse conclusion not erased.
