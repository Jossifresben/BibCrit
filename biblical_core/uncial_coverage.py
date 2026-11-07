"""Whether Vaticanus, Sinaiticus and Alexandrinus survive at a passage.

Worked out here, not by the model. The Psalm ranges are given in Hebrew numbering,
which is what BibCrit's references use. Boundaries are verse-exact only where the
source says so; edge chapters of a loss are reported as "check".

Sources: Sinaiticus from data/genealogy/skeleton.json (book level). Vaticanus and
Alexandrinus from the general descriptions of the codices, to be checked against
the facsimiles or the Goettingen introductions.
"""

import json
import os
import re

EXTANT, LOST, CHECK = 'extant', 'lost', 'check'

SIGLA = ('B (Vaticanus)', 'Aleph (Sinaiticus)', 'A (Alexandrinus)')

_OT_BOOKS = frozenset({
    'Genesis', 'Exodus', 'Leviticus', 'Numbers', 'Deuteronomy', 'Joshua', 'Judges', 'Ruth',
    '1 Samuel', '2 Samuel', '1 Kings', '2 Kings', '1 Chronicles', '2 Chronicles', 'Ezra',
    'Nehemiah', 'Esther', 'Job', 'Psalms', 'Proverbs', 'Ecclesiastes', 'Song of Songs',
    'Isaiah', 'Jeremiah', 'Lamentations', 'Ezekiel', 'Daniel', 'Hosea', 'Joel', 'Amos',
    'Obadiah', 'Jonah', 'Micah', 'Nahum', 'Habakkuk', 'Zephaniah', 'Haggai', 'Zechariah',
    'Malachi',
})

# Losses as (book, first chapter, first verse, last chapter, last verse).
_LOSSES = {
    'B (Vaticanus)': [('Genesis', 1, 1, 46, 28), ('Psalms', 106, 27, 138, 6)],
    'A (Alexandrinus)': [('1 Samuel', 12, 17, 14, 9), ('Psalms', 50, 20, 80, 12)],
}
# Leaves torn or damaged: parts of these chapters are missing.
_DAMAGED = {
    'A (Alexandrinus)': {'Genesis': {1, 2, 14, 15, 16}, 'Leviticus': {8}},
}

_REF = re.compile(r'^(?P<book>.+?)\s+(?P<ch>\d+)(?::(?P<vs>\d+))?')
_SKELETON = os.path.join(os.path.dirname(__file__), '..', 'data', 'genealogy', 'skeleton.json')
_sinaiticus = None


def _sinaiticus_list():
    global _sinaiticus
    if _sinaiticus is None:
        with open(_SKELETON, encoding='utf-8') as f:
            _sinaiticus = json.load(f)['overlays']['sinaiticus_extant']
    return _sinaiticus


def _parse(reference):
    m = _REF.match((reference or '').strip())
    if not m:
        return (reference or '').strip(), None, None
    book = m['book'].strip()
    book = {'Psalm': 'Psalms', 'Song of songs': 'Song of Songs'}.get(book, book)
    return book, int(m['ch']), int(m['vs']) if m['vs'] else None


def _state(siglum, book, ch, vs):
    if siglum == 'Aleph (Sinaiticus)':
        ext = _sinaiticus_list()
        if book not in _OT_BOOKS:
            return CHECK
        if book not in ext['books']:
            return LOST
        return CHECK if book in ext['fragmentary'] else EXTANT

    if book not in _OT_BOOKS:
        return CHECK
    for b, c1, v1, c2, v2 in _LOSSES.get(siglum, []):
        if b != book or ch is None:
            continue
        if ch in (c1, c2):
            whole_chapter_lost = ch == c1 and v1 == 1 and ch != c2
            if vs is None and whole_chapter_lost:
                return LOST
            if vs is None or vs == v2 or (vs == v1 and v1 > 1):
                return CHECK
            before = ch == c1 and vs < v1
            after = ch == c2 and vs > v2
            if before or after:
                continue
            return LOST
        if c1 < ch < c2:
            return LOST
    if ch is None and any(l[0] == book for l in _LOSSES.get(siglum, [])):
        return CHECK
    if ch in _DAMAGED.get(siglum, {}).get(book, ()):
        return CHECK
    return EXTANT


def coverage_for(reference):
    """{siglum: extant | lost | check} for a reference."""
    book, ch, vs = _parse(reference)
    return {s: _state(s, book, ch, vs) for s in SIGLA}


def coverage_for_prompt(reference):
    return '\n'.join(f'- {s}: {state}' for s, state in coverage_for(reference).items())


def _which(text):
    """The sigla a model's witness label names. "A" must not match inside "Aleph"."""
    t = str(text or '')
    found = set()
    if re.search(r'\bB\b|Vaticanus', t):
        found.add('B (Vaticanus)')
    if re.search(r'Aleph|Sinaiticus|ℵ|א', t):
        found.add('Aleph (Sinaiticus)')
    if re.search(r'\bA\b|Alexandrinus', t):
        found.add('A (Alexandrinus)')
    return found


def apply_coverage(result, reference):
    """Replace the model's say on which codices survive, and flag readings given for a lost one.

    Never cached: runs on every response.
    """
    cov = coverage_for(reference)
    given = {}
    for w in result.get('witnesses') or []:
        if isinstance(w, dict):
            for s in _which(w.get('siglum')):
                given.setdefault(s, w)
    witnesses = []
    for s in SIGLA:
        w = dict(given.get(s) or {'siglum': s})
        w['coverage'] = cov[s]
        w['extant'] = cov[s] != LOST
        witnesses.append(w)
    result['witnesses'] = witnesses

    lost = {s for s, state in cov.items() if state == LOST}
    for d in result.get('divergences') or []:
        if not isinstance(d, dict):
            continue
        for r in d.get('readings') or []:
            if isinstance(r, dict):
                wit = r.get('witnesses')
                labels = wit if isinstance(wit, list) else [wit]
                named = set().union(*[_which(x) for x in labels]) if labels else set()
                r['lost_witnesses'] = sorted(named & lost)
    return result
