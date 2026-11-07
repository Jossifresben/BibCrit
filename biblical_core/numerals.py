"""Read numbers out of the corpus text. No model involved.

Hebrew and Samaritan numerals are identified by their ETCBC lexeme, which keeps
"two" apart from "years" (both spelled שנים) and "thousand" apart from "clan".
Greek numerals are identified by lemma. figures_for_passage() lines the numbers
of MT, LXX and SP up verse by verse and computes the differences.
"""

import re
import unicodedata
from collections import Counter

MIN_VALUE = 10   # small numbers are too often not figures ("one", "two")

_HEBREW = {'>XD/': 1, 'CNJM/': 2, 'CLC/': 3, '>RB</': 4, 'XMC/': 5, 'CC/': 6,
           'CB</': 7, 'CMNH/': 8, 'TC</': 9, '<FR/': 10, '<FRH/': 10, '<FRH=/': 10, '<FR=/': 10,
           '<FRJM/': 20, 'M>H/': 100, '>LP=/': 1000, 'RBW/': 10000, 'RBW>/': 10000}

_GREEK = {
    'εἷς': 1, 'δύο': 2, 'τρεῖς': 3, 'τέσσαρες': 4, 'πέντε': 5, 'ἕξ': 6, 'ἑπτά': 7,
    'ὀκτώ': 8, 'ἐννέα': 9, 'δέκα': 10, 'ἕνδεκα': 11, 'δώδεκα': 12, 'δεκαδύο': 12,
    'δεκατρεῖς': 13, 'δεκατέσσαρες': 14, 'δεκαπέντε': 15, 'δεκαέξ': 16, 'δεκαἕξ': 16,
    'δεκαεπτά': 17, 'δεκαἑπτά': 17, 'δεκαοκτώ': 18, 'δεκαὀκτώ': 18, 'δεκαεννέα': 19,
    'τρισκαίδεκα': 13, 'τεσσαρεσκαίδεκα': 14, 'πεντεκαίδεκα': 15, 'ἑκκαίδεκα': 16,
    'ἑπτακαίδεκα': 17, 'ὀκτωκαίδεκα': 18, 'ἐννεακαίδεκα': 19,
    'εἴκοσι': 20, 'τριάκοντα': 30, 'τεσσαράκοντα': 40, 'τεσσεράκοντα': 40,
    'πεντήκοντα': 50, 'ἑξήκοντα': 60, 'ἑβδομήκοντα': 70, 'ὀγδοήκοντα': 80,
    'ἐνενήκοντα': 90, 'ἑκατόν': 100, 'διακόσιοι': 200, 'τριακόσιοι': 300,
    'τετρακόσιοι': 400, 'πεντακόσιοι': 500, 'ἑξακόσιοι': 600, 'ἑπτακόσιοι': 700,
    'ὀκτακόσιοι': 800, 'ἐνακόσιοι': 900, 'ἐννακόσιοι': 900, 'χίλιοι': 1000,
    'χιλιάς': 1000, 'δισχίλιοι': 2000, 'τρισχίλιοι': 3000, 'τετρακισχίλιοι': 4000,
    'πεντακισχίλιοι': 5000, 'ἑξακισχίλιοι': 6000, 'ἑπτακισχίλιοι': 7000,
    'ὀκτακισχίλιοι': 8000, 'ἐνακισχίλιοι': 9000, 'μύριοι': 10000, 'μυριάς': 10000,
    'δισμύριοι': 20000, 'τρισμύριοι': 30000, 'τετρακισμύριοι': 40000,
    # The Greek often uses ordinals where the Hebrew writes a cardinal ("the 440th year").
    'εἰκοστός': 20, 'τριακοστός': 30, 'τεσσαρακοστός': 40, 'πεντηκοστός': 50,
    'ἑξηκοστός': 60, 'ἑβδομηκοστός': 70, 'ὀγδοηκοστός': 80, 'ἐνενηκοστός': 90,
    'ἑκατοστός': 100, 'διακοσιοστός': 200, 'τριακοσιοστός': 300, 'τετρακοσιοστός': 400,
    'πεντακοσιοστός': 500, 'ἑξακοσιοστός': 600, 'ἑπτακοσιοστός': 700, 'ὀκτακοσιοστός': 800,
    'ἐνακοσιοστός': 900,
}
# Unit ordinals count only as the end of a larger number ("thirty-seventh"), never alone.
_GREEK_ORDINAL_UNITS = {'πρῶτος': 1, 'δεύτερος': 2, 'τρίτος': 3, 'τέταρτος': 4, 'πέμπτος': 5,
                        'ἕκτος': 6, 'ἕβδομος': 7, 'ὄγδοος': 8, 'ἔνατος': 9}


