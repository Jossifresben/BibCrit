"""Check the model's Back-Translation statuses against the texts.

The model suggests the Hebrew. Whether that Hebrew equals the MT, and whether it
is in a scroll BibCrit actually holds, is decided here. Any status the model got
wrong is replaced, and the original is kept in "status_from_model".
"""

import re
import unicodedata

from biblical_core.hebrew_text import join_words

UNDECIDABLE = 'translator_or_vorlage_undecidable'


def _consonants(text: str) -> str:
    """Hebrew letters only, with final forms folded."""
    bare = re.sub(r'[^א-ת]', '', unicodedata.normalize('NFD', text or ''))
    return bare.translate(str.maketrans('ךםןףץ', 'כמנפצ'))


def _spelling_key(text: str) -> str:
    """Consonants without internal vowel letters, for plene and defective spellings."""
    consonants = _consonants(text)
    return consonants[:1] + re.sub(r'[וי]', '', consonants[1:])


def check_status(word: dict, dss_consonants: str) -> dict:
    vorlage = _consonants(word.get('vorlage_word'))
    mt      = _consonants(word.get('mt_equivalent'))
    claimed = word.get('status')

    if claimed == UNDECIDABLE:
        # The Hebrew may equal the MT and the Greek still leave the question open.
        # The check corrects false claims of agreement; it never removes caution.
        status = UNDECIDABLE
    elif not vorlage:
        status = 'idiom_only'
    elif mt and _spelling_key(vorlage) == _spelling_key(mt):
        status = 'agrees_mt'
    elif dss_consonants and vorlage in dss_consonants:
        status = 'agrees_dss'
    elif claimed in (UNDECIDABLE, 'unattested'):
        status = claimed
    else:
        status = UNDECIDABLE

    if status != claimed:
        word['status_from_model'] = claimed
    word['status'] = status
    return word


def check_reconstruction(result: dict, dss_words: list) -> dict:
    """Apply the checks to a result in place, and record which scrolls were available."""
    dss_consonants = _consonants(''.join(w.word_text for w in dss_words or []))
    for word in result.get('reconstructed_words') or []:
        if isinstance(word, dict):
            check_status(word, dss_consonants)
    result['dss_in_corpus'] = sorted({w.manuscript for w in dss_words or []})
    return result


def dss_for_prompt(dss_words: list) -> str:
    """Corpus scroll text, grouped by manuscript, for the prompt."""
    by_ms = {}
    for w in dss_words or []:
        by_ms.setdefault(w.manuscript, []).append(w)
    return '; '.join(f"({ms}) {join_words(words)}" for ms, words in by_ms.items()) or '(none)'
