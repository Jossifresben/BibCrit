# tests/test_lxx_witness_examples.py
"""Every featured example on the LXX Manuscript Witnesses page has Greek in the corpus.

An example outside the corpus sends the model no Hebrew or Greek, so its whole
answer comes from memory (Tobit 1:1 did this).
"""
import os
import re

import pytest

from biblical_core.corpus import BiblicalCorpus

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

with open(os.path.join(ROOT, 'templates', 'lxx_witnesses.html'), encoding='utf-8') as f:
    EXAMPLES = re.findall(r'class="featured-ref" data-ref="([^"]+)"', f.read())


@pytest.fixture(scope='module')
def corpus():
    c = BiblicalCorpus()
    c.set_data_dir(os.path.join(ROOT, 'data'))
    return c


def test_page_has_examples():
    assert EXAMPLES


@pytest.mark.parametrize('ref', EXAMPLES)
def test_example_has_greek_and_hebrew(corpus, ref):
    assert corpus.get_passage_words(ref, 'LXX'), ref
    assert corpus.get_passage_words(ref, 'MT'), ref
