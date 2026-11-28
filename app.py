"""BibCrit — Biblical Textual Criticism Platform."""

import json
import logging
import os
import threading

# Load .env for local development (silently ignored if file absent or dotenv not installed)
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(__file__), '.env'), override=True)
except ImportError:
    pass

from flask import Flask

from biblical_core.rate_limit import limiter

logger = logging.getLogger(__name__)

BASE_DIR = os.path.dirname(__file__)
DATA_DIR = os.path.join(BASE_DIR, 'data')

_initialized = False
_init_lock = threading.Lock()


def create_app() -> Flask:
    app = Flask(__name__)

    from flask_compress import Compress
    Compress(app)

    limiter.init_app(app)

    from blueprints.textual import textual_bp
    from blueprints.critical import critical_bp
    from blueprints.research import research_bp
    from blueprints.discovery import discovery_bp
    from blueprints.literary import literary_bp
    from blueprints.targum import targum_bp
    from blueprints.nt_text import nt_text_bp
    from blueprints.stl import stl_bp
    from blueprints.lxx_ms import lxx_ms_bp
    from blueprints.admin import admin_bp
    from blueprints.api_v1 import api_v1_bp
    from blueprints.translation_technique import tt_bp

    app.register_blueprint(textual_bp)
    app.register_blueprint(critical_bp)
    app.register_blueprint(research_bp)
    app.register_blueprint(discovery_bp)
    app.register_blueprint(literary_bp)
    app.register_blueprint(targum_bp)
    app.register_blueprint(nt_text_bp)
    app.register_blueprint(stl_bp)
    app.register_blueprint(lxx_ms_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(api_v1_bp)
    app.register_blueprint(tt_bp)

    return app


app = create_app()


def _init() -> None:
    global _initialized
    if _initialized:
        return
    with _init_lock:
        if _initialized:
            return

        import state

        # Load i18n
        i18n_path = os.path.join(DATA_DIR, 'i18n.json')
        if os.path.exists(i18n_path):
            with open(i18n_path, 'r', encoding='utf-8') as f:
                state.i18n = json.load(f)

        # Load corpus (graceful if not yet built)
        try:
            from biblical_core.corpus import BiblicalCorpus
            state.corpus = BiblicalCorpus()
            state.corpus.set_data_dir(DATA_DIR)
            state.corpus.load_all()
        except Exception:
            logger.exception('BiblicalCorpus init failed — corpus unavailable until fixed')

        # Translation-technique data (graceful if not built)
        try:
            from translation_technique.store import TTStore
            state.tt = TTStore(os.path.join(DATA_DIR, 'tt'))
        except Exception:
            logger.exception('TTStore init failed')

        # Load Claude pipeline (graceful if no API key)
        try:
            from biblical_core.claude_pipeline import ClaudePipeline
            state.pipeline = ClaudePipeline(
                data_dir=DATA_DIR,
                api_key=os.environ.get('ANTHROPIC_API_KEY', ''),
                cap_usd=float(os.environ.get('BIBCRIT_API_CAP_USD', '10.0')),
                supabase_url=os.environ.get('SUPABASE_URL', ''),
                supabase_key=os.environ.get('SUPABASE_KEY', ''),
            )
        except Exception:
            logger.exception('ClaudePipeline init failed — analysis unavailable until fixed')

        _initialized = True


@app.before_request
def ensure_initialized():
    _init()


# ── SEO / Discovery files ──────────────────────────────────────────────────

@app.route('/robots.txt')
def robots_txt():
    from flask import Response
    content = """User-agent: *
Allow: /
Disallow: /api/

User-agent: GPTBot
Allow: /

User-agent: Claude-Web
Allow: /

User-agent: anthropic-ai
Allow: /

User-agent: PerplexityBot
Allow: /

Sitemap: https://bibcrit.app/sitemap.xml
"""
    return Response(content, mimetype='text/plain')


def _sitemap_lastmod() -> str:
    """Most recent templates/ change date (YYYY-MM-DD) for <lastmod>. A stable,
    honest signal that updates on each deploy (Render resets mtimes at checkout),
    so Google trusts it. Falls back to a fixed date if the walk fails."""
    import os
    from datetime import datetime, timezone
    try:
        tdir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'templates')
        newest = max(os.path.getmtime(os.path.join(r, f))
                     for r, _, fs in os.walk(tdir) for f in fs)
        return datetime.fromtimestamp(newest, timezone.utc).strftime('%Y-%m-%d')
    except Exception:
        return '2026-06-22'


