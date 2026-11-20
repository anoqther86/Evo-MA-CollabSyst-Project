"""Pre-call protocol amendment: replace partial excerpts with complete page text."""
from datetime import datetime, timezone
import json
import re
from prepare_public_cases import PUBLIC, PRIVATE, Text, digest

original = PUBLIC / 'cases.json'
packet = json.loads(original.read_text(encoding='utf-8'))
counts = []
for case in packet['cases']:
    for source in case['sources']:
        raw_path = PUBLIC / source['raw_snapshot_path']
        raw = raw_path.read_bytes()
        assert digest(raw) == source['raw_sha256']
        parser = Text()
        parser.feed(raw.decode('utf-8'))
        full = re.sub(r'\s+', ' ', ' '.join(parser.parts)).strip()
        # No claim, criterion, report or source fact is changed; extraction now
        # retains all parsed page text, including navigation/footer text.
        old = source['text']
        assert old in full, source['source_id']
        source['text'] = full
        source['partial'] = False
        source['source_origin'] = 'live_official_page_fulltext_snapshot'
        source['extraction_scope'] = 'Complete HTMLParser text from the downloaded page; only script/style text excluded, whitespace normalized. Includes navigation and footer. No content-length truncation.'
        source['full_text_sha256'] = digest(full.encode())
        source.pop('excerpt_sha256')
        counts.append({'source_id':source['source_id'], 'full_text_chars':len(full),
                       'full_text_bytes':len(full.encode()), 'excerpt_characters_in_original':len(old),
                       'full_text_sha256':source['full_text_sha256']})
packet['source_scope'] = 'Frozen actual complete official-page parsed text, identically supplied to both versions. This tests citation reasoning, not autonomous discovery.'
output = PUBLIC / 'cases.full.json'
output.write_text(json.dumps(packet, ensure_ascii=False, indent=2)+'\n',encoding='utf-8')
amendment = {
    'amended_before_first_provider_call':True,
    'confirmed_no_provider_calls_by_parent':True,
    'reason':'Reviewer requires complete source text to establish a full pass. Partial excerpts would confound clean controls with a known provenance guard.',
    'change':'Replace each literal excerpt with complete parsed text of the exact same already downloaded page; correct partial flag only because full text is now genuinely retained.',
    'unchanged':'Topics, neutral public goals/criteria, clean/adverse report bytes, model allocation, private expected propositions and scoring rules.',
    'original_cases_sha256':digest(original.read_bytes()),
    'full_cases_sha256':digest(output.read_bytes()),
    'rubric_sha256':digest((PRIVATE/'rubric.v1.json').read_bytes()),
    'frozen_at':datetime.now(timezone.utc).isoformat(timespec='seconds'),
    'sources':counts,
    'model_view_limit':'If the model context projects long source text, preserve full actual receipts for guards and record the model-visible projection honestly.'
}
(PRIVATE/'source_packaging_amendment.json').write_text(json.dumps(amendment,indent=2)+'\n',encoding='utf-8')
print(json.dumps(amendment))
