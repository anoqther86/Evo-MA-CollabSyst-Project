import json
from pathlib import Path

import pytest

from evo_ma.agents.reviewer.coverage_recheck import reassess_units
from evo_ma.agents.reviewer.document_coverage import CoverageWitness
from evo_ma.agents.reviewer.presentation import presentation_only
from test_coverage_recheck import setup
from test_quote_review import update_report
from test_receipt_metadata import live_packet
from test_whole_report_coverage import run


ARCHIVE = Path(__file__).resolve().parents[3] / 'docs/reports/course_reviewer_acceptance/verification'


@pytest.mark.parametrize('folder,needle', [('explicit-statement-control','this report uses only the two supplied records'),
                                           ('oral-history-omission','signed audio release')])
def test_ambiguous_mirror_never_reopens_unrelated_delivery_unit(folder,needle):
    task,ctx,raw = live_packet(ARCHIVE / folder / 'step')
    assert len(raw) == 4  # Genuine full judgment, reader and wrong repair are preserved.
    reply,model = run(task,ctx,raw)
    assert model.calls == 2
    assert reply.payload.verdict == 'changes_requested'
    issue, = reply.payload.issues
    assert needle in issue.expected.lower() and "brief for the editor" not in issue.expected


def test_explicit_declaration_already_in_report_overrides_duplicate_model_objection():
    task,ctx,raw = live_packet(ARCHIVE / 'explicit-statement-control/step')
    update_report(task,ctx,'Status: COMPLETE','Status: COMPLETE\n\nThis brief used only the two supplied records.')
    reply, model = run(task,ctx,raw)
    assert model.calls == 2
    assert reply.payload.verdict == 'pass' and not reply.payload.issues


def test_archived_absence_of_a_meta_statement_cannot_become_an_audio_fact():
    file = ARCHIVE / 'oral-history-omission/step/call-03-result.json'
    actual, *_ = json.loads(file.read_bytes())['content']['readings']
    client, params = setup({'readings':[actual]})
    params['units'][0]['text'] = 'Prepare a short permissions brief for the editor of an oral history exhibit.'
    params['rows'][0] = params['rows'][0].model_copy(update={'assessment':'answered',
        'witnesses':[CoverageWitness(line=3,excerpt='Rowan as backup')], 'reason':'The document supplies the brief.'})
    row, = reassess_units(**params)
    assert row.assessment == 'answered' and not row.correction and client.calls == 1


def test_missing_table_format_gets_formatting_edit_without_a_factual_lookup():
    absent = dict(unit_id='U1',status='absent_from_report',report_witnesses=[],
                  explanation='The report supplies a prose paragraph and the findings have no tabular layout.')
    client,params = setup({'readings':[absent]})
    params['units'][0]['text'] = 'Present the findings in a table.'
    row, = reassess_units(**params)
    assert row.assessment == 'missing' and 'table' in row.correction and not row.source_claim_id
    assert client.calls == 1
    assert not presentation_only({'id':'U1','text':'Write a report that identifies three new services.'})
