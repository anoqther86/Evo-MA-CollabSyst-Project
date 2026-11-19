"""Posthoc r2 Java discrimination plus one genuinely new HTTP report loop.

Earlier campaign inputs, outputs, scripts, rubrics and archives stay immutable.
Only explicitly authorized Java calls append to the original Java topic ledger;
its original binding and seven completed entries remain exactly unchanged.
"""
from copy import deepcopy
from datetime import datetime, timezone
import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import closed_loop_run as previous
import closed_loop_controller as ctl
from closed_loop_supplement_ledger import JavaSupplementLedger, HTTPTopicLedger, ThinkingClient, http_parameters, PHASE as JAVA_PHASE
from evo_ma.agents.requirements import apply_human_update, requirement_fingerprint
from evo_ma.contracts import AgentContext, TaskInput

base=ctl.base;REPO=previous.REPO
NAME='role_b_closed_loop_20261119d'
REPORT=REPO/'docs/reports'/NAME
DATA=REPO/'fixtures/dev_eval'/NAME/'public'
CASES=DATA/'cases.neutral.json'
INPUTS=REPORT/'inputs'
ROOT=Path('/home/aurora/evocollab-sandbox/reports/role-b-closed-loop-20261119d')
JAVA_LEDGER=previous.ROOT/'java_synchronized_iteration/control/topic-ledger.json'
JAVA_ARCHIVE=previous.REPORT/'results/java_synchronized_iteration/control/topic-ledger.json'
JAVA_INPUT=previous.INPUTS/'java_synchronized_iteration/review-regression.json'
JAVA_REPORT=previous.INPUTS/'java_synchronized_iteration/historical-report.md'
WORKER=previous.WORKER
BOUND=(
    'scripts/local/closed_loop_supplement_run.py','scripts/local/closed_loop_supplement_ledger.py',
    'scripts/local/prepare_closed_loop_supplement.py','scripts/local/neutralize_closed_loop_supplement.py','scripts/local/closed_loop_run.py',
    'scripts/local/closed_loop_controller.py','scripts/local/closed_loop_worker.py',
    'scripts/local/support_rework_controller.py','scripts/local/support_rework_run.py',
    'src/evo_ma/providers/budgeted.py','src/evo_ma/providers/profiles.py',
    'src/evo_ma/contracts/models.py','src/evo_ma/agents/requirements.py',
    'scripts/local/build_role_b_closed_loop_r2.sh','scripts/local/test_role_b_closed_loop_r2.sh',
    'scripts/local/images/role-b-closed-loop-r2-python311.def','scripts/local/closed_loop_source_integrity.py',
    'scripts/local/collect_closed_loop_supplement.py','tests/evaluation/test_closed_loop_supplement.py',
)


def packet_for(case,role,as_of,*,amended=False,artifact=None,feedback=None):
    # Reuse actual-byte and feedback mechanics, then apply the new topic's
    # authenticated amendment under its own task identity and scope.
    unamended=deepcopy(case);unamended.pop('simulated_human_amendment',None)
    packet=previous.task_context(unamended,role,as_of,artifact=artifact,feedback=feedback)
    task=TaskInput.model_validate(packet['task']).model_copy(update={
        'run_id':NAME,'task_id':'http-cache-report','scope_id':'group:http-cache-report'})
    context=AgentContext.model_validate(packet['context'])
    for message in context.messages:message.scope_id=task.scope_id
    amendment=case.get('simulated_human_amendment')
    if amended and amendment:
        task,context=apply_human_update(task,context,message_id=amendment['message_id'],content=amendment['content'],
            expected_fingerprint=requirement_fingerprint(task,context),goal=task.goal+'\n'+amendment['content'],
            acceptance=[*task.acceptance,*amendment['acceptance']])
    return {'task':task.model_dump(mode='json'),'context':context.model_dump(mode='json'),'as_of':as_of}


