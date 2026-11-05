"""Multi-tradition word-level corpus for biblical texts.

CSV schema (word-level, one row per word):
  book_order, book, chapter, verse, reference, position,
  word_text, lemma, morph, strong, manuscript, tradition

Memory strategy: LAZY LOADING BY BOOK.
CSVs are not loaded at startup. Each book is loaded on first access and
cached in memory. This keeps peak memory well under 512 MB on a free
Render instance even with full OT + NT corpora on disk.
"""

import csv
import os
import re
from collections import OrderedDict
from dataclasses import dataclass

# Maximum number of book-CSV files kept in memory simultaneously.
# Measured: a large book like Isaiah loads ~30 MB of Python objects
# (VerseWord dicts × 20k–27k rows). Baseline process is ~195 MB on the
# 512 MB Render starter plan, leaving ~267 MB for corpus.
# 6 slots × 30 MB worst-case = 180 MB → total ≤ 375 MB (73 % of limit).
# A DSS analysis needs 6 traditions for one book, which fits exactly: all the
# scrolls of one book share a slot.
_LRU_CAP = 6


@dataclass(slots=True)
class VerseWord:
    """A single morphologically-tagged word in a biblical verse."""
    reference: str        # "Isaiah 7:14"
    tradition: str        # "MT" | "LXX" | "GNT" | "DSS" | "SP"
    position: int         # 1-based word position in the verse
    word_text: str        # surface form with pointing/accents
    lemma: str            # dictionary form
    morph: str            # morphological tag string
    strong: str           # Strong's number (H#### or G####)
    manuscript: str       # "Leningrad" | "Vaticanus" | "1QIsa-a" ...


