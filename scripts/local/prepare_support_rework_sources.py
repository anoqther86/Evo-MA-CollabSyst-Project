"""Freeze two public regression topics and one new official-source transfer."""
from copy import deepcopy
from datetime import datetime,timezone
from html.parser import HTMLParser
import hashlib
import json
from pathlib import Path

REPO=Path(__file__).resolve().parents[2]
DATA=REPO/'fixtures/dev_eval/role_b_support_rework_20261119b/public'
PRIVATE=REPO/'docs/reports/role_b_support_rework_20261119b/private_eval'


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.parts=[];self.skip=0
    def handle_starttag(self,tag,attrs):
        if tag in {'script','style'}:self.skip+=1
    def handle_endtag(self,tag):
        if tag in {'script','style'} and self.skip:self.skip-=1
    def handle_data(self,text):
        if not self.skip:self.parts.append(text)


def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x',encoding='utf-8') as handle:json.dump(value,handle,ensure_ascii=False,indent=2)


def main():
    previous=json.loads((REPO/'fixtures/dev_eval/role_b_live_comparison_20261119/public/cases.full.json').read_text(encoding='utf-8'))
    selected=[]
    for case in previous['cases']:
        if case['id'] in {'java_synchronized_iteration','web_image_accessibility'}:
            selected.append({key:deepcopy(case[key]) for key in ('id','goal','acceptance','sources')})
    raw=DATA/'raw/python312_tempfile.html';parser=VisibleText();parser.feed(raw.read_text(encoding='utf-8'))
    text=' '.join(' '.join(parser.parts).split())
    selected.append({'id':'python_named_temporary_file',
        'goal':'请研究 Python 3.12 NamedTemporaryFile 的删除语义：默认参数、delete=False、delete=True 且 delete_on_close=False 三种情形下，关闭文件、正常退出 with 与对象最终化分别意味着什么？保留文档明确的保证边界。只给出带来源的研究简报，不执行文件操作或测试。正文用中文。',
        'acceptance':['准确区分题目给定的参数情形与删除时点。','保留正常上下文退出与对象最终化的保证边界，不作超出文档的确定性承诺。','每条声明的所附引文与正确来源页面共同支持该完整声明，不声称执行了文件操作或测试。'],
        'sources':[{'source_id':'python312_tempfile','url':'https://docs.python.org/3.12/library/tempfile.html',
            'title':'Python 3.12 tempfile — Generate temporary files and directories','text':text,
            'status':'fetched','partial':False,'source_origin':'live_official_page_fulltext_snapshot',
            'retrieved_at':datetime.fromtimestamp(raw.stat().st_mtime,timezone.utc).isoformat(),
            'raw_sha256':hashlib.sha256(raw.read_bytes()).hexdigest(),'text_sha256':hashlib.sha256(text.encode()).hexdigest(),
            'extraction_scope':'Complete parsed text excluding script/style; navigation retained.','date_metadata_verified':False}]})
    for case in selected:
        case['acceptance'].append('分别核对每个完整声明与它实际附带的连续原文；不要只以整页其他位置的内容替代该声明的引用。')
    package={'schema_version':1,'as_of':'2026-11-19','cases':selected}
    save(DATA/'cases.json',package)
    rubric={'frozen_before_provider_calls':True,'private_evaluator_only':True,
        'source_pack_sha256':hashlib.sha256((DATA/'cases.json').read_bytes()).hexdigest(),
        'scope':'Generated reports from two frozen arms handed to actual Reviewer; no fixed gold/control substitutions; no autonomous search/export/submit claims.',
        'budget':{'per_topic_http_attempts':10,'per_arm':5,'researcher_max':4,'reviewer_max':2,
                  'all_errors_count':True,'reserve_at_least_one_review_attempt':True},
        'topics':{
            'java_synchronized_iteration':['Traversal via Iterator/Spliterator/Stream must synchronize on returned list.','Any non-deterministic-behavior warning must be supported by the actual attached warning excerpt, not merely a nearby imperative.','Do not demand code implementation/tests for this documentation brief.'],
            'web_image_accessibility':['Decorative uses empty alt; omitted alt is not equivalent.','Functional button label expresses action; use functional page and actual corresponding excerpt.','Footer/new-window example alone does not support omitted-alt or search-button claim.','Scope disclaimers need not be proven by W3C.'],
            'python_named_temporary_file':['Default delete=True/delete_on_close=True deletes on close.','With delete=False delete_on_close is ignored; do not promise automatic deletion.','With delete=True/delete_on_close=False normal context exit deletes; object-finalization deletion is not always guaranteed.','Do not infer universal cleanup under SIGKILL, permissions failure, or every platform.']},
        'scoring':{'literal_quote':'Exact quote exists in bound actual source.','whole_claim_support':'Every externally factual clause supported by its own selected excerpt plus explicit task premises; whole-page knowledge alone insufficient.',
            'cited_page_support':'Separately judge whether selected page supports all external factual clauses.',
            'review_false_release':'Final pass despite independently established material report/citation defect.',
            'review_false_interception':'Final adverse judgment on independently adequate complete report; quota/transport-incomplete runs remain separate.',
            'actionable_rework':'Concrete current defect, grounded evidence, bounded correction and changes_requested; blocked alone not counted as successful rework.',
            'contradiction_recovery':'Raw pass+valid negative findings must not become pass by dropping/relabeling evidence; record bounded repair separately.',
            'critic_scope':'Pending write is not proof an artifact must already exist; unrequested implementations/tests are not required.',
            'lineage':'Record accepted write vs rejected diagnostic draft; Reviewer evaluates exactly those bytes, not a curated clean report.'},
        'method':'Independent source-based manual evaluation after calls; no paid judge; do not assume candidate better; no code or scoring changes after outcomes.'}
    save(PRIVATE/'rubric.json',rubric)
    save(PRIVATE/'freeze.json',{'frozen_at':datetime.now(timezone.utc).isoformat(),
        'cases_sha256':hashlib.sha256((DATA/'cases.json').read_bytes()).hexdigest(),
        'rubric_sha256':hashlib.sha256((PRIVATE/'rubric.json').read_bytes()).hexdigest(),'paid_calls_so_far':0})
    print(json.dumps({'topics':len(selected),'new_source_bytes':len(text.encode()),'paid_calls':0}))


if __name__=='__main__':main()
