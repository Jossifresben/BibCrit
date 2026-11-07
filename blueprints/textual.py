"""Textual Analysis blueprint — MT/LXX Divergence Analyzer and corpus browser API."""

import json
import os
import time
import unicodedata
import threading
from queue import Queue, Empty
import requests as _requests
from flask import Blueprint, render_template, request, jsonify, Response, stream_with_context
from biblical_core.witness_labels import apply_labels, label_manuscripts
from biblical_core.claude_pipeline import (
    DIVERGENCE_MODEL, DSS_MODEL, GENEALOGY_MODEL, NT_OT_MODEL, CACHE_META_KEYS,
    PROMPT_VERSIONS,
)
from biblical_core.ref_utils import estimate_verse_count, TOOL_VERSE_LIMITS
from biblical_core.hebrew_text import join_words
from biblical_core.nt_ot_texts import attach_forms, context_for_prompt
from biblical_core.vorlage_check import check_reconstruction, dss_for_prompt
from biblical_core.genealogy_graph import (
    build_graph, graph_for_prompt, validate_proposed_edges, load_skeleton,
)
from biblical_core.api_auth import require_api_key
from biblical_core.rate_limit import limiter, api_key_or_ip
import state



def _check_ref_length(reference: str, tool: str) -> str | None:
    """Return an error message string if the passage is too long, else None."""
    max_v = TOOL_VERSE_LIMITS.get(tool)
    if not max_v:
        return None
    est = estimate_verse_count(reference)
    if est > max_v:
        return (
            f'Passage too long (≈{est} verses estimated). '
            f'Please limit to {max_v} verses or fewer for this tool.'
        )


# ── DSS witness provenance ────────────────────────────────────────────────
# Distinguish manuscript cards whose text came from the project corpus from
# those whose siglum/reading the model supplied from its own training (i.e.
# scrolls not held in the corpus). Backend-authoritative: provenance is keyed
# to what the corpus actually provided for the verse, not to the model's claim.
def _norm_siglum(s: str) -> str:
    """Normalize a manuscript siglum for matching (fold superscripts, drop
    punctuation/case): '1QIsaᵃ', '1QIsa-a', '1QIsaa' → '1qisaa'."""
    s = unicodedata.normalize('NFKD', s or '')
    return ''.join(ch for ch in s.lower() if ch.isalnum())


def _tag_dss_provenance(cards, corpus_sigla_norm):
    """Mark each DSS card 'corpus' (text supplied from the corpus for this verse)
    or 'model' (siglum returned from the model's training, not a corpus witness)."""
    if not isinstance(cards, list):
        return cards
    for c in cards:
        if isinstance(c, dict):
            c['source'] = 'corpus' if _norm_siglum(c.get('siglum', '')) in corpus_sigla_norm else 'model'
    return cards


_votes_lock = threading.Lock()

textual_bp = Blueprint('textual', __name__)

_DIVERGENCE_PROMPT      = PROMPT_VERSIONS['divergence']
_BACKTRANSLATION_PROMPT = PROMPT_VERSIONS['backtranslation']
_DSS_PROMPT             = PROMPT_VERSIONS['dss']
_GENEALOGY_PROMPT       = PROMPT_VERSIONS['genealogy']
_NT_OT_PROMPT           = PROMPT_VERSIONS['nt_ot']

_STEPS = {
    'en': {
        'load_verse':     '📖 Loading verse text…',
        'load_genealogy': '📚 Loading genealogy data…',
        'checking_cache': '🔍 Checking analysis cache…',
        'found_cache':    '⚡ Found in cache — loading instantly',
        'found_es':       '⚡ Found in Spanish cache — loading instantly',
        'translating':    '🌐 Translating to Spanish…',
        'div_generating': 'Analyzing — new passages typically take 60–90s…',
        'bt_generating':  'Reconstructing Vorlage — new passages typically take 60–90s…',
        'dss_generating': 'Comparing DSS witnesses — this typically takes 60–90 seconds…',
        'gen_generating': 'Writing the commentary on the transmission diagram — this typically takes 60–90 seconds…',
        'nt_ot_generating': 'Analyzing NT use of OT — this typically takes 60–90 seconds…',
    },
    'es': {
        'load_verse':     '📖 Cargando texto del versículo…',
        'load_genealogy': '📚 Cargando datos genealógicos…',
        'checking_cache': '🔍 Verificando caché de análisis…',
        'found_cache':    '⚡ Encontrado en caché — cargando al instante',
        'found_es':       '⚡ Encontrado en caché español — cargando al instante',
        'translating':    '🌐 Traduciendo al español…',
        'div_generating': 'Analizando — los pasajes nuevos tardan 60–90 s…',
        'bt_generating':  'Reconstruyendo el Vorlage — los pasajes nuevos tardan 60–90 s…',
        'dss_generating': 'Comparando testigos DSS — esto tarda 60–90 segundos…',
        'gen_generating': 'Redactando el comentario del diagrama de transmisión — esto tarda 60–90 segundos…',
        'nt_ot_generating': 'Analizando el uso del AT en el NT — esto tarda 60–90 segundos…',
    },
}


def _step(lang: str, key: str) -> str:
    return _STEPS.get(lang, _STEPS['en']).get(key, _STEPS['en'].get(key, key))


def _translate_step(pipeline, lang, result, ref_or_book, tool, prompt, model):
    """Translate result to Spanish and cache it. Returns translated result (or original on error)."""
    translated = pipeline.translate_to_spanish(result, tool)
    if not translated.get('error'):
        pipeline.save_cache_es(ref_or_book, tool, prompt, model, translated)
    return translated if not translated.get('error') else result


# ── Page routes ────────────────────────────────────────────────────────────

@textual_bp.route('/')
def index():
    lang = request.args.get('lang', 'en')
    return render_template('index.html', lang=lang, t=state.t)


@textual_bp.route('/divergence')
def divergence():
    lang = request.args.get('lang', 'en')
    reference = request.args.get('ref', '')
    return render_template('divergence.html', lang=lang, reference=reference, t=state.t)


@textual_bp.route('/backtranslation')
def backtranslation():
    lang = request.args.get('lang', 'en')
    reference = request.args.get('ref', '')
    return render_template('backtranslation.html', lang=lang, reference=reference, t=state.t)


@textual_bp.route('/dss')
def dss():
    lang = request.args.get('lang', 'en')
    reference = request.args.get('ref', '')
    return render_template('dss.html', lang=lang, reference=reference, t=state.t)


@textual_bp.route('/genealogy')
def genealogy():
    book = request.args.get('book', '').strip()
    lang = request.args.get('lang', 'en')
    return render_template('genealogy.html', book=book, lang=lang, t=state.t)


@textual_bp.route('/nt-ot')
def nt_ot():
    lang      = request.args.get('lang', 'en')
    reference = request.args.get('ref', '')
    return render_template('nt_ot.html', lang=lang, reference=reference, t=state.t)


