"""Join corpus Hebrew tokens into readable text.

The ETCBC corpus splits prefixes from their word ("הָ עַלְמָה") and leaves a space
after maqaf ("אֵין־ קֵץ"). Joining those tokens with spaces shows the reader words
that no manuscript has. Counts still use the tokens; this is only for reading.
"""

import re
import unicodedata

_PROCLITICS = set('בהוכלמש')


def _consonants(token: str) -> str:
    return re.sub(r'[^א-ת]', '', unicodedata.normalize('NFD', token))


def join_words(words) -> str:
    """Text of a list of corpus words, with prefixes and maqaf attached."""
    out = ''
    glue = False
    for w in words or []:
        token = w.word_text
        out += token if glue or not out else ' ' + token
        glue = token.endswith('־') or _consonants(token) in _PROCLITICS
    return out
