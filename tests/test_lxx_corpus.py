# -*- coding: utf-8 -*-
"""The LXX ingest and lettered verses.

A reference the old parser rejected was dropped, so the previous verse absorbed its
words: Bel landed in Ezekiel 48:35, Susanna in Daniel 12:13, Obadiah in Jonah 4:11.
"""
import csv
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))

from ingest_lxx_rahlfs import parse_verse_ref  # noqa: E402
from biblical_core.corpus import BiblicalCorpus  # noqa: E402


# ── Parser ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('raw,book,ch,label,ref', [
    ('「Gen 1:1」', 'Genesis', 1, '1', 'Genesis 1:1'),
    ('1/3Kgs 12:24a', '1 Kings', 12, '24a', '1 Kings 12:24a'),
    ('Esth 4:17k', 'Esther', 4, '17k', 'Esther 4:17k'),
    ('Obad 1', 'Obadiah', 1, '1', 'Obadiah 1:1'),
    ('Obad 21', 'Obadiah', 1, '21', 'Obadiah 1:21'),
    ('2Esdr 10:44', 'Ezra', 10, '44', 'Ezra 10:44'),
    ('2Esdr 11:1', 'Nehemiah', 1, '1', 'Nehemiah 1:1'),
    ('2Esdr 23:31', 'Nehemiah', 13, '31', 'Nehemiah 13:31'),
    ('Jer 7:27/28', 'Jeremiah', 7, '27', 'Jeremiah 7:27'),
    ('Lam', 'Lamentations', 1, '0', 'Lamentations 1:0'),
    ('Ps 144:13a', 'Psalms', 145, '13a', 'Psalms 145:13a'),
    ('Ps 9:22', 'Psalms', 10, '1', 'Psalms 10:1'),
    ('JoshB 9:2a', 'Joshua', 9, '2a', 'Joshua 9:2a'),   # B is Rahlfs's main Joshua
    ('JudgA 5:1', 'Judges', 5, '1', 'Judges 5:1'),
])
def test_parser_keeps_every_form(raw, book, ch, label, ref):
    parsed = parse_verse_ref(raw)
    assert (parsed[0], parsed[2], parsed[3], parsed[4]) == (book, ch, label, ref)


@pytest.mark.parametrize('raw', ['Bel', 'Bel 2', 'BelTh 1', 'Sus 7/8', 'SusTh 64', 'Od', 'PsSol',
                                 'EpJer', 'EpJer 1', 'Dan 4:17a', 'Sir Prolog:1', 'TobS 9:3-4', 'JoshA 15:21',
                                 'JudgB 5:1'])
def test_excluded_books_end_their_range_instead_of_vanishing(raw):
    """A skipped book must still mark a boundary, or the verse before it absorbs its words."""
    parsed = parse_verse_ref(raw)
    assert parsed is not None and parsed[0] is None


@pytest.mark.parametrize('raw', ['Gen', 'Gen 1', 'Gen Prolog:1', 'Isa 7:14-15', 'Unknown 1:1'])
def test_unrecognised_reference_fails_loudly(raw):
    with pytest.raises(ValueError):
        parse_verse_ref(raw)


# ── Corpus: lettered verses ───────────────────────────────────────────────

FIELDS = ['book_order', 'book', 'chapter', 'verse', 'reference', 'position', 'word_text',
          'lemma', 'morph', 'strong', 'manuscript', 'tradition']