# ── Analysis API ───────────────────────────────────────────────────────────

@textual_bp.route('/api/divergence')
@limiter.limit('20/hour', key_func=api_key_or_ip)
@require_api_key
def api_divergence():
    """Run (or return cached) MT/LXX divergence analysis for a reference."""
    reference = request.args.get('ref', '').strip()
    if not reference:
        return jsonify({'error': 'ref parameter required'}), 400

    corpus   = state.corpus
    pipeline = state.pipeline

    if corpus is None or pipeline is None:
        return jsonify({'error': 'Server not ready — corpus or pipeline not initialized'}), 503

    mt_words  = corpus.get_passage_words(reference, 'MT')
    lxx_words = corpus.get_passage_words(reference, 'LXX')

    if not mt_words and not lxx_words:
        return jsonify({'error': f'No data found for "{reference}". '
                                  'Check spelling — e.g. "Isaiah 7:14"'}), 404

    mt_text  = join_words(mt_words)
    lxx_text = ' '.join(w.word_text for w in lxx_words)
    dss_text = dss_for_prompt(corpus.get_passage_words(reference, 'DSS'))

    result = pipeline.analyze_divergence(reference, mt_text, lxx_text, dss_text)

    result['mt_words']  = _words_to_dicts(mt_words)
    result['lxx_words'] = _words_to_dicts(lxx_words)
    result['reference'] = reference

    return jsonify(result)
textual_bp.add_url_rule('/api/v1/divergence', view_func=api_divergence)


# ── SSE streaming analysis ────────────────────────────────────────────────

@textual_bp.route('/api/divergence/stream')
@limiter.limit('20/hour', key_func=api_key_or_ip)
@require_api_key
def api_divergence_stream():
    """SSE endpoint: streams step-by-step progress then final result."""
    reference = request.args.get('ref', '').strip()
    lang      = request.args.get('lang', 'en')

    def generate():
        def event(type_, **kwargs):
            payload = json.dumps({'type': type_, **kwargs})
            return f'data: {payload}\n\n'

        if not reference:
            yield event('error', msg='ref parameter required')
            return
        len_err = _check_ref_length(reference, 'divergence')
        if len_err:
            yield event('error', msg=len_err)
            return

        corpus   = state.corpus
        pipeline = state.pipeline

        if corpus is None or pipeline is None:
            yield event('error', msg='Server not ready — corpus or pipeline not initialized')
            return

        # Step 1: load verse text
        yield event('step', msg=_step(lang, 'load_verse'))
        mt_words  = corpus.get_passage_words(reference, 'MT')
        lxx_words = corpus.get_passage_words(reference, 'LXX')

        if not mt_words and not lxx_words:
            yield event('error', msg=f'No data found for "{reference}". Check spelling — e.g. "Isaiah 7:14"')
            return

        mt_text  = join_words(mt_words)
        lxx_text = ' '.join(w.word_text for w in lxx_words)
        dss_text = dss_for_prompt(corpus.get_passage_words(reference, 'DSS'))

        # Emit corpus texts immediately — pure DB lookup, no Claude needed.
        yield event('section', key='_corpus', data={
            'mt_words':  _words_to_dicts(mt_words),
            'lxx_words': _words_to_dicts(lxx_words),
        })

        if lang == 'es':
            cached_es = pipeline.get_cached_es(reference, 'divergence', _DIVERGENCE_PROMPT, DIVERGENCE_MODEL)
            if cached_es:
                yield event('step', msg=_step(lang, 'found_es'))
                cached_es['mt_words']  = _words_to_dicts(mt_words)
                cached_es['lxx_words'] = _words_to_dicts(lxx_words)
                cached_es['reference'] = reference
                yield event('done', data=cached_es)
                return

        # Step 2: check cache
        yield event('step', msg=_step(lang, 'checking_cache'))
        cached = pipeline.get_cached(reference, 'divergence', _DIVERGENCE_PROMPT, DIVERGENCE_MODEL)

        if cached:
            yield event('step', msg=_step(lang, 'found_cache'))
            for _key, _val in cached.items():
                if _key not in CACHE_META_KEYS:
                    yield event('section', key=_key, data=_val)
                    time.sleep(0.04)
            result = cached
        else:
            # Step 3: call Claude
            yield event('step', msg=_step(lang, 'div_generating'))
            q = Queue()

            def _run_divergence():
                try:
                    for key, value in pipeline.stream_divergence(reference, mt_text, lxx_text, dss_text):
                        if key is None:
                            q.put(('done', None, value))
                            return
                        q.put(('section', key, value))
                    q.put(('done', None, {}))
                except Exception as exc:
                    q.put(('error', None, str(exc)))

            _t = threading.Thread(target=_run_divergence, daemon=True)
            _t.start()

            result = {}
            while True:
                try:
                    item = q.get(timeout=8)
                except Empty:
                    yield ': keepalive\n\n'
                    continue

                evt_type, key, data = item
                if evt_type == 'section':
                    result[key] = data
                    yield event('section', key=key, data=data)
                elif evt_type == 'done':
                    result = data if data else result
                    break
                elif evt_type == 'error':
                    yield event('error', msg=data)
                    return

            if result.get('parse_error'):
                yield event('error', msg='Analysis could not be parsed — please try again')
                return

        if result.get('error'):
            yield event('error', msg=result['error'])
            return

        result['mt_words']  = _words_to_dicts(mt_words)
        result['lxx_words'] = _words_to_dicts(lxx_words)
        result['reference'] = reference

        if lang == 'es':
            yield event('step', msg=_step(lang, 'translating'))
            _tr_box = [result]
            def _run_tr_div():
                _tr_box[0] = _translate_step(pipeline, lang, result, reference,
                                             'divergence', _DIVERGENCE_PROMPT, DIVERGENCE_MODEL)
                # Restore corpus word data after translation (not stored in cache)
                _tr_box[0]['mt_words']  = result['mt_words']
                _tr_box[0]['lxx_words'] = result['lxx_words']
            _tt = threading.Thread(target=_run_tr_div, daemon=True)
            _tt.start()
            while _tt.is_alive():
                _tt.join(timeout=8)
                if _tt.is_alive():
                    yield ': keepalive\n\n'
            result = _tr_box[0]

        yield event('done', data=result)

    return Response(
        stream_with_context(generate()),
        mimetype='text/event-stream',
        headers={
            'Cache-Control':    'no-cache',
            'X-Accel-Buffering': 'no',   # disable nginx buffering on Render
        },
    )
textual_bp.add_url_rule('/api/v1/divergence/stream', view_func=api_divergence_stream)


# ── Back-translation SSE stream ───────────────────────────────────────────

