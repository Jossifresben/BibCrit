# -*- coding: utf-8 -*-
"""Tier 3: code that replaces the model's say, and errors the prompts must not repeat."""
import json
import os
from types import SimpleNamespace

import pytest

from biblical_core.claude_pipeline import PROMPT_VERSIONS, ClaudePipeline
from biblical_core.nt_ot_texts import attach_forms, context_for_prompt
from biblical_core.uncial_coverage import CHECK, EXTANT, LOST, apply_coverage, coverage_for

B, S, A = 'B (Vaticanus)', 'Aleph (Sinaiticus)', 'A (Alexandrinus)'
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _prompt(tool):
    with open(os.path.join(ROOT, 'data', 'prompts', f'{tool}_{PROMPT_VERSIONS[tool]}.txt'), encoding='utf-8') as f:
        return f.read()


@pytest.mark.parametrize('ref,siglum,state', [
    ('Genesis 1:1', B, LOST),
    ('Genesis 30:1', B, LOST),
    ('Genesis 46:27', B, LOST),
    ('Genesis 46:28', B, CHECK),
    ('Genesis 46:29', B, EXTANT),
    ('Genesis 47:1', B, EXTANT),
    ('Exodus 3:14', B, EXTANT),
    ('Psalm 110:1', B, LOST),
    ('Psalms 110:1', B, LOST),
    ('Psalm 106:26', B, EXTANT),
    ('Psalm 22:17', B, EXTANT),
    ('Psalm 60:1', A, LOST),
    ('Psalm 22:17', A, EXTANT),
    ('1 Samuel 13:1', A, LOST),
    ('1 Samuel 12:1', A, EXTANT),
    ('Genesis 14:15', A, CHECK),
    ('Isaiah 7:14', A, EXTANT),
    ('Genesis 1', B, LOST),
    ('Genesis 46', B, CHECK),
    ('Exodus 3:14', S, LOST),
    ('Judges 5:1', S, LOST),
    ('Isaiah 7:14', S, EXTANT),
    ('Genesis 24:1', S, CHECK),
    ('Tobit 1:1', S, CHECK),
])
def test_coverage(ref, siglum, state):
    assert coverage_for(ref)[siglum] == state


def test_code_overrides_the_model_on_survival():
    result = {
        'witnesses': [{'siglum': 'Aleph (Sinaiticus)', 'extant': True, 'character': 'x'}],
        'divergences': [{'readings': [
            {'witnesses': ['Aleph', 'A'], 'lexeme': 'x'},
            {'witnesses': 'B', 'lexeme': 'y'},
        ]}],
    }
    out = apply_coverage(result, 'Exodus 3:14')
    by = {w['siglum']: w for w in out['witnesses']}
    assert by[S]['extant'] is False and by[S]['coverage'] == LOST
    assert by[S]['character'] == 'x'
    assert by[B]['extant'] is True and by[A]['extant'] is True
    assert out['divergences'][0]['readings'][0]['lost_witnesses'] == [S]
    assert out['divergences'][0]['readings'][1]['lost_witnesses'] == []


def test_a_does_not_match_inside_aleph():
    out = apply_coverage({'divergences': [{'readings': [{'witnesses': ['Aleph']}]}]}, 'Psalm 60:1')
    assert out['divergences'][0]['readings'][0]['lost_witnesses'] == []


class _Corpus:
    def get_passage_words(self, ref, tradition):
        if ref == 'Isaiah 40:3' and tradition == 'MT':
            return [SimpleNamespace(word_text=t) for t in ('ב', 'מדבר', 'פנו')]
        if ref == 'Isaiah 40:3' and tradition == 'LXX':
            return [SimpleNamespace(word_text=t) for t in ('φωνὴ', 'βοῶντος')]
        return []