@app.route('/sitemap.xml')
def sitemap_xml():
    from flask import Response
    # (path, priority, changefreq) — keep in sync with the public page routes
    pages = [
        ('/', '1.0', 'weekly'),
        ('/divergence', '0.9', 'weekly'),
        ('/backtranslation', '0.9', 'weekly'),
        ('/dss', '0.9', 'weekly'),
        ('/scribal', '0.9', 'weekly'),
        ('/numerical', '0.9', 'weekly'),
        ('/theological', '0.9', 'weekly'),
        ('/patristic', '0.9', 'weekly'),
        ('/genealogy', '0.9', 'weekly'),
        ('/chiasm', '0.9', 'weekly'),
        ('/source', '0.9', 'weekly'),
        ('/targum', '0.9', 'weekly'),
        ('/nt-text', '0.9', 'weekly'),
        ('/nt-ot', '0.9', 'weekly'),
        ('/lxx-witnesses', '0.9', 'weekly'),
        ('/stl', '0.9', 'weekly'),
        ('/discovery', '0.8', 'monthly'),
        ('/guide', '0.7', 'monthly'),
        ('/methods', '0.7', 'monthly'),
        ('/paper', '0.6', 'monthly'),
    ]
    lastmod = _sitemap_lastmod()
    urls = ''
    for path, priority, freq in pages:
        urls += f"""  <url>
    <loc>https://bibcrit.app{path}</loc>
    <lastmod>{lastmod}</lastmod>
    <changefreq>{freq}</changefreq>
    <priority>{priority}</priority>
    <xhtml:link rel="alternate" hreflang="en" href="https://bibcrit.app{path}"/>
    <xhtml:link rel="alternate" hreflang="es" href="https://bibcrit.app{path}?lang=es"/>
  </url>\n"""
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"
        xmlns:xhtml="http://www.w3.org/1999/xhtml">
{urls}</urlset>"""
    return Response(xml, mimetype='application/xml')


@app.route('/llms.txt')
def llms_txt():
    from flask import Response
    content = """# BibCrit

> AI-powered toolkit for biblical textual criticism. Fifteen specialized scholarly tools for analyzing divergences between the Masoretic Text (MT) and the Septuagint (LXX), profiling scribal tendencies, comparing Dead Sea Scrolls witnesses, reconstructing Hebrew Vorlagen, comparing Targum Onkelos/Jonathan against MT and LXX, analyzing NT textual traditions and variant registers, comparing the great LXX uncial codices (Vaticanus, Sinaiticus, Alexandrinus), tracing patristic citations, modeling numerical discrepancies, detecting theological revisions, visualizing manuscript genealogies, detecting chiastic literary structures, comparing documentary, supplementary and P/non-P readings of Pentateuchal passages, and mapping intertextual connections with Second Temple literature.

BibCrit streams AI analysis (powered by Anthropic Claude) directly in the browser. Frequently analyzed passages are cached and load instantly. All tools are free and openly accessible.

## Tools

- MT/LXX Divergence Analyzer: https://bibcrit.app/divergence
- Back-Translation Workbench: https://bibcrit.app/backtranslation
- DSS Bridge Tool: https://bibcrit.app/dss
- Scribal Tendency Profiler: https://bibcrit.app/scribal
- Numerical Discrepancy Modeler: https://bibcrit.app/numerical
- Theological Revision Detector: https://bibcrit.app/theological
- Patristic Citation Tracker: https://bibcrit.app/patristic
- Manuscript Genealogy: https://bibcrit.app/genealogy
- Chiasm & Literary Structure Detector: https://bibcrit.app/chiasm
- Pentateuchal Source and Redaction Analysis: https://bibcrit.app/source
- Targum Comparator (Onkelos/Jonathan): https://bibcrit.app/targum
- NT Textual Tradition Analyzer: https://bibcrit.app/nt-text
- LXX Manuscript Witnesses: https://bibcrit.app/lxx-witnesses
- Second Temple Literature Bridge: https://bibcrit.app/stl