@textual_bp.route('/api/backtranslation/stream')
@limiter.limit('20/hour', key_func=api_key_or_ip)
@require_api_key
def api_backtranslation_stream():
    """SSE endpoint: streams Vorlage reconstruction progress then final result."""
    reference = request.args.get('ref', '').strip()
    lang      = request.args.get('lang', 'en')

    def generate():
        def event(type_, **kwargs):
            payload = json.dumps({'type': type_, **kwargs})
            return f'data: {payload}\n\n'

        if not reference:
            yield event('error', msg='ref parameter required')
            return
        len_err = _check_ref_length(reference, 'backtranslation')
        if len_err:
            yield event('error', msg=len_err)
            return

        corpus   = state.corpus
        pipeline = state.pipeline

        if corpus is None or pipeline is None:
            yield event('error', msg='Server not ready — corpus or pipeline not initialized')
            return

        # Step 1: load verse text
        yield event('step', msg=_step(lang, 'load_verse'))
        lxx_words = corpus.get_passage_words(reference, 'LXX')
        mt_words  = corpus.get_passage_words(reference, 'MT')
        dss_words = corpus.get_passage_words(reference, 'DSS')

        if not lxx_words:
            yield event('error', msg=f'No LXX data found for "{reference}". Check spelling — e.g. "Isaiah 7:14"')
            return

        lxx_text = ' '.join(w.word_text for w in lxx_words)
        mt_text  = join_words(mt_words)

        # Emit corpus texts immediately — pure DB lookup, no Claude needed.
        yield event('section', key='_corpus', data={
            'lxx_words': _words_to_dicts(lxx_words),
            'mt_words':  _words_to_dicts(mt_words),
        })

        if lang == 'es':
            cached_es = pipeline.get_cached_es(reference, 'backtranslation',
                                               _BACKTRANSLATION_PROMPT, DIVERGENCE_MODEL)
            if cached_es:
                yield event('step', msg=_step(lang, 'found_es'))
                cached_es['lxx_words'] = _words_to_dicts(lxx_words)
                cached_es['mt_words']  = _words_to_dicts(mt_words)
                cached_es['reference'] = reference
                yield event('done', data=check_reconstruction(cached_es, dss_words))
                return

        # Step 2: check cache
        yield event('step', msg=_step(lang, 'checking_cache'))
        cached = pipeline.get_cached(reference, 'backtranslation',
                                     _BACKTRANSLATION_PROMPT, DIVERGENCE_MODEL)

        if cached:
            yield event('step', msg=_step(lang, 'found_cache'))
            for _key, _val in cached.items():
                if _key not in CACHE_META_KEYS:
                    yield event('section', key=_key, data=_val)
                    time.sleep(0.04)
            result = cached
        else:
            yield event('step', msg=_step(lang, 'bt_generating'))
            q = Queue()

            def _run_backtranslation():
                try:
                    for key, value in pipeline.stream_backtranslation(reference, lxx_text, mt_text,
                                                                    dss_for_prompt(dss_words)):
                        if key is None:
                            q.put(('done', None, value))
                            return
                        q.put(('section', key, value))
                    q.put(('done', None, {}))
                except Exception as exc:
                    q.put(('error', None, str(exc)))

            _t = threading.Thread(target=_run_backtranslation, daemon=True)
            _t.start()

            result = {}
            while True:
                try:
                    item = q.get(timeout=8)
                except Empty:
                    yield ': keepalive\n\n'
                    continue

                evt_type, key, data = item
                if evt_type == 'section':
                    result[key] = data
                    yield event('section', key=key, data=data)
                elif evt_type == 'done':
                    result = data if data else result
                    break
                elif evt_type == 'error':
                    yield event('error', msg=data)
                    return

            if result.get('parse_error'):
                yield event('error', msg='Analysis could not be parsed — please try again')
                return

        if result.get('error'):
            yield event('error', msg=result['error'])
            return

        result['lxx_words'] = _words_to_dicts(lxx_words)
        result['mt_words']  = _words_to_dicts(mt_words)
        result['reference'] = reference
        check_reconstruction(result, dss_words)

        if lang == 'es':
            yield event('step', msg=_step(lang, 'translating'))
            _tr_box = [result]
            def _run_tr_bt():
                _tr_box[0] = _translate_step(pipeline, lang, result, reference,
                                             'backtranslation', _BACKTRANSLATION_PROMPT, DIVERGENCE_MODEL)
                _tr_box[0]['lxx_words'] = result['lxx_words']
                _tr_box[0]['mt_words']  = result['mt_words']
            _tt = threading.Thread(target=_run_tr_bt, daemon=True)
            _tt.start()
            while _tt.is_alive():
                _tt.join(timeout=8)
                if _tt.is_alive():
                    yield ': keepalive\n\n'
            result = _tr_box[0]

        check_reconstruction(result, dss_words)
        yield event('done', data=result)

    return Response(
        stream_with_context(generate()),
        mimetype='text/event-stream',
        headers={
            'Cache-Control':     'no-cache',
            'X-Accel-Buffering': 'no',
        },
    )
textual_bp.add_url_rule('/api/v1/backtranslation/stream', view_func=api_backtranslation_stream)


# ── DSS Bridge SSE stream ─────────────────────────────────────────────────

