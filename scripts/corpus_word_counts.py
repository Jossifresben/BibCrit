#!/usr/bin/env python3
"""Count the words in each corpus, for the figures the README and guide publish.

A word is a token with at least one letter. Some sources space their punctuation,
so the Vulgate CSVs hold tokens such as ':' and '?' that are kept for display.

Usage:
    python scripts/corpus_word_counts.py
"""
import csv
import glob
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def count_words(folder: str) -> int:
    total = 0
    for path in glob.glob(os.path.join(folder, '*.csv')):
        with open(path, encoding='utf-8', newline='') as f:
            total += sum(any(c.isalpha() for c in row['word_text']) for row in csv.DictReader(f))
    return total


if __name__ == '__main__':
    corpora = os.path.join(ROOT, 'data', 'corpora')
    for name in sorted(os.listdir(corpora)):
        folder = os.path.join(corpora, name)
        if glob.glob(os.path.join(folder, '*.csv')):
            print(f'{name}: {count_words(folder):,}')
