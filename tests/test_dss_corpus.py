# -*- coding: utf-8 -*-
"""The scroll files hold the scrolls they are named for, and every book finds its files."""
import csv
import os

import pytest

from biblical_core.corpus import _LRU_CAP, BiblicalCorpus
from biblical_core.vorlage_check import dss_for_prompt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DSS_DIR = os.path.join(ROOT, 'data', 'corpora', 'dss')


def _corpus():
    c = BiblicalCorpus()
    c.set_data_dir(os.path.join(ROOT, 'data'))
    return c


def _text(words, ms):
    return ' '.join(w.word_text for w in words if w.manuscript == ms)


@pytest.mark.parametrize('filename,siglum,rows,first_ref', [
    ('1qisaa.csv', '1QIsaA', 22780, 'Isaiah 1:1'),
    ('1qisab.csv', '1QIsaB', 8181, 'Isaiah 7:20'),
])
def test_each_isaiah_file_holds_its_own_scroll(filename, siglum, rows, first_ref):
    with open(os.path.join(DSS_DIR, filename), encoding='utf-8') as f:
        data = list(csv.DictReader(f))
    assert len(data) == rows
    assert data[0]['reference'] == first_ref
    assert {r['manuscript'] for r in data} == {siglum}


def test_1qisaa_covers_the_whole_book():
    with open(os.path.join(DSS_DIR, '1qisaa.csv'), encoding='utf-8') as f:
        assert {int(r['chapter']) for r in csv.DictReader(f)} == set(range(1, 67))


@pytest.mark.parametrize('ref,siglum,present', [
    ('Isaiah 49:13', '1QIsaB', 'גבעות צעקה'),
    ('Isaiah 12:6', '1QIsaA', 'בת יושבת'),
    ('Isaiah 53:3', '1QIsaA', 'יודע'),
    ('Isaiah 53:3', '1QIsaB', 'ידע'),
])
def test_readings_belong_to_the_right_scroll(ref, siglum, present):
    assert present in _text(_corpus().get_verse_words(ref, 'DSS'), siglum)


def test_the_plus_at_49_13_is_not_in_1qisaa():
    assert 'גבעות' not in _text(_corpus().get_verse_words('Isaiah 49:13', 'DSS'), '1QIsaA')


def test_fragment_numbers_are_not_taken_for_chapters():
    # ETCBC tags some 1Q8 words chapter "4", meaning fragment 4, not Isaiah 4.
    assert {w.manuscript for w in _corpus().get_verse_words('Isaiah 4:1', 'DSS')} == {'1QIsaA'}


def test_verse_only_in_1qisaa():
    words = _corpus().get_verse_words('Isaiah 7:14', 'DSS')
    assert {w.manuscript for w in words} == {'1QIsaA'}


def test_scrolls_stay_apart_for_the_prompt():
    text = dss_for_prompt(_corpus().get_passage_words('Isaiah 53:11', 'DSS'))
    assert text.startswith('(1QIsaA) ') and '; (1QIsaB) ' in text
    assert text.count('(1QIsaA)') == 1 and text.count('(1QIsaB)') == 1


def test_passage_range_keeps_each_scroll_in_verse_order():
    words = _corpus().get_passage_words('Isaiah 53:10-11', 'DSS')
    for ms in ('1QIsaA', '1QIsaB'):
        refs = [w.reference for w in words if w.manuscript == ms]
        assert refs == sorted(refs) and {'Isaiah 53:10', 'Isaiah 53:11'} == set(refs)


def test_positions_restart_within_each_scroll():
    words = _corpus().get_verse_words('Isaiah 53:11', 'DSS')
    for ms in ('1QIsaA', '1QIsaB'):
        pos = [w.position for w in words if w.manuscript == ms]
        assert pos == list(range(1, len(pos) + 1))


def test_manuscript_list_names_both():
    assert _corpus().get_manuscripts('Isaiah', 'DSS') == ['1QIsaA', '1QIsaB']


def test_second_book_of_a_scroll_loads_without_the_first():
    # 4QSamA is one file for two books; its first row is 1 Samuel.
    assert _corpus().get_verse_words('2 Samuel 5:1', 'DSS')


def test_books_list_includes_every_book_in_a_file():
    assert {'1 Samuel', '2 Samuel', 'Isaiah'} <= set(_corpus().get_books('DSS'))


def test_eviction_does_not_leave_half_a_book():
    c = _corpus()
    assert {w.manuscript for w in c.get_verse_words('Isaiah 53:11', 'DSS')} == {'1QIsaA', '1QIsaB'}
    for book in ['Genesis', 'Exodus', 'Leviticus', 'Numbers', 'Deuteronomy', 'Joshua', 'Judges'][:_LRU_CAP + 1]:
        c.get_verse_words(f'{book} 1:1', 'MT')
    assert ('Isaiah 53:11', 'DSS') not in c._words
    assert {w.manuscript for w in c.get_verse_words('Isaiah 53:11', 'DSS')} == {'1QIsaA', '1QIsaB'}


def test_ordinary_books_still_load_by_name():
    c = _corpus()
    assert c.get_verse_words('Genesis 1:1', 'MT')
    assert c.get_verse_words('Song of Songs 1:1', 'MT')


def test_ingest_uses_exact_scroll_ids():
    import scripts.ingest_dss_witnesses as ingest
    by_file = {filename: (scroll, siglum) for scroll, filename, siglum in ingest.SCROLLS}
    assert by_file['1qisaa.csv'] == ('1Qisaa', '1QIsaA')
    assert by_file['1qisab.csv'] == ('1Q8', '1QIsaB')
