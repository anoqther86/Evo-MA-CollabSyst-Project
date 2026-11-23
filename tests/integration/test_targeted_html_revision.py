import hashlib

import pytest

from evo_ma.contracts import AgentContext, AgentServices, Observation
from evo_ma.integration.coder import commissioned_author_step
from evo_ma.integration.gateway import PhaseToolGateway
from evo_ma.providers import MockModelClient
from test_team_gateway import task, call


def test_two_local_revisions_open_and_export_exact_versions(tmp_path):
    gateway = PhaseToolGateway(tmp_path)
    name = "museum/visit.html"
    html = ('<html><head><title>Gallery</title></head><body>\r\n'
        '<section class="slide"><h1>Maps</h1></section>\r\n'
        '<section class="slide"><h2>References</h2></section><!-- Keep markup unchanged -->\r\n</body></html>')
    author = task()
    gateway.bind_task(author)
    assert call(gateway, author, "files.write", {"path":name,"content":html}).ok
    original = call(gateway, author, "artifacts.export", {"paths":[name]}).artifact_refs[0]
    previous = original
    edits = [{"old":"<title>Gallery</title>","new":"<title>Visitors</title>"},
             {"old":"<h1>Maps</h1>","new":"<h1>Maps</h1><p>Public guide</p>"},
             {"old":"<h2>References</h2>","new":"<h2>References</h2><p>Desk closes at four.</p>"}]
    for i, (request, changes) in enumerate([
            ('Change the tab title to Visitors, add the subtitle “Public guide” on the opening slide; '
             'add “Desk closes at four.” on the last slide.', edits),
            ('Add “Summer edition” on the first slide. Keep earlier changes.',
             [{"old":"<p>Public guide</p>","new":"<p>Public guide</p><p>Summer edition</p>"}])]):
        writer = task(run=f"change-{i}", refs=[previous])
        ctx = AgentContext(scenario={"html_edit_order":{"base":previous.model_dump(mode="json"),"amendment":request},
                                    "input_filenames":{previous.artifact_id:name}})
        model = MockModelClient([{"strategy":"local_edits","edits":changes}])
        services = AgentServices(model=model)
        steps = []
        for _ in range(4):
            gateway.bind_task(writer, context=ctx)
            reply = commissioned_author_step(writer,ctx,services)
            ctx.resume_state = reply.resume_state
            if reply.kind != "tool":
                break
            tool, args = reply.payload.tool_name, reply.payload.arguments
            steps.append(tool)
            assert "content" not in args
            receipt = call(gateway,writer,tool,args)
            assert receipt.ok, receipt.error
            ctx.observations.append(Observation(type="tool",status="success",request_id=receipt.request_id,
                evidence_event_ids=[f"evt-{len(steps)}"],payload=receipt.model_dump(mode="json")))
        assert steps == ["files.read","files.write","artifacts.export"]
        assert reply.kind == "submit"
        previous, = reply.payload.artifact_refs
        for edit in changes:
            html = html.replace(edit["old"],edit["new"])
        assert previous.sha256 == hashlib.sha256(html.encode()).hexdigest()
        reviewer = task("reviewer",run=f"review-{i}",refs=[previous])
        gateway.bind_task(reviewer)
        assert call(gateway,reviewer,"files.read",{"artifact_ref":previous.model_dump()}).data["text"] == html


@pytest.mark.parametrize("edits", [
    [{"old":"one","new":"new"},{"old":"absent","new":"new"}],
    [{"old":"one","new":"new"},{"old":"one two","new":"new two"}],
    [{"old":"two","new":"other"}],
])
def test_bad_batch_or_stale_hash_leaves_workspace_intact(tmp_path, edits):
    gateway = PhaseToolGateway(tmp_path)
    writer = task()
    gateway.bind_task(writer)
    prior = call(gateway,writer,"files.write",{"path":"a.html","content":"one two two"})
    data = {"path":"a.html","mode":"update","expected_hash":prior.data["sha256"],"edits":edits}
    assert not call(gateway,writer,"files.write",data).ok
    assert not call(gateway,writer,"files.write",{**data,"edits":[{"old":"one","new":"new"}],
                                               "expected_hash":"f"*64}).ok
    assert call(gateway,writer,"files.read",{"path":"a.html"}).data["text"] == "one two two"


def test_large_embedded_style_and_wrong_page_repair(tmp_path):
    gateway = PhaseToolGateway(tmp_path)
    producer = task()
    gateway.bind_task(producer)
    name = "exhibit.html"
    css = "/* archived style */" * 7000
    html = "<style>"+css+"</style>"+('<section class="slide"><h1>Overview</h1></section>'
            '<section class="slide"><h2>Sources and credits</h2></section>')
    assert call(gateway, producer,"files.write",{"path":name,"content":html}).ok
    base = call(gateway,producer,"artifacts.export",{"paths":[name]}).artifact_refs[0]
    order = {"base":base.model_dump(mode="json"),"amendment":'Add “Public exhibit” on the last slide.'}
    writer = task(run="repair",refs=[base])
    ctx = AgentContext(scenario={"html_edit_order":order,"input_filenames":{base.artifact_id:name}})
    source = call(gateway,producer,"files.read",{"path":name,"limit":262144})
    assert source.data["text"] == html
    bad = {"strategy":"local_edits","edits":[{"old":"Overview</h1>","new":"Overview</h1><p>Public exhibit</p>"}]}
    good = {"strategy":"local_edits","edits":[{"old":"credits</h2>","new":"credits</h2><p>Public exhibit</p>"}]}
    class Model(MockModelClient):
        def generate_json(self,messages,schema,budget):
            assert css not in messages[-1]["content"]
            assert "<h2>Sources and credits</h2>" in messages[-1]["content"]
            return super().generate_json(messages,schema,budget)
    services = AgentServices(model=Model([bad,good]))
    for expected in ("files.read","files.read","files.write","artifacts.export"):
        gateway.bind_task(writer,context=ctx)
        reply = commissioned_author_step(writer,ctx,services)
        assert reply.kind == "tool" and reply.payload.tool_name == expected
        ctx.resume_state = reply.resume_state
        r = call(gateway,writer,expected,reply.payload.arguments)
        assert r.ok, r.error
        ctx.observations.append(Observation(type="tool",status="success",request_id=r.request_id,
            evidence_event_ids=[f"ev-{len(ctx.observations)}"],payload=r.model_dump(mode="json")))
    answer = commissioned_author_step(writer,ctx,services)
    ref, = answer.payload.artifact_refs
    assert ref.sha256 == hashlib.sha256(html.replace("credits</h2>","credits</h2><p>Public exhibit</p>").encode()).hexdigest()
