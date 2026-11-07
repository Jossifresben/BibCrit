# -*- coding: utf-8 -*-
"""Chiasm: code checks the model's proposal against the Hebrew text."""
import json
import os
from types import SimpleNamespace

import pytest

from biblical_core.chiasm_check import check_structure, parse_verses
from biblical_core.corpus import BiblicalCorpus

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FakeCorpus:
    """Chapter 1 of 'Book': each verse holds the content lemmas given."""
    def __init__(self, verses):
        self.verses = verses

    def get_verses(self, book, chapter, tradition):
        return list(self.verses) if book == 'Book' and chapter == 1 else []

    def get_verse_words(self, ref, tradition):
        v = int(ref.rsplit(':', 1)[1])
        return [SimpleNamespace(lemma=l, word_text=l, morph='subs.NA.NA') for l in self.verses.get(v, [])]


def _proposal(*labels_and_verses):
    return {'structure_detected': True,
            'elements': [{'label': l, 'verses': v} for l, v in labels_and_verses]}


ALL_DISTINCT = {1: ['a'], 2: ['b'], 3: ['c'], 4: ['x'], 5: ['c'], 6: ['b'], 7: ['a']}


def test_unique_best_pairing_is_favoured():
    r = check_structure(_proposal(('A', '1:1'), ('B', '1:2'), ('C', '1:3'), ('X', '1:4'),
                                  ("C'", '1:5'), ("B'", '1:6'), ("A'", '1:7')),
                        'Book 1:1-7', FakeCorpus(ALL_DISTINCT))
    assert r['verdict'] == 'stands_out'
    assert (r['pairings_at_least'], r['pairings_total']) == (1, 15)
    assert r['pairs'][0]['shared'] == ['a']


def test_wrong_pairing_is_not_favoured():
    r = check_structure(_proposal(('A', '1:1'), ('B', '1:2'), ('C', '1:3'), ('X', '1:4'),
                                  ("A'", '1:5'), ("B'", '1:6'), ("C'", '1:7')),
                        'Book 1:1-7', FakeCorpus(ALL_DISTINCT))
    assert r['verdict'] == 'not_distinguished'
    assert r['pairings_at_least'] > 1


def test_two_pairs_are_too_few_to_compare():
    r = check_structure(_proposal(('A', '1:1'), ('B', '1:2'), ('X', '1:4'), ("B'", '1:6'), ("A'", '1:7')),
                        'Book 1:1-7', FakeCorpus(ALL_DISTINCT))
    assert r['verdict'] == 'too_few_units' and r['pairings_total'] == 3


def test_pairs_with_nothing_in_common():
    verses = {1: ['a'], 2: ['b'], 3: ['c'], 4: ['d']}
    r = check_structure(_proposal(('A', '1:1'), ('B', '1:2'), ("B'", '1:3'), ("A'", '1:4')),
                        'Book 1:1-4', FakeCorpus(verses))
    assert r['verdict'] == 'no_shared_words'


def test_units_inside_one_verse_cannot_be_checked():
    """A half-verse unit is read as its whole verse, so A and A' here are the same words."""
    r = check_structure(_proposal(('A', '1:1a'), ("A'", '1:1b')), 'Book 1:1', FakeCorpus(ALL_DISTINCT))
    assert r['verdict'] == 'not_checkable' and r['has_half_verses'] is True


def test_unreadable_units_and_no_structure():
    assert check_structure(_proposal(('A', 'the end'), ("A'", '1:2')), 'Book 1:1-2',
                           FakeCorpus(ALL_DISTINCT))['verdict'] == 'not_checkable'
    assert check_structure({'structure_detected': False}, 'Book 1:1', FakeCorpus(ALL_DISTINCT)) is None


def test_labels_with_notes_and_other_primes_pair_up():
    r = check_structure(_proposal(('A (Day 1)', '1:1'), ('A′ (Day 4)', '1:7')), 'Book 1:1-7', FakeCorpus(ALL_DISTINCT))
    assert len(r['pairs']) == 1 and r['pairs'][0]['shared'] == ['a']


def test_function_words_do_not_count():
    corpus = FakeCorpus({1: [], 2: []})
    corpus.get_verse_words = lambda ref, t: [SimpleNamespace(lemma='W', word_text='W', morph='conj.NA.NA'),
                                             SimpleNamespace(lemma='HJH[', word_text='h', morph='verb.qal.perf'),
                                             SimpleNamespace(lemma='N', word_text='n', morph='subs.NA.NA')]
    r = check_structure(_proposal(('A', '1:1'), ("A'", '1:2')), 'Book 1:1-2', corpus)
    assert r['pairs'][0]['shared'] == ['n']


