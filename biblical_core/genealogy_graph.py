"""Deterministic transmission graph for the Manuscript Transmission tool.

The graph of how the traditions relate is curated by hand in
data/genealogy/skeleton.json; per-book changes (SP only for the Pentateuch,
the Targum's name, no DSS node for Esther, Sinaiticus only where it survives,
and so on) are applied here. The model never draws the graph. It may propose
extra edges between existing nodes, which validate_proposed_edges() checks
before they are shown, dashed and labelled as model suggestions.
"""

import copy
import json
import os

RELATIONS = ('derived_from', 'translated_from', 'revised_toward',
             'compiled_in', 'corrected_against', 'influenced_by')

# Relations that place a node below another when the graph is laid out.
DESCENT = ('derived_from', 'translated_from')

# The Jewish revisions of the Greek: revised toward the Hebrew, compiled into
# the Hexapla, never descended from the Hexapla or the Christian LXX tradition.
JEWISH_REVISIONS = frozenset({'kaige', 'aquila', 'symmachus'})
LXX_DOWNSTREAM   = frozenset({'hexapla', 'antiochene', 'vaticanus', 'sinaiticus',
                              'alexandrinus', 'rahlfs', 'old_latin', 'og_daniel'})

_SKELETON_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              'data', 'genealogy', 'skeleton.json')
_skeleton_cache: dict | None = None


def load_skeleton(path: str = _SKELETON_PATH) -> dict:
    global _skeleton_cache
    if path != _SKELETON_PATH:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    if _skeleton_cache is None:
        with open(path, encoding='utf-8') as f:
            _skeleton_cache = json.load(f)
    return _skeleton_cache


def _pick(value, lang: str):
    """Pick the language from an {'en', 'es'} dict; pass plain strings through."""
    if isinstance(value, dict):
        return value.get(lang) or value.get('en', '')
    return value


def _overlays_for(book: str, skeleton: dict) -> list:
    """Overlays that apply to this book. sinaiticus_extant is an inclusion list, handled apart."""
    return [(name, o) for name, o in skeleton['overlays'].items()
            if name != 'sinaiticus_extant' and book in o.get('books', [])]


def build_graph(book: str, lang: str = 'en', dss_sigla=(), skeleton: dict | None = None) -> dict:
    """Return {'nodes', 'edges', 'notes', 'status', 'version'} for one book.

    dss_sigla: scrolls of this book present in BibCrit's own corpus. They are
    named on the DSS node; no other sigla are ever listed.
    """
    sk = skeleton or load_skeleton()
    nodes = {n['id']: copy.deepcopy(n) for n in sk['nodes']}
    edges = [copy.deepcopy(e) for e in sk['edges']]
    notes = []
    overlays = dict(_overlays_for(book, sk))

    for name, o in overlays.items():
        for n in o.get('add_nodes', []):
            nodes[n['id']] = copy.deepcopy(n)
        for gone in o.get('remove_nodes', []):
            nodes.pop(gone, None)
        for r in o.get('remove_edges', []):
            edges = [e for e in edges if not (e['from'] == r['from'] and e['to'] == r['to'])]
        edges.extend(copy.deepcopy(o.get('add_edges', [])))
        if 'targum_label' in o and 'targum' in nodes:
            nodes['targum']['label'] = o['targum_label']
        if 'vulgate_label' in o and 'vulgate' in nodes:
            nodes['vulgate']['label'] = o['vulgate_label']
        if 'reason' in o:
            notes.append({'text': _pick(o['reason'], lang), 'sources': o.get('sources', [])})

    ext = sk['overlays'].get('sinaiticus_extant')
    if ext and 'sinaiticus' in nodes:
        if book not in ext['books']:
            nodes.pop('sinaiticus')
            notes.append({'text': _pick(ext['reason'], lang), 'sources': ext.get('sources', [])})
        elif book in ext.get('fragmentary', []):
            d = nodes['sinaiticus']['description']
            nodes['sinaiticus']['description'] = {k: d[k] + ' ' + ext['fragment_note'][k] for k in d}

    if 'dss' in nodes:
        sigla = sorted(set(dss_sigla))
        if sigla:
            extra = {'en': ' In BibCrit\'s corpus: ' + ', '.join(sigla) + '.',
                     'es': ' En el corpus de BibCrit: ' + ', '.join(sigla) + '.'}
            d = nodes['dss']['description']
            nodes['dss']['description'] = {k: d[k] + extra[k] for k in d}

    edges = [e for e in edges if e['from'] in nodes and e['to'] in nodes]

    out_nodes = []
    for n in nodes.values():
        out_nodes.append({
            'id':          n['id'],
            'type':        n['type'],
            'tradition':   n.get('tradition'),
            'label':       _pick(n['label'], lang).replace('{book}', book),
            'date':        n.get('date', ''),
            'description': _pick(n.get('description', ''), lang),
        })
    out_edges = []
    for e in edges:
        out_edges.append({
            'from':          e['from'],
            'to':            e['to'],
            'relation':      e['relation'],
            'relation_label': _pick(sk['relations'][e['relation']], lang),
            'note':          _pick(e.get('note', ''), lang),
            'debated':       bool(e.get('debated')),
            'sources':       [{'citation': sk['sources'][s['key']], 'locus': s['locus']}
                              for s in e.get('sources', [])],
            'locus_checked': bool(e.get('locus_checked')),
            'origin':        'skeleton',
        })
    for note in notes:
        note['sources'] = [{'citation': sk['sources'][s['key']], 'locus': s['locus']}
                           for s in note['sources']]
    return {
        'nodes':   out_nodes,
        'edges':   out_edges,
        'notes':   notes,
        'status':  sk['status_es'] if lang == 'es' else sk['status'],
        'version': sk['version'],
    }


