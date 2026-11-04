"""Check a proposed literary structure against the words of the Hebrew text.

The model proposes units and which unit answers which. Finding such a pattern is
easy, so the proposal is tested here: code counts the content lemmas each paired
unit shares, then compares the proposed pairing with every other way of pairing
the same units. A pairing no better than the alternatives gives the repeated
words no special weight.

Limits, shown to the reader: the units were chosen by the model after it saw the
text; only repeated lemmas are tested, not themes; a half-verse unit is read as
its whole verse.
"""

import random
import re

from biblical_core.corpus import _norm_ref

MIN_PAIRS_TO_TEST = 3      # two pairs allow only 3 pairings, too few to compare
# A working convention, not a significance level. Set so that two structures known
# to rest on repeated words, Genesis 11:1-9 (13 of 105) and Leviticus 24:13-23
# (1 of 15), count as favoured. Two cases is thin evidence. Amos 5:1-17 (8 of 15)
# does not: its accepted structure is mainly thematic, which this check cannot see.
STANDS_OUT_SHARE = 0.15
MAX_EXACT_PAIRS = 7        # 135,135 pairings; above this, a fixed-seed sample
SAMPLE_SIZE = 100_000

_CONTENT_POS = {'subs', 'verb', 'adjv', 'nmpr'}
# "Be" and "all" carry no echo. The divine names and "say" are the speech formulas
# of the whole corpus: the prompt tells the model they are not evidence, so code
# does not count them either.
_TOO_COMMON = {'HJH[', 'KL/', 'JHWH/', '>DNJ/', '>MR['}
_PRIMES = str.maketrans({'′': "'", 'ʹ': "'", '’': "'", '`': "'", '´': "'"})


def _is_content(word) -> bool:
    return (word.morph or '').split('.')[0] in _CONTENT_POS and word.lemma not in _TOO_COMMON


def parse_verses(text: str, book: str, default_chapter: int, corpus):
    """Turn '5:1-3', '25:4a' or '1:31-2:3' into verses. Returns (verses, has_half_verse), or None."""
    cleaned = (text or '').replace('–', '-').replace('—', '-')
    if book and cleaned.lower().startswith(book.lower()):
        cleaned = cleaned[len(book):]
    cleaned = re.sub(r'\bvv?\.\s*', '', cleaned).strip()
    verses, half = [], False
    chapter = default_chapter
    for part in re.split(r'[,;]\s*', cleaned):
        m = re.fullmatch(r'\s*(?:(\d+):)?(\d+)([a-z]?)(?:\s*-\s*(?:(\d+):)?(\d+)([a-z]?))?\s*', part)
        if not m:
            return None
        c1, v1, s1, c2, v2, s2 = m.groups()
        chapter = int(c1) if c1 else chapter
        start = (chapter, int(v1))
        end_ch = int(c2) if c2 else chapter
        end = (end_ch, int(v2)) if v2 else start
        half = half or bool(s1 or s2)
        for c in range(start[0], end[0] + 1):
            verses += [(c, v) for v in corpus.get_verses(book, c, 'MT') if start <= (c, v) <= end]
        chapter = end_ch
    return (verses, half) if verses else None


def _pair_units(elements: list):
    """Pair each label with its primed partner: A with A'. Unpaired units (the pivot) drop out."""
    plain, primed = {}, {}
    for el in elements or []:
        label = re.sub(r'\s*\(.*?\)', '', str(el.get('label') or '')).translate(_PRIMES).strip()
        if label.endswith("'"):
            primed.setdefault(label.rstrip("'"), el)
        elif label:
            plain.setdefault(label, el)
    return [(base, plain[base], primed[base]) for base in plain if base in primed]


def _dice(a: dict, b: dict) -> float:
    return 2 * len(a.keys() & b.keys()) / (len(a) + len(b)) if a and b else 0.0


def _matchings(items: list):
    if not items:
        yield []
        return
    first, rest = items[0], items[1:]
    for i, other in enumerate(rest):
        for tail in _matchings(rest[:i] + rest[i + 1:]):
            yield [(first, other)] + tail


