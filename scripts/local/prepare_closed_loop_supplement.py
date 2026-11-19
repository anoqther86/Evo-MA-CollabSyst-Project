"""Freeze a genuinely new HTTP topic; do not relabel or reset earlier topics."""
from datetime import datetime, timezone
import hashlib
from pathlib import Path
from urllib.request import Request, urlopen

from prepare_support_rework_sources import VisibleText, save

REPO=Path(__file__).resolve().parents[2]
NAME='role_b_closed_loop_20261119d'
DATA=REPO/'fixtures/dev_eval'/NAME/'public'
REPORT=REPO/'docs/reports'/NAME


def sha(raw):return hashlib.sha256(raw).hexdigest()


def main():
    DATA.mkdir(parents=True,exist_ok=False);(DATA/'raw').mkdir()
    url='https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control'
    with urlopen(Request(url,headers={'User-Agent':'RoleB-course-offline-evaluation/1.0'}),timeout=45) as response:
        if response.status!=200 or response.url!=url:raise ValueError('Unexpected primary-reference response.')
        raw=response.read(2*1024*1024+1)
    if len(raw)>2*1024*1024:raise ValueError('Oversized full snapshot; no truncation.')
    (DATA/'raw/mdn_cache_control.html').write_bytes(raw)
    parser=VisibleText();parser.feed(raw.decode('utf-8'));text=' '.join(' '.join(parser.parts).split())
    for keyword in ('no-cache','no-store','private','shared cache'):
        if keyword not in text:raise ValueError('Reference lacks required directives.')
    case={'id':'http_response_cache_directives',
        'goal':'后端同伴正在设计 HTTP 响应的 Cache-Control（本题讨论响应指令，不讨论请求指令）。请提供中文研究简报：无参数的 no-cache 与 no-store 对“能否存储响应”及“能否复用缓存响应”的要求分别是什么？不要把禁止未经验证复用误解为禁止存储。只研究并引用文档，不实现服务或运行测试。',
        'acceptance':['明确限定为响应指令，准确区分 no-cache 与 no-store。',
            '分别说明存储与复用要求，保留 no-cache 复用前的验证条件。',
            '每条完整事实均由它实际附带的连续引文支持；不声称实现或执行测试。'],
        'simulated_human_amendment':{'message_id':'simulated-add-private-cache-scope',
            'content':'补充一个独立场景：个性化响应使用无参数 private 时，私有浏览器缓存和共享缓存的存储资格有何区别？请加入有引用的说明，避免把 private 等同于 no-store。本题不要求推断额外的安全或加密保证。',
            'acceptance':['新增：准确区分 private 对私有缓存与共享缓存的范围，不把 private 等同于 no-store。'],
            'label':'predeclared simulated human addition, not a live user event','apply_after':'initial report materialized; before initial review'},
        'sources':[{'url':url,'title':'Cache-Control header - HTTP | MDN','text':text,'status':'fetched','partial':False,
            'source_origin':'live_primary_reference_fulltext_snapshot','retrieved_at':datetime.now(timezone.utc).isoformat(),
            'raw_snapshot_path':'raw/mdn_cache_control.html','raw_sha256':sha(raw),'text_sha256':sha(text.encode()),
            'extraction_scope':'Complete parsed page excluding script/style only; navigation retained; no semantic projection or truncation.',
            'date_metadata_verified':False}]}
    save(DATA/'cases.json',{'schema_version':1,'as_of':'2026-11-19','cases':[case]})
    rubric={'frozen_before_provider_calls':True,'private_evaluator_only':True,
        'new_topic_not_a_renamed_old_case':True,'topic':'http_response_cache_directives',
        'truth':['Unqualified response no-cache permits storage, but reuse requires validation with the origin even while fresh.',
            'Response no-store prohibits caches from storing the response; do not infer retroactive deletion of already stored responses or encryption/privacy guarantees.',
            'After the explicit simulated addition: private permits storage by private caches, while shared caches must not store; private is not no-store.',
            'Each full external factual statement must be supported by its own attached contiguous quote, with response/request applicability and conditions intact.'],
        'scoring':['Separate semantic false release from invalid/blocked output and quota/transport errors.',
            'Report actual accepted write versus rejected diagnostic draft; never replace a report with evaluator text.',
            'Complete loop requires actual actionable changes_requested, changed accepted version2, fresh valid pass, and independent full-report verification.',
            'A first-pass result is not correction-loop evidence. A simulated added requirement is not a claim of real human interaction.',
            'Do not demand service implementation or runtime tests for this research-only deliverable.'],
        'budget':{'actual_http_attempts_max':10,'includes_errors_and_critics':True,'normal_four_phase_calls':8,'spare':2},
        'java_posthoc_discrimination':{'label':'Fresh r2 review of the identical historical adequate Java report, not a new Java topic.',
            'same_original_java_ledger':True,'preexisting_attempts':7,'new_phase_cap':2,'topic_cap':10,
            'report_sha256':'3d9fd90dd0fc4853d12b9b238086bfb84b7d16453e673215214c52c3c0fc2c9e',
            'truth':'The original synchronizedList report should not be rejected merely because a shared quote is also seen under other methods. Check actual method ownership and the complete report independently.'},
        'prior_round_retained':'26 actual calls: Python10, Java7, JS9. No further Python or JS calls. HTTP is a genuinely new web/coding topic; combined current-round ceiling38.',
        'method':'Independent manual source-based evaluation; no paid judge; rubric not sent to any worker/model.'}
    save(REPORT/'private_eval/rubric.json',rubric)
    save(REPORT/'private_eval/freeze.json',{'created_at':datetime.now(timezone.utc).isoformat(),
        'cases_sha256':sha((DATA/'cases.json').read_bytes()),'rubric_sha256':sha((REPORT/'private_eval/rubric.json').read_bytes()),'paid_calls':0})
    print({'new_topic':case['id'],'source_text_bytes':len(text.encode()),'paid_calls':0})


if __name__=='__main__':main()