## Languages

Available in English and Spanish. Append `?lang=es` to any URL for the Spanish interface.

## Open Data API

Full REST API for programmatic access to all analysis results.
- API endpoint: https://bibcrit.app/api/discovery
- Documentation: https://github.com/Jossifresben/BibCrit/blob/main/docs/api-reference.md

## Source & License

- GitHub: https://github.com/Jossifresben/BibCrit
- License: Apache 2.0

## Citation

Fresco Benaim, J. (2026). BibCrit: AI-assisted biblical textual criticism. https://bibcrit.app ORCID:0009-0000-2026-0836
"""
    return Response(content, mimetype='text/plain')



# Reader views chosen on the home page; ?persona= in a link selects one (see static/persona.js).
PERSONAS = ('student', 'phd', 'scholar')


@app.context_processor
def inject_globals():
    """Inject _t() translation helper, current lang, and JS i18n dict into every template."""
    from flask import request
    import state
    lang = request.args.get('lang', 'en')

    def _t(key: str) -> str:
        return state.t(key, lang)

    i18n_lang = state.i18n.get(lang, state.i18n.get('en', {})) if state.i18n else {}

    # Share previews (WhatsApp, Slack, social): the canonical URL keeps a valid lang and persona, so a link
    # sent in Spanish or for a student previews as such. Anything else in the query is dropped.
    from urllib.parse import urlencode
    url_persona = request.args.get('persona', '').strip().lower()
    url_persona = url_persona if url_persona in PERSONAS else ''
    share_args = [(k, v) for k, v in (('lang', lang if lang == 'es' else ''), ('persona', url_persona)) if v]
    og_url = 'https://bibcrit.app' + request.path + ('?' + urlencode(share_args) if share_args else '')
    return dict(_t=_t, lang=lang, i18n_lang=i18n_lang, url_persona=url_persona, og_url=og_url)


_CORS_ALLOWED_PREFIXES = (
    '/api/v1/books', '/api/v1/chapters', '/api/v1/verses',
    '/api/v1/cache', '/api/v1/discovery/cards',
    '/api/v1/export', '/api/v1/divergence/export',
    '/api/v1/scribal/export', '/api/v1/numerical/export',
    '/api/v1/votes', '/api/v1/hypothesis/votes', '/api/v1/budget',
    '/api/v1/openapi.json',
    # bare (deprecated) aliases get the same CORS posture as their v1 form
    '/api/books', '/api/chapters', '/api/verses',
    '/api/cache', '/api/discovery/cards',
    '/api/export', '/api/divergence/export',
    '/api/scribal/export', '/api/numerical/export',
    '/api/votes', '/api/hypothesis/votes', '/api/budget',
    # NOTE: the bare, non-stream /api/divergence route is intentionally absent
    # — it's Tier-1 (it calls Claude on a cache miss, same as its /stream
    # sibling), so it correctly gets no CORS, same as every other Analysis-
    # tagged route.
)


@app.after_request
def add_cors_for_open_reads(response):
    """CORS only for keyless, read-only, GET endpoints — lets a seminary or
    journal's client-side JS fetch cached results directly. Deliberately NOT
    applied to POST/vote routes or the API-key-gated analysis streams — see
    docs/superpowers/specs/2026-07-01-open-api-v1-design.md §4 CORS."""
    from flask import request
    if request.method == 'GET' and request.path.startswith(_CORS_ALLOWED_PREFIXES):
        response.headers['Access-Control-Allow-Origin'] = '*'
    return response


@app.errorhandler(429)
def rate_limit_exceeded(e):
    from flask import jsonify
    return jsonify({
        'error': 'rate_limit_exceeded',
        'message': str(e.description),
    }), 429


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5001))
    app.run(debug=True, port=port)
