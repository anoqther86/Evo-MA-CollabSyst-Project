"""Generic citation navigation controls, not source-specific answer fixtures."""
from copy import deepcopy
import pytest

from evo_ma.agents.researcher.evidence_choices import build_evidence_choices, MAX_CATALOG_BYTES
from evo_ma.contracts import AgentContext, canonical_json
from test_evidence_choices import envelope
from test_researcher_v2 import fetched, task


@pytest.mark.parametrize('topic,body', [
    ('battery charging', 'The charger accepts a rechargeable battery. Charging stops when the battery reaches the thermal limit.'),
    ('archive retention', 'The archive retains entries for thirty days. Expired entries are removed during the next scheduled sweep.'),
    ('buffer transfer', 'The caller must keep the buffer alive. Releasing it before transfer completion invalidates the view.'),
])
def test_adjacent_evidence_keeps_condition_and_effect_in_one_real_window(topic, body):
    ctx = AgentContext(observations=[fetched(text=body)])
    bound = task().model_copy(update={'goal':topic})
    catalog = build_evidence_choices(ctx,envelope(ctx,bound))
    assert any(row['quote']==body for row in catalog['choices'])
    assert all(body[row['receipt_start']:row['receipt_end']]==row['quote'] for row in catalog['choices'])
    assert all(row['semantic_support_inferred'] is False for row in catalog['choices'])


def test_keyword_dense_navigation_does_not_displace_actual_instructions():
    instructions='The archive retains entries for thirty days. Expired entries are removed during the next scheduled sweep.'
    footer=('Previous: Archive retention. Next: Archive retention. Help improve this page. '
            'Share your feedback about archive retention. Privacy policy. Copyright notice.')
    text=instructions+' '+('Z'*650)+'. '+footer
    ctx=AgentContext(observations=[fetched(text=text)])
    catalog=build_evidence_choices(ctx,envelope(ctx,task().model_copy(update={'goal':'archive retention'})))
    assert 'retains entries for thirty days' in catalog['choices'][0]['quote']
    assert 'Privacy policy' not in catalog['choices'][0]['quote']


def test_keyword_dense_site_header_does_not_replace_document_body():
    header='Buffer transfer timeout cancellation manual Skip to main content Navigation menu.'
    instructions='Transfer retains the buffer until completion.'
    text=header+' '+('Z'*650)+'. '+instructions
    ctx=AgentContext(observations=[fetched(text=text)])
    catalog=build_evidence_choices(ctx,envelope(ctx,task().model_copy(update={
        'goal':'buffer transfer timeout cancellation'})))
    assert instructions in catalog['choices'][0]['quote']
    assert 'Navigation menu' not in catalog['choices'][0]['quote']
    # A navigation task can still inspect exactly that same header.
    navigation=build_evidence_choices(ctx,envelope(ctx,task().model_copy(update={
        'goal':'Describe the navigation menu and skip to main content link.'})))
    assert any('Navigation menu' in row['quote'] for row in navigation['choices'])


def test_neighbor_context_never_crosses_a_model_view_gap_or_another_source():
    text='The first visible sentence. A hidden important exception. The last visible sentence.'
    ctx=AgentContext(observations=[fetched(text=text),fetched(number=2,text='Another receipt has a different exception.')])
    view=envelope(ctx)
    data=view['context']['observations'][0]['payload']['data']
    tail=text.index('The last')
    data['text']=''
    data['model_view_passages']=[{'field':'text','text':text[:27],'start_offset':0,'end_offset':27},
        {'field':'text','text':text[tail:],'start_offset':tail,'end_offset':len(text)}]
    before=deepcopy(view)
    catalog=build_evidence_choices(ctx,view)
    assert before==view
    assert all('hidden important' not in row['quote'] for row in catalog['choices'])
    assert all(not('first visible' in row['quote'] and 'last visible' in row['quote']) for row in catalog['choices'])
    assert all(not('Another receipt' in row['quote'] and 'visible sentence' in row['quote']) for row in catalog['choices'])


def test_navigation_can_be_the_legitimate_subject_and_choices_still_fit_budget():
    text='Copyright applies to the article. The privacy policy explains retention. Contact us for a license.'
    ctx=AgentContext(observations=[fetched(text=text)])
    catalog=build_evidence_choices(ctx,envelope(ctx,task().model_copy(update={'goal':'Describe copyright and privacy policy.'})))
    assert any('Copyright' in row['quote'] for row in catalog['choices'])
    assert len(canonical_json(catalog).encode('utf-8'))<=MAX_CATALOG_BYTES
    assert all(len(row['quote'])<=600 for row in catalog['choices'])
