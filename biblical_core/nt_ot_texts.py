"""Corpus MT and LXX text for the Old Testament passages an NT passage uses.

The model first names the passages, then compares the NT with this text. The forms
shown to the reader also come from here, so the model never supplies them.
"""

import re

from biblical_core.hebrew_text import join_words

MAX_REFS = 8
MAX_WORDS = 150


def _split(reference):
    """Model references may hold several passages ("Isaiah 40:3; Malachi 3:1")."""
    return [r.strip() for r in re.split(r'[;/]', str(reference or '')) if r.strip()]


def _words(corpus, ref, tradition):
    try:
        return corpus.get_passage_words(ref, tradition) or []
    except Exception:
        return []


def _read(corpus, ref):
    mt = _words(corpus, ref, 'MT')[:MAX_WORDS]
    lxx = _words(corpus, ref, 'LXX')[:MAX_WORDS]
    return join_words(mt), ' '.join(w.word_text for w in lxx)


def context_for_prompt(corpus, references):
    """The text block for the prompt. A passage the corpus lacks is said to be missing."""
    lines = []
    seen = set()
    for reference in references or []:
        for ref in _split(reference):
            if ref in seen or len(seen) >= MAX_REFS:
                continue
            seen.add(ref)
            mt, lxx = _read(corpus, ref)
            lines.append(f"{ref}\n  MT: {mt or '(not in corpus)'}\n  LXX: {lxx or '(not in corpus)'}")
    return '\n'.join(lines) or '(none identified)'


def attach_forms(result, corpus):
    """Replace any model-written forms with corpus text. Never cached: runs on every response."""
    for a in result.get('allusions') or []:
        if not isinstance(a, dict):
            continue
        a.pop('ot_mt_form', None)
        a.pop('ot_lxx_form', None)
        pairs = [_read(corpus, ref) for ref in _split(a.get('ot_reference'))]
        a['ot_mt_text'] = ' / '.join(p[0] for p in pairs if p[0])
        a['ot_lxx_text'] = ' / '.join(p[1] for p in pairs if p[1])
    return result