class BiblicalCorpus:
    """Provides verse/word access across biblical traditions with lazy book loading.

    Each tradition (MT, LXX, GNT, DSS, SP) lives in its own subdirectory under
    data_dir/corpora/<tradition_dir>/. Books are loaded on first access only.

    Tradition directory mapping:
      MT  → corpora/mt_etcbc/
      LXX → corpora/lxx_stepbible/
      GNT → corpora/gnt_opengnt/
      DSS → corpora/dss/
      SP  → corpora/sp_etcbc/
    """

    _TRADITION_DIRS: dict = {
        'MT':   'mt_etcbc',
        'LXX':  'lxx_stepbible',
        'GNT':  'gnt_opengnt',
        'DSS':  'dss',
        'SP':   'sp_etcbc',
        'PESH': 'pesh_etcbc',
        'TARG': 'targ_sefaria',
        'VUL':  'vul_clementine',
    }

    def __init__(self) -> None:
        # (reference, tradition) → sorted list of VerseWord
        self._words: dict = {}
        self._data_dir: str | None = None
        # (tradition, book_stem) → csv_path   (built at set_data_dir time)
        self._file_index: dict = {}
        # (tradition, book_stem) → canonical book name
        self._book_names: dict = {}
        # (tradition, canonical_book_name) → [csv_path, ...]  — primary lookup path.
        # A book can have several files (two Isaiah scrolls), and a file several
        # books (4QSamA holds 1 and 2 Samuel).
        self._book_files: dict = {}
        # LRU cache: tuple of file paths → set of (reference, tradition) keys added.
        # Oldest entry is evicted when len exceeds _LRU_CAP.
        self._lru: OrderedDict = OrderedDict()

    def set_data_dir(self, data_dir: str) -> None:
        """Set base data directory and scan available files (no CSV data loaded)."""
        self._data_dir = data_dir
        self._words = {}
        self._file_index = {}
        self._book_names = {}
        self._book_files = {}
        self._lru = OrderedDict()
        self._build_file_index()

    # ── Index building (startup — reads filenames only, no word data) ──────

    def _build_file_index(self) -> None:
        """Scan tradition directories and index available CSV files.

        Reads only the first data row of each CSV to obtain the canonical
        book name (e.g. 'song_of_songs.csv' → 'Song of Songs').
        This is fast (~1 ms per file, ~150 files total).
        """
        corpora_dir = os.path.join(self._data_dir, 'corpora')
        for tradition, subdir in self._TRADITION_DIRS.items():
            path = os.path.join(corpora_dir, subdir)
            if not os.path.isdir(path):
                continue
            for filename in sorted(os.listdir(path)):
                if not filename.endswith('.csv'):
                    continue
                stem = filename[:-4]
                fpath = os.path.join(path, filename)
                self._file_index[(tradition, stem)] = fpath
                # Peek at first row to get canonical book name
                canonical = _canonical_book_from_csv(fpath)
                if canonical:
                    self._book_names[(tradition, stem)] = canonical
                    # Scroll files are named for the scroll, not the book, and
                    # may hold more than one book. All other files hold one.
                    books = _books_in_csv(fpath) if tradition == 'DSS' else [canonical]
                    for book in books:
                        self._book_files.setdefault((tradition, book), []).append(fpath)

    # ── Lazy loading ────────────────────────────────────────────────────────

    def _ensure_book_loaded(self, book: str, tradition: str) -> None:
        """Load every CSV for this (book, tradition) pair if not already cached.

        Uses canonical book name first (handles DSS, where files are named for
        the scroll), then falls back to stem-based lookup for standard naming.
        The files of a book load and evict together, so a book is never half there.
        """
        # Primary: canonical-name index (handles DSS manuscript filenames)
        paths = self._book_files.get((tradition, book))
        # Fallback: stem-based (e.g., 'genesis' → 'genesis.csv')
        if not paths:
            fpath = self._file_index.get((tradition, _book_to_stem(book)))
            paths = [fpath] if fpath else []
        if paths:
            unit = tuple(paths)
            if unit in self._lru:
                self._lru.move_to_end(unit)   # mark as recently used
            else:
                added_keys = self._load_files(paths, tradition)
                self._lru[unit] = added_keys
                # Evict oldest entry when cap exceeded
                while len(self._lru) > _LRU_CAP:
                    _, evicted = self._lru.popitem(last=False)
                    for k in evicted:
                        self._words.pop(k, None)

    def _load_files(self, paths: list, tradition: str) -> set:
        """Read CSVs into self._words: position order within a file, files one after another.

        Returns the set of (reference, tradition) keys added, so the caller
        can register them in the LRU index for later eviction.
        """
        added_keys: set = set()
        for path in paths:
            tmp: dict = {}
            with open(path, 'r', encoding='utf-8') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    if not row.get('word_text', '').strip():
                        continue
                    word = VerseWord(
                        reference=row['reference'],
                        tradition=tradition,
                        position=int(row['position']),
                        word_text=row['word_text'],
                        lemma=row.get('lemma', ''),
                        morph=row.get('morph', ''),
                        strong=row.get('strong', ''),
                        manuscript=row.get('manuscript', ''),
                    )
                    key = (row['reference'], tradition)
                    tmp.setdefault(key, []).append(word)

            for key, words in tmp.items():
                words.sort(key=lambda w: w.position)
                if key in added_keys:
                    self._words[key].extend(words)
                else:
                    self._words[key] = words
                    added_keys.add(key)
        return added_keys

    # ── Public query API ────────────────────────────────────────────────────

    def get_verse_words(self, reference: str, tradition: str) -> list:
        """Return words for a verse in a given tradition, ordered by position."""
        ref = _norm_ref(reference)
        book = _book_from_ref(ref)
        self._ensure_book_loaded(book, tradition)
        return list(self._words.get((ref, tradition), []))

    def get_verse_text(self, reference: str, tradition: str) -> str:
        """Return all words joined by spaces (surface text of the verse)."""
        return ' '.join(w.word_text for w in self.get_verse_words(reference, tradition))

    def get_passage_words(self, reference: str, tradition: str) -> list:
        """Return words for a verse, a verse range or a whole chapter, in order.

        Accepts 'Genesis 6:5', 'Genesis 6:1-8', 'Genesis 1:1-2:25' and
        'Genesis 37'. get_verse_words() only resolves single verses, so a
        range passed to it returns nothing.
        """
        ref = _norm_ref(reference.strip())
        idx = ref.rfind(' ')
        if idx == -1:
            return []
        book, span = ref[:idx], ref[idx + 1:].replace('–', '-')
        try:
            if ':' not in span:
                return self.get_chapter_words(book, int(span), tradition)
            start, _, end = span.partition('-')
            first_chapter, first_label = start.split(':')
            c1 = int(first_chapter)
            if not end:
                return self.get_verse_words(ref, tradition)
            c2, last_label = end.split(':') if ':' in end else (c1, end)
            c2 = int(c2)
            low, high = (c1, *_verse_key(first_label)), (c2, *_verse_key(last_label))
        except ValueError:
            return []
        words = []
        for chapter in range(c1, c2 + 1):
            for label in self.get_verse_labels(book, chapter, tradition):
                if low <= (chapter, *_verse_key(str(label))) <= high:
                    words.extend(self.get_verse_words(f'{book} {chapter}:{label}', tradition))
        return words

    def get_chapter_words(self, book: str, chapter: int, tradition: str) -> list:
        """Return all words in a chapter, in verse order.

        Used for chapter-level references (e.g. 'Genesis 5') where the corpus
        stores individual verse keys like 'Genesis 5:1', 'Genesis 5:2', …
        """
        words = []
        for v in self.get_verse_labels(book, chapter, tradition):
            words.extend(self.get_verse_words(f'{book} {chapter}:{v}', tradition))
        return words

    def get_chapter_text(self, book: str, chapter: int, tradition: str) -> str:
        """Return all chapter words joined by spaces."""
        return ' '.join(w.word_text for w in self.get_chapter_words(book, chapter, tradition))

    def available_traditions(self, reference: str) -> list:
        """Return which traditions have data for this reference."""
        ref = _norm_ref(reference)
        book = _book_from_ref(ref)
        result = []
        for tradition in self._TRADITION_DIRS:
            self._ensure_book_loaded(book, tradition)
            if (ref, tradition) in self._words:
                result.append(tradition)
        return result

    def get_manuscripts(self, book: str, tradition: str) -> list:
        """Return the distinct manuscript sigla for a book in this tradition."""
        self._ensure_book_loaded(book, tradition)
        prefix = f'{book} '
        found: set = set()
        for (ref, trad), words in self._words.items():
            if trad == tradition and ref.startswith(prefix):
                found.update(w.manuscript for w in words if w.manuscript)
        return sorted(found)

    def get_books(self, tradition: str) -> list:
        """Return distinct book names available in this tradition.

        Uses the file index — no full CSV loading required.
        """
        return sorted({book for (trad, book) in self._book_files if trad == tradition})

    def get_chapters(self, book: str, tradition: str) -> list:
        """Return sorted chapter numbers for a book in this tradition."""
        self._ensure_book_loaded(book, tradition)
        chapters: set = set()
        for (ref, trad) in self._words:
            if trad != tradition:
                continue
            if _book_from_ref(ref) != book:
                continue
            chapters.add(_chapter_from_ref(ref))
        return sorted(chapters)

    def get_verses(self, book: str, chapter: int, tradition: str) -> list:
        """Return sorted whole-number verses for a book+chapter in this tradition."""
        return [v for v in self.get_verse_labels(book, chapter, tradition) if isinstance(v, int)]

    def get_verse_labels(self, book: str, chapter: int, tradition: str) -> list:
        """Return every verse in order, with Rahlfs' lettered verses as strings: [23, 24, '24a', 25].

        A lettered verse is Greek text with no verse number of its own, such as
        1 Kings 12:24a-z or the additions to Esther. It is a separate verse, so
        'Book 12:24' pairs with the Hebrew verse and 'Book 12:24a' asks for the plus.
        """
        self._ensure_book_loaded(book, tradition)
        prefix = f'{book} {chapter}:'
        labels: set = set()
        for (ref, trad) in self._words:
            if trad == tradition and ref.startswith(prefix):
                labels.add(ref[len(prefix):])
        ordered = sorted(labels, key=_verse_key)
        return [int(v) if v.isdigit() else v for v in ordered]

    # Legacy compat: called by old code that expected load_all() ─────────────

    def load_all(self) -> None:  # pragma: no cover
        """Deprecated shim — lazy loading makes this a no-op.

        Kept for backward compatibility; individual books are loaded on demand.
        """
        pass


