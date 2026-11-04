"""LXX Manuscript Witnesses blueprint — /lxx-witnesses page and /api/lxx-ms/stream SSE endpoint."""

import json
import time
import threading
from queue import Queue, Empty
from flask import Blueprint, render_template, request, Response, stream_with_context
from biblical_core.claude_pipeline import LXX_MS_MODEL, CACHE_META_KEYS, PROMPT_VERSIONS
from biblical_core.ref_utils import estimate_verse_count, TOOL_VERSE_LIMITS
from biblical_core.api_auth import require_api_key
from biblical_core.uncial_coverage import apply_coverage
from biblical_core.rate_limit import limiter, api_key_or_ip
import state


lxx_ms_bp = Blueprint('lxx_ms', __name__)

_LXX_MS_PROMPT = PROMPT_VERSIONS['lxx_ms_variants']

_STEPS = {
    'en': {
        'load_verse':     '📖 Loading verse text…',
        'checking_cache': '🔍 Checking analysis cache…',
        'found_cache':    '⚡ Found in cache — loading instantly',
        'found_es':       '⚡ Found in Spanish cache — loading instantly',
        'generating':     'Analyzing manuscript witnesses — this typically takes 60–90 seconds…',
        'translating':    '🌐 Translating to Spanish…',
    },
    'es': {
        'load_verse':     '📖 Cargando texto del versículo…',
        'checking_cache': '🔍 Verificando caché de análisis…',
        'found_cache':    '⚡ Encontrado en caché — cargando al instante',
        'found_es':       '⚡ Encontrado en caché español — cargando al instante',
        'generating':     'Analizando testigos manuscritos — esto tarda 60–90 segundos…',
        'translating':    '🌐 Traduciendo al español…',
    },
}


def _step(lang: str, key: str) -> str:
    return _STEPS.get(lang, _STEPS['en']).get(key, _STEPS['en'].get(key, key))


def _check_ref_length(reference: str) -> str | None:
    max_v = TOOL_VERSE_LIMITS.get('lxx_ms_variants')
    if not max_v:
        return None
    est = estimate_verse_count(reference)
    if est > max_v:
        return (
            f'Passage too long (≈{est} verses estimated). '
            f'Please limit to {max_v} verses or fewer for this tool.'
        )
    return None


# ── Page route ──────────────────────────────────────────────────────────────

@lxx_ms_bp.route('/lxx-witnesses')
def lxx_witnesses():
    lang      = request.args.get('lang', 'en')
    reference = request.args.get('ref', '')
    return render_template('lxx_witnesses.html', lang=lang, reference=reference, t=state.t)


# ── SSE stream ──────────────────────────────────────────────────────────────

@lxx_ms_bp.route('/api/lxx-ms/stream')
@limiter.limit('20/hour', key_func=api_key_or_ip)
@require_api_key
def api_lxx_ms_stream():
    reference = request.args.get('ref', '').strip()
    lang      = request.args.get('lang', 'en')

    def generate():
        def event(type_, **kwargs):
            payload = json.dumps({'type': type_, **kwargs})
            return f'data: {payload}\n\n'

        if not reference:
            yield event('error', msg='ref parameter required')
            return

        len_err = _check_ref_length(reference)
        if len_err:
            yield event('error', msg=len_err)
            return

        corpus   = state.corpus
        pipeline = state.pipeline

        if corpus is None or pipeline is None:
            yield event('error', msg='Server not ready — corpus or pipeline not initialized')
            return

        # No tradition gate: the LXX covers OT + deuterocanon, and the prompt
        # handles any reference (including non-LXX) honestly.

        # Step 1: load LXX (Rahlfs) text where available — display only.
        yield event('step', msg=_step(lang, 'load_verse'))
        lxx_words = corpus.get_passage_words(reference, 'LXX')
        lxx_text  = ' '.join(w.word_text for w in lxx_words) if lxx_words else ''

        # Emit corpus text immediately — pure DB lookup, no Claude needed.
        if lxx_text:
            yield event('section', key='_corpus', data={'lxx_text': lxx_text})

        if lang == 'es':
            cached_es = pipeline.get_cached_es(reference, 'lxx_ms_variants', _LXX_MS_PROMPT, LXX_MS_MODEL)
            if cached_es:
                yield event('step', msg=_step(lang, 'found_es'))
                cached_es['lxx_text'] = lxx_text
                yield event('done', data=apply_coverage(cached_es, reference))
                return

        # Step 2: check English cache
        yield event('step', msg=_step(lang, 'checking_cache'))
        cached = pipeline.get_cached(reference, 'lxx_ms_variants', _LXX_MS_PROMPT, LXX_MS_MODEL)

        if cached:
            yield event('step', msg=_step(lang, 'found_cache'))
            for _key, _val in cached.items():
                if _key not in CACHE_META_KEYS:
                    yield event('section', key=_key, data=_val)
                    time.sleep(0.04)
            result = cached
        else:
            # Step 3: call Claude
            yield event('step', msg=_step(lang, 'generating'))
            q = Queue()

            def _run_lxx_ms():
                try:
                    for key, value in pipeline.stream_lxx_ms(reference, lxx_text):
                        if key is None:
                            q.put(('done', None, value))
                            return
                        q.put(('section', key, value))
                    q.put(('done', None, {}))
                except Exception as exc:
                    q.put(('error', None, str(exc)))

            _t = threading.Thread(target=_run_lxx_ms, daemon=True)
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

        result['lxx_text'] = lxx_text

        if lang == 'es':
            yield event('step', msg=_step(lang, 'translating'))
            _tr_box = [result]

            def _run_tr():
                from blueprints.textual import _translate_step
                translated = _translate_step(pipeline, lang, result, reference,
                                             'lxx_ms_variants', _LXX_MS_PROMPT, LXX_MS_MODEL)
                translated['lxx_text'] = result['lxx_text']
                _tr_box[0] = translated

            _tt = threading.Thread(target=_run_tr, daemon=True)
            _tt.start()
            while _tt.is_alive():
                _tt.join(timeout=8)
                if _tt.is_alive():
                    yield ': keepalive\n\n'
            result = _tr_box[0]

        yield event('done', data=apply_coverage(result, reference))

    return Response(
        stream_with_context(generate()),
        mimetype='text/event-stream',
        headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'},
    )
lxx_ms_bp.add_url_rule('/api/v1/lxx-ms/stream', view_func=api_lxx_ms_stream)
