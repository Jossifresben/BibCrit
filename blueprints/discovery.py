"""Discovery blueprint — public-facing plain-language findings.

Surfaces analysis_plain entries from the cache where discovery_ready=True.
Content grows automatically as scholars use the analysis tools (the flywheel).

Admin toggle: POST /api/admin/discovery/flag?ref=Isaiah+7:14&ready=true&key=ADMIN_KEY
"""

import os
import random
import threading
import time
from flask import Blueprint, render_template, request, jsonify, url_for
import state
from biblical_core.claude_pipeline import PROMPT_VERSIONS, TOOL_MODELS, _detect_tool, current_rows_filter
from biblical_core.rate_limit import limiter

discovery_bp = Blueprint('discovery', __name__)

# The card and stats loaders read the whole analysis_cache table (~700 rows of
# full analysis JSON). Uncached, one /discovery view did that three times and
# each pull added ~100 MB to the process, which ran the 512 MB Render instance
# out of memory on 2026-10-09. Results are memoised for _CACHE_TTL seconds, and
# a single lock means only one thread ever rebuilds at a time.
_CACHE_TTL = 600
_cache: dict = {}
_cache_lock = threading.Lock()


def _memo(key, build):
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < _CACHE_TTL:
        return hit[1]
    with _cache_lock:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < _CACHE_TTL:
            return hit[1]
        value = build()
        _cache[key] = (time.monotonic(), value)
        return value


def _invalidate_cache() -> None:
    with _cache_lock:
        _cache.clear()


# ── Page route ─────────────────────────────────────────────────────────────

@discovery_bp.route('/discovery')
def discovery():
    lang  = request.args.get('lang', 'en')
    all_cards  = _load_all_cards(lang)
    total      = len(all_cards)
    has_more   = total > 12
    cards      = _load_discovery_cards(limit=12, lang=lang)
    stats      = _load_stats()
    return render_template('discovery.html', lang=lang, t=state.t,
                           cards=cards, has_more=has_more, total=total,
                           stats=stats)


# ── Cards API (paginated) ──────────────────────────────────────────────────

@discovery_bp.route('/api/discovery/cards')
@limiter.limit('60/minute;1000/day')
def api_discovery_cards():
    """Return a page of discovery cards as JSON for infinite-scroll / load-more."""
    try:
        offset = int(request.args.get('offset', 0))
        limit  = int(request.args.get('limit',  12))
    except ValueError:
        return jsonify({'error': 'offset and limit must be integers'}), 400

    limit   = min(limit, 50)   # cap per request
    persona = request.args.get('persona', '').strip().lower()
    lang    = request.args.get('lang', 'en')

    all_cards = _load_all_cards(lang)
    if persona in _PERSONA_TYPE_ORDER:
        order = _PERSONA_TYPE_ORDER[persona]
        all_cards = sorted(all_cards, key=lambda c: _type_rank(c, order))
    elif len(all_cards) > 1:
        tail = all_cards[1:]
        random.shuffle(tail)
        all_cards = all_cards[:1] + tail
    page      = all_cards[offset: offset + limit]
    has_more  = (offset + limit) < len(all_cards)

    return jsonify({
        'cards':    page,
        'offset':   offset,
        'limit':    limit,
        'total':    len(all_cards),
        'has_more': has_more,
    })

discovery_bp.add_url_rule('/api/v1/discovery/cards', view_func=api_discovery_cards)


# ── Public Open-Data API ───────────────────────────────────────────────────

