"""Literal candidate windows retain later conditions without inventing support."""
from copy import deepcopy

import pytest

from evo_ma.agents.researcher.evidence_choices import (
    EvidenceChoiceError, MAX_CATALOG_BYTES, build_evidence_choices, expand_evidence_choices,
)
from evo_ma.contracts import AgentContext, canonical_json
from test_evidence_choices import choices, compact, envelope
from test_researcher_v2 import fetched, task


def test_four_short_sentences_can_form_one_complete_contiguous_candidate():
    text = ('The resource can be retained. A caller may close its view. '
            'The handle remains usable by its owner. This applies only before shutdown.')
    rows = choices([fetched(text=text)])
    whole = next(row for row in rows if row['quote'] == text)
    assert whole['receipt_start'] == 0 and whole['receipt_end'] == len(text)
    assert whole['unconfirmed_sentence_edges'] == []
    assert whole['semantic_support_inferred'] is False


def test_complete_long_sentence_out_ranks_its_old_arbitrary_480_character_prefix():
    text = 'The protocol supplies ' + 'documented context ' * 24 + 'only after the acknowledgment arrives.'
    assert 480 < len(text) <= 600
    rows = choices([fetched(text=text)])
    assert rows[0]['quote'] == text
    assert rows[0]['unconfirmed_sentence_edges'] == []


def test_longer_than_public_quote_limit_remains_bounded_and_exposes_unknown_edges():
    text = 'The protocol supplies ' + 'documented context ' * 50 + 'only after acknowledgment.'
    rows = choices([fetched(text=text)])
    assert rows and all(len(row['quote']) <= 600 for row in rows)
    assert any(row['unconfirmed_sentence_edges'] for row in rows)
    assert all(row['quote'] == text[row['receipt_start']:row['receipt_end']] for row in rows)
    assert all(row['semantic_support_inferred'] is False for row in rows)


def test_nonzero_receipt_start_does_not_claim_known_start_boundary():
    row = choices([fetched(text='the remaining conditional text.', offset=700, truncated=True)])[0]
    assert 'start' in row['unconfirmed_sentence_edges']


def test_fuller_windows_never_bridge_an_omitted_condition():
    text = 'First visible sentence. Hidden prerequisite. Last visible sentence.'
    context = AgentContext(observations=[fetched(text=text)])
    view = envelope(context)
    shown = view['context']['observations'][0]['payload']['data']
    last = text.index('Last visible')
    shown['text'] = ''
    shown['model_view_passages'] = [
        {'field': 'text', 'text': text[:23], 'start_offset': 0, 'end_offset': 23},
        {'field': 'text', 'text': text[last:], 'start_offset': last, 'end_offset': len(text)},
    ]
    rows = build_evidence_choices(context, view)['choices']
    assert rows and all('Hidden' not in row['quote'] for row in rows)
    assert not any('First' in row['quote'] and 'Last' in row['quote'] for row in rows)


@pytest.mark.parametrize('field', ['goal', 'acceptance'])
def test_same_task_id_human_requirement_change_invalidates_choice_identity(field):
    old_task = task()
    old = choices([fetched()], old_task)[0]
    current_task = old_task.model_copy(update={
        field: old_task.goal + ' Also account for shutdown.' if field == 'goal'
        else [*old_task.acceptance, 'Account for shutdown.']})
    assert current_task.task_id == old_task.task_id
    current = choices([fetched()], current_task)
    registry = {row['evidence_choice_id']: row for row in current}
    with pytest.raises(EvidenceChoiceError, match='EVIDENCE_CHOICE_UNKNOWN'):
        expand_evidence_choices([compact(old)], registry)


def test_catalog_does_not_rewrite_a_selected_statement_to_fit_a_wider_quote():
    text = 'The flag is ignored. Closing retains the resource. Shutdown remains unspecified.'
    row = choices([fetched(text=text)])[0]
    selected = compact(row, statement='The resource always survives.')
    original = deepcopy(selected)
    result = expand_evidence_choices([selected], {row['evidence_choice_id']: row})
    assert result[0]['statement'] == original['statement']
    assert result[0]['quote'] == row['quote']
    assert selected == original
    # The ordinary semantic audit must reject any unsupported broad claim;
    # candidate selection neither rewrites it nor supplies semantic approval.


def test_punctuation_dense_full_receipt_has_bounded_windows_and_retained_candidates(monkeypatch):
    from evo_ma.agents.researcher import evidence_choices as module
    text = 'A. ' * 11000 + 'The final marker retains the payload until reset.'
    assert len(text) > 30000
    counts = {'ranked': 0, 'retained': 0}
    rank, diverse = module._rank_score, module._diverse
    def measured_rank(quote, terms):
        counts['ranked'] += 1
        return rank(quote, terms)
    def measured_diversity(candidates):
        counts['retained'] += len(candidates)
        return diverse(candidates)
    monkeypatch.setattr(module, '_rank_score', measured_rank)
    monkeypatch.setattr(module, '_diverse', measured_diversity)
    context = AgentContext(observations=[fetched(text=text)])
    bound = task().model_copy(update={'goal': 'Explain final marker payload retention.'})
    catalog = build_evidence_choices(context, envelope(context, bound))
    assert counts['ranked'] <= 3 * 11001
    assert counts['retained'] <= 2 * (len(text) // 600 + 1)
    assert any('final marker retains the payload until reset' in row['quote'] for row in catalog['choices'])
    assert len(canonical_json(catalog).encode()) <= MAX_CATALOG_BYTES