def _bare(text: str) -> str:
    """Greek without accents or breathings, since the corpus and this table differ in them."""
    return ''.join(c for c in unicodedata.normalize('NFD', text or '')
                   if not unicodedata.combining(c)).lower()


_GREEK = {_bare(k): v for k, v in _GREEK.items()}
_GREEK_ORDINAL_UNITS = {_bare(k): v for k, v in _GREEK_ORDINAL_UNITS.items()}
_GREEK_MULTIPLIERS = {_bare('χιλιάς'), _bare('μυριάς')}

_CONJUNCTIONS = {'W', _bare('καί')}
_YEAR_WORDS   = {'CNH/', _bare('ἔτος')}


def _consonants(text: str) -> str:
    """Hebrew letters only: no points, accents, maqaf or section marks."""
    return re.sub(r'[^א-ת]', '', unicodedata.normalize('NFD', text or ''))


def _token(word) -> tuple | None:
    """(value, can_multiply) for a numeral word, or None for any other word."""
    lemma = word.lemma or ''
    bare  = _bare(lemma)
    if bare in _GREEK:
        return _GREEK[bare], bare in _GREEK_MULTIPLIERS
    if lemma not in _HEBREW:
        return None
    value = _HEBREW[lemma]
    text  = _consonants(word.word_text)
    if value == 100:
        return (200, False) if text.endswith('תים') else (100, True)
    if value >= 1000:
        # אלפים is "thousands" after a number and "two thousand" on its own.
        return value, True
    if value == 1:
        return None if text.endswith('ים') else (1, False)
    if value == 10:
        return (20, False) if text.endswith('ים') else (10, False)
    if value in (2, 20):
        return value, False
    if text.endswith('ים'):
        return value * 10, False
    return value, False


def _places(value: int) -> set:
    """Which decimal places a number fills."""
    return {i for i, digit in enumerate(reversed(str(value))) if digit != '0'}


def _bridges(gap: list) -> bool:
    """Can two numerals separated by these words belong to one number?"""
    lemmas = [w.lemma if w.lemma in ('W', 'CNH/') else _bare(w.lemma) for w in gap]
    if len(lemmas) == 1:
        return lemmas[0] in _CONJUNCTIONS
    return len(lemmas) == 2 and lemmas[0] in _YEAR_WORDS and lemmas[1] in _CONJUNCTIONS


def _atoms(words: list) -> list:
    """Numerals in order as (value, can_multiply, word, gap before it).

    A unit directly before "hundreds" is one atom (שמנה מאות = 800), so that in
    "seven years and eight hundred years" the seven and the eight do not clash.
    """
    atoms, gap = [], []
    for word in words:
        token = _token(word)
        ordinal = _GREEK_ORDINAL_UNITS.get(_bare(word.lemma))
        if ordinal and atoms and (not gap or _bridges(gap)):
            token = (ordinal, False)
        if token is None:
            gap.append(word)
            continue
        value, can_multiply = token
        if value == 100 and not gap and atoms and atoms[-1][0] < 10:
            prev = atoms.pop()
            atoms.append((prev[0] * 100, False, word, prev[3]))
        else:
            atoms.append((value, can_multiply, word, gap))
        gap = []
    return atoms


