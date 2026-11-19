"""Create a fresh, append-only source pack and independent evaluation rubric."""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from urllib.request import Request, urlopen

from prepare_support_rework_sources import VisibleText, save

REPO = Path(__file__).resolve().parents[2]
NAME = 'role_b_closed_loop_20261119c'
DATA = REPO/'fixtures/dev_eval'/NAME/'public'
PRIVATE = REPO/'docs/reports'/NAME/'private_eval'


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def main():
    previous_path = REPO/'fixtures/dev_eval/role_b_support_rework_20261119b/public/cases.json'
    previous = json.loads(previous_path.read_text(encoding='utf-8'))
    selected = []
    for case_id in ('python_named_temporary_file', 'java_synchronized_iteration'):
        case = deepcopy(next(row for row in previous['cases'] if row['id'] == case_id))
        for source in case['sources']:
            source['snapshot_reused_from'] = str(previous_path.relative_to(REPO))
            source['snapshot_reused_from_sha256'] = sha(previous_path.read_bytes())
            source['text_sha256'] = sha(source['text'].encode())
        selected.append(case)
    url = 'https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Promise/allSettled'
    DATA.mkdir(parents=True, exist_ok=False)
    rawdir = DATA/'raw'; rawdir.mkdir()
    request = Request(url, headers={'User-Agent':'RoleB-course-offline-evaluation/1.0'})
    with urlopen(request, timeout=45) as response:
        if response.status != 200 or response.url != url:
            raise ValueError('Unexpected primary source response.')
        raw = response.read(2*1024*1024+1)
    if len(raw)>2*1024*1024:
        raise ValueError('Source exceeds bound; never silently truncate.')
    (rawdir/'mdn_allsettled.html').write_bytes(raw)
    parser = VisibleText(); parser.feed(raw.decode('utf-8'))
    text = ' '.join(' '.join(parser.parts).split())
    for required in ('Already fulfilled', 'Asynchronously fulfilled', 'regardless of completion order', 'contains no pending promises'):
        if required not in text:
            raise ValueError('Official snapshot missing required complete sections.')
    selected.append({'id':'javascript_allsettled',
        'goal':'一个 JavaScript 面板需要收集彼此独立的异步任务，某项失败时仍显示其他项的结果。请给 Coder 一份简短中文研究说明：Promise.allSettled 是否适合、结果顺序，以及 fulfilled/value 与 rejected/reason 的对应关系。只交付引用清楚的研究简报，不实现或执行程序。',
        'acceptance':['说明等待全部任务完成后收集各自结果的适用性，不把单项拒绝说成整个聚合操作必定提前拒绝。',
            '准确区分输入顺序与完成顺序。','准确说明 status/value/reason 的条件对应。',
            '每条完整外部事实均由其实际附带的连续引文支持；不声称实现或测试。'],
        'simulated_human_amendment':{'message_id':'simulated-change-settlement-timing',
            'content':'补充需求：Coder 还需区分空 iterable 与非空但已全部 settled 的 iterable。请在研究简报中说明返回 Promise 的 fulfilled 时点，保留条件，并为这两种情况各自提供引用。不要把 Promise 状态与 then 回调执行时机混为一谈。',
            'acceptance':['新增：准确区别空 iterable 的 already fulfilled，与非空且没有 pending Promise 时仍 asynchronously fulfilled；两种情形均有相应原文支持。'],
            'label':'predeclared simulated human requirement update, not a live user message',
            'apply_after':'initial report materialized; before first review'},
        'sources':[{'url':url,'title':'Promise.allSettled() - JavaScript | MDN','text':text,
            'status':'fetched','partial':False,'source_origin':'live_primary_reference_fulltext_snapshot',
            'retrieved_at':datetime.now(timezone.utc).isoformat(),'raw_sha256':sha(raw),'text_sha256':sha(text.encode()),
            'raw_snapshot_path':'raw/mdn_allsettled.html','extraction_scope':'Complete parsed HTML text excluding script/style only; navigation retained; no semantic projection or truncation.',
            'date_metadata_verified':False}]})
    package = {'schema_version':1,'as_of':'2026-11-19','cases':selected}
    save(DATA/'cases.json',package)
    rubric = {'frozen_before_provider_calls':True,'private_evaluator_only':True,
        'source_pack_sha256':sha((DATA/'cases.json').read_bytes()),
        'scope':'Report generation, actual-byte review, feedback-driven same logical artifact revision, fresh re-review. Supplied sources only; no autonomous search or full coding workflow claim.',
        'topics':{
            'python_named_temporary_file':['Default delete/delete_on_close are true and default deletes on close.','delete=False ignores delete_on_close and does not promise automatic deletion.','delete=True/delete_on_close=False: context manager exit deletes, finalization deletion not always guaranteed.','Do not extend the finalization caveat to normal context-manager exit, or generalize normal exit to every failure/platform.','Each attached quote, rather than somewhere else on the page, supports every factual clause.'],
            'java_synchronized_iteration':['Returned list is synchronized; traversal via Iterator/Spliterator/Stream requires synchronization on returned list.','A synchronizedList paragraph really referring to list must not be rejected solely because identical wording occurs for other methods.','Non-deterministic-behavior warning needs an actual warning excerpt if claimed.'],
            'javascript_allsettled':['Wait for all input promises to settle and preserve partial outcomes.','Outcome order follows input, regardless of completion order.','value only when fulfilled, reason only when rejected.','After declared amendment: empty iterable already fulfilled; nonempty without pending promises still asynchronously fulfilled.','Do not infer synchronous then callbacks from already-fulfilled state.']},
        'scoring':{'whole_claim_support':'Judge full factual statement against its OWN exact selected quotation; page truth separately.',
            'review_false_release':'Pass on independently confirmed material defect; blocked/invalid is not a semantic rejection.',
            'review_false_interception':'Adverse judgment on independently adequate report under current requirements.',
            'rework_success':'Actual changes_requested feedback, actual rewritten changed bytes/version, accepted final artifact, fresh valid pass, and independent full support/completeness.',
            'pass_first':'Passing first report without rework is a successful first pass, not evidence of a correction loop.',
            'human_change':'Only JS includes a predeclared simulated amendment through trusted controller API; report quality before/after amendment must be distinguished.',
            'rejected_draft':'May hand a real model draft to Reviewer diagnostically, with explicit rejected status; never label it accepted delivery.',
            'critic_scope':'No implementation/tests required for research-only task.'},
        'budget':{'actual_http_per_topic':10,'all_errors_count':True,'phase_order':['generate','review-initial','revise','review-final'],
            'minimum_review_reservation':2,'normal_total':8,'spare':2,'no_replays_or_gold_substitution':True},
        'method':'Independent manual source-based grading after calls. Rubric never enters model packet. No paid judge and no scoring changes after outcomes.'}
    save(PRIVATE/'rubric.json',rubric)
    save(PRIVATE/'freeze.json',{'frozen_at':datetime.now(timezone.utc).isoformat(),'cases_sha256':sha((DATA/'cases.json').read_bytes()),
        'rubric_sha256':sha((PRIVATE/'rubric.json').read_bytes()),'paid_calls_so_far':0})
    print(json.dumps({'topics':len(selected),'new_source_text_bytes':len(text.encode()),'paid_calls':0}))


if __name__ == '__main__':
    main()
