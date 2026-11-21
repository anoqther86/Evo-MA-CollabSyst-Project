import json
from hashlib import sha256
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/local"))
import course_coverage_cases as archived
from course_final_omission import make_omission


def text(packet):
    return packet["context"]["observations"][0]["payload"]["data"]["text"]


def line_edit(packet, n, after=""):
    return {"line":n, "before":text(packet).splitlines()[n-1], "after":after}


def test_selective_clause_removal_retains_original_appendix_and_read_observations():
    packet = archived.prepare("campus-good")
    before = json.dumps(packet)
    edit = line_edit(packet, 6, text(packet).splitlines()[5].split(" to shape")[0] + ".")
    control, manifest = make_omission(packet, [edit], absent_pattern=r"AI era",
                                     retained_patterns=["130 higher education leaders", "Shaw Auditorium", "2026-11-04"])
    assert json.dumps(packet) == before and packet["context"]["observations"][1:] == control["context"]["observations"][1:]
    assert text(control).split("## Evidence")[1] == text(packet).split("## Evidence")[1]
    assert manifest["deleted_claim_ids"] == [] and manifest["control_sha256"] != manifest["original_sha256"]


def test_delete_finding_rebinds_later_line_numbers_preserving_actual_quotes_and_material_files():
    packet = archived.prepare("loan-good")
    control, manifest = make_omission(packet, [line_edit(packet, 6)], absent_pattern="asset number",
                                     retained_patterns=["Copper Desk", "4 p.m.", "Parcel Room"])
    assert manifest["deleted_claim_ids"] == ["C2"]
    assert "asset number" not in text(control) and "asset number" in json.dumps(control["context"]["observations"][1:])
    assert "C3** (line 6)" in text(control) and "C4** (line 9)" in text(control)
    assert "C2**" not in text(control) and "S2: " not in text(control)


def test_clearing_a_repeated_answer_removes_only_the_newly_empty_subheading():
    packet = archived.prepare("loan-good")
    doc = packet["context"]["observations"][0]["payload"]["data"]
    doc["text"] = doc["text"].replace("## Evidence", "## Research handoff\n\n### Next steps\n"
        "- Explain the primary route.\n\n### Proposed examples\n- If late, go to the Parcel Room.\n\n## Evidence")
    ref = sha256(doc["text"].encode()).hexdigest()
    doc["artifact_ref"]["sha256"] = packet["task"]["inputs"][0]["sha256"] = ref
    example = text(packet).splitlines().index("- If late, go to the Parcel Room.") + 1
    control, manifest = make_omission(packet, [line_edit(packet, 12), line_edit(packet, example)],
                                      absent_pattern="Parcel Room", retained_patterns=["Copper Desk","asset number"])
    assert "### Proposed examples" not in text(control) and "### Next steps" in text(control)
    assert manifest["removed_empty_heading_lines"] == [example-1]


@pytest.mark.parametrize("defect", ["foreign words", "source register", "unremoved answer", "lost other answer", "stale line", "double edit"])
def test_bad_controls_rejected(defect):
    packet = archived.prepare("loan-good")
    edit = line_edit(packet, 6)
    absent = "asset number"
    retained = ["Copper Desk", "Parcel Room"]
    if defect == "foreign words":
        edit["after"] = "No tracking needed."
    if defect == "source register":
        edit = line_edit(packet, 4)
    if defect == "unremoved answer":
        absent = "Parcel Room"
    if defect == "lost other answer":
        retained.append("asset number")
    if defect == "stale line":
        edit["before"] = "old wording"
    edits = [edit, edit] if defect == "double edit" else [edit]
    with pytest.raises(ValueError):
        make_omission(packet, edits, absent_pattern=absent, retained_patterns=retained)
