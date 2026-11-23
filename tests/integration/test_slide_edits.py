import pytest

from evo_ma.agents.temporal_evidence import TemporalPolicy
from evo_ma.contracts import AgentContext, AgentServices, TaskInput
from evo_ma.integration.gateway import PhaseToolGateway
from evo_ma.integration.slide_edits import inspect
from evo_ma.integration.supplied import pinned_read
from evo_ma.integration.team import TeamReviewer
from evo_ma.providers import MockModelClient


def deck(where):
    titles = ("Opening remarks", "Next actions", "Further reading")
    return '<title>Adapted for libraries</title><main id="deck">' + "".join(
        f'<section class="slide"><h2>{title}</h2>' +
        ('<p>Adapted for <b>libraries</b></p>' if i == where else '') +
        '<aside class="notes">Adapted for libraries</aside></section>' for i, title in enumerate(titles, 1)
    ) + "</main>"


def inspect_one(html, request):
    return inspect([{"alias":"r1", "use":"target", "filename":"talk.html", "text":html}], request)


@pytest.mark.parametrize("where,expected", [(2, "changes_requested"), (3, "pass")])
def test_actual_reviewer_uses_current_version_and_counts_reference_slide(tmp_path, where, expected):
    task = TaskInput(run_id="outreach",task_id="revision",scope_id="group:library",assigned_agent="reviewer",
                     goal="Check the requested edits only against the previous deck.")
    gateway = PhaseToolGateway(tmp_path)
    refs = [gateway.supplied_file(task.run_id,task.scope_id,name,html,"material")
            for name, html in (("prior.html",deck(3)), ("current.html",deck(where)))]
    task = TaskInput.model_validate({**task.model_dump(), "inputs":refs})
    amendment = 'Add “Adapted for libraries” on the last slide.'
    context = AgentContext(scenario={"revision_targets":[refs[1]], "revision_baselines":[refs[0]],
        "revision_amendment":amendment, "input_filenames":{refs[0]["artifact_id"]:"prior.html",
        refs[1]["artifact_id"]:"current.html"}}, observations=[pinned_read(gateway,task,r) for r in refs])
    votes = {"ref1":{"verdict":"reference","excerpt":"","reason":"Earlier deck."},
             "ref2":{"verdict":"pass","excerpt":"Next actions","reason":"The new wording appears."}}
    model = MockModelClient([votes])
    role = TeamReviewer(source_mode="local_only",temporal_policy=TemporalPolicy(as_of="2031-01-01"))
    result = role.step(task,context,AgentServices(model=model,tool_catalog=["files.read"]))
    assert result.kind == "submit" and model.calls == 1
    row = result.resume_state["file_verdicts"]["ref2"]
    assert row["verdict"] == expected
    if where == 2:
        assert "3 of 3 (Further reading)" in row["reason"] and "slides: 2" in row["reason"]
        assert row["excerpt"] in deck(where)


def test_followup_move_with_anaphora_and_second_slide_number():
    request = ('Add “Open to everyone” on page 2. The note “Adapted for libraries” currently appears on the '
               'penultimate slide; move that same note to the actual last slide, including references.')
    mapping, findings = inspect_one(deck(2), request)
    assert mapping["r1"]["pages_containing_quoted_text"]["Adapted for libraries"] == [2]
    assert "slide 2 of 3" in findings["r1"]["reason"] and "slide 3 of 3" in findings["r1"]["reason"]
    assert not inspect_one(deck(2), 'Do not add “Evening hours” to the final slide.')[1]
    duplicate = deck(2).replace("Further reading</h2>", "Further reading</h2><p>Adapted for libraries</p>")
    assert "Remove the previous occurrence from slide 2" in inspect_one(duplicate, request)[1]["r1"]["reason"]


def test_reveal_stacks_hidden_text_and_other_products():
    html = ('<div class="slides"><section><h1>Welcome</h1><span hidden>Reminder</span></section>'
            '<section><section><h2>Middle</h2></section><section><h2>Appendix</h2>'
            '<p>Reminder</p></section></section></div>')
    mapping, findings = inspect_one(html, 'On the first slide, add "Reminder".')
    assert mapping["r1"]["headings_in_order"] == ["Welcome","Middle","Appendix"]
    assert mapping["r1"]["pages_containing_quoted_text"]["Reminder"] == [3]
    assert "slide 1 of 3" in findings["r1"]["reason"]
    files = [{"alias":key,"use":"target","filename":key+".html","text":html} for key in ("one","two")]
    assert not inspect(files, 'On the first slide, add "Reminder".')[1]


def test_dynamic_decks_remain_unverified_and_tab_title_is_not_a_slide_edit():
    request = 'Add "Opening remarks" to the last slide.'
    for html in ('<div id="app"></div><script src="presentation.js"></script>',
                 deck(3) + '<script>slides.reverse();</script>'):
        mapping, finding = inspect_one(html, request)
        assert mapping["r1"]["order"] == "unverified" and "rendered deck" in finding["r1"]["reason"]
    assert not inspect_one(deck(1), 'Replace the browser tab title "Slides" with "Summer schedule".')[1]


def test_preserved_location_is_checked_until_the_requester_supersedes_it():
    files = [{"alias":"r1", "use":"target", "filename":"talk.html", "text":deck(2)}]
    earlier = {"talk.html":['Add "Adapted for libraries" on the final page.']}
    _, findings = inspect(files, 'Add "Next actions" on page 2. Keep all previous changes.', earlier)
    assert "slide 3 of 3" in findings["r1"]["reason"]
    _, findings = inspect(files, 'Keep the other changes. Move "Adapted for libraries" to page 2.', earlier)
    assert findings == {}
