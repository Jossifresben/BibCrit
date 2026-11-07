# scripts/build_scribal_measures.py
"""Compute data/scribal/measures.json from the corpus. Deterministic; no model."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from biblical_core.corpus import BiblicalCorpus  # noqa: E402
from biblical_core.translation_measures import build_measures  # noqa: E402

corpus = BiblicalCorpus()
corpus.set_data_dir(os.path.join(ROOT, 'data'))
corpus.load_all()
out = os.path.join(ROOT, 'data', 'scribal', 'measures.json')
with open(out, 'w', encoding='utf-8') as f:
    json.dump(build_measures(corpus), f, ensure_ascii=False, indent=1, sort_keys=True)
    f.write('\n')
print('wrote', out)