@discovery_bp.route('/api/cache')
@limiter.limit('60/minute;1000/day')
def api_cache():
    """Public read-only endpoint for BibCrit's open analysis corpus.

    Query params (all optional):
        tool      — filter by tool: divergence | backtranslation | scribal |
                    numerical | dss | theological | patristic | genealogy
        ref       — filter by reference (case-insensitive substring match)
        discovery_ready — "true" | "false" (default: no filter)
        include_retired — "true" also returns rows from earlier prompts or models
        limit     — max records to return (default 50, max 200)
        offset    — pagination offset (default 0)

    Returns JSON:
        { total, offset, limit, has_more, records: [...] }

    Each record contains:
        cache_key, reference, tool, prompt_version, model_version,
        discovery_ready, cached_at, data
    """
    tool    = request.args.get('tool', '').strip()
    ref     = request.args.get('ref', '').strip()
    dr      = request.args.get('discovery_ready', '').strip().lower()
    include_retired = request.args.get('include_retired', '').strip().lower() == 'true'
    try:
        limit  = min(int(request.args.get('limit',  50)),  200)
        offset = max(int(request.args.get('offset',  0)),    0)
    except ValueError:
        return jsonify({'error': 'limit and offset must be integers'}), 400

    records = []

    if state.pipeline and state.pipeline._supabase:
        try:
            q = state.pipeline._supabase.table('analysis_cache') \
                .select('cache_key, reference, tool, prompt_version, model_version, discovery_ready, cached_at, data')
            if not include_retired:
                q = q.or_(current_rows_filter())
            if tool:
                q = q.eq('tool', tool)
            if dr == 'true':
                q = q.eq('discovery_ready', True)
            elif dr == 'false':
                q = q.eq('discovery_ready', False)
            if ref:
                q = q.ilike('reference', f'%{ref}%')
            result = q.range(offset, offset + limit - 1).execute()
            records = result.data or []
        except Exception as e:
            # Fall through to disk
            pass

    if not records:
        # Disk fallback
        import json as _json
        cache_dir = state.pipeline._cache_dir if state.pipeline else ''
        if cache_dir and os.path.isdir(cache_dir):
            _SKIP = {'budget.json', 'votes.json', 'quality_votes.json'}
            all_files = [f for f in os.listdir(cache_dir)
                         if f.endswith('.json') and f not in _SKIP]
            for fn in sorted(all_files):
                try:
                    with open(os.path.join(cache_dir, fn), encoding='utf-8') as fp:
                        data = _json.load(fp)
                except Exception:
                    continue
                row_tool = data.get('tool') or _detect_tool(data)
                if not include_retired and (
                        data.get('prompt_version') != PROMPT_VERSIONS.get(row_tool)
                        or (data.get('model_version') or data.get('model')) != TOOL_MODELS.get(row_tool)):
                    continue
                if tool and row_tool != tool:
                    continue
                if dr == 'true' and not data.get('discovery_ready'):
                    continue
                if dr == 'false' and data.get('discovery_ready'):
                    continue
                if ref and ref.lower() not in (data.get('reference', '') or '').lower():
                    continue
                records.append({
                    'cache_key':       fn[:-5],
                    'reference':       data.get('reference', data.get('book', '')),
                    'tool':            row_tool,
                    'prompt_version':  data.get('prompt_version', ''),
                    'model_version':   data.get('model', ''),
                    'discovery_ready': data.get('discovery_ready', False),
                    'cached_at':       data.get('cached_at', ''),
                    'data':            data,
                })

    total    = len(records)
    page     = records[offset:offset + limit] if not state.pipeline._supabase else records
    has_more = (offset + limit) < total if not state.pipeline._supabase else len(records) == limit

    return jsonify({
        'total':    total,
        'offset':   offset,
        'limit':    limit,
        'has_more': has_more,
        'records':  page,
        'license':  'Apache 2.0 — https://github.com/Jossifresben/bibcrit',
        'citation': 'Fresco Benaim, J. (2026). BibCrit: AI-assisted biblical textual criticism. ORCID:0009-0000-2026-0836',
    })

discovery_bp.add_url_rule('/api/v1/cache', view_func=api_cache)


# ── Admin API ──────────────────────────────────────────────────────────────

