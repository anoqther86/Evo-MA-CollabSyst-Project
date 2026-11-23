import pytest

from evo_ma.integration.native_work import validate_plan


@pytest.mark.parametrize(("outputs", "inputs", "checks", "valid"), [
    (["schedule.html", "schedule.js"], [], ["code.run"], False),
    (["deck.html"], [], [], True),
    (["deck.html", "inspect_slides.py"], [], ["code.run"], True),
    (["report.md"], ["check_links.py"], ["code.run"], True),
    (["service.py"], [], ["code.run", "code.test"], True),
])
def test_mandatory_execution_has_a_runnable_entry(outputs, inputs, checks, valid):
    roster = [{"actor_id":"maker"},{"actor_id":"reader"}]
    tools = ["files.read", "files.write", "artifacts.export", "code.run", "code.test"]
    plan = {"deliverables":[outputs[0]], "orders":[
        {"id":"build", "actor_id":"maker", "goal":"Make the result.", "capability":"produce",
         "depends_on":[], "acceptance":["Meet the request."], "tools":tools[:3], "outputs":outputs},
        {"id":"inspect", "actor_id":"reader", "goal":"Check the submitted result.", "capability":"review",
         "depends_on":["build"], "acceptance":["Verify intended use."], "tools":["files.read", *checks],
         "outputs":[], "required_checks":checks}]}
    if valid:
        assert validate_plan(plan,roster,tools,supplied=bool(inputs),input_names=inputs)["deliverables"] == [outputs[0]]
    else:
        with pytest.raises(ValueError, match=r"code.run needs a \.py entry"):
            validate_plan(plan,roster,tools,supplied=bool(inputs),input_names=inputs)
