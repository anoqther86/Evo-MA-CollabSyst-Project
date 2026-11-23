"""Reader date and requester-intent acceptance on the prompt-native work order."""
import json
from hashlib import sha256

import pytest

from evo_ma.integration import native_work, native_claim_checks


def review(body, evidence, answer, check, *, other_file=False, goal="Issue a public notice.", name="notice.md"):
    def ref(path, text, owner):
        return {"name":path, "text":text, "owner":owner, "sha256":sha256(text.encode()).hexdigest()}
    target = ref(name, body, "producer")
    inputs = [target, ref("source.txt", evidence, "research")]
    targets = [target]
    if other_file:
        targets.append(ref("other.md", "Doors open at 9 a.m.", "producer"))
        inputs.extend(targets[1:])
    order = {"id":"inspect","actor_id":"checker","capability":"review","goal":"Confirm publishable wording.",
             "acceptance":["Confirm accuracy for the final audience."],"tools":["files.read"],"outputs":[],"depends_on":["write"]}
    def decide(messages, schema):
        packet = json.loads(messages[-1]["content"])
        checks = packet.get("claim_verification", {}).get("cases", {})
        items = [{"name":row["name"],"sha256":row["sha256"],"verdict":"pass","reason":"Checked source."}
                 for row in targets]
        extra = {"claim_checks":{key:check for key in checks}} if checks and check else {}
        return {"kind":"review","verdict":"pass","items":items, **extra}
    return native_work.perform(decide, actor={"actor_id":"checker","instructions":"Inspect the assigned copy."},
                               order=order, goal=goal, inputs=inputs, review_targets=targets,
                               requester_answers=[answer], reference_date="2026-11-23")


def supported(quote, basis="input1", **kw):
    return {"assessment":"supported", "basis":basis, "quote":quote, "reason":"Examined the source and claim.", **kw}


def test_event_date_is_checked_even_when_the_page_was_fetched_today_and_model_votes_pass():
    claim = "Join the demonstration today at the observatory!"
    source = "Retrieved November 23, 2026. The demonstration was held on April 19, 2025."
    result = review(claim, source, "", supported("The demonstration was held on April 19, 2025."), other_file=True)
    assert result["verdict"] == "revise"
    first, second = result["items"]
    assert first["current_excerpt"] == claim and "2025-04-19" in first["correction"]
    assert second["verdict"] == "pass"


@pytest.mark.parametrize("claim,source,goal,context", [
    ("The demonstration is tomorrow.", "The demonstration takes place on 24 November 2026.", "Issue a public notice.", {}),
    ("Join us today at the pier.", "The opening took place on June 11, 2017.",
     "Write a simulated edition as of June 11, 2017.", {"frame_quote":"simulated edition as of June 11, 2017"}),
])
def test_correct_calendar_or_explicit_publication_frame_can_pass(claim, source, goal, context):
    assert review(claim, source, "", supported(source, **context), goal=goal)["verdict"] == "pass"


def test_attributed_quote_in_retrospective_is_allowed():
    source = 'The organizer wrote “Come today!” on 2023-02-21.'
    response = {"assessment":"other_use", "reason":"The wording is a dated quotation, not today's invitation."}
    assert review(source, source, "", response)["verdict"] == "pass"


def test_conditional_action_cannot_be_turned_into_consent_by_a_passing_model():
    statement = "I would postpone departure after a two-hour delay."
    target = "The two-hour delay you said you could tolerate is within our service limit."
    row = review(target, "Our team thinks this delay is acceptable.", statement, supported(statement, "requester1"))["items"][0]
    assert row["verdict"] == "revise" and statement in row["reason"] and row["current_excerpt"] == target


def test_occurrence_and_announcement_are_distinct_without_a_relative_date():
    source = "The device landed on 3 March 2026. The results were announced on 8 March 2026."
    proof = supported("The device landed on 3 March 2026.")
    assert review("The device landed on 8 March 2026.",source,"",proof)["verdict"] == "revise"
    assert review("The device landed on 8 March 2026.",source,"",supported("The results were announced on 8 March 2026."))["verdict"] == "revise"
    assert review("The device landed on 3 March 2026.",source,"",proof)["verdict"] == "pass"


def test_explicit_nonconfirmation_must_not_become_client_confirmation():
    statement = "I have not confirmed the shipment."
    row = review("You confirmed the shipment.", "", statement, supported(statement, "requester1"))["items"][0]
    assert row["verdict"] == "revise" and statement in row["reason"]


def test_actual_customer_agreement_and_accurate_conditional_paraphrase_can_pass():
    for target, answer in [("You said you could accept two hours.", "I can accept a delay of two hours if necessary."),
                           ("You said you would postpone the trip in that case.", "If the service stops, I will postpone the trip.")]:
        result = review(target, "", answer, supported(answer, "requester1"))
        assert result["verdict"] == "pass"
        assert result["items"][0]["claim_checks"][0]["quote"] == answer


def test_staff_opinion_and_invented_excerpt_are_not_proof_of_requester_intent():
    claim = "You agreed to weekday deliveries."
    with pytest.raises(ValueError, match="requester's own words"):
        review(claim, "The client accepts weekdays.", "Delivery time is undecided.", supported("The client accepts weekdays."))
    with pytest.raises(ValueError, match="exact passage"):
        review(claim, "", "Delivery time is undecided.", supported("I accept weekdays.", "requester1"))


def test_only_actual_reviewed_prose_needs_claim_comparisons():
    assert review("x = 'Come tomorrow.'", "", "", None, name="stock.py")["verdict"] == "pass"
    assert not native_claim_checks.candidates([{"use":"target","filename":"index.html",
        "text":"<style>.today{}</style><script>var announcement='today';</script><p>Outreach plan</p>"}])
    with pytest.raises(ValueError, match="claim check"):
        review("You agreed to weekday deliveries.", "", "Delivery time is undecided.", None)
