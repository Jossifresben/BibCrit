# tests/test_corpus_credits.py
"""What BibCrit says about its corpora matches the corpora on disk."""
import csv
import importlib.util
import os
import unicodedata

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, 'scripts', f'{name}.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


counts = _load('corpus_word_counts')
targum = _load('ingest_targum_sefaria')


def _read(path):
    with open(os.path.join(ROOT, path), encoding='utf-8') as f:
        return f.read()


def test_punctuation_is_not_a_word(tmp_path):
    (tmp_path / 'a.csv').write_text('word_text\nverbum\n:\n?)\nאמר\nλόγος\n', encoding='utf-8')
    assert counts.count_words(str(tmp_path)) == 3


@pytest.mark.parametrize('folder,path', [
    (folder, path)
    for folder in ('vul_clementine', 'targ_sefaria', 'gnt_opengnt', 'lxx_stepbible')
    for path in ('README.md', 'templates/guide.html')
] + [('vul_clementine', 'paper.md'), ('targ_sefaria', 'paper.md')])
def test_published_counts_match_the_data(folder, path):
    figure = f"{counts.count_words(os.path.join(ROOT, 'data', 'corpora', folder)):,}"
    assert figure in _read(path)


def test_the_old_inflated_counts_are_gone():
    for path in ('README.md', 'templates/guide.html', 'paper.md'):
        text = _read(path)
        assert '569,588' not in text and '240,297' not in text


@pytest.mark.parametrize('path', [
    'templates/guide.html', 'templates/guide_es.html', 'templates/divergence.html',
    'templates/backtranslation.html', 'biblical_core/divergence.py', 'paper.md',
])
def test_no_page_credits_step_bible_for_the_lxx(path):
    text = _read(path)
    assert 'STEPBible' not in text and 'STEP Bible' not in text
    assert 'eliranwong' in text or 'Rahlfs 1935' in text


def test_the_lxx_errors_and_gnt_form_are_stated():
    en, es = _read('templates/guide.html'), _read('templates/guide_es.html')
    for phrase in ('only 95 verses', 'Ezra 11–23', 'Jonah 4:11', 'Daniel 12:13', 'normalised form'):
        assert phrase in en
    for phrase in ('solo 95 versículos', 'Esdras 11–23', 'Jonás 4:11', 'Daniel 12:13', 'forma normalizada'):
        assert phrase in es


def test_joshua_really_is_95_verses():
    with open(os.path.join(ROOT, 'data/corpora/lxx_stepbible/joshua.csv'), encoding='utf-8', newline='') as f:
        assert len({r['reference'] for r in csv.DictReader(f)}) == 95


@pytest.mark.parametrize('path,joshua,daniel', [
    ('README.md', 'Judges uses the A text', 'Theodotion'),
    ('templates/guide.html', 'For Judges', 'Theodotion'),
    ('templates/guide_es.html', 'En Jueces', 'Teodoción'),
])
def test_lxx_choices_are_disclosed(path, joshua, daniel):
    text = _read(path)
    assert joshua in text and daniel in text and 'CC BY-NC-SA' in text


def test_spanish_guide_credits_the_gnt():
    text = _read('templates/guide_es.html')
    assert 'SBLGNT' in text and 'github.com/morphgnt/sblgnt' in text
    assert 'dos conjuntos' not in text


def test_ingest_cuts_the_alternative_targum():
    assert targum.remove_alternative_targum('אֲמַר יְיָ: [ת"א] אֲמָרֵת יְרוּשְׁלֵם:') == 'אֲמַר יְיָ:'
    assert targum.remove_alternative_targum('אֲמַר (כָּל) יְיָ:') == 'אֲמַר (כָּל) יְיָ:'


@pytest.mark.parametrize('reference,length,last', [
    ('Isaiah 49:24', 7, 'יִשְׁתַּזֵיב:'),
    ('Isaiah 49:25', 19, 'אֶפְרוֹק:'),
])
def test_shipped_isaiah_has_no_alternative_targum(reference, length, last):
    with open(os.path.join(ROOT, 'data/corpora/targ_sefaria/isaiah_jonathan.csv'), encoding='utf-8', newline='') as f:
        rows = list(csv.DictReader(f))
    assert not [r for r in rows if 'ת"א' in r['word_text']]
    verse = [r for r in rows if r['reference'] == reference]
    assert len(verse) == length
    assert unicodedata.normalize('NFC', verse[-1]['word_text']) == unicodedata.normalize('NFC', last)