@discovery_bp.route('/api/admin/discovery/flag', methods=['POST'])
def admin_flag():
    """Toggle discovery_ready on a cached analysis.

    Query params:
        ref   — reference string, e.g. "Isaiah 7:14"
        ready — "true" | "false"
        key   — must match BIBCRIT_ADMIN_KEY env var
    """
    admin_key = os.environ.get('BIBCRIT_ADMIN_KEY', '')
    if not admin_key or request.args.get('key', '') != admin_key:
        return jsonify({'error': 'Unauthorized'}), 403

    ref   = request.args.get('ref', '').strip()
    ready = request.args.get('ready', 'true').lower() == 'true'

    if not ref:
        return jsonify({'error': 'ref parameter required'}), 400
    if state.pipeline is None:
        return jsonify({'error': 'Pipeline not initialized'}), 503

    updated = state.pipeline.set_discovery_ready(ref, ready)
    if not updated:
        return jsonify({'error': f'No cached analysis found for "{ref}"'}), 404

    _invalidate_cache()
    return jsonify({'reference': ref, 'discovery_ready': ready})


# ── Helpers ────────────────────────────────────────────────────────────────

def _load_all_cards(lang: str = 'en') -> list:
    """Return ALL discovery cards (no limit) for pagination.

    Priority: discovery_ready=True entries first.
    Falls back to all high-confidence entries in demo / early-content mode.
    """
    if not state.pipeline:
        return []
    lang = lang if lang in ('en', 'es') else 'en'   # bounded cache keys
    return _memo(('cards', lang), lambda: _build_all_cards(lang))


def _build_all_cards(lang: str) -> list:
    curated = state.pipeline.get_discovery_cards(min_confidence=0.6, limit=9999, lang=lang)

    if len(curated) >= 3:
        return curated

    return state.pipeline.get_all_analysis_cards(min_confidence=0.6, limit=9999, lang=lang)


_FEATURED_TYPES = {'different_vorlage', 'theological_tendency', 'scribal_error'}

_PERSONA_TYPE_ORDER = {
    'scholar': ['different_vorlage', 'theological_tendency', 'harmonization', 'scribal_error', 'omission', 'addition'],
    'phd':     ['theological_tendency', 'different_vorlage', 'harmonization', 'scribal_error', 'omission', 'addition'],
    'student': ['scribal_error', 'omission', 'addition', 'different_vorlage', 'theological_tendency', 'harmonization'],
}

def _type_rank(card, order):
    t = card.get('card_type') or card.get('divergence_type') or ''
    try:
        return order.index(t)
    except ValueError:
        return 999

def _load_discovery_cards(limit: int = 12, lang: str = 'en') -> list:
    """Return first `limit` cards for the initial page render.

    Featured card (index 0) is chosen from the most interesting divergence types:
    different_vorlage, theological_tendency, or scribal_error — these tell compelling
    stories for a general audience. Falls back to the top high-confidence card if
    none of those types are in the pool.
    The remaining cards are shuffled for variety.
    """
    all_cards = _load_all_cards(lang)
    if not all_cards:
        return []

    # Separate into interesting-type candidates vs. the rest
    interesting = [c for c in all_cards if c.get('divergence_type') in _FEATURED_TYPES]
    other       = [c for c in all_cards if c.get('divergence_type') not in _FEATURED_TYPES]

    if interesting:
        # Pick randomly from the up-to-5 highest-confidence interesting cards
        pool_size   = min(5, len(interesting))
        pool        = interesting[:pool_size]
        featured    = pool.pop(random.randrange(pool_size))
        remaining   = pool + interesting[pool_size:] + other
    else:
        # Fall back: pick from top-5 overall
        pool_size   = min(5, len(all_cards))
        pool        = all_cards[:pool_size]
        featured    = pool.pop(random.randrange(pool_size))
        remaining   = pool + all_cards[pool_size:]

    random.shuffle(remaining)
    return ([featured] + remaining)[:limit]


def _load_stats() -> dict:
    """Return aggregate stats for the hero bar."""
    if not state.pipeline:
        return {'passages': 0, 'divergences': 0}
    return _memo(('stats',), state.pipeline.get_discovery_stats)