# ── Internal helpers ──────────────────────────────────────────────────────────

def _canonical_book_from_csv(path: str) -> str:
    """Read the first data row of a CSV and return the 'book' field value."""
    try:
        with open(path, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                return row.get('book', '')
    except Exception:
        pass
    return ''


def _books_in_csv(path: str) -> list:
    """Every distinct 'book' value in a CSV, in order of first appearance."""
    with open(path, 'r', encoding='utf-8') as f:
        return list(dict.fromkeys(row['book'] for row in csv.DictReader(f) if row.get('book')))


def _book_to_stem(book: str) -> str:
    """Convert a canonical book name to its CSV filename stem.

    'Song of Songs' → 'song_of_songs'
    '1 Corinthians' → '1_corinthians'
    """
    return book.lower().replace(' ', '_').replace("'", '')


def _book_from_ref(reference: str) -> str:
    """'Isaiah 7:14' → 'Isaiah'"""
    idx = reference.rfind(' ')
    return reference[:idx] if idx != -1 else reference


def _chapter_from_ref(reference: str) -> int:
    """'Isaiah 7:14' → 7"""
    idx = reference.rfind(' ')
    chv = reference[idx + 1:] if idx != -1 else reference
    return int(chv.split(':')[0])


def _verse_key(label: str) -> tuple:
    """'24a' → (24, 'a'), so a lettered verse sorts after its base verse. ValueError if neither."""
    match = re.fullmatch(r'(\d+)([a-z]*)', label.strip())
    if not match:
        raise ValueError(f'Not a verse label: {label!r}')
    return int(match.group(1)), match.group(2)


def _norm_ref(reference: str) -> str:
    """Normalize legacy book name variants to match ETCBC canonical names.

    'Psalm 22:1' → 'Psalms 22:1'  (ETCBC uses plural)
    """
    _ALIASES = {
        'Psalm ': 'Psalms ',
        'Song of songs ': 'Song of Songs ',
    }
    for alias, canonical in _ALIASES.items():
        if reference.startswith(alias):
            return canonical + reference[len(alias):]
    return reference