def _count_pairings(n_pairs: int) -> int:
    total = 1
    for k in range(1, 2 * n_pairs, 2):
        total *= k
    return total


def _rank(score, n_pairs: int, observed: float):
    """How many pairings of the units score at least as well. Returns (at_least, compared, sampled)."""
    units = list(range(2 * n_pairs))
    at_least = compared = 0
    if n_pairs <= MAX_EXACT_PAIRS:
        for m in _matchings(units):
            compared += 1
            at_least += sum(score(a, b) for a, b in m) >= observed - 1e-9
        return at_least, compared, False
    rng = random.Random(0)
    for _ in range(SAMPLE_SIZE):
        rng.shuffle(units)
        compared += 1
        at_least += sum(score(units[i], units[i + 1]) for i in range(0, 2 * n_pairs, 2)) >= observed - 1e-9
    return at_least, compared, True


def check_structure(result: dict, reference: str, corpus) -> dict:
    """Return the code's check of a detected structure, or None if none was proposed."""
    if not result.get('structure_detected') or corpus is None:
        return None
    pairs = _pair_units(result.get('elements'))
    base = {'verdict': 'not_checkable', 'pairs': [], 'pairings_total': None, 'pairings_at_least': None,
            'sampled': False, 'has_half_verses': False}
    if not pairs:
        return base

    ref = _norm_ref(reference.replace('–', '-').strip())
    book, _, span = ref.rpartition(' ')
    first = re.match(r'\d+', span)
    if not book or not first:
        return base
    default_chapter = int(first.group())

    units, half_any = [], False
    for _, a, b in pairs:
        for el in (a, b):
            parsed = parse_verses(el.get('verses'), book, default_chapter, corpus)
            if not parsed:
                return base
            verses, half = parsed
            half_any = half_any or half
            lemmas = {}
            for c, v in verses:
                for w in corpus.get_verse_words(f'{book} {c}:{v}', 'MT'):
                    if _is_content(w):
                        lemmas.setdefault((c, v), {}).setdefault(w.lemma, w.word_text)
            units.append({'verses': set(verses), 'by_verse': lemmas})

    def lemmas_of(i, j):
        """Unit i's lemmas, leaving out any verse it shares with unit j (half-verse units)."""
        out = {}
        for verse, words in units[i]['by_verse'].items():
            if verse not in units[j]['verses']:
                for lemma, surface in words.items():
                    out.setdefault(lemma, surface)
        return out

    memo = {}

    def score(i, j):
        key = (min(i, j), max(i, j))
        if key not in memo:
            memo[key] = _dice(lemmas_of(*key), lemmas_of(key[1], key[0]))
        return memo[key]

    out_pairs, blank = [], False
    for n, (label, a, b) in enumerate(pairs):
        i, j = 2 * n, 2 * n + 1
        left, right = lemmas_of(i, j), lemmas_of(j, i)
        blank = blank or not left or not right
        shared = sorted(left.keys() & right.keys())
        out_pairs.append({
            'pair': [a.get('label'), b.get('label')],
            'verses': [a.get('verses'), b.get('verses')],
            'shared': [left[lemma].rstrip('־׃ ') for lemma in shared],
            'shared_count': len(shared),
        })

    observed = sum(score(2 * n, 2 * n + 1) for n in range(len(pairs)))
    at_least, compared, sampled = _rank(score, len(pairs), observed)
    if blank:
        verdict = 'not_checkable'
    elif not any(p['shared_count'] for p in out_pairs):
        verdict = 'no_shared_words'
    elif len(pairs) < MIN_PAIRS_TO_TEST:
        verdict = 'too_few_units'
    elif at_least / compared <= STANDS_OUT_SHARE:
        verdict = 'stands_out'
    else:
        verdict = 'not_distinguished'
    return {'verdict': verdict, 'pairs': out_pairs, 'pairings_total': _count_pairings(len(pairs)),
            'pairings_at_least': at_least, 'pairings_compared': compared, 'sampled': sampled,
            'has_half_verses': half_any}
