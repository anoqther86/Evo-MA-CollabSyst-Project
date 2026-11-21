import hashlib

import pytest

from evo_ma.agents.source_labels import PRIMARY, SYNTHETIC
from evo_ma.agents.source_metadata import metadata_part, metadata_permitted, metadata_scope
from evo_ma.contracts import AgentContext, Message, TaskInput


def receipt():
    body = ("Source metadata: River Archive. Publication date 2025-06-03. Title: North Gallery.\n"
            "Verbatim source excerpt: The north gallery opened on Tuesday.\n"
            "Upstream publication: https://archive.example.org/gallery")
    return {"tool_name":"search.fetch", "status":"fetched", "text":body,
            "sha256":hashlib.sha256(body.encode()).hexdigest(), "source_origin":PRIMARY,
            "body_kind":"complete_local_card", "title":"North Gallery",
            "provenance":"River Archive, 2025-06-03, https://archive.example.org/gallery"}


@pytest.mark.parametrize("statement,relation,only", [
    ("The source card is a local card containing an excerpt from a River Archive publication.", "source_kind", True),
    ("The upstream publisher is River Archive.", "publisher_identity", True),
    ("The original publication was published by a different archive.", "wrong_publisher", False),
    ("The supplied north file is the complete original publication.", "wrong_kind", False),
    ("The supplied south file is an excerpt of the original publication.", "unscoped", False),
    ("The original publisher is River Archive and approved all events.", "unscoped", False),
    ("The card is an excerpt from the original publication, and the gallery is free.", "unscoped", False),
    ("According to Visitor Services, the gallery is free.", "unscoped", False),
    ("River Archive proved that admission is free.", "unscoped", False),
    ("The cited publication was published by River Archive.", "publisher_identity", True),
])
def test_metadata_classification_preserves_substantive_assertions(statement, relation, only):
    view = metadata_scope(statement, receipt())
    assert view["relation"] == relation and view["metadata_only"] == only
    if not only:
        assert view["proposition"] == statement


def test_attribution_binding_never_establishes_another_fragment():
    view = metadata_scope("According to River Archive, the gallery opened and admission is free.", receipt())
    assert metadata_part(view, "According to River Archive,")["witness"] == "River Archive"
    assert metadata_part(view, "the gallery opened and admission is free.") is None
    mixed = metadata_part(view, "According to River Archive, the gallery opened")
    assert mixed["quote_required"] and mixed["proposition"] == "the gallery opened"
    view = metadata_scope("The upstream publisher is River Archive.", receipt())
    assert metadata_part(view, view["metadata_span"])["field"] == "publisher"


@pytest.mark.parametrize("changes", [{"sha256":"a"*64}, {"source_partial":True}, {"truncated":True},
                         {"source_origin":SYNTHETIC}, {"body_kind":"unknown"}])
def test_unbound_kind_never_creates_identity_evidence(changes):
    assert metadata_scope("The card is a primary excerpt.", {**receipt(), **changes}) is None


@pytest.mark.parametrize("changes", [{"publisher":"Elsewhere"}, {"upstream_url":"https://other.example.org/"},
                         {"published_at":"2025-06-12"}, {"provenance":"Elsewhere, 2025-06-03, https://archive.example.org/gallery"},
                         {"provenance":"River Archive, 2025-06-03, https://other.example.org/gallery"}])
def test_conflicting_publication_fields_do_not_assign_a_byline(changes):
    view = metadata_scope("According to River Archive, it opened.", {**receipt(), **changes})
    assert "publisher" not in view and view["relation"] == "unscoped"


def test_structured_and_historical_publication_fields_agree():
    old = receipt()
    structured = {**old, "provenance":"Supplied publication record", "publisher":"River Archive",
                  "upstream_url":"https://archive.example.org/gallery"}
    claim = "According to River Archive, the gallery opened on Tuesday."
    assert metadata_scope(claim, old) == metadata_scope(claim, structured)


@pytest.mark.parametrize("label,relation", [
    (f"a {PRIMARY}, a bounded local study card excerpting an attributed River Archive publication, "
     f"not a {SYNTHETIC}", "source_kind"),
    (f"a {PRIMARY}, a card excerpting an attributed publication", "source_kind"),
    (f"not a {SYNTHETIC}", "source_kind"),
    (f"a {PRIMARY}, a document excerpting a Different Archive publication", "wrong_publisher"),
    (f"a {PRIMARY}, not a {PRIMARY}", "wrong_kind"),
    (f"a {PRIMARY}, a document excerpting an attributed publication, and admission is free", "unscoped"),
    (f"a {PRIMARY}, where admission was always free", "unscoped"),
    ("a verbatim excerpt of the original publication", "unscoped"),
    ("a card containing a verbatim excerpt of the original publication", "source_kind"),
])
def test_typed_kind_only_covers_independently_verified_appositions(label, relation):
    scope = metadata_scope("The supplied card is " + label + ".", receipt())
    assert scope["relation"] == relation and scope["metadata_only"] == (relation == "source_kind")


def test_local_card_kind_does_not_describe_the_upstream_document():
    assert metadata_scope("The upstream document is a primary excerpt.", receipt())["relation"] == "unscoped"


def test_requirement_scope_and_human_amendment():
    task = TaskInput(task_id="task", run_id="run", scope_id="group", assigned_agent="researcher",
                     goal="Attribute the report to its publisher and provide verbatim quotations for event facts.")
    context = AgentContext()
    assert metadata_permitted(task, context)
    context.messages.append(Message(message_id="update", sender="human", scope_id="group",
                                    content="The publisher must be quoted verbatim."))
    assert not metadata_permitted(task, context)
    context.messages[0] = context.messages[0].model_copy(update={"scope_id":"elsewhere"})
    assert metadata_permitted(task, context)