@textual_bp.route('/api/dss/stream')
@limiter.limit('20/hour', key_func=api_key_or_ip)
@require_api_key
def api_dss_stream():
    """SSE endpoint: streams DSS bridge analysis progress then final result."""
    reference = request.args.get('ref', '').strip()
    lang      = request.args.get('lang', 'en')

    def generate():
        def event(type_, **kwargs):
            payload = json.dumps({'type': type_, **kwargs})
            return f'data: {payload}\n\n'

        if not reference:
            yield event('error', msg='ref parameter required')
            return
        len_err = _check_ref_length(reference, 'dss')
        if len_err:
            yield event('error', msg=len_err)
            return

        corpus   = state.corpus
        pipeline = state.pipeline

        if pipeline is None:
            yield event('error', msg='Server not ready — pipeline not initialized')
            return

        # Step 1: load verse text
        yield event('step', msg=_step(lang, 'load_verse'))
        mt_text   = ''
        lxx_text  = ''
        dss_text  = ''
        sp_text   = ''
        pesh_text = ''
        vul_text  = ''
        corpus_dss_sigla: set[str] = set()
        if corpus is not None:
            mt_words   = corpus.get_passage_words(reference, 'MT')
            lxx_words  = corpus.get_passage_words(reference, 'LXX')
            dss_words  = corpus.get_passage_words(reference, 'DSS')
            sp_words   = corpus.get_passage_words(reference, 'SP')
            pesh_words = corpus.get_passage_words(reference, 'PESH')
            vul_words  = corpus.get_passage_words(reference, 'VUL')
            mt_text   = join_words(mt_words)
            lxx_text  = ' '.join(w.word_text for w in lxx_words)  if lxx_words  else ''
            dss_text  = dss_for_prompt(dss_words) if dss_words else ''
            corpus_dss_sigla = {_norm_siglum(w.manuscript) for w in dss_words}
            sp_text   = join_words(sp_words)
            pesh_text = ' '.join(w.word_text for w in pesh_words) if pesh_words else ''
            vul_text  = ' '.join(w.word_text for w in vul_words)  if vul_words  else ''

        # Emit corpus verse texts immediately — pure DB lookup, no Claude needed.
        # The client renders the verse panel while waiting for the Claude analysis.
        _early_corpus = {'mt': mt_text, 'lxx': lxx_text, 'dss': dss_text}
        if any(_early_corpus.values()):
            yield event('section', key='_corpus', data=_early_corpus)

        if lang == 'es':
            cached_es = pipeline.get_cached_es(reference, 'dss', _DSS_PROMPT, DSS_MODEL)
            if cached_es:
                yield event('step', msg=_step(lang, 'found_es'))
                cached_es['reference'] = reference
                _tag_dss_provenance(cached_es.get('dss_manuscripts'), corpus_dss_sigla)
                apply_labels(cached_es)
                yield event('done', data=cached_es)
                return

        # Step 2: check cache
        yield event('step', msg=_step(lang, 'checking_cache'))
        cached = pipeline.get_cached(reference, 'dss', _DSS_PROMPT, DSS_MODEL)

        if cached:
            yield event('step', msg=_step(lang, 'found_cache'))
            for _key, _val in cached.items():
                if _key not in CACHE_META_KEYS:
                    if _key == 'dss_manuscripts':
                        _tag_dss_provenance(_val, corpus_dss_sigla)
                        label_manuscripts(_val)
                    yield event('section', key=_key, data=_val)
                    time.sleep(0.04)
            result = cached
        else:
            yield event('step', msg=_step(lang, 'dss_generating'))
            q = Queue()

            def _run_dss():
                try:
                    for key, value in pipeline.stream_dss(reference, mt_text, lxx_text, dss_text, sp_text, pesh_text, vul_text):
                        if key is None:
                            q.put(('done', None, value))
                            return
                        q.put(('section', key, value))
                    q.put(('done', None, {}))
                except Exception as exc:
                    q.put(('error', None, str(exc)))

            _t = threading.Thread(target=_run_dss, daemon=True)
            _t.start()

            result = {}
            while True:
                try:
                    item = q.get(timeout=8)
                except Empty:
                    yield ': keepalive\n\n'
                    continue

                evt_type, key, data = item
                if evt_type == 'section':
                    result[key] = data
                    if key == 'dss_manuscripts':
                        _tag_dss_provenance(data, corpus_dss_sigla)
                        label_manuscripts(data)
                    yield event('section', key=key, data=data)
                elif evt_type == 'done':
                    result = data if data else result
                    break
                elif evt_type == 'error':
                    yield event('error', msg=data)
                    return

            if result.get('parse_error'):
                yield event('error', msg='Analysis could not be parsed — please try again')
                return

        if result.get('error'):
            yield event('error', msg=result['error'])
            return

        result['reference'] = reference
        _tag_dss_provenance(result.get('dss_manuscripts'), corpus_dss_sigla)
        # Inject live corpus texts so the client can display the verse
        # (not stored in cache — always pulled fresh from the corpus files)
        result['_corpus'] = {
            'mt':  mt_text,
            'lxx': lxx_text,
        }

        if lang == 'es':
            yield event('step', msg=_step(lang, 'translating'))
            _tr_box = [result]
            def _run_tr_dss():
                _tr_box[0] = _translate_step(pipeline, lang, result, reference,
                                             'dss', _DSS_PROMPT, DSS_MODEL)
            _tt = threading.Thread(target=_run_tr_dss, daemon=True)
            _tt.start()
            while _tt.is_alive():
                _tt.join(timeout=8)
                if _tt.is_alive():
                    yield ': keepalive\n\n'
            result = _tr_box[0]

        # After translation, so it holds whatever the translator did. Never cached.
        apply_labels(result)
        yield event('done', data=result)

    return Response(
        stream_with_context(generate()),
        mimetype='text/event-stream',
        headers={
            'Cache-Control':     'no-cache',
            'X-Accel-Buffering': 'no',
        },
    )
textual_bp.add_url_rule('/api/v1/dss/stream', view_func=api_dss_stream)


# ── Genealogy: fixed graph in code, model commentary on top ────────────────

def _genealogy_dss_sigla(book: str) -> list:
    """Scrolls of this book in BibCrit's own corpus; the only sigla the graph names."""
    if state.corpus is None:
        return []
    try:
        return state.corpus.get_manuscripts(book, 'DSS')
    except Exception:
        return []


def _genealogy_graph_section(graph: dict) -> dict:
    return {'nodes': graph['nodes'], 'edges': graph['edges'], 'notes': graph['notes'],
            'status': graph['status'], 'version': graph['version']}


def _merge_genealogy(result: dict, graph: dict, lang: str, english: dict | None = None) -> dict:
    """Attach the fixed graph and the validated model proposals to the commentary.

    Proposals are taken from the English result when there is one, so a
    translated relation or node id can never slip past the validator.
    """
    proposals = (english or result).get('proposed_edges') or []
    accepted, rejected = validate_proposed_edges(graph, proposals, lang)
    merged = dict(result)
    merged['stemma_nodes']     = graph['nodes']
    merged['stemma_edges']     = graph['edges'] + accepted
    merged['rejected_edges']   = rejected
    merged['graph_notes']      = graph['notes']
    merged['graph_status']     = graph['status']
    merged['skeleton_version'] = graph['version']
    return merged


@textual_bp.route('/genealogy/skeleton.json')
@limiter.limit('60/minute;1000/day')
def genealogy_skeleton():
    """The hand-curated graph, with its sources, exactly as the tool uses it."""
    return jsonify(load_skeleton())
textual_bp.add_url_rule('/api/v1/genealogy/skeleton', view_func=genealogy_skeleton)


# ── Genealogy SSE stream ──────────────────────────────────────────────────

