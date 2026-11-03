# tests/test_corpus_passages.py
"""get_passage_words resolves verse ranges and chapters, not just single verses."""
from pathlib import Path

from biblical_core.corpus import BiblicalCorpus

ROOT = Path(__file__).resolve().parent.parent

HEADER = 'book_order,book,chapter,verse,reference,position,word_text,lemma,morph,strong,manuscript,tradition\n'


def _corpus(tmp_path) -> BiblicalCorpus:
    rows = []
    for ch, n in ((1, 3), (2, 2)):
        for v in range(1, n + 1):
            ref = f'Genesis {ch}:{v}'
            rows.append(f'1,Genesis,{ch},{v},{ref},1,w{ch}_{v},l,m,H1,Leningrad,MT\n')
    d = tmp_path / 'corpora' / 'mt_etcbc'
    d.mkdir(parents=True)
    (d / 'genesis.csv').write_text(HEADER + ''.join(rows))
    c = BiblicalCorpus()
    c.set_data_dir(str(tmp_path))
    return c


def _text(c, ref):
    return [w.word_text for w in c.get_passage_words(ref, 'MT')]


def test_single_verse(tmp_path):
    assert _text(_corpus(tmp_path), 'Genesis 1:2') == ['w1_2']


def test_range_within_chapter(tmp_path):
    assert _text(_corpus(tmp_path), 'Genesis 1:2-3') == ['w1_2', 'w1_3']


def test_range_across_chapters(tmp_path):
    assert _text(_corpus(tmp_path), 'Genesis 1:3-2:1') == ['w1_3', 'w2_1']


def test_whole_chapter(tmp_path):
    assert _text(_corpus(tmp_path), 'Genesis 2') == ['w2_1', 'w2_2']


def test_en_dash_and_garbage(tmp_path):
    c = _corpus(tmp_path)
    assert _text(c, 'Genesis 1:1–2') == ['w1_1', 'w1_2']
    assert _text(c, 'Genesis 1:x') == []


def test_verse_lookup_alone_misses_ranges(tmp_path):
    """The bug this method exists to fix."""
    assert _corpus(tmp_path).get_verse_words('Genesis 1:2-3', 'MT') == []


def test_analysis_blueprints_use_passage_lookup():
    """Every analysis tool accepts ranges; a single-verse lookup sends the model an empty text."""
    for path in (ROOT / 'blueprints').glob('*.py'):
        if path.name == 'translation_technique.py':   # per-verse by design
            continue
        assert 'get_verse_words(' not in path.read_text(), path.name