def prepare():
    cases=base.load_object(CASES);freeze=base.load_object(REPORT/'private_eval/freeze.neutral.json')
    if base.sha_file(CASES)!=freeze['cases_sha256'] or base.sha_file(REPORT/'private_eval/rubric.json')!=freeze['rubric_sha256']:
        raise ValueError('Supplement source/rubric freeze changed.')
    if base.sha_file(JAVA_LEDGER)!=base.sha_file(JAVA_ARCHIVE):raise ValueError('Java ledger differs from frozen seven-call archive.')
    predecessor=base.load_object(JAVA_ARCHIVE)
    if len(predecessor['calls'])!=7:raise ValueError('Wrong original Java call count.')
    INPUTS.mkdir(parents=True,exist_ok=False)
    base.save(INPUTS/'java-predecessor-ledger.json',predecessor)
    (INPUTS/'java-review.json').write_bytes(JAVA_INPUT.read_bytes())
    (INPUTS/'java-historical-report.md').write_bytes(JAVA_REPORT.read_bytes())
    case=cases['cases'][0]
    base.save(INPUTS/'http-generate.json',packet_for(case,'researcher',cases['as_of']))
    plan={'campaign':NAME,'posthoc':True,'created_at':datetime.now(timezone.utc).isoformat(),'paid_calls':0,
        'as_of':cases['as_of'],'cases_sha256':freeze['cases_sha256'],'rubric_sha256':freeze['rubric_sha256'],
        'neutral_question_amendment_sha256':base.sha_file(REPORT/'private_eval/freeze.neutral.json'),
        'bounded_files':{path:base.sha_file(REPO/path) for path in BOUND},
        'source_raw_sha256':base.sha_file(DATA/'raw/mdn_cache_control.html'),
        'http_input_sha256':base.sha_file(INPUTS/'http-generate.json'),
        'java_input_sha256':base.sha_file(INPUTS/'java-review.json'),'java_report_sha256':base.sha_file(JAVA_REPORT),
        'java_original_ledger_sha256':base.sha_file(JAVA_ARCHIVE),
        'java_predecessor_snapshot_sha256':base.sha_file(INPUTS/'java-predecessor-ledger.json'),
        'java_original_binding':predecessor['binding'],
        'http_generation_parameters':http_parameters(),
        'java_generation_parameters':base.parameters(),
        'http_configuration_confound':'New HTTP topic uses r2 plus thinking-enabled low-effort and 8192 output tokens. This is an experimental configuration, not a code-only A/B comparison. Java retains original nonthinking4096 parameters.',
        'official_configuration_sources':['https://api-docs.deepseek.com/guides/thinking_mode/','https://api-docs.deepseek.com/api/create-chat-completion/'],
        'allocation':{'prior_total':26,'prior_by_topic':{'python':10,'java':7,'javascript':9},
            'java_extra_max':2,'java_topic_max':10,'http_new_topic_max':10,'combined_current_request_max':38,
            'http_phase_policy':ctl.POLICY,'order':['java-posthoc-r2','http_response_cache_directives'],
            'no_python_or_javascript_calls':True},
        'scope':'Java identical historical report, posthoc r2 fresh review only. HTTP genuinely new coding/web question with simulated private/shared-cache requirement amendment; actual generation/review/revision/rereview. No autonomous search/application code claim.'}
    base.save(INPUTS/'manifest.json',plan)
    print(json.dumps({'prepared':True,'new_topic':case['id'],'paid_calls':0,'java_preexisting_attempts':7}))


def execute(directory,packet,ledger,image_sha,phase):
    directory.mkdir(parents=True,exist_ok=False);public=directory/'public';public.mkdir()
    worker_phase='review-regression' if phase==JAVA_PHASE else phase
    packet={**packet,'phase':worker_phase}
    base.save(public/'input.json',packet)
    base.save(directory/'manifest.json',{'controller_phase':phase,'worker_phase':worker_phase,
        'execution_image_sha256':image_sha,'phase_cap':ledger.phase_limit,'input_sha256':base.sha_file(public/'input.json'),
        'worker_sha256':base.sha_file(WORKER),'ledger_path':str(ledger.path),'network':'none','credential_in_worker':False})
    print('START '+phase,flush=True)
    client_class=base.FixedClient if phase==JAVA_PHASE else ThinkingClient
    client=client_class(base.bound_key(os.environ,'deepseek'),ledger)
    result=base.run_worker(base.worker_command(WORKER,public,'candidate'),packet,client,directory)
    base.save(directory/'summary.json',result)
    previous.reject_provider_configuration_failure(directory)
    return result['worker_final']