@textual_bp.route('/api/genealogy/stream')
@limiter.limit('20/hour', key_func=api_key_or_ip)
@require_api_key
def api_genealogy_stream():
    """SSE endpoint: streams manuscript genealogy analysis progress then final result."""
    book = request.args.get('book', '').strip()
    lang = request.args.get('lang', 'en')

    def generate():
        def event(type_, **kwargs):
            payload = json.dumps({'type': type_, **kwargs})
            return f'data: {payload}\n\n'

        if not book:
            yield event('error', msg='book parameter required')
            return

        pipeline = state.pipeline

        if pipeline is None:
            yield event('error', msg='Server not ready — pipeline not initialized')
            return

        # Fetch first verse of the book as Vulgate grounding sample
        vul_sample_ref = f'{book} 1:1'
        vul_words      = state.corpus.get_passage_words(vul_sample_ref, 'VUL') if state.corpus else None
        vul_text       = ' '.join(w.word_text for w in vul_words) if vul_words else ''

        # The graph is deterministic: build it and show it before any model call.
        dss_sigla = _genealogy_dss_sigla(book)
        graph     = build_graph(book, lang, dss_sigla)
        yield event('section', key='stemma_graph', data=_genealogy_graph_section(graph))

        if lang == 'es':
            cached_es = pipeline.get_cached_es(book, 'genealogy', _GENEALOGY_PROMPT, GENEALOGY_MODEL)
            if cached_es:
                yield event('step', msg=_step(lang, 'found_es'))
                english = pipeline.get_cached(book, 'genealogy', _GENEALOGY_PROMPT, GENEALOGY_MODEL)
                cached_es = _merge_genealogy(cached_es, graph, lang, english)
                cached_es['book'] = book
                yield event('done', data=cached_es)
                return

        # Step 1: announce loading
        yield event('step', msg=_step(lang, 'load_genealogy'))

        # Step 2: check cache
        yield event('step', msg=_step(lang, 'checking_cache'))
        cached = pipeline.get_cached(book, 'genealogy', _GENEALOGY_PROMPT, GENEALOGY_MODEL)

        if cached:
            yield event('step', msg=_step(lang, 'found_cache'))
            for _key, _val in cached.items():
                if _key not in CACHE_META_KEYS:
                    yield event('section', key=_key, data=_val)
                    time.sleep(0.04)
            result = cached
        else:
            yield event('step', msg=_step(lang, 'gen_generating'))
            q = Queue()
            graph_text = graph_for_prompt(build_graph(book, 'en', dss_sigla))

            def _run_genealogy():
                try:
                    for key, value in pipeline.stream_genealogy(book, vul_text, graph_text,
                                                                ', '.join(dss_sigla)):
                        if key is None:
                            q.put(('done', None, value))
                            return
                        q.put(('section', key, value))
                    q.put(('done', None, {}))
                except Exception as exc:
                    q.put(('error', None, str(exc)))

            _t = threading.Thread(target=_run_genealogy, daemon=True)
            _t.start()

            result = {}
            while True:
                try:
                    item = q.get(timeout=8)
                except Empty:
                    yield ': keepalive\n\n'
                    continue

                evt_type, key, data = item
                if evt_type == 'section':
                    result[key] = data
                    yield event('section', key=key, data=data)
                elif evt_type == 'done':
                    result = data if data else result
                    break
                elif evt_type == 'error':
                    yield event('error', msg=data)
                    return

            if result.get('parse_error'):
                yield event('error', msg='Analysis could not be parsed — please try again')
                return

        if result.get('error'):
            yield event('error', msg=result['error'])
            return

        result['book'] = book
        english = result

        if lang == 'es':
            yield event('step', msg=_step(lang, 'translating'))
            _tr_box = [result]
            def _run_tr_gen():
                _tr_box[0] = _translate_step(pipeline, lang, result, book,
                                             'genealogy', _GENEALOGY_PROMPT, GENEALOGY_MODEL)
            _tt = threading.Thread(target=_run_tr_gen, daemon=True)
            _tt.start()
            while _tt.is_alive():
                _tt.join(timeout=8)
                if _tt.is_alive():
                    yield ': keepalive\n\n'
            result = _tr_box[0]

        result = _merge_genealogy(result, graph, lang, english)
        yield event('done', data=result)

    return Response(
        stream_with_context(generate()),
        mimetype='text/event-stream',
        headers={
            'Cache-Control':     'no-cache',
            'X-Accel-Buffering': 'no',
        },
    )
textual_bp.add_url_rule('/api/v1/genealogy/stream', view_func=api_genealogy_stream)


# ── Corpus browser API ─────────────────────────────────────────────────────

@textual_bp.route('/api/books')
@limiter.limit('60/minute;1000/day')
def api_books():
    tradition = request.args.get('tradition', 'MT')
    if state.corpus is None:
        return jsonify({'books': []})
    books = state.corpus.get_books(tradition)
    return jsonify({'books': books})
textual_bp.add_url_rule('/api/v1/books', view_func=api_books)


@textual_bp.route('/api/chapters')
@limiter.limit('60/minute;1000/day')
def api_chapters():
    book      = request.args.get('book', '')
    tradition = request.args.get('tradition', 'MT')
    if not book:
        return jsonify({'error': 'book parameter required'}), 400
    if state.corpus is None:
        return jsonify({'chapters': []})
    chapters = state.corpus.get_chapters(book, tradition)
    return jsonify({'chapters': chapters})
textual_bp.add_url_rule('/api/v1/chapters', view_func=api_chapters)


@textual_bp.route('/api/verses')
@limiter.limit('60/minute;1000/day')
def api_verses():
    book      = request.args.get('book', '')
    tradition = request.args.get('tradition', 'MT')
    try:
        chapter = int(request.args.get('chapter', '1'))
    except ValueError:
        return jsonify({'error': 'chapter must be an integer'}), 400
    if not book:
        return jsonify({'error': 'book parameter required'}), 400
    if state.corpus is None:
        return jsonify({'verses': []})
    verses = state.corpus.get_verse_labels(book, chapter, tradition)
    return jsonify({'verses': verses})
textual_bp.add_url_rule('/api/v1/verses', view_func=api_verses)


# ── Budget API ─────────────────────────────────────────────────────────────

@textual_bp.route('/api/budget')
@limiter.limit('60/minute;1000/day')
def api_budget():
    if state.pipeline is None:
        return jsonify({'spend_usd': 0.0, 'cap_usd': 10.0, 'pct': 0.0,
                        'month': ''})
    budget = state.pipeline.get_budget()
    cap = budget['cap_usd'] or 10.0
    pct = round((budget['spend_usd'] / cap) * 100, 1)
    budget['pct'] = pct
    return jsonify(budget)
textual_bp.add_url_rule('/api/v1/budget', view_func=api_budget)


# ── Export API ─────────────────────────────────────────────────────────────

@textual_bp.route('/api/divergence/export/sbl')
@limiter.limit('60/minute;1000/day')
def export_sbl():
    reference = request.args.get('ref', '').strip()
    if not reference:
        return jsonify({'error': 'ref parameter required'}), 400
    if state.pipeline is None:
        return jsonify({'error': 'Pipeline not initialized'}), 503
    data = state.pipeline.get_cached(
        reference, 'divergence', _DIVERGENCE_PROMPT, DIVERGENCE_MODEL
    )
    if not data:
        return jsonify({'error': f'No cached analysis for "{reference}". '
                                  'Run the Divergence Analyzer first.'}), 404
    from biblical_core.divergence import parse_claude_response, format_sbl_footnote
    records   = parse_claude_response(data, reference)
    footnotes = [format_sbl_footnote(r) for r in records]
    return jsonify({'reference': reference, 'footnotes': footnotes})
