# -*- coding: utf-8 -*-
"""Code, not the model, labels each witness in the Ancient Witness Bridge."""
import os

import pytest

from biblical_core.claude_pipeline import _DSS_SYSTEM, PROMPT_VERSIONS
from biblical_core.witness_labels import apply_labels, derive_label

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _v(substantive, shared=()):
    return {'substantive': substantive, 'shared_with': list(shared)}


@pytest.mark.parametrize('divergences,label', [
    ([], 'sides_with_mt'),
    ([_v(False)], 'sides_with_mt'),
    ([_v(False, ['lxx'])], 'sides_with_mt'),
    ([_v(True)], 'independent'),
    ([_v(True, ['lxx'])], 'sides_with_lxx'),
    ([_v(True, ['SP ']), _v(True, ['lxx'])], 'sides_with_lxx+sp'),
    ([_v(True, ['vul', 'pesh', 'lxx'])], 'sides_with_lxx+pesh+vul'),
    ([_v(True, ['the Targum'])], 'independent'),
])
def test_label_follows_the_substantive_variants(divergences, label):
    assert derive_label({'verse_present': True, 'divergences': divergences}) == label


@pytest.mark.parametrize('witness', [
    {'present': True, 'analysis_missing': True, 'divergences': []},
    {'verse_present': True},
    {'verse_present': True, 'divergences': [{'shared_with': ['lxx']}]},
    {'verse_present': True, 'divergences': [{'substantive': 'yes'}]},
])
def test_missing_data_is_never_read_as_agreement_with_mt(witness):
    assert derive_label(witness) == 'unclear'


def test_translation_technique_does_not_count_toward_the_label():
    free = {'substantive': True, 'shared_with': ['lxx'], 'direction': 'translation_technique'}
    source = {'substantive': True, 'shared_with': ['lxx'], 'direction': 'vorlage_variant'}
    assert derive_label({'present': True, 'divergences': [free]}) == 'rendering_only'
    assert derive_label({'present': True, 'divergences': [free, source]}) == 'sides_with_lxx'
    out = apply_labels({'vul_witness': {'present': True, 'divergences': [free, source]}})['vul_witness']
    assert (out['substantive_count'], out['technique_count']) == (2, 1)


def test_absent_witness():
    assert derive_label({'verse_present': False, 'divergences': []}) == 'absent'
    assert derive_label({'present': False}) == 'absent'


def test_code_overrides_a_label_from_the_model_and_counts_variants():
    out = apply_labels({
        'dss_manuscripts': [
            {'verse_present': True, 'label': 'sides_with_mt', 'divergences': [_v(True, ['lxx']), _v(False)]},
            {'verse_present': True, 'divergences': []},
        ],
        'sp_witness': None,
        'vul_witness': {'present': True, 'divergences': [_v(True, ['lxx'])]},
    })
    first, second = out['dss_manuscripts']
    assert first['label'] == 'sides_with_lxx'
    assert (first['variant_count'], first['substantive_count']) == (2, 1)
    assert second['label'] == 'sides_with_mt'
    assert out['vul_witness']['label'] == 'sides_with_lxx'
    assert out['sp_witness'] is None


def test_prompt_asks_for_variants_not_a_verdict():
    assert PROMPT_VERSIONS['dss'] == 'v14'
    with open(os.path.join(ROOT, 'data', 'prompts', 'dss_v14.txt'), encoding='utf-8') as f:
        t = f.read()
    assert '"alignment"' not in t and 'key_readings' not in t
    assert '"shared_with"' in t and '"substantive"' in t
    assert 'one dss_manuscripts entry for each scroll' in t
    assert "Jerome's" not in t
    assert 'alignment' not in _DSS_SYSTEM
