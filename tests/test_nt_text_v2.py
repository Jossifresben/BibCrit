# tests/test_nt_text_v2.py
"""NT Textual Tradition Analyzer, prompt v2: no Caesarean text-type, no UBS letter ratings."""
import json
import re
from pathlib import Path

from biblical_core.claude_pipeline import (
    PROMPT_VERSIONS, DISCOVERY_SUSPENDED, _NT_TEXT_SYSTEM, _detect_tool, _extract_cards,
)

ROOT   = Path(__file__).resolve().parent.parent
PROMPT = ROOT / 'data' / 'prompts' / f"nt_text_{PROMPT_VERSIONS['nt_text']}.txt"


def _schema() -> dict:
    """The JSON skeleton the prompt asks the model to return."""
    text = PROMPT.read_text()
    start = text.index('Return JSON')
    body  = text[text.index('{', start):]
    depth = 0
    for i, ch in enumerate(body):
        depth += ch == '{'
        depth -= ch == '}'
        if depth == 0:
            return json.loads(body[:i + 1].replace('0.00', '0.0'))
    raise AssertionError('unterminated schema')


def test_registry_points_past_v1():
    assert PROMPT_VERSIONS['nt_text'] != 'v1'
    assert PROMPT.exists()


def test_schema_has_no_caesarean_group():
    groups = _schema()['witness_groups']
    assert set(groups) == {'alexandrian', 'western', 'byzantine'}


def test_schema_has_no_metzger_rating():
    schema = _schema()
    assert 'metzger_rating' not in schema
    assert 'manuscript_families' not in schema
    assert set(_schema()['text_stability']) == {'level', 'basis'}


def test_prompt_forbids_committee_ratings_and_names_hurtado():
    text = PROMPT.read_text()
    assert 'Never quote or invent a UBS/NA committee letter rating' in text
    assert 'Hurtado' in text
    assert 'late medieval' not in text.replace('Do not call it "late medieval"', '')


def test_prompt_forbids_rebundling_and_reconstructed_text():
    text = PROMPT.read_text()
    assert 'Never combine 038, f1 and f13' in text
    assert 'do not reconstruct the SBLGNT wording from memory' in text


def test_system_prompt_drops_caesarean_family():
    assert 'Caesarean' not in _NT_TEXT_SYSTEM
    assert 'Coherence-Based Genealogical Method' in _NT_TEXT_SYSTEM


def test_nt_text_back_on_discovery():
    assert 'nt_text' not in DISCOVERY_SUSPENDED


def test_v2_output_detected_as_nt_text():
    assert _detect_tool({'witness_groups': {}, 'text_stability': {}}) == 'nt_text'


def test_card_headline_never_mentions_metzger():
    data = {'witness_groups': {}, 'variant_register': [],
            'assessment': {'title': 'Stable text', 'plain': 'Plain summary.', 'confidence': 0.9}}
    cards = _extract_cards('John 1:1', data, 0.6, tool='nt_text')
    assert cards and 'Metzger' not in cards[0]['headline']


def test_front_end_has_no_caesarean_or_metzger():
    js = (ROOT / 'static' / 'nt_text.js').read_text()
    html = (ROOT / 'templates' / 'nt_text.html').read_text()
    for src in (js, html):
        assert not re.search(r'caesarean|metzger', src, re.I)


def test_nt_strings_have_spanish():
    d = json.loads((ROOT / 'data' / 'i18n.json').read_text())
    en = {k for k in d['en'] if k.startswith('nt_')}
    es = {k for k in d['es'] if k.startswith('nt_')}
    assert en == es


def test_user_facing_copy_drops_old_claims():
    d = json.loads((ROOT / 'data' / 'i18n.json').read_text())
    for lang in ('en', 'es'):
        for k, v in d[lang].items():
            if 'nt_text' not in k and not k.startswith('nt_'):
                continue
            assert 'Metzger' not in v, (lang, k)
            if k != 'nt_text_method_note':
                assert not re.search(r'Caesarean|Cesarense|cesarense', v), (lang, k)
