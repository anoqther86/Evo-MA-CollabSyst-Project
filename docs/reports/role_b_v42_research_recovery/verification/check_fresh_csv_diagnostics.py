"""Offline evaluator-only reproduction of actual r5 critique defects; zero API."""
from pathlib import Path
import csv
import io
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
run = ROOT / "20261117-r5/app-csv-fresh"
result = json.loads((run / "role/step-04-result.json").read_text())
events = [json.loads(line) for line in result["stderr"].splitlines() if line]
audits = [item for item in events if item["event"] == "researcher_proposal_audit"]
bad_bindings = []
for event in audits:
    goal = event["audit_input"]["task"]["goal"]
    bad_bindings.append({"attempt": event["critic_attempt"],
                         "diagnostic": event["validation_diagnostic"],
                         "nonliteral_task_quotes": [
                             {"step_index": row["step_index"], "quote": row["task_basis_quote"]}
                             for row in event["raw_judgment"]["step_checks"]
                             if row["task_basis_quote"] not in goal]})

note_input = 'category,amount,note\nFood,12.34,"line1\nline2"'
category_input = 'category,amount,note\n"Food\nTravel",12.34,note'
result = {"paid_api_calls": 0, "python": sys.version.split()[0],
          "actual_critic_binding_failures": bad_bindings,
          "note_example_splitlines_actual": list(csv.reader(note_input.splitlines())),
          "category_example_splitlines_actual": list(csv.reader(category_input.splitlines())),
          "category_example_newline_preserving": list(csv.reader(io.StringIO(category_input, newline="")))}
for name, operation in (
    ("critic_reader_newline_keyword", lambda: list(csv.reader(io.StringIO(note_input), newline=""))),
    ("critic_whole_multiline_string_list", lambda: list(csv.reader([note_input]))),
):
    try:
        result[name] = {"rows": operation()}
    except Exception as exc:
        result[name] = {"exception": type(exc).__name__, "message": str(exc)}
assert result["note_example_splitlines_actual"][1][2] == "line1line2"
assert result["category_example_splitlines_actual"][1][0] == "FoodTravel"
assert result["category_example_newline_preserving"][1][0] == "Food\nTravel"
assert result["critic_reader_newline_keyword"]["exception"] == "TypeError"
assert result["critic_whole_multiline_string_list"]["exception"] == "Error"
(run / "independent_diagnostics.json").write_text(json.dumps(result, indent=2) + "\n")
print(json.dumps(result, indent=2))
