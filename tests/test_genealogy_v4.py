# tests/test_genealogy_v4.py
"""Manuscript Transmission, prompt v4: the graph is curated and built in code; the model only comments."""
import json
import re
from pathlib import Path

import pytest

from biblical_core.claude_pipeline import (
    PROMPT_VERSIONS, DISCOVERY_SUSPENDED, _extract_cards, _detect_tool,
)
from biblical_core.genealogy_graph import (
    RELATIONS, DESCENT, build_graph, load_skeleton, validate_proposed_edges,
    graph_for_prompt, _has_cycle,
)

ROOT   = Path(__file__).resolve().parent.parent
PROMPT = ROOT / 'data' / 'prompts' / f"genealogy_{PROMPT_VERSIONS['genealogy']}.txt"
BOOKS  = re.findall(r'<option value="([^"]+)">', (ROOT / 'templates' / 'genealogy.html').read_text())


def _ids(graph):
    return {n['id'] for n in graph['nodes']}


def _edge(graph, a, b):
    return next((e for e in graph['edges'] if e['from'] == a and e['to'] == b), None)


# ── The curated file ──────────────────────────────────────────────────────

def test_every_edge_is_typed_and_sourced():
    sk = load_skeleton()
    edges = list(sk['edges'])
    for o in sk['overlays'].values():
        edges += o.get('add_edges', [])
    for e in edges:
        assert e['relation'] in RELATIONS, e
        assert e['sources'], e
        for s in e['sources']:
            assert s['key'] in sk['sources'], s
            assert s['locus'], s


def test_nodes_are_bilingual():
    sk = load_skeleton()
    nodes = list(sk['nodes'])
    for o in sk['overlays'].values():
        nodes += o.get('add_nodes', [])
    for n in nodes:
        assert n['label']['en'] and n['label']['es'], n['id']
        assert n['description']['en'] and n['description']['es'], n['id']


def test_status_says_review_is_pending_until_signed_off():
    sk = load_skeleton()
    if sk['signed_off'] is None:
        assert 'pending' in sk['status']
        assert 'genealogy' in DISCOVERY_SUSPENDED


def test_skeleton_has_no_root_archetype():
    assert 'archetype' not in {n['id'] for n in load_skeleton()['nodes']}


# ── The reviewer's charge: the Hexapla is a compilation, not a source ─────

def test_jewish_revisions_are_compiled_into_the_hexapla_never_out_of_it():
    g = build_graph('Isaiah')
    for rev in ('aquila', 'symmachus', 'kaige'):
        assert _edge(g, rev, 'hexapla')['relation'] == 'compiled_in'
        assert _edge(g, 'hexapla', rev) is None


def test_nothing_descends_from_the_hexapla():
    for book in BOOKS:
        g = build_graph(book)
        assert not [e for e in g['edges'] if e['from'] == 'hexapla' and e['relation'] in DESCENT], book


def test_jewish_revisions_are_revised_toward_the_hebrew():
    g = build_graph('Isaiah')
    for rev in ('kaige', 'aquila', 'symmachus'):
        assert _edge(g, 'proto_mt', rev)['relation'] == 'revised_toward'


def test_every_book_graph_is_acyclic_and_closed():
    assert len(BOOKS) == 39
    for book in BOOKS:
        g = build_graph(book)
        ids = _ids(g)
        assert all(e['from'] in ids and e['to'] in ids for e in g['edges']), book
        assert not _has_cycle(ids, g['edges']), book


# ── Per-book overlays ──────────────────────────────────────────────────────

def test_samaritan_pentateuch_only_for_the_pentateuch():
    assert {'sp', 'pre_samaritan'} <= _ids(build_graph('Genesis'))
    assert 'sp' not in _ids(build_graph('Isaiah'))


def test_targum_by_book():
    assert build_graph('Genesis')['nodes'][[n['id'] for n in build_graph('Genesis')['nodes']].index('targum')]['label'].startswith('Targum Onkelos')
    labels = {n['id']: n['label'] for n in build_graph('Isaiah')['nodes']}
    assert labels['targum'] == 'Targum Jonathan'
    for book in ('Daniel', 'Ezra', 'Nehemiah'):
        assert 'targum' not in _ids(build_graph(book)), book


def test_esther_has_no_scrolls_and_has_the_sinaiticus_colophon():
    g = build_graph('Esther')
    assert 'dss' not in _ids(g)
    assert _edge(g, 'hexapla', 'sinaiticus')['relation'] == 'corrected_against'
    assert _edge(build_graph('Isaiah'), 'hexapla', 'sinaiticus') is None


def test_sinaiticus_only_where_it_survives():
    assert 'sinaiticus' in _ids(build_graph('Isaiah'))
    for book in ('Daniel', 'Ezekiel', 'Hosea', 'Amos', 'Micah', 'Exodus'):
        assert 'sinaiticus' not in _ids(build_graph(book)), book