@pytest.fixture
def small(tmp_path):
    folder = tmp_path / 'corpora' / 'lxx_stepbible'
    folder.mkdir(parents=True)
    with open(folder / 'kings.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for label, word in (('23', 'c'), ('24', 'd'), ('24a', 'e'), ('24b', 'f'), ('25', 'g')):
            w.writerow({'book_order': 1, 'book': 'Kings', 'chapter': 12, 'verse': label,
                        'reference': f'Kings 12:{label}', 'position': 1, 'word_text': word,
                        'lemma': word, 'morph': '', 'strong': '', 'manuscript': 'R', 'tradition': 'LXX'})
    c = BiblicalCorpus()
    c.set_data_dir(str(tmp_path))
    return c


def _text(words):
    return ''.join(w.word_text for w in words)


def test_base_verse_excludes_its_lettered_verses(small):
    assert _text(small.get_passage_words('Kings 12:24', 'LXX')) == 'd'
    assert _text(small.get_passage_words('Kings 12:24a', 'LXX')) == 'e'


def test_get_verses_stays_whole_numbers(small):
    assert small.get_verses('Kings', 12, 'LXX') == [23, 24, 25]


def test_labels_include_lettered_in_order(small):
    assert small.get_verse_labels('Kings', 12, 'LXX') == [23, 24, '24a', '24b', 25]


def test_chapter_includes_lettered_verses(small):
    assert _text(small.get_passage_words('Kings 12', 'LXX')) == 'cdefg'


def test_ranges(small):
    assert _text(small.get_passage_words('Kings 12:23-25', 'LXX')) == 'cdefg'
    assert _text(small.get_passage_words('Kings 12:23-24', 'LXX')) == 'cd'
    assert _text(small.get_passage_words('Kings 12:24-24b', 'LXX')) == 'def'
    assert _text(small.get_passage_words('Kings 12:24a-25', 'LXX')) == 'efg'


# ── The real corpus ───────────────────────────────────────────────────────

@pytest.fixture(scope='module')
def corpus():
    c = BiblicalCorpus()
    c.set_data_dir(os.path.join(ROOT, 'data'))
    return c


@pytest.mark.parametrize('ref,limit', [('Ezekiel 48:35', 30), ('Daniel 12:13', 30), ('Jonah 4:11', 40),
                                       ('1 Kings 12:24', 60), ('Esther 4:17', 30), ('Esther 8:12', 30),
                                       ('1 Kings 2:35', 40), ('Nehemiah 13:31', 40)])
def test_known_bad_verses_are_their_own_size(corpus, ref, limit):
    assert 0 < len(corpus.get_passage_words(ref, 'LXX')) <= limit


def test_no_verse_is_far_larger_than_the_hebrew(corpus):
    """Catches the whole class of fault. A real Greek plus can run long, so the bar is high."""
    worst = []
    for book in corpus.get_books('LXX'):
        for chapter in corpus.get_chapters(book, 'LXX'):
            for label in corpus.get_verse_labels(book, chapter, 'LXX'):
                n = len(corpus.get_verse_words(f'{book} {chapter}:{label}', 'LXX'))
                if n > 130:
                    worst.append((n, f'{book} {chapter}:{label}'))
    assert not worst, sorted(worst, reverse=True)[:10]


def test_excluded_text_is_gone(corpus):
    """Daniel in the lions' den with Bel (Ezekiel) and Susanna's name (Daniel) must not appear."""
    assert 'Σουσαννα' not in _text(corpus.get_passage_words('Daniel 12', 'LXX'))
    assert 'Βηλ' not in _text(corpus.get_passage_words('Ezekiel 48', 'LXX'))


def test_every_mt_book_has_lxx_under_the_same_name(corpus):
    assert set(corpus.get_books('MT')) == set(corpus.get_books('LXX'))


def test_obadiah_and_nehemiah_are_restored(corpus):
    assert corpus.get_passage_words('Obadiah 1:1', 'LXX')
    assert 'Νεεμια' in _text(corpus.get_passage_words('Nehemiah 1:1', 'LXX'))
    assert corpus.get_chapters('Ezra', 'LXX') == list(range(1, 11))
    assert corpus.get_chapters('Nehemiah', 'LXX') == list(range(1, 14))


def test_song_of_songs_pairs(corpus):
    assert corpus.get_passage_words('Song of Songs 1:1', 'MT')
    assert corpus.get_passage_words('Song of Songs 1:1', 'LXX')


def test_esther_addition_a_is_in_esther(corpus):
    assert corpus.get_passage_words('Esther 1:1a', 'LXX')
    assert 'Αρταξερξ' not in _text(corpus.get_passage_words('Nehemiah 13:31', 'LXX'))


def test_additions_are_reachable_by_label(corpus):
    assert '24a' in corpus.get_verse_labels('1 Kings', 12, 'LXX')
    assert corpus.get_passage_words('1 Kings 12:24a', 'LXX')
    assert corpus.get_passage_words('Lamentations 1:0', 'LXX')