def parse_numbers(words: list, min_value: int = MIN_VALUE) -> list:
    """Return the numbers written in a run of words, in order, as integers."""
    found, current = [], None

    def close():
        if current is not None and current >= min_value:
            found.append(current)

    for value, can_multiply, word, gap in _atoms(words):
        low = (current % value) if current is not None and can_multiply else 0
        # A lone אלפים is two thousand, also after a larger number.
        if value == 1000 and not low and _consonants(word.word_text).endswith('פים'):
            value = 2000
        if can_multiply and not gap and low:
            current = current - low + low * value
        elif current is not None and (not gap or _bridges(gap)) and not (_places(current) & _places(value)):
            current += value
        else:
            close()
            current = value
    close()
    return found


def _subject(words: list) -> str:
    """First capitalised Greek word after the verse's opening: usually the name."""
    for word in words[1:]:
        if word.word_text[:1].isupper():
            return word.word_text
    return ''


def _verse_order(reference: str) -> tuple:
    """Sort key for 'Book 6:1a'. LXX verses with no MT counterpart carry a letter."""
    chapter, verse = reference.rsplit(' ', 1)[1].split(':')
    number = re.match(r'\d+', verse).group()
    return int(chapter), int(number), verse[len(number):]


def figures_for_passage(corpus, reference: str) -> dict:
    """Numbers per verse in MT, LXX and SP, with differences computed here.

    Numbers are paired by their order in the verse. When the traditions do not
    have the same count of numbers in a verse, the row is marked count_differs,
    because that pairing is then only a guess and the verse must be read.
    """
    per_verse = {}
    verses = []
    for tradition in ('MT', 'LXX', 'SP'):
        for word in corpus.get_passage_words(reference, tradition) or []:
            if word.reference not in per_verse:
                per_verse[word.reference] = {}
                verses.append(word.reference)
            per_verse[word.reference].setdefault(tradition, []).append(word)

    verses.sort(key=_verse_order)
    has_sp = any('SP' in v for v in per_verse.values())

    figures, offsets = [], Counter()
    for verse in verses:
        texts   = per_verse[verse]
        numbers = {t: parse_numbers(w) for t, w in texts.items()}
        longest = max((len(n) for n in numbers.values()), default=0)
        if not longest:
            continue
        counts = {len(numbers[t]) for t in texts}
        for i in range(longest):
            row = {t.lower() + '_value': (numbers[t][i] if t in numbers and i < len(numbers[t]) else None)
                   for t in ('MT', 'LXX', 'SP')}
            values = {v for v in row.values() if v is not None}
            # A verse only one of MT and LXX has, like an LXX plus at 6:1a, cannot be paired.
            if len(counts) > 1 or 'MT' not in texts or 'LXX' not in texts:
                kind = 'count_differs'
            elif len(values) > 1:
                kind = 'differs'
            else:
                kind = 'none'
            figures.append({
                'name':            verse,
                'subject':         _subject(texts.get('LXX', [])),
                'divergence_type': kind,
                **row,
            })
            if len(counts) == 1:
                for other, key in (('lxx', 'LXX−MT'), ('sp', 'SP−MT')):
                    a, b = row[other + '_value'], row['mt_value']
                    if a is not None and b is not None and a != b:
                        offsets[(key, a - b)] += 1

    return {
        'figures': figures,
        'has_sp':  has_sp,
        'offsets': [{'pair': pair, 'offset': off, 'count': n}
                    for (pair, off), n in sorted(offsets.items(), key=lambda kv: (-kv[1], kv[0]))],
    }


def figures_for_prompt(table: dict) -> str:
    """A compact listing of the computed table for the model."""
    lines = ['verse | MT | LXX | SP | comparison']
    for f in table['figures']:
        cells = ['—' if f[k] is None else str(f[k]) for k in ('mt_value', 'lxx_value', 'sp_value')]
        subject = f" ({f['subject']})" if f.get('subject') else ''
        lines.append(f"{f['name']}{subject} | {' | '.join(cells)} | {f['divergence_type']}")
    if table['offsets']:
        lines.append('')
        lines.append('Repeated differences, counted by code:')
        lines += [f"{o['pair']} = {o['offset']:+d}: {o['count']} time(s)" for o in table['offsets']]
    return '\n'.join(lines)