def test_daniel_codices_carry_theodotion():
    g = build_graph('Daniel')
    assert _edge(g, 'kaige', 'vaticanus')['relation'] == 'derived_from'
    assert _edge(g, 'og', 'vaticanus') is None
    assert 'og_daniel' in _ids(g)


def test_psalms_vulgate_is_the_gallican_psalter():
    g = build_graph('Psalms')
    labels = {n['id']: n['label'] for n in g['nodes']}
    assert 'Gallican' in labels['vulgate']
    assert _edge(g, 'proto_mt', 'vulgate') is None
    assert _edge(g, 'hexapla', 'vulgate')['relation'] == 'revised_toward'


def test_dss_node_names_only_corpus_scrolls():
    g = build_graph('Isaiah', 'en', ['1QIsaA'])
    desc = next(n['description'] for n in g['nodes'] if n['id'] == 'dss')
    assert '1QIsaA' in desc
    plain = next(n['description'] for n in build_graph('Jeremiah')['nodes'] if n['id'] == 'dss')
    assert 'corpus' not in plain


def test_spanish_graph():
    g = build_graph('Psalms', 'es')
    labels = {n['id']: n['label'] for n in g['nodes']}
    assert labels['hexapla'] == 'Hexapla de Orígenes'
    assert 'pendiente' in g['status']
    assert _edge(g, 'aquila', 'hexapla')['relation_label'] == 'compilado en'


# ── Validator for model proposals ──────────────────────────────────────────

@pytest.mark.parametrize('edge,reason', [
    ({'from': 'hexapla', 'to': 'aquila', 'relation': 'derived_from'}, 'descends_from_hexapla'),
    ({'from': 'vaticanus', 'to': 'symmachus', 'relation': 'influenced_by'}, 'jewish_revision_from_lxx_tradition'),
    ({'from': 'mt', 'to': 'proto_mt', 'relation': 'derived_from'}, 'cycle'),
    ({'from': 'og', 'to': 'nowhere', 'relation': 'derived_from'}, 'unknown_node'),
    ({'from': 'og', 'to': 'targum', 'relation': 'descends'}, 'unknown_relation'),
    ({'from': 'og', 'to': 'og', 'relation': 'influenced_by'}, 'self_loop'),
    ({'from': 'og', 'to': 'kaige', 'relation': 'derived_from'}, 'duplicate'),
])
def test_validator_rejects(edge, reason):
    accepted, rejected = validate_proposed_edges(build_graph('Isaiah'), [edge])
    assert not accepted
    assert rejected[0]['reason'] == reason


def test_validator_accepts_and_marks_a_plausible_suggestion():
    accepted, rejected = validate_proposed_edges(
        build_graph('Isaiah'), [{'from': 'og', 'to': 'targum', 'relation': 'influenced_by', 'basis': 'x'}])
    assert not rejected
    assert accepted[0]['origin'] == 'model' and accepted[0]['debated']


def test_validator_ignores_garbage():
    assert validate_proposed_edges(build_graph('Isaiah'), ['x', None, 3]) == ([], [])


# ── Prompt and pipeline ────────────────────────────────────────────────────

def test_prompt_takes_the_graph_and_does_not_ask_for_one():
    text = PROMPT.read_text()
    assert '{{GRAPH}}' in text and '{{DSS_SIGLA}}' in text
    assert 'stemma_nodes' not in text and 'stemma_edges' not in text
    assert 'proposed_edges' in text and 'graph_comments' in text


def test_graph_listing_for_prompt():
    text = graph_for_prompt(build_graph('Isaiah'))
    assert '- aquila -> hexapla, compiled_in' in text


def test_pipeline_no_longer_self_flags_genealogy_for_discovery():
    src = (ROOT / 'biblical_core' / 'claude_pipeline.py').read_text()
    assert "data['discovery_ready'] = True" not in src


def test_v4_output_detected_and_carded_without_default_confidence():
    data = {'proposed_edges': [], 'bibcrit_assessment': {'title': 't', 'plain': 'p'}}
    assert _detect_tool(data) == 'genealogy'
    assert _extract_cards('Isaiah', data, 0.6, tool='genealogy') == []


def test_genealogy_strings_have_spanish():
    d = json.loads((ROOT / 'data' / 'i18n.json').read_text())
    en = {k for k in d['en'] if k.startswith('gen_')}
    es = {k for k in d['es'] if k.startswith('gen_')}
    assert en == es and len(en) >= 20


def test_prompt_keeps_corpus_and_diagram_remarks_out_of_reader_fields():
    text = PROMPT.read_text()
    assert 'never describe it as a single root' in text
    assert 'Do not mention BibCrit, its corpus' in text
    assert 'without numbers' in text
