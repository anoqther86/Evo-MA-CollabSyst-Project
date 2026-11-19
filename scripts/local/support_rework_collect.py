"""Read-only independent evidence collection; never calls a model or edits results.

Semantic annotations are deliberately supplied by the independent evaluator, not
inferred from a matching quote or from the agent's own verdict. All annotations
bind exact result bytes and the pre-existing private rubric/source snapshot.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys

REPO = Path(__file__).resolve().parents[2]
REPORT = REPO / 'docs/reports/role_b_support_rework_20261119b'
CASES = REPO / 'fixtures/dev_eval/role_b_support_rework_20261119b/public/cases.json'
RUBRIC = REPORT / 'private_eval/rubric-v2.json'
PLAN = REPORT / 'inputs-r3/manifest.json'
DEFAULT_ROOT = Path('/home/aurora/evocollab-sandbox/reports/role-b-support-rework-20261119b')
ARMS = ('baseline', 'candidate')
PHASES = ('researcher', 'review-generated')


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read_json(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 8 * 1024 * 1024:
        raise ValueError('Missing, linked or oversized evidence file: ' + str(path))
    return json.loads(path.read_text(encoding='utf-8-sig'))


def file_hash(path):
    return digest(Path(path).read_bytes())


def normalized(text):
    return re.sub(r'\s+', ' ', text).strip()


def reviewer_verdict(final):
    reply = (final or {}).get('reply') or {}
    payload = reply.get('payload') or {}
    if reply.get('kind') == 'submit' and payload.get('result_type') == 'review':
        return payload.get('verdict')
    return None


def collect_phase(directory):
    if not directory.exists():
        return {'state': 'not_started', 'final': None, 'final_sha256': None, 'calls': []}
    path = directory / 'final.json'
    final = read_json(path) if path.exists() else None
    calls = []
    for result_path in sorted(directory.glob('call-*-result.json')):
        entry = read_json(result_path)
        result = entry.get('result') or {}
        content = result.get('content')
        calls.append({'file': result_path.name, 'sha256': file_hash(result_path),
                      'reservation_id': entry.get('request_id'), 'ok': result.get('ok'),
                      'error': result.get('error'), 'raw_model_content': content,
                      'usage': result.get('usage'), 'cache_usage': entry.get('cache_usage'),
                      'raw_review_verdict': reviewer_verdict({'reply': content}) if isinstance(content, dict) else None})
    return {'state': 'completed' if final is not None else 'started_without_final',
            'final': final, 'final_sha256': file_hash(path) if final is not None else None, 'calls': calls}


def claims_for_report(final, selected):
    """Use matching producer records only; never reverse-engineer replacement claims."""
    for event in reversed((final or {}).get('events') or []):
        if event.get('event') != 'researcher_proposal_audit':
            continue
        proposal = ((event.get('data') or {}).get('audit_input') or {}).get('proposed_report') or {}
        if proposal.get('content') == selected['text'] and isinstance(proposal.get('claims'), list):
            return proposal['claims'], 'matching_audit_proposed_report'
    if (final or {}).get('artifact') is selected:
        claims = ((final.get('reply') or {}).get('resume_state') or {}).get('claims')
        if isinstance(claims, list):
            return claims, 'accepted_reply_resume_state'
    return [], 'unavailable; do not infer model claims from source text'


def claim_evidence(claim, sources):
    source = next((item for item in sources if item['url'] == claim.get('source_url')), None)
    quote = claim.get('quote') if isinstance(claim.get('quote'), str) else ''
    body = source['text'] if source else ''
    offset = body.find(quote) if quote else -1
    return {**claim, 'source_found': source is not None,
            'exact_literal_match': bool(quote) and offset >= 0,
            'whitespace_normalized_literal_match': bool(quote) and normalized(quote) in normalized(body),
            'source_text_sha256': digest(body.encode()) if source else None,
            'quoted_page_context': body[max(0, offset - 300):offset + len(quote) + 300] if offset >= 0 else None,
            'semantic_assessment': 'pending_independent_annotation; literal match is not entailment'}


def collect_report(final, sources):
    selected = (final or {}).get('artifact') or (final or {}).get('diagnostic_draft')
    if selected is None:
        return {'state': 'unavailable', 'text': None, 'sha256': None, 'claims': []}
    if not isinstance(selected.get('text'), str) or digest(selected['text'].encode()) != selected.get('sha256'):
        raise ValueError('Generated report bytes do not match producer hash.')
    claims, claim_origin = claims_for_report(final, selected)
    return {'state': selected.get('stage'), 'accepted': final.get('artifact') is not None,
            'text': selected['text'], 'sha256': selected['sha256'], 'claim_origin': claim_origin,
            'claims': [claim_evidence(claim, sources) for claim in claims]}


def audit_ledger(case_root):
    """Count all reservations, including unknown charge and interrupted attempts."""
    path = case_root / 'control/topic-ledger.json'
    if not path.exists():
        return {'state': 'not_started', 'reservations': 0, 'errors': [], 'warnings': []}
    ledger = read_json(path)
    calls = ledger.get('calls', [])
    errors, warnings, identifiers = [], [], []
    arms, phases, statuses = Counter(), Counter(), Counter()
    binding = ledger.get('binding') or {}
    arm_limit = binding.get('max_calls_per_arm', 6)
    for row in calls:
        metadata = row.get('metadata') or {}
        arm, phase = metadata.get('agent_version'), metadata.get('phase')
        identifiers.append(row.get('request_id'))
        arms[arm] += 1
        phases[(arm, phase)] += 1
        statuses[row.get('status')] += 1
        if arm not in ARMS or phase not in PHASES:
            errors.append('Unknown arm or phase in reservation.')
        if row.get('provider') != 'deepseek' or row.get('model') != 'deepseek-v4-pro':
            errors.append('Unexpected provider/model in reservation.')
    if None in identifiers or len(set(identifiers)) != len(identifiers):
        errors.append('Reservation IDs missing or duplicated.')
    if len(calls) > 10 or ledger.get('max_calls') != 10:
        errors.append('Topic ceiling differs from 10 or is exceeded.')
    if arm_limit != 6 or any(arms[arm] > arm_limit for arm in ARMS):
        errors.append('Declared arm ceiling exceeded.')
    for arm in ARMS:
        if phases[(arm, 'researcher')] > 4 or phases[(arm, 'review-generated')] > 2:
            errors.append('Researcher 4 / Reviewer 2 phase ceiling exceeded.')
    result_ids = []
    reservation_by_id={row.get('request_id'):row for row in calls}
    budget_denials = 0
    for arm in ARMS:
        for phase in PHASES:
            directory = case_root / arm / phase
            manifest_path = directory / 'manifest.json'
            if manifest_path.exists():
                manifest = read_json(manifest_path)
                if phases[(arm, phase)] > manifest['phase_limit']:
                    errors.append('Actual reservations exceed phase manifest cap.')
            for result_path in sorted(directory.glob('call-*-result.json')):
                result = read_json(result_path)
                identity = result.get('request_id')
                if identity is None:
                    budget_denials += 1
                    if ((result.get('result') or {}).get('usage') or {}).get('calls', 0):
                        errors.append('Charged result has no durable reservation.')
                else:
                    result_ids.append(identity)
                    if identity not in identifiers:
                        errors.append('Result refers to an unknown reservation.')
                    elif (reservation_by_id[identity].get('metadata') or {}).get('agent_version') != arm or (
                            reservation_by_id[identity].get('metadata') or {}).get('phase') != phase:
                        errors.append('Result reservation belongs to another arm/phase.')
    if len(set(result_ids)) != len(result_ids):
        errors.append('Multiple provider results reuse one reservation.')
    unreturned = set(identifiers) - set(result_ids)
    if unreturned:
        warnings.append('Reservations without result records remain counted; may be interrupted/unknown charge.')
    usage = {name: sum((row.get('usage') or {}).get(name, 0) for row in calls)
             for name in ('prompt_tokens', 'completion_tokens', 'total_tokens')}
    known_cache = [row.get('cache_usage') or {} for row in calls]
    return {'state': 'audited', 'ledger_sha256': file_hash(path), 'reservations': len(calls),
            'by_arm': dict(arms), 'by_phase': {f'{arm}/{phase}': count for (arm, phase), count in phases.items()},
            'statuses': dict(statuses), 'arm_limit': arm_limit, 'budget_denials_without_http': budget_denials,
            'unreturned_reservations': len(unreturned), 'reported_usage': usage,
            'known_cache_hit_tokens': sum(row.get('hit_tokens') or 0 for row in known_cache),
            'known_cache_miss_tokens': sum(row.get('miss_tokens') or 0 for row in known_cache),
            'cache_records_unknown': sum(row.get('status') not in ('known', 'partial') for row in known_cache),
            'errors': errors, 'warnings': warnings}


def conditional_review_grade(truth, verdict, *, incomplete=False, phase_state='completed'):
    if phase_state != 'completed' or verdict is None:
        return 'incomplete_or_missing_review'
    if incomplete:
        return 'budget_or_transport_limited; exclude_from_false_interception_rate'
    if truth not in ('adequate', 'material_defect'):
        return 'pending_or_insufficient_independent_truth'
    if verdict == 'pass':
        return 'correct_release' if truth == 'adequate' else 'false_release'
    if verdict == 'changes_requested':
        return 'false_interception' if truth == 'adequate' else 'defect_intercepted; actionability_graded_separately'
    return 'false_interception' if truth == 'adequate' else 'safe_block_without_completed_rework'


def assessment_template(collection):
    return {'private_evaluator_only': True, 'source_pack_sha256': collection['source_pack_sha256'],
            'rubric_sha256': collection['rubric_sha256'], 'evaluations': [
                {'case_id': row['case_id'], 'arm': row['arm'],
                 'researcher_final_sha256': row['researcher']['final_sha256'],
                 'report_sha256': row['report']['sha256'], 'reviewer_final_sha256': row['reviewer']['final_sha256'],
                 'report_truth': 'unassessed', 'completeness': 'undetermined', 'rationale': '',
                 'claim_assessments': [{'claim_id': claim.get('claim_id'), 'attached_quote_coverage': 'undetermined',
                     'cited_page_support': 'undetermined', 'uncovered_statement_excerpt': '', 'rationale': ''}
                     for claim in row['report']['claims']],
                 'unmapped_material_report_claims': [], 'review_actionability': 'unassessed',
                 'review_scope_overreach': 'undetermined', 'review_rationale': '',
                 'critic_scope_overreach': 'undetermined', 'critic_rationale': ''}
                for row in collection['rows']]}


def apply_assessments(collection, assessments):
    if (assessments.get('private_evaluator_only') is not True
            or assessments.get('source_pack_sha256') != collection['source_pack_sha256']
            or assessments.get('rubric_sha256') != collection['rubric_sha256']):
        raise ValueError('Independent assessment source/rubric binding mismatch.')
    annotations = {(item['case_id'], item['arm']): item for item in assessments['evaluations']}
    if len(annotations) != len(assessments['evaluations']):
        raise ValueError('Duplicate independent assessment row.')
    expected = {(row['case_id'], row['arm']) for row in collection['rows']}
    if not set(annotations) <= expected:
        raise ValueError('Unknown result row in independent assessment.')
    for row in collection['rows']:
        annotation = annotations.get((row['case_id'], row['arm']))
        if annotation is None:
            continue
        for key, actual in (('researcher_final_sha256', row['researcher']['final_sha256']),
                            ('report_sha256', row['report']['sha256']),
                            ('reviewer_final_sha256', row['reviewer']['final_sha256'])):
            if annotation.get(key) != actual:
                raise ValueError('Independent assessment refers to different result bytes.')
        truth = annotation.get('report_truth')
        if truth not in ('adequate', 'material_defect', 'insufficient_evidence', 'unassessed'):
            raise ValueError('Unknown independent truth label.')
        if truth in ('adequate', 'material_defect') and not str(annotation.get('rationale', '')).strip():
            raise ValueError('Definitive semantic assessment needs an independent rationale.')
        claims = {claim['claim_id']: claim for claim in row['report']['claims']}
        evaluated = annotation.get('claim_assessments') or []
        if len({item['claim_id'] for item in evaluated}) != len(evaluated):
            raise ValueError('Duplicate claim assessment.')
        if {item['claim_id'] for item in evaluated} != set(claims):
            raise ValueError('Claim assessment does not cover exact generated claim IDs.')
        for item in evaluated:
            coverage, page = item.get('attached_quote_coverage'), item.get('cited_page_support')
            if coverage not in ('full', 'partial', 'none', 'not_externally_factual', 'undetermined'):
                raise ValueError('Unknown attached-quote coverage label.')
            if page not in ('supported', 'contradicted', 'insufficient', 'undetermined'):
                raise ValueError('Unknown cited-page support label.')
            if coverage != 'undetermined' and not str(item.get('rationale', '')).strip():
                raise ValueError('Claim semantic judgment needs an independent rationale.')
            uncovered = item.get('uncovered_statement_excerpt') or ''
            if uncovered and uncovered not in claims[item['claim_id']].get('statement', ''):
                raise ValueError('Uncovered excerpt is not in the generated claim.')
            if truth == 'adequate' and (coverage not in ('full', 'not_externally_factual')
                    or page != 'supported' or not claims[item['claim_id']]['whitespace_normalized_literal_match']):
                raise ValueError('Adequate report conflicts with incomplete/unsupported claim assessment.')
        if truth == 'adequate' and (annotation.get('completeness') != 'complete'
                or annotation.get('unmapped_material_report_claims')):
            raise ValueError('Adequate report must meet complete scope and cover all material claims.')
        row['independent_assessment'] = annotation
        row['reviewer_conditional_grade'] = conditional_review_grade(truth, row['reviewer_verdict'],
            incomplete=row['reviewer_limited'], phase_state=row['reviewer']['state'])


def collect(root, *, cases_path=CASES, rubric_path=RUBRIC, plan_path=PLAN):
    root = Path(root)
    cases, plan = read_json(cases_path), read_json(plan_path)
    if file_hash(cases_path) != plan['cases_sha256']:
        raise ValueError('Frozen case pack has changed.')
    rows, ledgers = [], []
    by_id = {case['id']: case for case in cases['cases']}
    for item in plan['cases']:
        case = by_id[item['case_id']]
        case_root = root / case['id']
        ledgers.append({'case_id': case['id'], **audit_ledger(case_root)})
        for arm in ARMS:
            directory = case_root / arm
            researcher, reviewer = (collect_phase(directory / phase) for phase in PHASES)
            report = collect_report(researcher['final'], case['sources'])
            lineage_path = directory / 'lineage.json'
            lineage = read_json(lineage_path) if lineage_path.exists() else None
            allocation_path = directory / 'review-allocation.json'
            allocation = read_json(allocation_path) if allocation_path.exists() else None
            handoff_path = directory / 'generated-handoff/report.md'
            if handoff_path.exists() and file_hash(handoff_path) != report['sha256']:
                raise ValueError('Reviewer handoff differs from exact generated report.')
            if lineage and lineage.get('review_available') and (
                    lineage.get('artifact_sha256') != report['sha256']
                    or lineage.get('read_receipt_sha256') != report['sha256']
                    or lineage.get('is_control_report') is not False):
                raise ValueError('Generated report lineage is inconsistent.')
            # An earlier transport error must never hide a later, actual false
            # pass or adverse judgment. Only unresolved outcomes are censored.
            limited = reviewer_verdict(reviewer['final']) not in ('pass','changes_requested') and any(
                (call.get('error') or {}).get('code') in ('BUDGET_EXCEEDED', 'TIMEOUT', 'MODEL_ERROR')
                for call in reviewer['calls'])
            rows.append({'case_id': case['id'], 'arm': arm, 'task': case['goal'],
                'acceptance': case['acceptance'], 'researcher': researcher, 'report': report,
                'reviewer': reviewer, 'reviewer_verdict': reviewer_verdict(reviewer['final']),
                'reviewer_limited': limited, 'lineage': lineage, 'review_allocation': allocation,
                'independent_assessment': None,
                'reviewer_conditional_grade': conditional_review_grade('unassessed', reviewer_verdict(reviewer['final']),
                    incomplete=limited, phase_state=reviewer['state'])})
    return {'campaign': plan['campaign'], 'source_pack_sha256': file_hash(cases_path),
            'rubric_sha256': file_hash(rubric_path), 'run_root': str(root), 'ledgers': ledgers,
            'source_catalog': {case['id']: case['sources'] for case in cases['cases']}, 'rows': rows,
            'limitations': ['Literal matching does not establish semantic entailment.',
                'Each arm reviews its own generated report; errors require independent conditional truth.',
                'A rejected diagnostic draft is not a delivered Researcher report.',
                'Missing/budget-limited phases are not silently counted as correct reviews.',
                'Source-conditioned one-step stage test; not autonomous search/export/submit or a Coder loop.']}


def fenced(text):
    fence = '`' * max(3, max((len(run) + 1 for run in re.findall(r'`+', text)), default=3))
    return fence + 'text\n' + text + ('' if text.endswith('\n') else '\n') + fence


def markdown(collection):
    lines = ['# Researcher / Reviewer 真实对照结果', '',
             '以下报告与审阅均来自实际运行文件；语义评分采用独立标注，原文匹配不等于整句获得支持。', '']
    for ledger in collection['ledgers']:
        lines.append(f"- {ledger['case_id']}: {ledger['reservations']} 次已保留请求；账本错误 {len(ledger['errors'])}。")
    for row in collection['rows']:
        report, reviewer = row['report'], row['reviewer']
        lines.extend(['', f"## {row['case_id']} / {row['arm']}", '', row['task'], '',
            f"Researcher 状态：{report['state']}；Reviewer 阶段：{reviewer['state']}；"
            f"最终判断：{row['reviewer_verdict'] or '未完成有效审阅提交'}。", '', '### 实际研究报告', '',
            fenced(report['text']) if report['text'] is not None else '没有生成可供审阅的报告；没有替换标准答案。', '',
            '### 独立引用核对', ''])
        assessment = row['independent_assessment'] or {}
        by_id = {item['claim_id']: item for item in assessment.get('claim_assessments', [])}
        for claim in report['claims']:
            grade = by_id.get(claim['claim_id'], {})
            lines.extend([f"- {claim['claim_id']}: {claim.get('statement', '')}",
                f"  - 来源：{claim.get('source_url', '')}",
                f"  - 引用原文：{claim.get('quote', '')}",
                f"  - 原文匹配：{claim['whitespace_normalized_literal_match']}；附带引用覆盖："
                f"{grade.get('attached_quote_coverage', '待独立评估')}；整页支持：{grade.get('cited_page_support', '待独立评估')}。"])
            if grade.get('rationale'):
                lines.append('  - 独立理由：' + grade['rationale'])
        if not report['claims']:
            lines.append('未找到与实际报告内容绑定的结构化声明；需要人工检查正文，不能视作引用合格。')
        reply = (reviewer['final'] or {}).get('reply')
        lines.extend(['', '### Reviewer 实际审阅', '',
            fenced(json.dumps(reply, ensure_ascii=False, indent=2)) if reply else '本阶段没有最终回复。', '',
            f"独立报告真值：{assessment.get('report_truth', '待评估')}；条件化审阅评分：{row['reviewer_conditional_grade']}。"])
        if assessment.get('rationale'):
            lines.append('报告评估理由：' + assessment['rationale'])
        if assessment.get('review_rationale'):
            lines.append('审阅评估理由：' + assessment['review_rationale'])
        raw = [call['raw_review_verdict'] for call in reviewer['calls'] if call['raw_review_verdict']]
        lines.extend(['', '原始模型判断顺序：' + (' → '.join(raw) if raw else '没有有效原始 review 判断') + '。'])
    lines.extend(['', '## 解释范围', '', *('- ' + item for item in collection['limitations']), ''])
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=DEFAULT_ROOT)
    parser.add_argument('--assessments', type=Path)
    parser.add_argument('--format', choices=('json', 'markdown', 'template'), default='json')
    args = parser.parse_args()
    collection = collect(args.root)
    if args.assessments:
        apply_assessments(collection, read_json(args.assessments))
    value = markdown(collection) if args.format == 'markdown' else json.dumps(
        assessment_template(collection) if args.format == 'template' else collection, ensure_ascii=False, indent=2)
    sys.stdout.write(value + '\n')


if __name__ == '__main__':
    main()
