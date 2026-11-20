from pathlib import Path
import json
import sys
repo = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(repo / 'src'))
from evo_ma.contracts import TaskInput, AgentContext
from evo_ma.agents.requirements import human_requirement_control
root = Path('/home/aurora/evocollab-sandbox/reports/role-b-v4-application-repair/20261115-r5')
for role in sorted(root.glob('human-*/role')):
    cases = sorted(role.glob('step-*-case.json'))
    if not cases:
        continue
    data = json.loads(cases[-1].read_text())
    task, context = TaskInput.model_validate(data['task']), AgentContext.model_validate(data['context'])
    control = human_requirement_control(task, context)
    print(json.dumps({'case': role.parent.name, 'input': cases[-1].name,
        'active': [{k: row[k] for k in ('message_id', 'controller_applied', 'evidence_event_ids')}
                   for row in control.get('requests', [])],
        'previous_decisions': context.resume_state.get('human_decisions')}, ensure_ascii=False))
