# tests/test_computed_numbers.py
"""Numerical v4 and Scribal v2: code computes every number; the model only discusses them."""
import json
import os
from pathlib import Path

import pytest

from biblical_core.claude_pipeline import PROMPT_VERSIONS
from biblical_core.corpus import BiblicalCorpus
from biblical_core.numerals import figures_for_passage, figures_for_prompt
from biblical_core.translation_measures import build_measures, measures_for, measures_for_prompt

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope='module')
def corpus():
    c = BiblicalCorpus()
    c.set_data_dir(str(ROOT / 'data'))
    c.load_all()
    return c


def _row(corpus, ref):
    rows = figures_for_passage(corpus, ref)['figures']
    return rows[0]['mt_value'], rows[0]['lxx_value'], rows[0]['sp_value']


@pytest.mark.parametrize('ref,expected', [
    ('Genesis 5:3',   (130, 230, 130)),    # hundred before and after the tens
    ('Genesis 5:7',   (807, 707, 807)),    # "seven years and eight hundred years"
    ('Genesis 5:8',   (912, 912, 912)),    # teens, then hundreds
    ('Genesis 5:18',  (162, 162, 62)),
    ('Genesis 11:24', (29, 79, 79)),
    ('Numbers 1:46',  (603550, 603550, 603550)),   # thousands multiplied, Greek and Hebrew
    ('Exodus 12:40',  (430, 430, 430)),
    ('1 Kings 6:1',   (480, 440, None)),   # Greek ordinal
])
def test_numbers_read_from_the_corpus(corpus, ref, expected):
    assert _row(corpus, ref) == expected


def test_two_is_not_years_and_clan_is_not_thousand(corpus):
    # שנים means "years" in Gen 11:13, and אלף in Judg 6:15 means "clan".
    assert figures_for_passage(corpus, 'Genesis 5:5')['figures'][0]['mt_value'] == 930
    assert all(f['mt_value'] is None for f in figures_for_passage(corpus, 'Judges 6:15')['figures'])


def test_unequal_counts_are_marked_not_paired_silently(corpus):
    rows = figures_for_passage(corpus, 'Genesis 11:13')['figures']
    assert {r['divergence_type'] for r in rows} == {'count_differs'}


def test_offsets_are_counted_by_code(corpus):
    table = figures_for_passage(corpus, 'Genesis 5')
    assert {'pair': 'LXX−MT', 'offset': 100, 'count': 6} in table['offsets']
    assert 'LXX−MT = +100: 6 time(s)' in figures_for_prompt(table)


def test_passage_without_numbers_has_no_figures(corpus):
    assert figures_for_passage(corpus, 'Genesis 1:1-5')['figures'] == []


def test_numerical_prompt_takes_the_table_and_asks_for_no_numbers():
    text = (ROOT / 'data' / 'prompts' / f"numerical_{PROMPT_VERSIONS['numerical']}.txt").read_text()
    assert '{{FIGURES}}' in text
    for field in ('mt_value', 'lxx_value', 'sp_value', '"score"', '"figures"', 'is_systematic'):
        assert field not in text


def test_scribal_prompt_takes_measures_and_asks_for_no_scores():
    text = (ROOT / 'data' / 'prompts' / f"scribal_{PROMPT_VERSIONS['scribal']}.txt").read_text()
    assert '{{MEASURES}}' in text and '{{SAMPLE_PASSAGES}}' in text
    for field in ('translator_profile', '"score"'):
        assert field not in text


def test_measures_file_matches_the_corpus(corpus):
    stored = json.loads((ROOT / 'data' / 'scribal' / 'measures.json').read_text())
    assert stored == json.loads(json.dumps(build_measures(corpus)))


def test_measures_separate_known_extremes():
    # Ecclesiastes is famously literal; Job and Proverbs famously free.
    ecc, job, prov = (measures_for(b)['values'] for b in ('Ecclesiastes', 'Job', 'Proverbs'))
    assert ecc['length_correlation'] > job['length_correlation']
    assert ecc['kai_share'] > job['kai_share'] and ecc['kai_share'] > prov['kai_share']


def test_measures_listing_for_prompt():
    assert 'median' in measures_for_prompt(measures_for('Isaiah'))
    assert measures_for_prompt(None) == 'Not available for this book.'


def test_lxx_plus_verses_with_a_letter_do_not_crash_and_are_not_paired():
    import os
    from biblical_core.corpus import BiblicalCorpus
    from biblical_core.numerals import _verse_order, figures_for_passage
    assert sorted(['K 6:2', 'K 6:1a', 'K 6:1', 'K 6:10'], key=_verse_order) == ['K 6:1', 'K 6:1a', 'K 6:2', 'K 6:10']
    c = BiblicalCorpus()
    c.set_data_dir(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data'))
    for ref in ('1 Kings 6', '2 Chronicles 36'):
        table = figures_for_passage(c, ref)
        for row in table['figures']:
            if row['name'].rsplit(':', 1)[1][-1].isalpha():
                assert row['divergence_type'] == 'count_differs'
