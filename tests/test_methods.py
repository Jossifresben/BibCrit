# -*- coding: utf-8 -*-
"""Phase 6: self-reported labels, provenance and the /methods page."""
import json
import os

import pytest

from biblical_core.claude_pipeline import PROMPT_VERSIONS, ClaudePipeline
from biblical_core.methods_table import CORPORA, HYBRID, MODEL, TOOLS, rows_for

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _i18n():
    return json.load(open(os.path.join(ROOT, 'data', 'i18n.json'), encoding='utf-8'))


def test_every_prompted_tool_has_a_row():
    assert {t['key'] for t in TOOLS} == set(PROMPT_VERSIONS)


def test_rows_are_bilingual_and_read_versions_from_the_pipeline():
    for lang in ('en', 'es'):
        rows = rows_for(lang)
        assert len(rows) == len(PROMPT_VERSIONS)
        for r in rows:
            assert r['code'] and r['text'] and r['model'] and r['tier'] in (HYBRID, MODEL)
    numerical = next(r for r in rows_for('en') if r['path'] == 'numerical')
    assert numerical['prompt'] == f"numerical {PROMPT_VERSIONS['numerical']}"
    for t in TOOLS:
        assert t['code']['en'] != t['code']['es']


def test_tool_names_exist_in_both_languages():
    data = _i18n()
    for t in TOOLS:
        assert data['en'][t['i18n']] and data['es'][t['i18n']]


def test_page_strings_are_bilingual():
    src = open(os.path.join(ROOT, 'templates', 'methods.html'), encoding='utf-8').read()
    keys = {k for k in __import__('re').findall(r"_t\('([a-z_]+)'\)", src)}
    keys |= {f'methods_tier_{t}' for t in (HYBRID, MODEL)} | {f'methods_status_{s}' for s in ('revised', 'partly', 'not_yet')}
    keys |= {'prov_self_reported', 'prov_model', 'prov_prompt', 'prov_date', 'prov_how', 'prov_translated', 'prov_confidence_note', 'nav_methods'}
    data = _i18n()
    for k in keys:
        assert data['en'][k] and data['es'][k], k


@pytest.mark.parametrize('lang', ['en', 'es'])
def test_methods_page_renders(lang):
    from app import app
    resp = app.test_client().get(f'/methods?lang={lang}')
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200 and 'methods-tier-model' in html and 'methods-tier-hybrid' in html
    for t in TOOLS:
        assert f'id="{t["path"]}"' in html
    for name, _, _ in CORPORA:
        assert f'<strong>{name}</strong>' in html


def test_row_paths_are_real_pages_and_in_the_sitemap():
    from app import app
    client = app.test_client()
    for t in TOOLS:
        assert client.get('/' + t['path']).status_code == 200, t['path']
    assert '/methods' in client.get('/sitemap.xml').get_data(as_text=True)


def test_every_page_loads_the_provenance_script_before_tool_scripts():
    src = open(os.path.join(ROOT, 'templates', 'base.html'), encoding='utf-8').read()
    assert src.index('provenance.js') < src.index('{% block scripts %}')
    assert 'id="provenance-footer"' in src


def test_translation_keeps_provenance(tmp_path, monkeypatch):
    """They are stripped before translating, and the footer needs them back."""
    p = ClaudePipeline(data_dir=str(tmp_path), api_key='fake', cap_usd=5.0)

    class Reply:
        content = [type('C', (), {'text': '{"title": "Título"}'})]
        usage = type('U', (), {'input_tokens': 1, 'output_tokens': 1})

    monkeypatch.setattr(p._client.messages, 'create', lambda **kw: Reply)
    out = p.translate_to_spanish({'title': 'Title', 'model_version': 'm', 'prompt_version': 'v2',
                                  'cached_at': '2026-11-04T00:00:00'}, 'chiasm')
    assert out == {'title': 'Título', 'model_version': 'm', 'prompt_version': 'v2', 'cached_at': '2026-11-04T00:00:00'}


def test_guide_no_longer_claims_calibration():
    for name in ('guide.html', 'guide_es.html'):
        src = open(os.path.join(ROOT, 'templates', name), encoding='utf-8').read()
        assert 'consensus density' not in src and 'how well-attested' not in src


def test_theological_does_not_rank_by_confidence():
    src = open(os.path.join(ROOT, 'static', 'theological.js'), encoding='utf-8').read()
    assert 'b.confidence' not in src
