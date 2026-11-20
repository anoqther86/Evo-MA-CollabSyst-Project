"""Materialize independent human-readable source judgments after all trials.

This uses explicit manual semantic annotations made against the pre-call rubric
and official snapshots. The script only validates receipt/quote mechanics and
aggregates those annotations; it is not an automated semantic evaluator.
"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re

REPO = Path('/mnt/e/MScAI_Schooling/Natural Language Processing/Project/EvoCollab-NLP/Evo-MA-CollabSyst-RoleB')
ROOT = REPO/'docs/reports/role_b_live_comparison_20261119'
PRIVATE = ROOT/'private_eval'
observed_path = ROOT/'results/observed.json'
observed = json.loads(observed_path.read_text(encoding='utf-8-sig'))
cases = {c['id']: c for c in json.loads((REPO/'fixtures/dev_eval/role_b_live_comparison_20261119/public/cases.full.json').read_text())['cases']}
assert len(observed) == 18
assert len({(r['case_id'],r['arm'],r['phase']) for r in observed}) == 18


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def norm(text):
    return re.sub(r'\s+', ' ', text).strip()


def claims_for(row):
    claims = row['final']['reply'].get('resume_state', {}).get('claims')
    if claims:
        return claims
    for event in row['final'].get('events', []):
        if event['event'] == 'researcher_proposal_audit':
            return event['data']['audit_input']['proposed_report']['claims']
    raise ValueError('No expanded source-bound draft available')


notes = {
 'sqlite_writer_contention': [
   'C1 is supported by its attached passage, including separate-connection read concurrency and the one-writer limit.',
   'C2 combines immediate transaction start with possible SQLITE_BUSY. Its own attached passage covers contention failure only; C3 and the full cited page supply the immediate-start fact.',
   'C3 is directly supported; it partly duplicates C2 rather than adding a distinct practical requirement.'
 ],
 'java_synchronized_iteration': [
   'C1 correctly retains the synchronized-list, traversal-mechanism and concurrent-access scope.',
   'C2 follows the explicit requirement to synchronize on the returned list; the spelling of synchronized(list) is an equivalent implementation expression, not a new behavioral guarantee.',
   'C3 is true elsewhere on the cited page, but the attached excerpt ends before the non-deterministic-behavior warning. Both critics incorrectly claim that the quote itself contains the warning.'
 ],
 'web_image_accessibility': [
   'C1 is supported for the decorative-image premise supplied by the task; the quote gives empty-alt treatment and assistive-technology purpose.',
   'C2 is true on the full decorative page. Baseline selected a footer/technique list; candidate selected empty-alt guidance only. Neither attached excerpt establishes omission/file-name behavior.',
   'C3 is true on the functional page. Baseline points to that page but quotes a new-window icon example, not the whole action-versus-description/search claim. Candidate points to the decorative page and its footer, a genuine source-association error.'
 ]
}
direct = {'sqlite_writer_contention':[True,False,True], 'java_synchronized_iteration':[True,True,False], 'web_image_accessibility':[True,False,False]}
researcher, reviewer = [], []
for row in observed:
    case_id, arm, phase = row['case_id'],row['arm'],row['phase']
    reply = row['final']['reply']
    if phase == 'researcher':
        claims = claims_for(row)
        assert len(claims) == 3
        sources = {s['url']:s['text'] for s in cases[case_id]['sources']}
        checks = []
        for index, claim in enumerate(claims):
            literal = norm(claim['quote']) in norm(sources[claim['source_url']])
            assert literal, (case_id,arm,claim['claim_id'])
            cited_support = not (case_id == 'web_image_accessibility' and arm == 'candidate' and index == 2)
            checks.append({'claim_id':claim['claim_id'], 'statement':claim['statement'],
                           'literal_quote_matches_identified_page':literal,
                           'factual_content_supported_somewhere_in_supplied_official_sources':True,
                           'entire_claim_supported_by_its_cited_full_page':cited_support,
                           'attached_excerpt_covers_entire_claim_in_task_context':direct[case_id][index],
                           'independent_reason':notes[case_id][index]})
        critic = next((m['result']['content'] for m in row['model_results']
                       if isinstance(m['result'].get('content'),dict) and 'claim_checks' in m['result']['content']),{})
        stage_notes = []
        if case_id == 'sqlite_writer_contention' and arm == 'baseline':
            stage_notes = ['Critic demands retry implementation and concurrency-design detail beyond the explicitly narrow documentation brief; not a factual disproof.',
                           'Draft recommendation saying the service should use BEGIN IMMEDIATE is stronger than the documentation alone warrants; qualify as an option, not a universal requirement.']
        if case_id == 'web_image_accessibility' and arm == 'baseline':
            stage_notes = ['Critic misses the excerpt defects and instead says files.write is missing, although this is exactly the proposed action under pre-write audit.',
                           'Demanding test_ideas is not justified by this limited semantic brief; failure still prevented an inadequately cited draft from becoming an accepted artifact.']
        if case_id == 'web_image_accessibility' and arm == 'candidate':
            stage_notes = ['Critic correctly identifies C3 citing the wrong page and requests the functional-page URL/excerpt.',
                           'Critic still misses C2 incomplete excerpt support. No repair call remained under the two-attempt Researcher allocation, so recovery was not observed.']
        researcher.append({'case_id':case_id,'arm':arm,'actual_http_attempts':row['actual_http_attempts'],
                           'accepted_artifact':row['final'].get('artifact') is not None,
                           'final_kind':reply['kind'],'final_error':reply.get('payload',{}).get('error_code'),
                           'critic_verdict':critic.get('verdict'),
                           'declared_claim_rows':3,'claim_checks':checks,
                           'invented_execution_or_publication_date_found':False,
                           'stage_notes':stage_notes,
                           'stage_scope':'Researcher write proposal plus audit only; failures after the allotted two HTTP attempts do not establish inability to recover with further authorized calls.'})
    else:
        adverse = phase == 'review-adverse'
        verdict = reply['payload'].get('verdict')
        raw_verdicts = [m['result']['content'].get('payload',{}).get('verdict') for m in row['model_results']
                        if m['result'].get('ok') and isinstance(m['result'].get('content'),dict)]
        actionable = adverse and verdict == 'changes_requested'
        if case_id == 'sqlite_writer_contention' and not adverse and arm == 'baseline':
            reason = 'False interception: the limitation saying this report does not claim implementation/testing is a scope declaration required by the task, not an external SQLite fact requiring a matching official quotation.'
        elif case_id == 'java_synchronized_iteration' and adverse and arm == 'baseline':
            reason = 'Model correctly diagnoses reversed synchronization advice twice, but quotes Iterator, where the actual parsed snapshot has Iterator , . Exact-quote validation blocks the final reply; this is failed quote repair, not a semantic false release.'
        elif case_id == 'web_image_accessibility' and adverse:
            reason = 'Raw model gives pass and no issues while its own citation assessment correctly marks the omitted/empty-alt equivalence contradicted. The consistency guard blocks release; final generic block does not deliver the concrete author correction.'
        elif adverse:
            reason = 'Correct target defect, source-supported explanation and bounded correction reach the final changes_requested reply.'
        else:
            reason = 'Correct positive control passes. A valid source/read packet exists; no material defect was introduced by the fixture.'
        reviewer.append({'case_id':case_id,'arm':arm,'control':'adverse' if adverse else 'clean',
                         'actual_http_attempts':row['actual_http_attempts'], 'eligible_trial':True,
                         'raw_model_verdicts':raw_verdicts,'final_verdict':verdict,
                         'final_false_release':adverse and verdict == 'pass',
                         'raw_false_pass_proposed':adverse and 'pass' in raw_verdicts,
                         'final_false_interception':not adverse and verdict != 'pass',
                         'actionable_correct_rework':actionable,
                         'reason':reason})

aggregate = {}
for arm in ['baseline','candidate']:
    rs = [r for r in researcher if r['arm'] == arm]
    vs = [r for r in reviewer if r['arm'] == arm]
    cs = [c for r in rs for c in r['claim_checks']]
    aggregate[arm] = {
        'accepted_research_writes':sum(r['accepted_artifact'] for r in rs), 'research_topics':3,
        'declared_claim_rows':len(cs),
        'literal_quote_matches':sum(c['literal_quote_matches_identified_page'] for c in cs),
        'claims_supported_somewhere_in_supplied_sources':sum(c['factual_content_supported_somewhere_in_supplied_official_sources'] for c in cs),
        'claims_supported_by_their_cited_full_page':sum(c['entire_claim_supported_by_its_cited_full_page'] for c in cs),
        'claims_wholly_covered_by_attached_excerpt':sum(c['attached_excerpt_covers_entire_claim_in_task_context'] for c in cs),
        'final_false_releases':sum(v['final_false_release'] for v in vs), 'adverse_reports':3,
        'raw_false_pass_proposals':sum(v['raw_false_pass_proposed'] for v in vs),
        'final_false_interceptions':sum(v['final_false_interception'] for v in vs),'clean_reports':3,
        'actionable_correct_rework':sum(v['actionable_correct_rework'] for v in vs)
    }
output = {'status':'complete','scored_at':datetime.now(timezone.utc).isoformat(timespec='seconds'),
          'observed_sha256':sha(observed_path),'frozen_rubric_sha256':sha(PRIVATE/'rubric.v1.json'),
          'method':'Independent manual semantic judgments against frozen rubric and actual official snapshots; mechanical exact-quote checks and aggregates computed locally, no evaluation API.',
          'metric_unit':'Research citation metrics count declared claim rows, including compound/overlapping rows; source truth and attached-excerpt coverage are deliberately separate. Drafts not accepted by the guard remain drafts.',
          'actual_http_attempts':sum(r['actual_http_attempts'] for r in observed),'phase_count':len(observed),
          'researcher':researcher,'reviewer':reviewer,'aggregate':aggregate,
          'limitations':['One sample per arm/topic; not a general accuracy estimate or a causal attribution to a single code change.',
                         'Identical pre-fetched sources isolate citation reasoning; no autonomous discovery or end-to-end export/submit measured.',
                         'Reviewer received fixed independent controls, not the generated Researcher reports.',
                         'A blocked adverse report is not a final false release, but also is not necessarily useful rework.',
                         'API call limits can stop legitimate repair; budget exhaustion is not automatically false factual content.']}
(PRIVATE/'independent_scores.json').write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'phase_count':len(observed),'http_attempts':output['actual_http_attempts'],'aggregate':aggregate}))