textual_bp.add_url_rule('/api/v1/divergence/export/sbl', view_func=export_sbl)


@textual_bp.route('/api/divergence/export/bibtex')
@limiter.limit('60/minute;1000/day')
def export_bibtex():
    reference = request.args.get('ref', '').strip()
    if not reference:
        return jsonify({'error': 'ref parameter required'}), 400
    if state.pipeline is None:
        return jsonify({'error': 'Pipeline not initialized'}), 503
    data = state.pipeline.get_cached(
        reference, 'divergence', _DIVERGENCE_PROMPT, DIVERGENCE_MODEL
    )
    if not data:
        return jsonify({'error': f'No cached analysis for "{reference}".'}), 404
    from biblical_core.divergence import parse_claude_response, format_bibtex
    model_version = data.get('model_version', 'Claude')
    records = parse_claude_response(data, reference)
    bibtex  = '\n\n'.join(format_bibtex(r, model_version) for r in records)
    return jsonify({'reference': reference, 'bibtex': bibtex})
textual_bp.add_url_rule('/api/v1/divergence/export/bibtex', view_func=export_bibtex)


@textual_bp.route('/api/divergence/export/ris')
@limiter.limit('60/minute;1000/day')
def export_ris():
    reference = request.args.get('ref', '').strip()
    if not reference:
        return jsonify({'error': 'ref parameter required'}), 400
    if state.pipeline is None:
        return jsonify({'error': 'Pipeline not initialized'}), 503
    data = state.pipeline.get_cached(
        reference, 'divergence', _DIVERGENCE_PROMPT, DIVERGENCE_MODEL
    )
    if not data:
        return jsonify({'error': f'No cached analysis for "{reference}". Run the Divergence Analyzer first.'}), 404
    from biblical_core.divergence import parse_claude_response, format_ris
    model_version = data.get('model_version', 'Claude')
    records = parse_claude_response(data, reference)
    ris = '\r\n\r\n'.join(format_ris(r, model_version) for r in records)
    return jsonify({'reference': reference, 'ris': ris})
textual_bp.add_url_rule('/api/v1/divergence/export/ris', view_func=export_ris)


@textual_bp.route('/api/divergence/export/tei')
@limiter.limit('60/minute;1000/day')
def export_tei():
    reference = request.args.get('ref', '').strip()
    if not reference:
        return jsonify({'error': 'ref parameter required'}), 400
    if state.pipeline is None:
        return jsonify({'error': 'Pipeline not initialized'}), 503
    data = state.pipeline.get_cached(
        reference, 'divergence', _DIVERGENCE_PROMPT, DIVERGENCE_MODEL
    )
    if not data:
        return jsonify({'error': f'No cached analysis for "{reference}". Run the Divergence Analyzer first.'}), 404
    from biblical_core.divergence import parse_claude_response, format_tei
    model_version = data.get('model_version', 'Claude')
    records = parse_claude_response(data, reference)
    tei = format_tei(records, reference, model_version, data.get('cached_at', ''))
    return jsonify({'reference': reference, 'tei': tei})
textual_bp.add_url_rule('/api/v1/divergence/export/tei', view_func=export_tei)


# ── NT Use of OT SSE stream ───────────────────────────────────────────────

# OT book names (lower-case) used to reject OT references server-side.
# Must stay in sync with OT_BOOKS in static/nt_ot.js.
_OT_BOOKS = frozenset({
    'genesis', 'exodus', 'leviticus', 'numbers', 'deuteronomy', 'joshua',
    'judges', 'ruth', '1 samuel', '2 samuel', '1 kings', '2 kings',
    '1 chronicles', '2 chronicles', 'ezra', 'nehemiah', 'esther', 'job',
    'psalm', 'psalms', 'proverbs', 'ecclesiastes', 'song of solomon',
    'song of songs', 'isaiah', 'jeremiah', 'lamentations', 'ezekiel',
    'daniel', 'hosea', 'joel', 'amos', 'obadiah', 'jonah', 'micah',
    'nahum', 'habakkuk', 'zephaniah', 'haggai', 'zechariah', 'malachi',
    # Abbreviations
    'gen', 'exo', 'exod', 'lev', 'num', 'deut', 'josh', 'judg',
    'isa', 'jer', 'ezek', 'dan', 'hos', 'mic', 'zech', 'mal',
    'psa', 'prov', 'ecc', 'neh', 'est',
    '1sam', '2sam', '1kgs', '2kgs', '1ki', '2ki', '1king', '2king',
    '1chr', '2chr', '1chron', '2chron',
})

import re as _re

def _is_ot_ref(ref: str) -> bool:
    """Return True if ref appears to be an OT passage (not NT)."""
    # Strip chapter:verse suffix then trailing chapter number
    cleaned = _re.sub(r'\s*\d+:\d+.*$', '', ref.strip())
    cleaned = _re.sub(r'\s+\d+$', '', cleaned).strip().lower()
    return cleaned in _OT_BOOKS


