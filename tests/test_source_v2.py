# tests/test_source_v2.py
"""Pentateuchal source and redaction analysis, prompt v2: three parallel models, no single verdict."""
import json
import re
from pathlib import Path

from biblical_core.claude_pipeline import PROMPT_VERSIONS, DISCOVERY_SUSPENDED, _SOURCE_SYSTEM
from biblical_core.ref_utils import is_pentateuch_reference
from blueprints.literary import _restore_source_labels

ROOT   = Path(__file__).resolve().parent.parent
PROMPT = ROOT / 'data' / 'prompts' / f"source_{PROMPT_VERSIONS['source']}.txt"
MODELS = ['documentary', 'supplementary', 'compositional']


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
    assert PROMPT_VERSIONS['source'] != 'v1'
    assert PROMPT.exists()


def test_schema_has_three_parallel_readings():
    assert [r['model'] for r in _schema()['readings']] == MODELS


def test_schema_has_no_single_framework_verdict():
    schema = _schema()
    for key in ('framework', 'source_units', 'framework_note', 'competing_positions'):
        assert key not in schema
    assert 'points_of_disagreement' in schema
    assert 'contested_criteria' in schema


def test_prompt_files_baden_as_neo_documentarian():
    text = PROMPT.read_text()
    assert 'Baden is neo-documentarian' in text
    assert 'Never present him as an exponent of the classical Wellhausen model' in text


def test_prompt_flags_contested_criteria():
    text = PROMPT.read_text()
    assert 'Whether E ever existed' in text
    assert 'Exod 3' in text and 'Exod 6' in text
    assert 'Do not invent page references' in text
    assert 'Do not rank the models' in text
    assert 'Put every qualification' in text


def test_system_prompt_is_not_single_framework():
    assert 'no consensus model' in _SOURCE_SYSTEM
    assert 'Wellhausen' not in _SOURCE_SYSTEM


def test_source_stays_off_discovery():
    assert 'source' in DISCOVERY_SUSPENDED


def test_pentateuch_check():
    for ref in ('Genesis 6:1-8', 'Exodus 19:1-20:21', 'leviticus 17', 'Deuteronomy 5'):
        assert is_pentateuch_reference(ref), ref
    for ref in ('Joshua 1', '1 Samuel 3', 'Isaiah 7:14', 'Mark 1:1', ''):
        assert not is_pentateuch_reference(ref), ref


def test_spanish_translation_keeps_machine_labels():
    en = {'readings': [{'model': m, 'units': [{'layer': 'non-P', 'status': 'debated'}]} for m in MODELS],
          'observations': [{'feature': 'doublet'}]}
    es = {'readings': [{'model': 'documental', 'units': [{'layer': 'no-P', 'status': 'debatida'}]}
                       for _ in MODELS],
          'observations': [{'feature': 'doblete'}]}
    out = _restore_source_labels(en, es)
    assert [r['model'] for r in out['readings']] == MODELS
    assert out['readings'][0]['units'][0] == {'layer': 'non-P', 'status': 'debated'}
    assert out['observations'][0]['feature'] == 'doublet'


def test_source_strings_have_spanish():
    d = json.loads((ROOT / 'data' / 'i18n.json').read_text())
    en = {k for k in d['en'] if k.startswith('source_') or k.startswith('tool_source_')}
    es = {k for k in d['es'] if k.startswith('source_') or k.startswith('tool_source_')}
    assert en == es


def test_copy_drops_single_framework_claims():
    d = json.loads((ROOT / 'data' / 'i18n.json').read_text())
    for lang in ('en', 'es'):
        for k, v in d[lang].items():
            if not (k.startswith('source_') or k.startswith('tool_source_')):
                continue
            assert 'J/E/D/P' not in v, (lang, k)
            assert 'No other digital tool' not in v and 'Ninguna otra herramienta' not in v, (lang, k)


def test_front_end_has_no_hard_coded_english_headings():
    js = (ROOT / 'static' / 'source.js').read_text()
    html = (ROOT / 'templates' / 'source.html').read_text()
    for heading in ('Source Attribution', 'Scholarly Positions', '% confidence', 'Divine name:'):
        assert heading not in js, heading
    assert not re.search(r'Documentary Hypothesis methodology|J/E/D/P', html)