def test_forms_come_from_the_corpus_not_the_model():
    result = {'allusions': [
        {'ot_reference': 'Isaiah 40:3', 'ot_mt_form': 'invented', 'ot_lxx_form': 'invented'},
        {'ot_reference': 'Hesitations 9:9', 'ot_mt_form': 'invented'},
    ]}
    a, b = attach_forms(result, _Corpus())['allusions']
    assert a['ot_mt_text'] == 'במדבר פנו'
    assert a['ot_lxx_text'] == 'φωνὴ βοῶντος'
    assert 'ot_mt_form' not in a and 'ot_lxx_form' not in a
    assert b['ot_mt_text'] == '' and 'ot_mt_form' not in b


def test_context_says_when_a_passage_is_missing():
    text = context_for_prompt(_Corpus(), ['Isaiah 40:3; Hesitations 9:9'])
    assert 'במדבר פנו' in text and 'Hesitations 9:9\n  MT: (not in corpus)' in text
    assert context_for_prompt(_Corpus(), []) == '(none identified)'


def test_dss_and_theological_drop_the_vulgate_errors():
    for tool in ('dss', 'theological'):
        t = _prompt(tool)
        assert 'foderunt' not in t and 'virgo' not in t and 'hebraica veritas' not in t
        assert 'Gallican' in t and '1592' in t


@pytest.mark.parametrize('tool', ['divergence', 'theological', 'targum', 'stl', 'nt_ot'])
def test_no_page_references_requested(tool):
    t = _prompt(tool)
    assert 'p.N' not in t and 'p. 00' not in t and 'never give page numbers' in t.lower()


@pytest.mark.parametrize('tool', ['targum', 'stl', 'nt_text'])
def test_model_writes_no_citations(tool):
    assert '"bibtex"' not in _prompt(tool)


def test_specific_corrections():
    assert 'hypostasis' not in _prompt('targum')
    assert 'Arguing with Scripture' not in _prompt('nt_ot')
    assert 'history of interpretation' in _prompt('stl')
    assert '70 CE)' not in _prompt('stl').split('\n')[0].split('4 Ezra')[0]
    assert 'no_clear_motive' in _prompt('theological')
    assert '{{DSS_TEXT}}' in _prompt('divergence')
    assert '{{COVERAGE}}' in _prompt('lxx_ms_variants')
    for slot in ('{{MT_TEXT}}', '{{LXX_TEXT}}', '{{TARG_TEXT}}', '{{PESH_TEXT}}', '{{SP_TEXT}}'):
        assert slot in _prompt('theological')


def test_targum_without_text_makes_no_model_call(monkeypatch):
    import state
    from app import app
    from biblical_core.corpus import BiblicalCorpus

    # Class-level, because the app's loader thread may replace state.corpus.
    monkeypatch.setattr(BiblicalCorpus, 'get_passage_words', lambda self, ref, t: [])
    monkeypatch.setattr(state, 'corpus', BiblicalCorpus())
    calls = []
    monkeypatch.setattr(ClaudePipeline, 'stream_targum', lambda self, *a, **k: calls.append(a) or iter(()))
    monkeypatch.setattr(state, 'pipeline', state.pipeline or ClaudePipeline(data_dir='data', api_key='', cap_usd=0))
    app.config['TESTING'] = True
    body = app.test_client().get('/api/targum/stream?ref=Genesis+1:1').get_data(as_text=True)
    done = [json.loads(l[6:]) for l in body.splitlines() if l.startswith('data: ') and '"done"' in l]
    assert done and done[0]['data']['no_corpus_text'] is True
    assert not calls


@pytest.mark.parametrize('ref,word', [
    ('Psalm 22:17', 'Foderunt'), ('Psalm 23:1', 'regit'), ('Psalm 51:3', 'Miserere'),
    ('Psalm 10:1', 'Ut'), ('Psalm 115:1', 'Non'), ('Psalm 147:12', 'Lauda'),
])
def test_vulgate_psalms_use_hebrew_numbering(ref, word):
    from biblical_core.corpus import BiblicalCorpus
    c = BiblicalCorpus()
    c.set_data_dir(os.path.join(ROOT, 'data'))
    c.load_all()
    assert word in [w.word_text.strip('.,:;') for w in c.get_passage_words(ref, 'VUL')]
