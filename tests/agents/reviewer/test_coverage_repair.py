"""The source-writing stage cannot create, reclassify or withdraw missing requirements."""
import json

import pytest

from evo_ma.agents.evidence import FetchedSource
from evo_ma.agents.reviewer.coverage_repair import repair_missing_units
from evo_ma.agents.reviewer.document_coverage import UnitCoverage
from evo_ma.contracts import AgentServices, Budget
from evo_ma.providers import MockModelClient


class Capture(MockModelClient):
    def generate_json(self, messages, schema, budget):
        self.budget, self.schema, self.packet = budget, schema, json.loads(messages[-1]['content'])
        return super().generate_json(messages, schema, budget)


def setup():
    src = FetchedSource(url='https://example.org/desk', urls=frozenset({'https://example.org/desk'}),
        text='Return damaged badges to the Jade Counter.', evidence_event_ids=frozenset({'e1'}), partial=False, request_id='read1')
    missing = UnitCoverage(unit_id='U2', assessment='missing', witnesses=[], reason='No damaged badge return location.')
    edit = dict(unit_id='U2', criterion_index=0, source_id='material/1',
                source_excerpt=src.text, correction='Add the damaged-badge route to the Jade Counter.', insert_after_line=5)
    model = Capture([{'repairs':[edit]}])
    args = dict(readings=[missing], units=[dict(id='U2', text='State where damaged badges go.'), dict(id='U3',
        text='Give the ordinary and damaged routes.', criterion_index=0)],
        lines=[dict(line=5,text='Return ordinary badges to the blue counter.',claim_ids=['C1'])],
        sources={'material/1':src}, remaining_budget=Budget(steps_remaining=3,remaining_seconds=10), services=AgentServices(model=model),
        remaining_seconds=6)
    return model, args, edit


def test_only_confirmed_omission_gets_grounded_edit_and_checked_placement():
    model, args, edit = setup()
    row, = repair_missing_units(**args)
    assert model.calls == 1 and model.budget.steps_remaining == 1 and model.budget.remaining_seconds == 6
    assert model.schema['title']=='MissingUnitRepairs'
    assert 'assessment' not in model.schema['$defs']['MissingEdit']['properties']
    assert row.assessment == 'missing' and row.unit_id=='U2' and row.reason == args['readings'][0].reason
    assert row.source_excerpt == edit['source_excerpt'] and row.witnesses[0].line == 5


@pytest.mark.parametrize('fault', ['zero budget','timed out','positive input','new unit','duplicate',
    'invented source','wrong passage','wrong criterion','appendix line','new verdict'])
def test_malformed_or_unbound_edits_cannot_replace_coverage(fault):
    model, args, edit = setup()
    if fault == 'zero budget':
        args['remaining_budget'] = args['remaining_budget'].model_copy(update={'steps_remaining':0})
    elif fault == 'timed out':
        args['remaining_seconds'] = 0
    elif fault == 'positive input':
        args['readings'][0].assessment = 'answered'
    else:
        data = [edit]
        if fault == 'new unit':
            edit['unit_id'] = 'U3'
        if fault == 'duplicate':
            data.append(dict(edit))
        if fault == 'invented source':
            edit['source_id'] = 'other'
        if fault == 'wrong passage':
            edit['source_excerpt'] = 'Send badges to the Red Counter.'
        if fault == 'wrong criterion':
            edit['criterion_index'] = 1
        if fault == 'appendix line':
            edit['insert_after_line'] = 200
        if fault == 'new verdict':
            edit['assessment'] = 'answered'
        model = Capture([{'repairs':data}])
        args['services'] = AgentServices(model=model)
    with pytest.raises(ValueError):
        repair_missing_units(**args)
    assert model.calls == (0 if fault in ('zero budget','timed out','positive input') else 1)


def test_invalid_sibling_quote_only_withholds_its_own_edit():
    _, args, edit = setup()
    args['readings'].append(UnitCoverage(unit_id='U4', assessment='missing', witnesses=[], reason='No closing hour.'))
    args['units'].append(dict(id='U4', text='Give the closing hour.'))
    invented = dict(edit, unit_id='U4', correction='Add that the counter closes at six.', source_excerpt='closes at six')
    args['services'] = AgentServices(model=Capture([{'repairs':[edit,invented]}]))
    valid, pending = repair_missing_units(**args)
    assert valid.assessment == 'missing' and valid.correction == edit['correction']
    assert pending.assessment == 'unresolved' and pending.correction is None and pending.source_excerpt is None
