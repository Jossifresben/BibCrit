# tests/test_discovery_filter.py
"""Discovery shows only analyses made with each tool's current prompt and model."""
import json
import re
from pathlib import Path

from biblical_core.claude_pipeline import (
    ClaudePipeline, PROMPT_VERSIONS, TOOL_MODELS, DISCOVERY_SUSPENDED, _is_current,
)

ROOT = Path(__file__).resolve().parent.parent


def make_pipeline(tmp_path) -> ClaudePipeline:
    return ClaudePipeline(data_dir=str(tmp_path), api_key='', cap_usd=5.0)


def _divergence(conf=0.9):
    return {'divergences': [{
        'divergence_type': 'different_vorlage', 'mt_word': 'a', 'lxx_word': 'b',
        'analysis_plain': 'plain text', 'confidence': conf,
    }]}


# ── _is_current ────────────────────────────────────────────────────────────

def test_is_current_matches_registry():
    assert _is_current('divergence', PROMPT_VERSIONS['divergence'], TOOL_MODELS['divergence'])


def test_is_current_rejects_old_prompt():
    assert not _is_current('divergence', 'v1', TOOL_MODELS['divergence'])


def test_is_current_rejects_other_model():
    assert not _is_current('divergence', PROMPT_VERSIONS['divergence'], 'unknown')


def test_is_current_rejects_suspended_tools():
    for tool in DISCOVERY_SUSPENDED:
        assert not _is_current(tool, PROMPT_VERSIONS[tool], TOOL_MODELS[tool])


def test_is_current_rejects_unknown_tool():
    assert not _is_current('unknown', 'v1', 'unknown')


# ── Disk path ──────────────────────────────────────────────────────────────

def test_superseded_prompt_is_not_shown(tmp_path):
    p = make_pipeline(tmp_path)
    model = TOOL_MODELS['divergence']
    p.save_cache('Isaiah 7:14', 'divergence', PROMPT_VERSIONS['divergence'], model, _divergence())
    p.save_cache('Genesis 1:1', 'divergence', 'v1', model, _divergence())

    refs = {c['reference'] for c in p.get_all_analysis_cards(limit=99)}
    assert refs == {'Isaiah 7:14'}


def test_cards_carry_provenance(tmp_path):
    p = make_pipeline(tmp_path)
    p.save_cache('Isaiah 7:14', 'divergence', PROMPT_VERSIONS['divergence'],
                 TOOL_MODELS['divergence'], _divergence())

    card = p.get_all_analysis_cards(limit=99)[0]
    assert card['prompt_version'] == PROMPT_VERSIONS['divergence']
    assert card['model_version'] == TOOL_MODELS['divergence']


# ── Supabase path: Spanish overlay ─────────────────────────────────────────

class _FakeQuery:
    def __init__(self, rows):
        self._rows = rows

    def select(self, *_):     return self
    def in_(self, *_):        return self
    def execute(self):        return type('R', (), {'data': self._rows})()


class _FakeSupabase:
    def __init__(self, es_rows):
        self._es_rows = es_rows

    def table(self, _name):
        return _FakeQuery(self._es_rows)


def _row(ref, prompt_version, model):
    return {'reference': ref, 'tool': 'divergence', 'data': _divergence(),
            'prompt_version': prompt_version, 'model_version': model}


def test_spanish_translation_used_only_for_same_version(tmp_path):
    p = make_pipeline(tmp_path)
    pv, model = PROMPT_VERSIONS['divergence'], TOOL_MODELS['divergence']
    es_same = _divergence();  es_same['divergences'][0]['analysis_plain'] = 'texto actual'
    es_old  = _divergence();  es_old['divergences'][0]['analysis_plain']  = 'texto antiguo'
    p._supabase = _FakeSupabase([
        {'reference': 'Isaiah 7:14', 'tool': 'divergence', 'data': es_same,
         'prompt_version': pv, 'model_version': model},
        {'reference': 'Genesis 1:1', 'tool': 'divergence', 'data': es_old,
         'prompt_version': 'v1', 'model_version': model},
    ])
    rows = [_row('Isaiah 7:14', pv, model), _row('Genesis 1:1', pv, model)]

    cards = {c['reference']: c for c in p._cards_from_rows(rows, 0.6, 'es')}
    assert cards['Isaiah 7:14']['analysis_plain'] == 'texto actual'
    assert cards['Genesis 1:1']['analysis_plain'] == 'plain text'


# ── Registry is the only source of prompt versions ─────────────────────────

def test_pipeline_has_no_prompt_version_literals():
    src = (ROOT / 'biblical_core' / 'claude_pipeline.py').read_text()
    assert not re.search(r"prompt_version\s*=\s*'v\d+'", src)


def test_blueprints_have_no_prompt_version_literals():
    for path in (ROOT / 'blueprints').glob('*.py'):
        src = path.read_text()
        assert not re.search(r"_PROMPT\s*=\s*'v\d+'", src), path.name


def test_every_registered_prompt_file_exists():
    for tool, version in PROMPT_VERSIONS.items():
        assert (ROOT / 'data' / 'prompts' / f'{tool}_{version}.txt').exists(), (tool, version)


# ── Copy ───────────────────────────────────────────────────────────────────

def _i18n():
    return json.loads((ROOT / 'data' / 'i18n.json').read_text())


def test_discovery_keys_have_spanish():
    d = _i18n()
    en = {k for k in d['en'] if k.startswith('disc')}
    es = {k for k in d['es'] if k.startswith('disc')}
    assert en == es


def test_discovery_copy_makes_no_research_grade_claims():
    d = _i18n()
    banned = ['Research-Grade', 'Dissertation-Ready', 'citable', 'scholarly significance',
              'Nivel Académico', 'Lista para la Tesis', 'citables', 'relevancia académica']
    for lang in ('en', 'es'):
        for k, v in d[lang].items():
            if not k.startswith('disc') or k == 'disc_ai_notice':
                continue
            for word in banned:
                assert word not in v, (lang, k, word)