@textual_bp.route('/api/nt-ot/stream')
@limiter.limit('20/hour', key_func=api_key_or_ip)
@require_api_key
def api_nt_ot_stream():
    """SSE endpoint: streams NT use of OT analysis progress then final result."""
    reference = request.args.get('ref', '').strip()
    lang      = request.args.get('lang', 'en')

    def generate():
        def event(type_, **kwargs):
            payload = json.dumps({'type': type_, **kwargs})
            return f'data: {payload}\n\n'

        if not reference:
            yield event('error', msg='ref parameter required')
            return
        len_err = _check_ref_length(reference, 'nt_ot')
        if len_err:
            yield event('error', msg=len_err)
            return

        # Server-side OT reference guard (mirrors _isOtRef in nt_ot.js)
        if _is_ot_ref(reference):
            yield event('error', msg=(
                f'"{reference}" is an Old Testament reference. '
                'This tool analyzes NT passages — try Matthew 1:23, Hebrews 1:6, or Romans 15:12.'
            ))
            return

        corpus   = state.corpus
        pipeline = state.pipeline

        if corpus is None or pipeline is None:
            yield event('error', msg='Server not ready — corpus or pipeline not initialized')
            return

        # Step 1: optionally load GNT text for the NT reference
        yield event('step', msg=_step(lang, 'load_verse'))
        gnt_words = corpus.get_passage_words(reference, 'GNT')
        nt_text   = ' '.join(w.word_text for w in gnt_words) if gnt_words else ''

        # Fetch English translation (World English Bible, public domain) alongside GNT
        en_text = ''
        try:
            _api_ref = reference.replace(' ', '+')
            _resp = _requests.get(
                f'https://bible-api.com/{_api_ref}?translation=web',
                timeout=2
            )
            if _resp.ok:
                en_text = _resp.json().get('text', '').strip().replace('\n', ' ')
        except Exception:
            pass  # English gloss is optional; fail silently

        # Emit corpus texts immediately — no Claude needed for these
        if nt_text or en_text:
            yield event('section', key='_corpus', data={
                'gnt_text': nt_text,
                'en_text':  en_text,
            })

        if lang == 'es':
            cached_es = pipeline.get_cached_es(reference, 'nt_ot', _NT_OT_PROMPT, NT_OT_MODEL)
            if cached_es:
                yield event('step', msg=_step(lang, 'found_es'))
                cached_es['reference'] = reference
                yield event('done', data=attach_forms(cached_es, corpus))
                return

        # Step 2: check cache
        yield event('step', msg=_step(lang, 'checking_cache'))
        cached = pipeline.get_cached(reference, 'nt_ot', _NT_OT_PROMPT, NT_OT_MODEL)

        if cached:
            yield event('step', msg=_step(lang, 'found_cache'))
            for _key, _val in cached.items():
                if _key not in CACHE_META_KEYS:
                    yield event('section', key=_key, data=_val)
                    time.sleep(0.04)
            result = cached
        else:
            # Step 3: call Claude
            yield event('step', msg=_step(lang, 'nt_ot_generating'))
            q = Queue()

            def _run_nt_ot():
                try:
                    ot_refs = pipeline.identify_ot_references(reference, nt_text)
                    ot_context = context_for_prompt(corpus, ot_refs)
                    for key, value in pipeline.stream_nt_ot(reference, nt_text, ot_context):
                        if key is None:
                            q.put(('done', None, value))
                            return
                        q.put(('section', key, value))
                    q.put(('done', None, {}))
                except Exception as exc:
                    q.put(('error', None, str(exc)))

            _t = threading.Thread(target=_run_nt_ot, daemon=True)
            _t.start()

            result = {}
            while True:
                try:
                    item = q.get(timeout=8)
                except Empty:
                    yield ': keepalive\n\n'
                    continue

                evt_type, key, data = item
                if evt_type == 'section':
                    result[key] = data
                    yield event('section', key=key, data=data)
                elif evt_type == 'done':
                    result = data if data else result
                    break
                elif evt_type == 'error':
                    yield event('error', msg=data)
                    return

            if result.get('parse_error'):
                yield event('error', msg='Analysis could not be parsed — please try again')
                return

        if result.get('error'):
            yield event('error', msg=result['error'])
            return

        result['reference'] = reference
        result['nt_text']   = nt_text   # GNT verse text for display

        if lang == 'es':
            yield event('step', msg=_step(lang, 'translating'))
            _tr_box = [result]
            def _run_tr_nt_ot():
                try:
                    _tr_box[0] = _translate_step(pipeline, lang, result, reference,
                                                 'nt_ot', _NT_OT_PROMPT, NT_OT_MODEL)
                except Exception:
                    pass  # _tr_box[0] retains English result as fallback
            _tt = threading.Thread(target=_run_tr_nt_ot, daemon=True)
            _tt.start()
            while _tt.is_alive():
                _tt.join(timeout=8)
                if _tt.is_alive():
                    yield ': keepalive\n\n'
            result = _tr_box[0] or result

        yield event('done', data=attach_forms(result, corpus))

    return Response(
        stream_with_context(generate()),
        mimetype='text/event-stream',
        headers={
            'Cache-Control':    'no-cache',
            'X-Accel-Buffering': 'no',
        },
    )
textual_bp.add_url_rule('/api/v1/nt-ot/stream', view_func=api_nt_ot_stream)


# ── Result quality vote API ────────────────────────────────────────────────