def run(images):
    base.configure_images(images);image,image_sha=base.IMAGES['candidate']
    plan=base.load_object(INPUTS/'manifest.json');plan_sha=base.sha_file(INPUTS/'manifest.json')
    checks=[(CASES,plan['cases_sha256']),(REPORT/'private_eval/rubric.json',plan['rubric_sha256']),
        (REPORT/'private_eval/freeze.neutral.json',plan['neutral_question_amendment_sha256']),
        (DATA/'raw/mdn_cache_control.html',plan['source_raw_sha256']),
        (INPUTS/'http-generate.json',plan['http_input_sha256']),(INPUTS/'java-review.json',plan['java_input_sha256']),
        (JAVA_REPORT,plan['java_report_sha256']),(JAVA_INPUT,plan['java_input_sha256']),
        (JAVA_ARCHIVE,plan['java_original_ledger_sha256']),
        (INPUTS/'java-predecessor-ledger.json',plan['java_predecessor_snapshot_sha256'])]
    checks += [(REPO/path,sha) for path,sha in plan['bounded_files'].items()]
    if any(base.sha_file(path)!=sha for path,sha in checks):raise ValueError('Supplement frozen inputs/code changed.')
    if image.is_symlink() or base.sha_file(image)!=image_sha:raise ValueError('Supplement image changed.')
    if base.sha_file(JAVA_LEDGER)!=plan['java_original_ledger_sha256']:raise ValueError('Java ledger no longer at predeclared predecessor.')
    if any(path.is_symlink() for path in (ROOT,*ROOT.parents)):raise ValueError('Supplement root may not be aliased.')
    ROOT.mkdir(parents=True,exist_ok=False)
    base.save(ROOT/'campaign-start.json',{'plan_sha256':plan_sha,'plan':plan,'execution_image_sha256':image_sha,
        'initial_campaign_image_sha256':plan['java_original_binding']['candidate_sha256'],'started_at':datetime.now(timezone.utc).isoformat()})
    predecessor=base.load_object(INPUTS/'java-predecessor-ledger.json')
    java_ledger=JavaSupplementLedger(JAVA_LEDGER,predecessor=predecessor,image_sha=image_sha,supplement_sha=plan_sha)
    java=execute(ROOT/'java-posthoc-r2',base.load_object(INPUTS/'java-review.json'),java_ledger,image_sha,JAVA_PHASE)
    current_java=base.load_object(JAVA_LEDGER)
    if current_java['binding']!=predecessor['binding'] or current_java['calls'][:7]!=predecessor['calls']:
        raise ValueError('Original Java binding/entries changed.')
    base.save(ROOT/'java-ledger-after.json',current_java)
    java_row={'case_id':'java_synchronized_iteration','posthoc':True,'additional_http_attempts':len(current_java['calls'])-7,
        'current_topic_attempts':len(current_java['calls']),'verdict':previous.verdict(java),
        'same_historical_report_sha256':plan['java_report_sha256'],'original_binding_and_seven_entries_unchanged':True,
        'execution_image_sha256':image_sha,'not_new_generation_or_closed_loop':True}
    base.save(ROOT/'java-posthoc-outcome.json',java_row)
    package=base.load_object(CASES);case=package['cases'][0];case_id=case['id'];directory=ROOT/case_id
    binding={'profile':NAME,'revision':1,'case_id':case_id,'plan_sha256':plan_sha,'candidate_sha256':image_sha,
        'max_calls':10,'provider':'deepseek','base_url':'https://api.deepseek.com','generation_parameters':http_parameters(),'allocation':ctl.POLICY}
    def step(phase,packet):
        ledger_path=directory/'control/topic-ledger.json'
        used=len(base.load_object(ledger_path)['calls']) if ledger_path.exists() else 0
        ledger=HTTPTopicLedger(ledger_path,binding,phase,ctl.phase_cap(phase,used))
        return execute(directory/phase,packet,ledger,image_sha,phase)
    initial=step('generate',base.load_object(INPUTS/'http-generate.json'))
    original=previous.materialize(initial,directory,1)
    row={'case_id':case_id,'outcome':'no_inspectable_report','actual_rework_loop':False,'simulated_human_amendment':True}
    if original:
        first=step('review-initial',packet_for(case,'reviewer',plan['as_of'],amended=True,artifact=original))
        feedback=previous.feedback_record(first,original);base.save(directory/'actual-feedback.json',feedback)
        row.update(initial_verdict=previous.verdict(first),initial_accepted=original['accepted'])
        if previous.verdict(first)=='pass':row['outcome']='pass_first' if original['accepted'] else 'diagnostic_draft_pass_only'
        else:
            revised=step('revise',packet_for(case,'researcher',plan['as_of'],amended=True,artifact=original,feedback=feedback))
            replacement=previous.materialize(revised,directory,2,previous=original);row['outcome']='revision_produced_no_report'
            if replacement:
                final=step('review-final',packet_for(case,'reviewer',plan['as_of'],amended=True,artifact=replacement))
                row.update(final_verdict=previous.verdict(final),final_accepted=replacement['accepted'],changed_bytes=replacement['bytes_changed'])
                complete=row['initial_verdict']=='changes_requested' and row['final_verdict']=='pass' and replacement['accepted'] and replacement['bytes_changed']
                row.update(outcome='provisional_closed_loop_pending_independent_grade' if complete else 'loop_incomplete_or_defect_remains',
                    actual_rework_loop=complete,independent_grade_required=True)
    calls=base.load_object(directory/'control/topic-ledger.json')['calls'];row['http_attempts']=len(calls)
    row['by_phase']={phase:sum(call['metadata']['phase']==phase for call in calls) for phase in ctl.PHASES[:4]}
    base.save(directory/'outcome.json',row)
    base.save(ROOT/'campaign-summary.json',{'posthoc_java':java_row,'new_http_topic':row,
        'supplement_http_attempts':java_row['additional_http_attempts']+len(calls),
        'combined_current_request_attempts':26+java_row['additional_http_attempts']+len(calls)})
    print(json.dumps({'java':java_row,'http':row},ensure_ascii=False),flush=True)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--prepare',action='store_true');parser.add_argument('--images',type=Path)
    args=parser.parse_args()
    if args.prepare:prepare()
    elif args.images:run(args.images)
    else:parser.error('Use --prepare or --images.')


if __name__=='__main__':main()