def _has_cycle(node_ids, edges) -> bool:
    children = {n: [] for n in node_ids}
    for e in edges:
        children.setdefault(e['from'], []).append(e['to'])
    WHITE, GREY, BLACK = 0, 1, 2
    colour = {n: WHITE for n in children}

    def visit(n) -> bool:
        colour[n] = GREY
        for c in children.get(n, []):
            if colour.get(c, WHITE) == GREY:
                return True
            if colour.get(c, WHITE) == WHITE and visit(c):
                return True
        colour[n] = BLACK
        return False

    return any(colour[n] == WHITE and visit(n) for n in list(children))


def validate_proposed_edges(graph: dict, proposed, lang: str = 'en',
                            skeleton: dict | None = None) -> tuple[list, list]:
    """Split model-proposed edges into (accepted, rejected); each rejection has a reason.

    Rules:
    - only between nodes already in the graph, with a known relation;
    - no duplicate of an existing edge and no self-loop;
    - nothing descends from the Hexapla or flows out of it into a Jewish revision;
    - no Jewish revision (kaige, Aquila, Symmachus) receives an edge from the
      Hexapla or the Christian LXX tradition;
    - no cycle in the resulting graph.
    """
    sk       = skeleton or load_skeleton()
    node_ids = {n['id'] for n in graph['nodes']}
    current  = list(graph['edges'])
    accepted, rejected = [], []
    for raw in proposed or []:
        if not isinstance(raw, dict):
            continue
        e = {'from': raw.get('from'), 'to': raw.get('to'), 'relation': raw.get('relation'),
             'basis': raw.get('basis', '')}
        reason = None
        if e['from'] not in node_ids or e['to'] not in node_ids:
            reason = 'unknown_node'
        elif e['relation'] not in RELATIONS:
            reason = 'unknown_relation'
        elif e['from'] == e['to']:
            reason = 'self_loop'
        elif any(c['from'] == e['from'] and c['to'] == e['to'] for c in current):
            reason = 'duplicate'
        elif e['from'] == 'hexapla' and e['relation'] in DESCENT:
            reason = 'descends_from_hexapla'
        elif e['to'] in JEWISH_REVISIONS and e['from'] in LXX_DOWNSTREAM:
            reason = 'jewish_revision_from_lxx_tradition'
        elif _has_cycle(node_ids, current + [e]):
            reason = 'cycle'
        if reason:
            rejected.append({**e, 'reason': reason})
            continue
        e.update({'origin': 'model', 'relation_label': _pick(sk['relations'][e['relation']], lang),
                  'note': e['basis'], 'debated': True, 'sources': [], 'locus_checked': False})
        current.append(e)
        accepted.append(e)
    return accepted, rejected


def graph_for_prompt(graph: dict) -> str:
    """A compact, model-readable listing of the fixed graph."""
    lines = ['NODES (id: label, date):']
    lines += [f"- {n['id']}: {n['label']}, {n['date']}" for n in graph['nodes']]
    lines.append('EDGES (from -> to, relation):')
    lines += [f"- {e['from']} -> {e['to']}, {e['relation']}" for e in graph['edges']]
    return '\n'.join(lines)
