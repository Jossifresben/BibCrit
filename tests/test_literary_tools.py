import pytest
from biblical_core.claude_pipeline import (
    PROMPT_VERSIONS, CHIASM_MODEL, SOURCE_MODEL,
    _CHIASM_SYSTEM, _SOURCE_SYSTEM,
)

def test_chiasm_constants_are_importable():
    assert isinstance(CHIASM_MODEL, str) and CHIASM_MODEL
    assert isinstance(_CHIASM_SYSTEM, str) and 'chiasm' in _CHIASM_SYSTEM.lower()

def test_source_constants_are_importable():
    assert isinstance(SOURCE_MODEL, str) and SOURCE_MODEL
    assert isinstance(_SOURCE_SYSTEM, str) and 'pentateuch' in _SOURCE_SYSTEM.lower()


from biblical_core.claude_pipeline import ClaudePipeline, CHIASM_MODEL


def make_pipeline(tmp_path) -> ClaudePipeline:
    return ClaudePipeline(data_dir=str(tmp_path), api_key='', cap_usd=5.0)


def test_analyze_chiasm_no_client_returns_error(tmp_path):
    p = make_pipeline(tmp_path)
    result = p.analyze_chiasm('Amos 5:1-17')
    assert 'error' in result
    assert result['elements'] == []


def test_analyze_chiasm_cache_roundtrip(tmp_path):
    p = make_pipeline(tmp_path)
    fake = {
        'passage': 'Amos 5:1-17',
        'structure_detected': True,
        'structure_type': 'concentric',
        'elements': [{'label': 'A', 'verses': '5:1-3', 'summary': 'Lament',
                      'text_excerpt': 'Fallen, no more', 'confidence': 0.88}],
        'pivot': {'label': 'X', 'verses': '5:8-9', 'summary': 'Doxology',
                  'theological_weight': "God's sovereignty grounds the ethics."},
        'correspondences': [],
        'overall_confidence': 0.85,
        'methodology_citations': 'Dorsey 1999 ch.11',
        'theological_significance': 'Test significance.',
        'scholarly_citations': 'Dorsey, Wolff.',
        'bibcrit_hypothesis': {'title': 'Doxology as pivot', 'reasoning': 'test', 'confidence': 0.82},
        'discovery_ready': True,
    }
    p.save_cache('Amos 5:1-17', 'chiasm', 'v1', CHIASM_MODEL, fake)
    cached = p.get_cached('Amos 5:1-17', 'chiasm', 'v1', CHIASM_MODEL)
    assert cached is not None
    assert cached['structure_type'] == 'concentric'
    assert cached['elements'][0]['label'] == 'A'


def test_analyze_chiasm_budget_cap_returns_error(tmp_path):
    p = ClaudePipeline(data_dir=str(tmp_path), api_key='fake-key', cap_usd=0.0)
    result = p.analyze_chiasm('Genesis 1:1-2:3')
    assert 'error' in result
    assert 'budget' in result['error'].lower() or 'cap' in result['error'].lower()
    assert result['elements'] == []


def test_analyze_source_no_client_returns_error(tmp_path):
    p = make_pipeline(tmp_path)
    result = p.analyze_source('Genesis 1:1-2:3')
    assert 'error' in result
    assert result['readings'] == []


def test_analyze_source_cache_roundtrip(tmp_path):
    p = make_pipeline(tmp_path)
    pv = PROMPT_VERSIONS['source']
    fake = {
        'passage': 'Genesis 1:1-2:3',
        'scope_note': 'Covers the first creation account.',
        'observations': [{'verses': '1:1-2:3', 'feature': 'divine_name',
                          'description': 'Elohim throughout.'}],
        'readings': [
            {'model': 'documentary', 'representatives': 'Friedman 2003',
             'units': [{'verses': '1:1-2:3', 'layer': 'P', 'status': 'standard', 'basis': 'test'}],
             'summary': 'P.'},
            {'model': 'supplementary', 'representatives': 'Van Seters', 'units': [], 'summary': 'P.'},
            {'model': 'compositional', 'representatives': 'Blum', 'units': [], 'summary': 'P.'},
        ],
        'points_of_disagreement': [],
        'contested_criteria': None,
        'synthesis': 'All three models assign the first account to P.',
        'bibcrit_hypothesis': {'title': 'P creation account in Genesis 1', 'reasoning': 'test', 'confidence': 0.9},
    }
    p.save_cache('Genesis 1:1-2:3', 'source', pv, SOURCE_MODEL, fake)
    cached = p.get_cached('Genesis 1:1-2:3', 'source', pv, SOURCE_MODEL)
    assert cached is not None
    assert [r['model'] for r in cached['readings']] == ['documentary', 'supplementary', 'compositional']
    assert cached['readings'][0]['units'][0]['layer'] == 'P'


def test_analyze_source_budget_cap_returns_error(tmp_path):
    p = ClaudePipeline(data_dir=str(tmp_path), api_key='fake-key', cap_usd=0.0)
    result = p.analyze_source('Exodus 19')
    assert 'error' in result
    assert result['readings'] == []
