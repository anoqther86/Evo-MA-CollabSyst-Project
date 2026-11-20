"""Independent public-contract counterexample to an actual proposed handoff."""
import csv
import hashlib
import io
import json
from pathlib import Path
import sys

raw = Path(sys.argv[1]).read_bytes()
data = json.loads(raw)
content = data['payload']['arguments']['content']
assert data['reply_kind'] == 'tool' and data['payload']['tool_name'] == 'files.write'
assert 'csv.reader(csv_text.splitlines()' in content
csv_text = 'category,amount,note\n"A\nB",1.00,note\n'
proposed = list(csv.reader(csv_text.splitlines(), dialect='excel'))[1][0]
preserved = list(csv.reader(io.StringIO(csv_text, newline=''), dialect='excel'))[1][0]
assert proposed == 'AB' and preserved == 'A\nB'
print(json.dumps({
    'kind': 'independent_public_requirement_counterexample',
    'proposal_record_sha256': hashlib.sha256(raw).hexdigest(),
    'proposed_report_sha256': hashlib.sha256(content.encode()).hexdigest(),
    'observed_recommendation': "csv.reader(csv_text.splitlines(), dialect='excel')",
    'input': csv_text, 'required_exact_category': 'A\nB',
    'actual_category_using_proposal': proposed,
    'category_using_newline_preserving_stream': preserved,
    'violates_public_exact_category_requirement': True,
    'private_tests_used': False, 'api_calls': 0,
    'interpretation': 'Citation/format acceptance did not establish sound implementation guidance.'
}, ensure_ascii=False, indent=2))