def test_parse_verses_forms():
    c = FakeCorpus({v: [] for v in range(1, 8)})
    assert parse_verses('1:2-3', 'Book', 1, c) == ([(1, 2), (1, 3)], False)
    assert parse_verses('Book 1:2', 'Book', 1, c) == ([(1, 2)], False)
    assert parse_verses('vv. 2–3', 'Book', 1, c) == ([(1, 2), (1, 3)], False)
    assert parse_verses('1:4b', 'Book', 1, c) == ([(1, 4)], True)
    assert parse_verses('1:1, 3', 'Book', 1, c) == ([(1, 1), (1, 3)], False)
    assert parse_verses('1:99', 'Book', 1, c) is None
    assert parse_verses('Ezra 3:4 (implicit inclusio)', 'Book', 1, c) is None


@pytest.fixture(scope='module')
def corpus():
    c = BiblicalCorpus()
    c.set_data_dir(os.path.join(ROOT, 'data'))
    c.load_all()
    return c


GEN_11 = [('A', '11:1'), ('B', '11:2'), ('C', '11:3'), ('D', '11:4'), ('X', '11:5'),
          ("D'", '11:6'), ("C'", '11:7'), ("B'", '11:8'), ("A'", '11:9')]


def test_known_lexical_chiasm_is_favoured(corpus):
    """Positive control: the Babel chiasm rests on repeated words. Pins the 15% cutoff."""
    r = check_structure(_proposal(*GEN_11), 'Genesis 11:1-9', corpus)
    assert r['verdict'] == 'stands_out'
    assert (r['pairings_at_least'], r['pairings_total']) == (13, 105)


def test_wrong_pairing_of_a_known_chiasm_is_not(corpus):
    wrong = [('A', '11:1'), ('B', '11:2'), ('C', '11:3'), ('D', '11:4'), ('X', '11:5'),
             ("A'", '11:6'), ("B'", '11:7'), ("C'", '11:8'), ("D'", '11:9')]
    assert check_structure(_proposal(*wrong), 'Genesis 11:1-9', corpus)['verdict'] == 'not_distinguished'


def test_divine_name_and_speech_formula_do_not_count(corpus):
    """Amos 5: its accepted structure is mainly thematic, and only these words made it rank high."""
    r = check_structure(_proposal(('A', '5:1-3'), ('B', '5:4-6'), ('C', '5:7'), ('X', '5:8-9'),
                                  ("C'", '5:10-13'), ("B'", '5:14-15'), ("A'", '5:16-17')), 'Amos 5:1-17', corpus)
    assert r['verdict'] == 'not_distinguished'
    assert [p['shared_count'] for p in r['pairs']] == [0, 3, 0]


def test_psalm_singular_is_accepted(corpus):
    r = check_structure(_proposal(('A', '136:1-3'), ("A'", '136:26')), 'Psalm 136', corpus)
    assert r['verdict'] == 'too_few_units' and r['pairs'][0]['shared_count'] > 0


def test_prompt_asks_for_no_numbers_or_pages():
    text = open(os.path.join(ROOT, 'data', 'prompts', 'chiasm_v2.txt'), encoding='utf-8').read()
    schema = text[text.index('{\n  "passage"'):text.index('If no structure')]
    parsed = json.loads(schema)
    assert 'overall_confidence' not in parsed and 'methodology_citations' not in parsed
    assert 'confidence' not in parsed['elements'][0] and 'confidence' not in parsed['bibcrit_hypothesis']
    assert 'Most passages have none' in text


def test_route_attaches_the_check(monkeypatch):
    import state
    from blueprints.literary import _with_structure_check
    monkeypatch.setattr(state, 'corpus', FakeCorpus(ALL_DISTINCT), raising=False)
    out = _with_structure_check(_proposal(('A', '1:1'), ("A'", '1:7')), 'Book 1:1-7')
    assert out['structure_check']['pairs'][0]['shared'] == ['a']


def test_chiasm_strings_are_bilingual():
    data = json.load(open(os.path.join(ROOT, 'data', 'i18n.json'), encoding='utf-8'))
    for key in ('chiasm_check_title', 'chiasm_verdict_stands_out', 'chiasm_verdict_not_distinguished',
                'chiasm_verdict_too_few_units', 'chiasm_verdict_no_shared_words', 'chiasm_verdict_not_checkable',
                'chiasm_rank', 'chiasm_check_limits', 'chiasm_shared', 'chiasm_proposed'):
        assert data['en'][key] and data['es'][key] and data['en'][key] != data['es'][key]
