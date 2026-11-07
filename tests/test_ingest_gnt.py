# tests/test_ingest_gnt.py
"""The GNT corpus stores the printed SBLGNT word, not MorphGNT's normalised form."""
import csv
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location('ingest_gnt', os.path.join(ROOT, 'scripts', 'ingest_gnt.py'))
ingest_gnt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ingest_gnt)


def test_keeps_the_printed_word():
    line = '010116 P- -------- ἐξ ἐξ ἐκ ἐκ'
    parsed = ingest_gnt.parse_line(line)
    assert parsed['word_text'] == 'ἐξ'
    assert parsed['lemma'] == 'ἐκ'


def test_keeps_movable_nu_and_capitals_as_printed():
    assert ingest_gnt.parse_line('010116 V- 3AAI-S-- ἐγέννησεν ἐγέννησεν ἐγέννησε(ν) γεννάω')['word_text'] == 'ἐγέννησεν'
    assert ingest_gnt.parse_line('010101 N- ----NSF- Βίβλος Βίβλος βίβλος βίβλος')['word_text'] == 'Βίβλος'


def test_strips_attached_punctuation():
    assert ingest_gnt.parse_line('010116 N- ----NSM- Χριστός. Χριστός Χριστός Χριστός')['word_text'] == 'Χριστός'


def test_shipped_corpus_has_no_normalised_forms():
    path = os.path.join(ROOT, 'data', 'corpora', 'gnt_opengnt', 'matthew.csv')
    with open(path, encoding='utf-8', newline='') as f:
        rows = list(csv.DictReader(f))
    words = [r['word_text'] for r in rows]
    assert not [w for w in words if '(' in w]
    assert 'ἐξ' in words and 'οὐκ' in words and 'Καὶ' in words
    # Lemmas keep MorphGNT's dictionary forms: only the text column changed.
    assert {r['lemma'] for r in rows if r['word_text'] == 'ἐξ'} == {'ἐκ'}
