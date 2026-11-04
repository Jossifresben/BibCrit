"""Literary Analysis blueprint — Chiasm Detector and Source Criticism Tool."""

import json
import time
import threading
from queue import Queue, Empty
from flask import Blueprint, render_template, request, Response, stream_with_context
from biblical_core.chiasm_check import check_structure
from biblical_core.hebrew_text import join_words
from biblical_core.claude_pipeline import CHIASM_MODEL, SOURCE_MODEL, CACHE_META_KEYS, PROMPT_VERSIONS
from biblical_core.ref_utils import estimate_verse_count, is_pentateuch_reference, TOOL_VERSE_LIMITS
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

literary_bp = Blueprint('literary', __name__)

_CHIASM_PROMPT = PROMPT_VERSIONS['chiasm']
_SOURCE_PROMPT = PROMPT_VERSIONS['source']

_STEPS = {
    'en': {
        'load_verse':        '📖 Loading passage text…',
        'checking_cache':    '🔍 Checking analysis cache…',
        'found_cache':       '⚡ Found in cache — loading instantly',
        'found_es':          '⚡ Found in Spanish cache — loading instantly',
        'translating':       '🌐 Translating to Spanish…',
        'chiasm_generating': 'Detecting literary structure — this typically takes 60–90 seconds…',
        'source_generating': 'Reading the passage under three models of composition — this typically takes 60–90 seconds…',
        'not_pentateuch':    'This tool covers the Pentateuch (Genesis–Deuteronomy) only. Its three models of composition do not apply elsewhere.',
    },
    'es': {
        'load_verse':        '📖 Cargando texto del pasaje…',
        'checking_cache':    '🔍 Verificando caché de análisis…',
        'found_cache':       '⚡ Encontrado en caché — cargando al instante',
        'found_es':          '⚡ Encontrado en caché español — cargando al instante',
        'translating':       '🌐 Traduciendo al español…',
        'chiasm_generating': 'Detectando estructura literaria — esto tarda 60–90 segundos…',
        'source_generating': 'Leyendo el pasaje según tres modelos de composición — esto tarda 60–90 segundos…',
        'not_pentateuch':    'Esta herramienta abarca solo el Pentateuco (Génesis–Deuteronomio). Sus tres modelos de composición no se aplican a otros libros.',
    },
}


def _step(lang: str, key: str) -> str:
    return _STEPS.get(lang, _STEPS['en']).get(key, _STEPS['en'].get(key, key))


def _restore_source_labels(english: dict, translated: dict) -> dict:
    """Put back the machine-readable fields the translator may have translated."""
    en_readings = english.get('readings') or []
    es_readings = translated.get('readings') or []
    if len(en_readings) != len(es_readings):
        return translated
    for en_r, es_r in zip(en_readings, es_readings):
        es_r['model'] = en_r.get('model')
        en_units, es_units = en_r.get('units') or [], es_r.get('units') or []
        if len(en_units) == len(es_units):
            for en_u, es_u in zip(en_units, es_units):
                es_u['layer'], es_u['status'] = en_u.get('layer'), en_u.get('status')
    en_obs, es_obs = english.get('observations') or [], translated.get('observations') or []
    if len(en_obs) == len(es_obs):
        for en_o, es_o in zip(en_obs, es_obs):
            es_o['feature'] = en_o.get('feature')
    return translated


def _translate_step(pipeline, lang, result, ref_or_book, tool, prompt, model):
    """Translate result to Spanish and cache it. Returns translated result (or original on error)."""
    translated = pipeline.translate_to_spanish(result, tool)
    if tool == 'source' and translated is not result:
        translated = _restore_source_labels(result, translated)
    if not translated.get('error'):
        pipeline.save_cache_es(ref_or_book, tool, prompt, model, translated)
    return translated if not translated.get('error') else result


# ── Page routes ────────────────────────────────────────────────────────────

@literary_bp.route('/chiasm')
def chiasm():
    lang      = request.args.get('lang', 'en')
    reference = request.args.get('ref', '')
    return render_template('chiasm.html', lang=lang, reference=reference, t=state.t)


@literary_bp.route('/source')
def source():
    lang      = request.args.get('lang', 'en')
    reference = request.args.get('ref', '')
    return render_template('source.html', lang=lang, reference=reference, t=state.t)


def _with_structure_check(result: dict, reference: str) -> dict:
    """Computed on every response and never cached, so a stored proposal gets the current check."""
    result['structure_check'] = check_structure(result, reference, state.corpus)
    return result


# ── SSE streaming endpoints ────────────────────────────────────────────────