@textual_bp.route('/api/vote', methods=['POST'])
@limiter.limit('20/hour')
def api_vote():
    """Record a quality vote (upvote=1, downvote=-1, remove=0) for a tool result."""
    try:
        body = request.get_json(force=True) or {}
        ref   = str(body.get('reference', ''))[:200]
        tool  = str(body.get('tool', ''))[:50]
        value = int(body.get('value', 0))
        if value not in (-1, 0, 1):
            return jsonify({'error': 'value must be -1, 0, or 1'}), 400
        quality_votes_path = _votes_path().replace('votes.json', 'quality_votes.json')
        with _votes_lock:
            try:
                with open(quality_votes_path, 'r', encoding='utf-8') as f:
                    quality_votes = json.load(f)
            except (FileNotFoundError, json.JSONDecodeError):
                quality_votes = {}
            key = f'{tool}:{ref}'
            if value == 0:
                quality_votes.pop(key, None)
            else:
                quality_votes[key] = quality_votes.get(key, 0) + value
            os.makedirs(os.path.dirname(quality_votes_path), exist_ok=True)
            with open(quality_votes_path, 'w', encoding='utf-8') as f:
                json.dump(quality_votes, f, ensure_ascii=False, indent=2)
        return jsonify({'ok': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500
textual_bp.add_url_rule('/api/v1/vote', view_func=api_vote, methods=['POST'])


# ── Result quality votes GET ──────────────────────────────────────────────

@textual_bp.route('/api/votes')
@limiter.limit('60/minute;1000/day')
def api_votes():
    """Return aggregate vote counts for a tool+reference pair."""
    ref  = request.args.get('ref',  '').strip()[:200]
    tool = request.args.get('tool', '').strip()[:50]
    quality_votes_path = os.path.join(
        os.path.dirname(os.path.dirname(__file__)), 'data', 'cache', 'quality_votes.json'
    )
    try:
        with open(quality_votes_path, 'r') as f:
            votes = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        votes = {}
    key_up   = f'{tool}:{ref}:up'
    key_down = f'{tool}:{ref}:down'
    # Also check the aggregated format stored by api_vote
    val = votes.get(f'{tool}:{ref}', 0)
    upvotes   = max(0, val) if val > 0 else votes.get(key_up, 0)
    downvotes = max(0, -val) if val < 0 else votes.get(key_down, 0)
    return jsonify({'tool': tool, 'reference': ref, 'upvotes': upvotes, 'downvotes': downvotes})
textual_bp.add_url_rule('/api/v1/votes', view_func=api_votes)


# ── Generic export API ─────────────────────────────────────────────────────

# Tools whose URL route differs from their internal tool name.
_TOOL_ROUTE_OVERRIDES = {
    'nt_text':         'nt-text',
    'nt_ot':           'nt-ot',
    'lxx_ms_variants': 'lxx-witnesses',
}


@textual_bp.route('/api/export/sbl')
@limiter.limit('60/minute;1000/day')
def export_generic_sbl():
    """Generic SBL footnote export for any tool."""
    ref  = request.args.get('ref', '').strip() or request.args.get('book', '').strip()
    tool = request.args.get('tool', '').strip()
    if not ref or not tool:
        return jsonify({'error': 'ref/book and tool parameters required'}), 400
    if state.pipeline is None:
        return jsonify({'error': 'Pipeline not initialized'}), 503

    route = _TOOL_ROUTE_OVERRIDES.get(tool, tool)
    year = '2026'
    footnote = (
        f'BibCrit, s.v. "{ref}" ({tool} analysis), '
        f'accessed {year}, https://bibcrit.app/{route}?ref={ref.replace(" ", "+")}, '
        f'powered by Anthropic Claude. '
        f'Jossi Fresco Benaim, ORCID: 0009-0000-2026-0836. '
        f'DOI: https://doi.org/10.5281/zenodo.19358424.'
    )
    return jsonify({'reference': ref, 'tool': tool, 'footnote': footnote, 'footnotes': [footnote]})
textual_bp.add_url_rule('/api/v1/export/sbl', view_func=export_generic_sbl)


@textual_bp.route('/api/export/bibtex')
@limiter.limit('60/minute;1000/day')
def export_generic_bibtex():
    """Generic BibTeX export for any tool."""
    ref  = request.args.get('ref', '').strip() or request.args.get('book', '').strip()
    tool = request.args.get('tool', '').strip()
    if not ref or not tool:
        return jsonify({'error': 'ref/book and tool parameters required'}), 400

    # Try to get model version from cache
    model_version = 'Claude'
    if state.pipeline:
        try:
            from biblical_core import claude_pipeline as _cp
            # Rebuild the cache key from the registry to read back the stored
            # model_version for the citation note.
            _model_map = _cp.TOOL_MODELS
            _pv_map    = _cp.PROMPT_VERSIONS
            _model  = _model_map.get(tool, _cp.DIVERGENCE_MODEL)
            _pv     = _pv_map.get(tool, 'v1')
            cached  = state.pipeline.get_cached(ref, tool, _pv, _model)
            if cached and cached.get('model_version'):
                model_version = cached['model_version']
        except Exception:
            pass

    route = _TOOL_ROUTE_OVERRIDES.get(tool, tool)
    import re as _re
    key = _re.sub(r'[^a-zA-Z0-9]', '', ref) + tool.capitalize() + '2026'
    bibtex = (
        f'@misc{{{key},\n'
        f'  author       = {{Fresco Benaim, Jossi}},\n'
        f'  orcid        = {{ORCID: 0009-0000-2026-0836}},\n'
        f'  title        = {{{{BibCrit {tool.title()} analysis of {ref}}}}},\n'
        f'  year         = {{2026}},\n'
        f'  howpublished = {{\\url{{https://bibcrit.app/{route}?ref={ref.replace(" ", "+")}}}}},\n'
        f'  doi          = {{10.5281/zenodo.19358424}},\n'
        f'  note         = {{Powered by {model_version}}},\n'
        f'}}'
    )
    return jsonify({'reference': ref, 'tool': tool, 'bibtex': bibtex})
textual_bp.add_url_rule('/api/v1/export/bibtex', view_func=export_generic_bibtex)


# ── Hypothesis voting API ──────────────────────────────────────────────────

@textual_bp.route('/api/hypothesis/votes')
@limiter.limit('60/minute;1000/day')
def hypothesis_votes():
    """Return upvote/downvote counts for a reference."""
    ref = request.args.get('ref', '').strip()
    if not ref:
        return jsonify({'error': 'ref required'}), 400
    counts = _get_votes(ref)
    return jsonify(counts)
textual_bp.add_url_rule('/api/v1/hypothesis/votes', view_func=hypothesis_votes)


@textual_bp.route('/api/hypothesis/vote', methods=['POST'])
@limiter.limit('20/hour')
def hypothesis_vote():
    """Cast or retract a vote. direction=up|down, action=cast|retract."""
    ref       = request.args.get('ref', '').strip()
    direction = request.args.get('direction', '')   # 'up' or 'down'
    action    = request.args.get('action', 'cast')  # 'cast' or 'retract'

    if not ref or direction not in ('up', 'down'):
        return jsonify({'error': 'ref and direction (up|down) required'}), 400

    delta = 1 if action == 'cast' else -1
    counts = _record_vote(ref, direction, delta)
    return jsonify(counts)
textual_bp.add_url_rule('/api/v1/hypothesis/vote', view_func=hypothesis_vote, methods=['POST'])


def _votes_path() -> str:
    """Path to the disk-based votes store."""
    if state.pipeline:
        return os.path.join(state.pipeline.cache_dir, 'votes.json')
    return os.path.join('data', 'cache', 'votes.json')


def _get_votes(ref: str) -> dict:
    """Return {upvotes, downvotes} for ref. Tries Supabase first, falls back to disk."""
    sb = getattr(state.pipeline, '_supabase', None) if state.pipeline else None
    if sb:
        try:
            result = sb.table('hypothesis_votes').select('upvotes,downvotes') \
                       .eq('reference', ref).limit(1).execute()
            if result.data:
                row = result.data[0]
                return {'upvotes': row['upvotes'], 'downvotes': row['downvotes']}
        except Exception:
            pass  # fall through to disk

    # Disk fallback
    store = _load_votes_store()
    row = store.get(ref, {'upvotes': 0, 'downvotes': 0})
    return {'upvotes': row['upvotes'], 'downvotes': row['downvotes']}


def _record_vote(ref: str, direction: str, delta: int) -> dict:
    """Atomically increment/decrement a vote. Returns updated counts."""
    with _votes_lock:
        current = _get_votes(ref)
        if direction == 'up':
            new_up   = max(0, current['upvotes']   + delta)
            new_down = current['downvotes']
        else:
            new_up   = current['upvotes']
            new_down = max(0, current['downvotes'] + delta)

        updated = {'upvotes': new_up, 'downvotes': new_down}

        # Write to Supabase
        sb = getattr(state.pipeline, '_supabase', None) if state.pipeline else None
        if sb:
            try:
                from datetime import datetime
                sb.table('hypothesis_votes').upsert({
                    'reference':  ref,
                    'upvotes':    new_up,
                    'downvotes':  new_down,
                    'updated_at': datetime.utcnow().isoformat(),
                }).execute()
            except Exception:
                pass

        # Always write disk fallback
        store = _load_votes_store()
        store[ref] = updated
        _save_votes_store(store)

        return updated


def _load_votes_store() -> dict:
    path = _votes_path()
    if os.path.exists(path):
        try:
            with open(path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def _save_votes_store(store: dict) -> None:
    path = _votes_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(store, f, ensure_ascii=False, indent=2)


# ── Helpers ────────────────────────────────────────────────────────────────

def _words_to_dicts(words) -> list:
    return [
        {
            'position': w.position,
            'word_text': w.word_text,
            'lemma': w.lemma,
            'morph': w.morph,
            'strong': w.strong,
        }
        for w in words
    ]
