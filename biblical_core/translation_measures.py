"""Measures of how closely a Greek book follows the Hebrew, computed from the corpus.

No word alignment exists for the LXX, so these are rough measures of unaligned
text, comparable across books. They describe a book, which may hold more than
one translator or revision. Written to data/scribal/measures.json by
scripts/build_scribal_measures.py, because they need the whole corpus.
"""

import json
import math
import os
import unicodedata
from statistics import median

_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     'data', 'scribal', 'measures.json')
_cache: dict | None = None

MEASURES = ('length_correlation', 'word_ratio', 'kai_share')
MIN_VERSES = 20


def _bare(text: str) -> str:
    return ''.join(c for c in unicodedata.normalize('NFD', text or '')
                   if not unicodedata.combining(c)).lower()


def _pearson(xs: list, ys: list) -> float | None:
    n = len(xs)
    if n < 2:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if not sx or not sy:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy)


def _ranks(values: list) -> list:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2
        i = j + 1
    return ranks


def measure_book(corpus, book: str) -> dict | None:
    """Measures for one book, over the verses present in both MT and LXX."""
    mt_len, lxx_len = [], []
    kai = de = 0
    for chapter in corpus.get_chapters(book, 'LXX') or []:
        if chapter not in (corpus.get_chapters(book, 'MT') or []):
            continue
        mt_verses, lxx_verses = {}, {}
        for w in corpus.get_chapter_words(book, chapter, 'MT') or []:
            mt_verses[w.reference] = mt_verses.get(w.reference, 0) + 1
        for w in corpus.get_chapter_words(book, chapter, 'LXX') or []:
            lxx_verses[w.reference] = lxx_verses.get(w.reference, 0) + 1
            lemma = _bare(w.lemma)
            kai += lemma == _bare('καί')
            de  += lemma == _bare('δέ')
        for ref in mt_verses.keys() & lxx_verses.keys():
            mt_len.append(mt_verses[ref])
            lxx_len.append(lxx_verses[ref])
    if len(mt_len) < MIN_VERSES:
        return None
    # Rank correlation: a single oversized verse must not decide the result.
    correlation = _pearson(_ranks(mt_len), _ranks(lxx_len))
    return {
        'verses_compared':    len(mt_len),
        'length_correlation': round(correlation, 3) if correlation is not None else None,
        'word_ratio':         round(median(g / h for g, h in zip(lxx_len, mt_len)), 3),
        'kai_share':          round(kai / (kai + de), 3) if kai + de else None,
    }


def build_measures(corpus) -> dict:
    """Measures for every book, plus each measure's range across the books."""
    books = {}
    for book in corpus.get_books('LXX') or []:
        measured = measure_book(corpus, book)
        if measured:
            books[book] = measured
    ranges = {}
    for key in MEASURES:
        values = sorted(b[key] for b in books.values() if b[key] is not None)
        ranges[key] = {'min': values[0], 'median': round(median(values), 3), 'max': values[-1]}
    return {'books': books, 'ranges': ranges}


def load_measures(path: str = _PATH) -> dict:
    global _cache
    if _cache is None:
        with open(path, encoding='utf-8') as f:
            _cache = json.load(f)
    return _cache


def measures_for(book: str) -> dict | None:
    """{'values', 'ranges'} for one book, or None if it was not measured."""
    data = load_measures()
    values = data['books'].get(book)
    return {'values': values, 'ranges': data['ranges']} if values else None


def measures_for_prompt(measured: dict | None) -> str:
    if not measured:
        return 'Not available for this book.'
    v, r = measured['values'], measured['ranges']
    labels = {'length_correlation': 'Rank correlation of Hebrew and Greek verse length',
              'word_ratio':         'Greek words per Hebrew word (ETCBC segments), median verse',
              'kai_share':          'Share of καί among καί and δέ'}
    lines = [f"Verses compared: {v['verses_compared']}"]
    lines += [f"{labels[k]}: {v[k]} (all books: min {r[k]['min']}, median {r[k]['median']}, max {r[k]['max']})"
              for k in MEASURES]
    return '\n'.join(lines)