@literary_bp.route('/api/chiasm/stream')
@limiter.limit('20/hour', key_func=api_key_or_ip)
@require_api_key
def api_chiasm_stream():
    """SSE endpoint: streams chiasm detection progress then final result."""
    reference = request.args.get('ref', '').strip()
    lang      = request.args.get('lang', 'en')

    def generate():
        def event(type_, **kwargs):
            payload = json.dumps({'type': type_, **kwargs})
            return f'data: {payload}\n\n'

        if not reference:
            yield event('error', msg='ref parameter required')
            return
        len_err = _check_ref_length(reference, 'chiasm')
        if len_err:
            yield event('error', msg=len_err)
            return

        corpus   = state.corpus
        pipeline = state.pipeline

        if corpus is None or pipeline is None:
            yield event('error', msg='Server not ready — corpus or pipeline not initialized')
            return

        # Step 1: optionally load MT text for context
        yield event('step', msg=_step(lang, 'load_verse'))
        mt_words = corpus.get_passage_words(reference, 'MT')
        mt_text  = join_words(mt_words)

        if lang == 'es':
            cached_es = pipeline.get_cached_es(reference, 'chiasm', _CHIASM_PROMPT, CHIASM_MODEL)
            if cached_es:
                yield event('step', msg=_step(lang, 'found_es'))
                cached_es['reference'] = reference
                yield event('done', data=_with_structure_check(cached_es, reference))
                return

        # Step 2: check cache
        yield event('step', msg=_step(lang, 'checking_cache'))
        cached = pipeline.get_cached(reference, 'chiasm', _CHIASM_PROMPT, CHIASM_MODEL)

        if cached:
            yield event('step', msg=_step(lang, 'found_cache'))
            for _key, _val in cached.items():
                if _key not in CACHE_META_KEYS:
                    yield event('section', key=_key, data=_val)
                    time.sleep(0.04)
            result = cached
        else:
            # Step 3: call Claude
            yield event('step', msg=_step(lang, 'chiasm_generating'))
            q = Queue()

            def _run_chiasm():
                try:
                    for key, value in pipeline.stream_chiasm(reference, mt_text):
                        if key is None:
                            q.put(('done', None, value))
                            return
                        q.put(('section', key, value))
                    q.put(('done', None, {}))
                except Exception as exc:
                    q.put(('error', None, str(exc)))

            _t = threading.Thread(target=_run_chiasm, daemon=True)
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

        if lang == 'es':
            yield event('step', msg=_step(lang, 'translating'))
            _tr_box = [result]
            def _run_tr_chiasm():
                _tr_box[0] = _translate_step(pipeline, lang, result, reference,
                                              'chiasm', _CHIASM_PROMPT, CHIASM_MODEL)
            _tt = threading.Thread(target=_run_tr_chiasm, daemon=True)
            _tt.start()
            while _tt.is_alive():
                _tt.join(timeout=8)
                if _tt.is_alive():
                    yield ': keepalive\n\n'
            result = _tr_box[0] or result

        yield event('done', data=_with_structure_check(result, reference))

    return Response(
        stream_with_context(generate()),
        mimetype='text/event-stream',
        headers={
            'Cache-Control':    'no-cache',
            'X-Accel-Buffering': 'no',
        },
    )
literary_bp.add_url_rule('/api/v1/chiasm/stream', view_func=api_chiasm_stream)


@literary_bp.route('/api/source/stream')
@limiter.limit('20/hour', key_func=api_key_or_ip)
@require_api_key
def api_source_stream():
    """SSE endpoint: streams source criticism analysis progress then final result."""
    reference = request.args.get('ref', '').strip()
    lang      = request.args.get('lang', 'en')

    def generate():
        def event(type_, **kwargs):
            payload = json.dumps({'type': type_, **kwargs})
            return f'data: {payload}\n\n'

        if not reference:
            yield event('error', msg='ref parameter required')
            return
        len_err = _check_ref_length(reference, 'source')
        if len_err:
            yield event('error', msg=len_err)
            return
        if not is_pentateuch_reference(reference):
            yield event('error', msg=_step(lang, 'not_pentateuch'))
            return

        corpus   = state.corpus
        pipeline = state.pipeline

        if corpus is None or pipeline is None:
            yield event('error', msg='Server not ready — corpus or pipeline not initialized')
            return

        # Step 1: optionally load MT text for context
        yield event('step', msg=_step(lang, 'load_verse'))
        mt_words = corpus.get_passage_words(reference, 'MT')
        mt_text  = ' '.join(w.word_text for w in mt_words) if mt_words else ''

        if lang == 'es':
            cached_es = pipeline.get_cached_es(reference, 'source', _SOURCE_PROMPT, SOURCE_MODEL)
            if cached_es:
                yield event('step', msg=_step(lang, 'found_es'))
                cached_es['reference'] = reference
                yield event('done', data=cached_es)
                return

        # Step 2: check cache
        yield event('step', msg=_step(lang, 'checking_cache'))
        cached = pipeline.get_cached(reference, 'source', _SOURCE_PROMPT, SOURCE_MODEL)

        if cached:
            yield event('step', msg=_step(lang, 'found_cache'))
            for _key, _val in cached.items():
                if _key not in CACHE_META_KEYS:
                    yield event('section', key=_key, data=_val)
                    time.sleep(0.04)
            result = cached
        else:
            # Step 3: call Claude
            yield event('step', msg=_step(lang, 'source_generating'))
            q = Queue()

            def _run_source():
                try:
                    for key, value in pipeline.stream_source(reference, mt_text):
                        if key is None:
                            q.put(('done', None, value))
                            return
                        q.put(('section', key, value))
                    q.put(('done', None, {}))
                except Exception as exc:
                    q.put(('error', None, str(exc)))

            _t = threading.Thread(target=_run_source, daemon=True)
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

        if lang == 'es':
            yield event('step', msg=_step(lang, 'translating'))
            _tr_box = [result]
            def _run_tr_source():
                _tr_box[0] = _translate_step(pipeline, lang, result, reference,
                                              'source', _SOURCE_PROMPT, SOURCE_MODEL)
            _tt = threading.Thread(target=_run_tr_source, daemon=True)
            _tt.start()
            while _tt.is_alive():
                _tt.join(timeout=8)
                if _tt.is_alive():
                    yield ': keepalive\n\n'
            result = _tr_box[0] or result

        yield event('done', data=result)

    return Response(
        stream_with_context(generate()),
        mimetype='text/event-stream',
        headers={
            'Cache-Control':    'no-cache',
            'X-Accel-Buffering': 'no',
        },
    )
literary_bp.add_url_rule('/api/v1/source/stream', view_func=api_source_stream)
