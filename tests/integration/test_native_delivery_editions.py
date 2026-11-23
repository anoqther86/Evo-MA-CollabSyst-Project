from hashlib import sha256

import pytest

from evo_ma.integration import native_work, standalone_units


PEOPLE = [{"actor_id":name, "instructions":"Serve the exhibit's visitors."} for name in ("guide","curator")]
TOOLS = ["files.read","files.write","artifacts.export"]
GOAL = "Announce the opening for publication across different channels."
USES = [{"filename":"opening.md", "purpose":purpose, "section":section} for purpose,section in
        (("Gallery visitors reading at the entrance","Noticeboard"),("Remote subscribers","Circular"))]


def plan(uses, goal=GOAL):
    def model(messages,schema):
        assert 'delivery_uses' in schema['properties']
        return {"deliverables":["opening.md"], "delivery_uses":uses, "orders":[
            {"id":"write","actor_id":"guide","goal":"Announce the opening", "acceptance":["Readable"],
             "capability":"produce","tools":TOOLS,"outputs":["opening.md"], "depends_on":[]},
            {"id":"check","actor_id":"curator","goal":"Verify the announcement", "acceptance":["Accurate"],
             "capability":"review","tools":["files.read"],"outputs":[],"depends_on":["write"]}]}
    return native_work.plan(model,actor=PEOPLE[0],roster=PEOPLE,goal=goal,tools=TOOLS)


def check(body, reviewer):
    digest = sha256(body.encode()).hexdigest()
    file = {"name":"opening.md", "text":body, "sha256":digest,"owner":"guide"}
    def model(messages,schema):
        return {"kind":"review","verdict":"pass", "items":[{"name":"opening.md","sha256":digest,
                "verdict":"pass","reason":"The opening dates match."}]}
    return native_work.perform(model, actor=PEOPLE[1],order=reviewer,goal=GOAL,inputs=[file],review_targets=[file])


def test_distribution_plan_maps_concrete_editions_to_authorship_and_review():
    with pytest.raises(native_work.InvalidWorkPlan, match="at least two"):
        plan([])
    with pytest.raises(native_work.InvalidWorkPlan, match="distinct visible"):
        plan([{**u,"section":"Notice"} for u in USES])
    assert plan([], "Compare reception across different channels.")["orders"]
    assert plan([], "Compare articles published across different channels.")["orders"]
    assert plan([], "Prepare a report. If desired, adapt it for publication across different channels.")["orders"]
    assert not standalone_units.requests_editions(GOAL,"Please send the main article only.")
    author,reviewer = plan(USES)["orders"]
    assert author['delivery_uses'] == reviewer['delivery_uses'] == USES
    assert check('# Noticeboard\nThe gallery opens Monday.',reviewer)['verdict']=='revise'
    empty = check('# Noticeboard\nThe gallery opens Monday.\n\n# Circular\n',reviewer)
    assert empty['verdict']=='revise' and 'Circular' in empty['items'][0]['correction']
    assert check('# Noticeboard\nThe gallery opens Monday.\n\n**Circular:** Join us on Monday.',reviewer)['verdict']=='pass'
