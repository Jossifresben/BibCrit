"""Claude API pipeline with Supabase caching and budget tracking.

Cache key = sha256(reference | tool | prompt_version | model_version)
Budget: supabase `budget` table tracks monthly spend in USD.
Falls back to disk cache (data/cache/) if Supabase is unavailable.
"""

from biblical_core.uncial_coverage import coverage_for_prompt
import hashlib
import json
import os
import re
import threading
import time
from queue import Queue, Empty
from datetime import datetime
from biblical_core.json_stream import extract_next_section

DIVERGENCE_MODEL  = 'claude-opus-4-7'
SCRIBAL_MODEL     = 'claude-opus-4-7'
NUMERICAL_MODEL   = 'claude-opus-4-7'
DSS_MODEL         = 'claude-opus-4-7'
THEOLOGICAL_MODEL = 'claude-opus-4-7'
PATRISTIC_MODEL   = 'claude-opus-4-7'
GENEALOGY_MODEL   = 'claude-opus-4-7'
NT_OT_MODEL       = 'claude-opus-4-7'
CHIASM_MODEL      = 'claude-opus-4-7'
SOURCE_MODEL      = 'claude-opus-4-7'
TARGUM_MODEL      = 'claude-opus-4-7'
NT_TEXT_MODEL     = 'claude-opus-4-7'
STL_MODEL         = 'claude-opus-4-7'
LXX_MS_MODEL      = 'claude-opus-4-7'

# Single source of truth for each tool's current prompt version and model.
# Cache keys, the blueprints and the Discovery filter all read from here, so
# bumping a prompt means editing this table only.
PROMPT_VERSIONS = {
    'divergence':      'v3',
    'backtranslation': 'v2',
    'scribal':         'v2',
    'numerical':       'v4',
    'dss':             'v14',
    'theological':     'v3',
    'patristic':       'v4',
    'genealogy':       'v4',
    'targum':          'v2',
    'nt_text':         'v3',
    'lxx_ms_variants': 'v2',
    'stl':             'v2',
    'nt_ot':           'v2',
    'chiasm':          'v2',
    'source':          'v2',
}

TOOL_MODELS = {
    'divergence':      DIVERGENCE_MODEL,
    'backtranslation': DIVERGENCE_MODEL,
    'scribal':         SCRIBAL_MODEL,
    'numerical':       NUMERICAL_MODEL,
    'dss':             DSS_MODEL,
    'theological':     THEOLOGICAL_MODEL,
    'patristic':       PATRISTIC_MODEL,
    'genealogy':       GENEALOGY_MODEL,
    'targum':          TARGUM_MODEL,
    'nt_text':         NT_TEXT_MODEL,
    'lxx_ms_variants': LXX_MS_MODEL,
    'stl':             STL_MODEL,
    'nt_ot':           NT_OT_MODEL,
    'chiasm':          CHIASM_MODEL,
    'source':          SOURCE_MODEL,
}

# Tools kept off Discovery. Genealogy stays off until a specialist signs off
# data/genealogy/skeleton.json (its "signed_off" field). Source analysis gives
# three parallel readings by design, which a single card would flatten.
DISCOVERY_SUSPENDED = frozenset({'genealogy', 'source'})

_SONNET_COST_IN  = 5.0  / 1_000_000   # $5 per MTok input (claude-opus-4-7)
_SONNET_COST_OUT = 25.0 / 1_000_000   # $25 per MTok output (claude-opus-4-7)

# Keys present in every cached result dict that are NOT analysis sections.
# Blueprint SSE endpoints import this to filter the cache-hit section-event loop
# so the client only receives keys that have DOM render targets.
CACHE_META_KEYS = frozenset((
    'cached_at', 'model_version', 'prompt_version',
    'reference', 'book', 'discovery_ready', 'cache_key',
    'parse_error', 'parse_error_len',
))

# Diagnostic passages used to build sample_passages for scribal profiling
_SCRIBAL_SAMPLE_REFS = {
    'Isaiah':      ['Isaiah 7:14', 'Isaiah 9:6', 'Isaiah 11:1', 'Isaiah 40:3',
                    'Isaiah 42:1', 'Isaiah 52:13', 'Isaiah 53:4', 'Isaiah 61:1'],
    'Jeremiah':    ['Jeremiah 1:5', 'Jeremiah 23:5', 'Jeremiah 31:31', 'Jeremiah 33:15'],
    'Psalms':      ['Psalm 2:7', 'Psalm 22:1', 'Psalm 22:17', 'Psalm 45:7', 'Psalm 110:1'],
    'Genesis':     ['Genesis 1:1', 'Genesis 1:26', 'Genesis 3:15', 'Genesis 18:1'],
    'Deuteronomy': ['Deuteronomy 18:15', 'Deuteronomy 32:8', 'Deuteronomy 32:43'],
    'Exodus':      ['Exodus 3:14', 'Exodus 24:10', 'Exodus 33:23'],
    'Proverbs':    ['Proverbs 8:22', 'Proverbs 8:30'],
    'Job':         ['Job 19:25', 'Job 38:7'],
    'Micah':       ['Micah 5:2', 'Micah 5:4'],
    'Zechariah':   ['Zechariah 9:9', 'Zechariah 12:10', 'Zechariah 13:7'],
}

_DIVERGENCE_SYSTEM = (
    "You are a specialist in biblical textual criticism with deep expertise in "
    "Masoretic Hebrew, Septuagint Greek, Dead Sea Scrolls, and the history of the "
    "biblical text. You apply rigorous scholarly methodology. "
    "CRITICAL: Return ONLY raw JSON. No markdown, no code fences, no backticks, "
    "no prose before or after. The response must start with { and end with }."
)

_BACKTRANSLATION_SYSTEM = (
    "You are a specialist in Septuagint studies and Hebrew retroversion, with deep "
    "expertise in LXX translation technique and Dead Sea Scrolls textual witnesses. "
    "You treat retroversion as a hypothesis, and you separate a translator's choices "
    "from evidence of a different Hebrew text. "
    "CRITICAL: Return ONLY raw JSON. No markdown, no code fences, no backticks, "
    "no prose before or after. The response must start with { and end with }."
)

_SCRIBAL_SYSTEM = (
    "You are a specialist in Septuagint translation technique, with deep expertise "
    "in the work of individual LXX translators, the degree of literalness of "
    "different LXX books, and the disputed question of theological tendencies in "
    "ancient translators. You give no scores; measures are computed by code. "
    "CRITICAL: Return ONLY raw JSON. No markdown, no code fences, no backticks, "
    "no prose before or after. The response must start with { and end with }."
)

_NUMERICAL_SYSTEM = (
    "You are a specialist in biblical textual criticism with deep expertise in the "
    "numerical divergences between the Masoretic Text, the Septuagint, and the "
    "Samaritan Pentateuch. The numbers are computed by code and given to you; you "
    "discuss them and never supply numbers of your own. "
    "CRITICAL: Return ONLY raw JSON. No markdown, no code fences, no backticks, "
    "no prose before or after. The response must start with { and end with }."
)

# Two scrolls at one verse run near 10,000 tokens; a cut-off reply is lost.
_DSS_MAX_TOKENS = 16000

_DSS_SYSTEM = (
    "You are a specialist in Dead Sea Scrolls textual criticism with deep expertise "
    "in the biblical scrolls from Qumran, their relationship to the proto-MT, "
    "proto-LXX, Samaritan Pentateuch, Peshitta (Syriac OT), and independent traditions, "
    "applying the methodology of Emanuel Tov and Eugene Ulrich. "
    "The JSON response must always include 'sp_witness' and 'pesh_witness' fields at the top level. "
    "Give each witness per-variant data and no overall label: the system derives the label. "
    "When SP corpus text is NOT provided, set sp_witness to null. "
    "When no Peshitta corpus text is provided, set pesh_witness.present to false. "
    "Keep dss_manuscripts for actual Dead Sea Scrolls only. "
    "CRITICAL: Return ONLY raw JSON. No markdown, no code fences, no backticks, "
    "no prose before or after. The response must start with { and end with }."
)

_THEOLOGICAL_SYSTEM = (
    "You are a specialist in textual criticism and the history of biblical interpretation. "
    "You test whether theological motive explains a difference between textual traditions "
    "better than translation technique, a different source or copying error. "
    "CRITICAL: Return ONLY raw JSON. No markdown, no code fences, no backticks, "
    "no prose before or after. The response must start with { and end with }."
)

_PATRISTIC_SYSTEM = (
    "You are a specialist in patristic biblical citation with deep expertise in how "
    "the Church Fathers cited both the Old and New Testaments. You list only citations "
    "you are confident of, never quote from memory, and treat no citations as a valid "
    "result. "
    "CRITICAL: Return ONLY raw JSON. No markdown, no code fences, no backticks, "
    "no prose before or after. The response must start with { and end with }."
)

_GENEALOGY_SYSTEM = (
    "You are a specialist in the transmission history of the Hebrew Bible and its "
    "ancient versions. You write commentary for a transmission diagram that has "
    "been curated by hand and is fixed: you never redraw it. You name manuscripts "
    "only when you are confident they attest what you say, and you separate what "
    "the witnesses show from interpretation. "
    "CRITICAL: Return ONLY raw JSON. No markdown, no code fences, no backticks, "
    "no prose before or after. The response must start with { and end with }."
)

_NT_OT_SYSTEM = (
    "You are a specialist in the New Testament's use of the Old Testament, with deep expertise in "
    "citation technique and text form identification (MT vs. LXX vs. recensions). You compare "
    "the NT wording with the Old Testament texts you are given, and say when they cannot decide. "
    "CRITICAL: Return ONLY raw JSON. No markdown, no code fences, no backticks, "
    "no prose before or after. The response must start with { and end with }."
)

_TARGUM_SYSTEM = (
    "You are a specialist in Jewish Aramaic translation technique and Targumic studies, "
    "with deep expertise in Targum Onkelos (Torah) and Targum Jonathan (Prophets). "
    "CRITICAL: Return ONLY raw JSON. No markdown, no code fences, no backticks, "
    "no prose before or after. The response must start with { and end with }."
)

_NT_TEXT_SYSTEM = (
    "You are a specialist in New Testament textual criticism who knows the current "
    "state of the field: the Coherence-Based Genealogical Method behind the Editio "
    "Critica Maior, the limits of the traditional text-type labels, and the "
    "reasoning recorded in Metzger's Textual Commentary. You distinguish what the "
    "manuscripts attest from your own interpretation, and you say 'uncertain' "
    "rather than guess at manuscript evidence. "
    "CRITICAL: Return ONLY raw JSON. No markdown, no code fences, no backticks, "
    "no prose before or after. The response must start with { and end with }."
)

# The NT Text prompt forbids a Caesarean text-type, and the model still wrote one at
# Matthew 1:16. So code holds the rule: the word never reaches a reader or the cache.
# "Caesarea" the place is fine. So is the title of Hurtado's book, which the prompt cites.
_CAESAREAN_RE = re.compile(r'c(?:ae|æ|e)sarean', re.I)
_HURTADO_TITLE_RE = re.compile(r'Text-Critical Methodology and the Pre-Caesarean Text', re.I)
_CAESAREAN_CORRECTION = (
    '\n\nCORRECTION: your previous answer used the word "Caesarean", which is not allowed '
    'here in any form. Answer again without that word. Name each witness or family '
    'individually under "other_witnesses".'
)


def _breaks_caesarean_rule(value) -> bool:
    """True if a parsed answer, or any part of one, uses the word in a key or a value."""
    text = json.dumps(value, ensure_ascii=False)
    return bool(_CAESAREAN_RE.search(_HURTADO_TITLE_RE.sub('', text)))


_LXX_MS_SYSTEM = (
    "You are a Septuagint textual critic analyzing manuscript divergences among the "
    "great LXX uncial codices: Vaticanus (B), Sinaiticus (Aleph), and Alexandrinus (A). "
    "You describe variants as you recall them from the standard critical apparatus (Rahlfs-Hanhart, "
    "the Goettingen Septuaginta, Swete's apparatus, Brooke-McLean). No apparatus is in front of you. "
    "CRITICAL CONSTRAINTS, which override any instinct to be comprehensive: "
    "(1) You are NOT transcribing the diplomatic text of any manuscript. When you cite a "
    "variant, name the specific lexeme or short phrase at issue and describe how it differs. "
    "NEVER present a full reconstructed verse as if it were a codex's exact wording. "
    "(2) The user message says which codices survive at this passage. Give no reading for a lost one. "
    "(3) When you are uncertain whether a variant is real, or which witness carries it, lower "
    "the confidence score and say so. Reporting three well-attested divergences is far better "
    "than manufacturing eight plausible ones. "
    "(4) For passages where the uncials substantially agree, say so honestly and return few or "
    "no divergences. "
    "CRITICAL: Return ONLY raw JSON. No markdown, no code fences, no backticks, "
    "no prose before or after. The response must start with { and end with }."
)

_CHIASM_SYSTEM = (
    "You are a specialist in biblical literary structure with deep expertise in "
    "chiasm and concentric compositions in the Hebrew Bible. You apply the "
    "methodology of Nils Lund (1942), John Welch (1981), David Dorsey (1999), "
    "and Jerome Walsh (2001). You know that such patterns are easy to find in almost "
    "any text, that most passages have none, and that a plausible description is not "
    "evidence. You report 'no structure' unless the words of the text compel otherwise. "
    "CRITICAL: Return ONLY raw JSON. No markdown, no code fences, no backticks, "
    "no prose before or after. The response must start with { and end with }."
)

_SOURCE_SYSTEM = (
    "You are a specialist in the composition of the Pentateuch who knows that the "
    "field has no consensus model. You can read a passage in the terms of the "
    "Documentary Hypothesis and its neo-documentarian revival, of the "
    "Supplementary Hypothesis, and of the P/non-P compositional models, without "
    "privileging one. You separate what the text shows from what each model "
    "infers, and you say 'uncertain' rather than invent a scholar's position. "
    "CRITICAL: Return ONLY raw JSON. No markdown, no code fences, no backticks, "
    "no prose before or after. The response must start with { and end with }."
)

_STL_SYSTEM = (
    "You are a specialist in early Jewish literature of the Second Temple period and just "
    "after it, with deep expertise in 1 Enoch, Jubilees, Sirach, Tobit and 4 Ezra. You weigh "
    "possible allusions with Richard Hays's seven criteria, adapted from his work on Paul. "
    "CRITICAL: Return ONLY raw JSON. No markdown, no code fences, no backticks, "
    "no prose before or after. The response must start with { and end with }."
)

_TRANSLATION_SYSTEM = (
    "You are a professional translator specializing in biblical textual criticism. "
    "Translate a JSON object from English to Spanish. "
    "PRESERVE EXACTLY — do not translate: "
    "(1) All JSON field/key names. "
    "(2) Hebrew, Greek, Aramaic, Syriac, or other non-Latin script text. "
    "(3) Manuscript sigla (e.g. 1QIsa-a, 4QSam, P46, Codex B, etc.). "
    "(4) Bible references (e.g. 'Isaiah 7:14', 'Gen 1:1', 'Ps 22:1'). "
    "(5) Scholar surnames and publication titles. "
    "(6) Technical abbreviations: MT, LXX, SP, DSS, BHS, BHQ, OT, NT, NETS, NRSV, etc. "
    "(7) All numbers and numeric values. "
    "(8) Boolean values (true/false) and null. "
    "(9) Values for keys: tool, model, model_version, prompt_version, cached_at, cache_key, "
    "reference, book, siglum, alignment, classification, types, shared_with, direction, label, "
    "text_critical_weight, source, revision_type, discovery_ready, "
    "status, status_from_model, basis, evidence, dimension, text_form, text_form_alignment, "
    "slug, divergence_type. "
    "Translate all other English prose text values into fluent, academic Spanish. "
    "CRITICAL: Return ONLY raw JSON with exactly the same structure. No markdown, no code fences."
)


class ClaudePipeline:
    """Manages Claude API calls, Supabase caching, and monthly budget tracking."""

    def __init__(self, data_dir: str, api_key: str, cap_usd: float = 10.0,
                 supabase_url: str = '', supabase_key: str = '') -> None:
        self._data_dir = data_dir
        self._cache_dir = os.path.join(data_dir, 'cache')
        self._prompts_dir = os.path.join(data_dir, 'prompts')
        self._budget_path = os.path.join(self._cache_dir, 'budget.json')
        self._cap_usd = cap_usd
        self._client = None
        self._supabase = None
        self._budget_lock = threading.Lock()

        os.makedirs(self._cache_dir, exist_ok=True)

        if api_key:
            try:
                import anthropic
                self._client = anthropic.Anthropic(api_key=api_key)
            except ImportError:
                pass

        if supabase_url and supabase_key:
            try:
                from supabase import create_client
                self._supabase = create_client(supabase_url, supabase_key)
            except ImportError:
                pass

    def _call_streaming(self, system: str, user_content: str,
                        model: str, max_tokens: int,
                        prefill: str = '{'):
        """Generator: yields (key, value) pairs as top-level JSON sections complete.

        Uses the Anthropic streaming API so sections arrive as Claude writes them,
        not all at once. Waits for the opening '{' in the token stream before
        starting section parsing (no assistant prefill — incompatible with
        claude-sonnet-4-6 which returns 400 for prefill requests).

        The final item yielded is always ``(None, (in_tok, out_tok, full_text))``:
        an epilogue carrying token usage and the full raw response for caching.
        Callers must handle ``key is None`` to consume this epilogue.

        Yields:
            (key: str, value: any) tuples for each completed JSON section,
            followed by (None, (in_tok: int, out_tok: int, full_text: str)).
        """
        if not self._client:
            yield None, (0, 0, '{}')
            return

        full_text = ''
        buffer = ''         # content AFTER the opening {
        _json_started = False

        with self._client.messages.stream(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[
                {'role': 'user', 'content': user_content},
            ],
        ) as stream:
            for text_chunk in stream.text_stream:
                full_text += text_chunk
                if not _json_started:
                    # Skip preamble text until we see the opening {
                    search = buffer + text_chunk
                    idx = search.find('{')
                    if idx == -1:
                        buffer = search[-20:]   # keep a small tail for multi-chunk {
                        continue
                    _json_started = True
                    buffer = search[idx + 1:]   # content AFTER the {
                else:
                    buffer += text_chunk

                while True:
                    result = extract_next_section(buffer)
                    if result is None:
                        break
                    key, value, buffer = result
                    yield key, value

            final_msg = stream.get_final_message()
            in_tok = final_msg.usage.input_tokens
            out_tok = final_msg.usage.output_tokens

        yield None, (in_tok, out_tok, full_text)

    # ── Public interface ───────────────────────────────────────────────────

    @property
    def cache_dir(self) -> str:
        """Public accessor for the local cache directory path."""
        return self._cache_dir

    # ── Cache key ──────────────────────────────────────────────────────────

    def _cache_key(self, reference: str, tool: str,
                   prompt_version: str, model: str) -> str:
        payload = f'{reference}|{tool}|{prompt_version}|{model}'
        return hashlib.sha256(payload.encode('utf-8')).hexdigest()

    # ── Supabase cache ─────────────────────────────────────────────────────

    def get_cached(self, reference: str, tool: str,
                   prompt_version: str, model: str):
        """Return cached result dict or None. Checks Supabase first, then disk."""
        key = self._cache_key(reference, tool, prompt_version, model)

        # 1. Try Supabase
        if self._supabase:
            try:
                result = (
                    self._supabase.table('analysis_cache')
                    .select('data, cached_at, model_version, prompt_version, discovery_ready')
                    .eq('cache_key', key)
                    .limit(1)
                    .execute()
                )
                if result.data:
                    row = result.data[0]
                    data = row['data']
                    data['cached_at'] = row['cached_at']
                    data['model_version'] = row['model_version']
                    data['prompt_version'] = row['prompt_version']
                    data['discovery_ready'] = row['discovery_ready']
                    return data
            except Exception:
                pass  # fall through to disk

        # 2. Fall back to disk
        path = os.path.join(self._cache_dir, f'{key}.json')
        if os.path.exists(path):
            with open(path, 'r', encoding='utf-8') as f:
                return json.load(f)

        return None

    def save_cache(self, reference: str, tool: str,
                   prompt_version: str, model: str, data: dict) -> None:
        """Write result to Supabase cache (and disk as fallback)."""
        key = self._cache_key(reference, tool, prompt_version, model)
        now = datetime.utcnow().isoformat()
        data.setdefault('discovery_ready', False)
        data['reference'] = reference

        # 1. Save to Supabase
        if self._supabase:
            try:
                self._supabase.table('analysis_cache').upsert({
                    'cache_key':      key,
                    'reference':      reference,
                    'tool':           tool,
                    'prompt_version': prompt_version,
                    'model_version':  model,
                    'data':           data,
                    'cached_at':      now,
                    'discovery_ready': data['discovery_ready'],
                }).execute()
            except Exception:
                pass  # fall through to disk

        # 2. Always write disk copy as fallback
        data['cached_at'] = now
        data['model_version'] = model
        data['prompt_version'] = prompt_version
        path = os.path.join(self._cache_dir, f'{key}.json')
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    # ── Spanish cache (analysis_cache_es) ─────────────────────────────────

    def get_cached_es(self, reference: str, tool: str,
                      prompt_version: str, model: str):
        """Return Spanish-translated cached result or None. Supabase only (no disk ES cache)."""
        if not self._supabase:
            return None
        key = self._cache_key(reference, tool, prompt_version, model)
        try:
            result = (
                self._supabase.table('analysis_cache_es')
                .select('data, translated_at, model_version, prompt_version')
                .eq('cache_key', key)
                .limit(1)
                .execute()
            )
            if result.data:
                row = result.data[0]
                data = row['data']
                data['cached_at']     = row['translated_at']
                data['model_version'] = row['model_version']
                data['prompt_version'] = row['prompt_version']
                return data
        except Exception:
            pass
        return None

    def save_cache_es(self, reference: str, tool: str,
                      prompt_version: str, model: str, data: dict) -> None:
        """Write Spanish translation to analysis_cache_es (Supabase only)."""
        if not self._supabase:
            return
        key = self._cache_key(reference, tool, prompt_version, model)
        now = datetime.utcnow().isoformat()
        try:
            self._supabase.table('analysis_cache_es').upsert({
                'cache_key':      key,
                'reference':      reference,
                'tool':           tool,
                'prompt_version': prompt_version,
                'model_version':  model,
                'data':           data,
                'translated_at':  now,
                'source_key':     key,
                'discovery_ready': data.get('discovery_ready', False),
            }).execute()
        except Exception:
            pass

    def translate_to_spanish(self, data: dict, tool: str) -> dict:
        """Return a Spanish-translated copy of an English analysis dict.

        Preserves Hebrew/Greek text, sigla, Bible refs, scholar names,
        technical abbreviations, and all JSON field names unchanged.
        Falls back to the original English dict on any error.
        """
        if not self._client:
            return data

        # Strip ephemeral housekeeping fields before sending to Claude
        translate_data = {k: v for k, v in data.items()
                          if k not in ('cached_at', 'model_version', 'prompt_version',
                                       'discovery_ready', 'mt_words', 'lxx_words')}

        user_content = (
            f'Tool: {tool}\n\n'
            + json.dumps(translate_data, ensure_ascii=False, indent=2)
        )

        try:
            response = self._client.messages.create(
                model=DIVERGENCE_MODEL,
                max_tokens=8192,
                system=_TRANSLATION_SYSTEM,
                messages=[
                    {'role': 'user',      'content': user_content},
                ],
            )
            cost = (response.usage.input_tokens  * _SONNET_COST_IN +
                    response.usage.output_tokens * _SONNET_COST_OUT)
            self.record_spend(cost)

            raw        = response.content[0].text
            translated = _parse_json_response(raw)
            if translated.get('error'):
                return data  # fallback to English on parse failure
            for key in ('cached_at', 'model_version', 'prompt_version', 'discovery_ready'):
                if key in data:
                    translated[key] = data[key]   # stripped before translating
            return translated
        except Exception:
            return data  # fallback to English on API error

    # ── Budget ─────────────────────────────────────────────────────────────

    def get_budget(self) -> dict:
        """Return current monthly budget dict: {month, spend_usd, cap_usd}."""
        current_month = datetime.utcnow().strftime('%Y-%m')

        if self._supabase:
            try:
                result = (
                    self._supabase.table('budget')
                    .select('month, spend_usd, cap_usd')
                    .eq('month', current_month)
                    .limit(1)
                    .execute()
                )
                if result.data:
                    row = result.data[0]
                    return {
                        'month':     row['month'],
                        'spend_usd': float(row['spend_usd']),
                        'cap_usd':   self._cap_usd,
                    }
            except Exception:
                pass  # fall through to disk

        # Disk fallback
        if os.path.exists(self._budget_path):
            with open(self._budget_path, 'r') as f:
                stored = json.load(f)
            if stored.get('month') == current_month:
                stored['cap_usd'] = self._cap_usd
                return stored

        return {'month': current_month, 'spend_usd': 0.0, 'cap_usd': self._cap_usd}

    def record_spend(self, amount_usd: float) -> None:
        """Add amount to this month's spend total (thread-safe)."""
        current_month = datetime.utcnow().strftime('%Y-%m')

        with self._budget_lock:
            budget = self.get_budget()
            new_spend = round(budget['spend_usd'] + amount_usd, 6)

            if self._supabase:
                try:
                    self._supabase.table('budget').upsert({
                        'month':      current_month,
                        'spend_usd':  new_spend,
                        'cap_usd':    self._cap_usd,
                        'updated_at': datetime.utcnow().isoformat(),
                    }).execute()
                except Exception:
                    pass  # fall through to disk

            # Disk fallback
            disk_budget = {'month': current_month, 'spend_usd': new_spend, 'cap_usd': self._cap_usd}
            # Atomic: get_budget() reads without the lock and must never see a half-written file.
            tmp_path = self._budget_path + '.tmp'
            with open(tmp_path, 'w') as f:
                json.dump(disk_budget, f)
            os.replace(tmp_path, self._budget_path)

    # ── Discovery cards ────────────────────────────────────────────────────

    _PAGE = 50

    def _cache_pages(self, columns: str, discovery_ready: bool | None = None):
        """Yield analysis_cache rows from Supabase a page at a time.

        Reading the whole table in one select held ~100 MB of JSON in memory at
        once on a 512 MB instance; paging keeps only _PAGE rows alive. Ordered by
        cache_key so pages are stable. Raises on a Supabase error (callers fall
        back to disk, as before).
        """
        start = 0
        while True:
            q = self._supabase.table('analysis_cache').select(columns)
            if discovery_ready is not None:
                q = q.eq('discovery_ready', discovery_ready)
            rows = q.order('cache_key').range(start, start + self._PAGE - 1).execute().data or []
            yield from rows
            if len(rows) < self._PAGE:
                return
            start += self._PAGE

    def _current_rows(self, discovery_ready: bool | None = None) -> list:
        """Supabase cache rows produced by the configuration the tools run today."""
        return [
            r for r in self._cache_pages(
                'reference, tool, data, prompt_version, model_version',
                discovery_ready=discovery_ready)
            if _is_current(r.get('tool'), r.get('prompt_version'), r.get('model_version'))
        ]

    def _cards_from_rows(self, rows: list, min_confidence: float, lang: str) -> list:
        """Extract cards from cache rows, in Spanish where a translation exists.

        A translation is used only if it was made from the same prompt version
        and model as the row; otherwise the card stays in English rather than
        showing Spanish text from an older analysis.
        """
        es_by_key: dict = {}
        if lang == 'es' and rows:
            refs = sorted({r['reference'] for r in rows if r.get('reference')})
            for i in range(0, len(refs), 80):
                try:
                    esr = (self._supabase.table('analysis_cache_es')
                           .select('reference, tool, data, prompt_version, model_version')
                           .in_('reference', refs[i:i + 80]).execute())
                    for er in (esr.data or []):
                        es_by_key[(er.get('reference'), er.get('tool'),
                                   er.get('prompt_version'), er.get('model_version'))] = er['data']
                except Exception:
                    pass
        cards = []
        for row in rows:
            key = (row.get('reference'), row.get('tool'),
                   row.get('prompt_version'), row.get('model_version'))
            data = es_by_key.get(key) or row['data']
            cards.extend(_extract_cards(row['reference'], data, min_confidence,
                                        tool=row.get('tool', 'divergence'),
                                        prompt_version=row.get('prompt_version', ''),
                                        model_version=row.get('model_version', '')))
        return cards

    def get_discovery_cards(self, min_confidence: float = 0.6, limit: int = 12, lang: str = 'en') -> list:
        """Return high-confidence discovery-ready records from current analyses.

        Only rows whose (prompt_version, model) match the tool's current
        configuration are used, so a prompt bump retires its old cards.
        When lang == 'es', the translated payload (analysis_cache_es) is used per
        finding where available, so the card text renders in Spanish.
        """
        cards = []

        if self._supabase:
            try:
                rows = self._current_rows(discovery_ready=True)
                cards = self._cards_from_rows(rows, min_confidence, lang)
                return sorted(cards, key=lambda c: c['confidence'], reverse=True)[:limit]
            except Exception:
                pass  # fall through to disk

        # Disk fallback
        if not os.path.isdir(self._cache_dir):
            return []
        for filename in os.listdir(self._cache_dir):
            if not filename.endswith('.json') or filename == 'budget.json':
                continue
            path = os.path.join(self._cache_dir, filename)
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
            except (json.JSONDecodeError, OSError):
                continue
            if data.get('discovery_ready'):
                if data.get('_validation', {}).get('reliability') == 'LOW':
                    continue  # skip LOW-reliability entries regardless of discovery_ready flag
                tool = _detect_tool(data)
                if not _is_current(tool, data.get('prompt_version'), data.get('model_version')):
                    continue
                cards.extend(_extract_cards(data.get('reference', '') or data.get('book', '') or filename[:-5][:32], data, min_confidence, tool=tool,
                                            prompt_version=data.get('prompt_version', ''),
                                            model_version=data.get('model_version', '')))

        return sorted(cards, key=lambda c: c['confidence'], reverse=True)[:limit]

    # ── Discovery helpers ─────────────────────────────────────────────────

    def set_discovery_ready(self, reference: str, ready: bool) -> bool:
        """Mark cached analysis for a reference as discovery_ready.

        Returns True if at least one entry was updated, False if none found.
        """
        updated = False
        prompt_version = PROMPT_VERSIONS['divergence']
        model = DIVERGENCE_MODEL
        key = self._cache_key(reference, 'divergence', prompt_version, model)

        # Update Supabase
        if self._supabase:
            try:
                result = self._supabase.table('analysis_cache').update(
                    {'discovery_ready': ready}
                ).eq('cache_key', key).execute()
                if result.data:
                    updated = True
            except Exception:
                pass

        # Update disk
        path = os.path.join(self._cache_dir, f'{key}.json')
        if os.path.exists(path):
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                data['discovery_ready'] = ready
                with open(path, 'w', encoding='utf-8') as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
                updated = True
            except (json.JSONDecodeError, OSError):
                pass

        return updated

    def get_all_analysis_cards(self, min_confidence: float = 0.6,
                               limit: int = 12, lang: str = 'en') -> list:
        """Return cards from all current cached analyses (ignores discovery_ready flag).

        Used when fewer than 3 curated entries exist.
        """
        cards = []

        if self._supabase:
            try:
                cards = self._cards_from_rows(self._current_rows(), min_confidence, lang)
                return sorted(cards, key=lambda c: c['confidence'],
                               reverse=True)[:limit]
            except Exception:
                pass

        # Disk fallback
        if not os.path.isdir(self._cache_dir):
            return []
        for filename in os.listdir(self._cache_dir):
            if not filename.endswith('.json') or filename in (
                    'budget.json', 'votes.json'):
                continue
            path = os.path.join(self._cache_dir, filename)
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
            except (json.JSONDecodeError, OSError):
                continue
            if data.get('_validation', {}).get('reliability') == 'LOW':
                continue  # skip LOW-reliability entries from discovery
            tool = _detect_tool(data)
            if not _is_current(tool, data.get('prompt_version'), data.get('model_version')):
                continue
            cards.extend(_extract_cards(data.get('reference', '') or data.get('book', '') or filename[:-5][:32], data,
                                        min_confidence, tool=tool,
                                        prompt_version=data.get('prompt_version', ''),
                                        model_version=data.get('model_version', '')))

        return sorted(cards, key=lambda c: c['confidence'],
                      reverse=True)[:limit]

    def get_discovery_stats(self) -> dict:
        """Return aggregate stats for the Discovery hero bar."""
        passages  = 0
        books: set = set()

        # Books that start with a number have two-word names (1 Kings, 2 Samuel…)
        def _book_name(ref: str) -> str:
            if not ref:
                return ''
            parts = ref.split()
            if parts and parts[0].isdigit() and len(parts) >= 2:
                return f'{parts[0]} {parts[1]}'
            return parts[0] if parts else ''

        rows: list = []
        if self._supabase:
            try:
                # Only the three fields the stats need, extracted per page.
                for r in self._cache_pages('data'):
                    d = r['data'] or {}
                    rows.append({'reference': d.get('reference'), 'book': d.get('book', ''),
                                 'theories': [None] * len(d.get('theories') or [])})
            except Exception:
                pass

        if not rows and os.path.isdir(self._cache_dir):
            for filename in os.listdir(self._cache_dir):
                if not filename.endswith('.json') or filename in (
                        'budget.json', 'votes.json'):
                    continue
                path = os.path.join(self._cache_dir, filename)
                try:
                    with open(path, 'r', encoding='utf-8') as f:
                        rows.append(json.load(f))
                except (json.JSONDecodeError, OSError):
                    continue

        theories = 0
        for data in rows:
            passages += 1
            ref = data.get('reference') or data.get('book', '')
            book = _book_name(str(ref))
            if book:
                books.add(book)
            theories += len(data.get('theories', []))

        # Traditions: count corpus directories that have at least one CSV loaded
        traditions = 6  # MT, LXX, DSS, SP, GNT, PESH

        return {
            'passages':   passages,
            'books':      len(books),
            'traditions': traditions,
            'theories':   theories,
        }

    # ── Prompts ────────────────────────────────────────────────────────────

    def load_prompt(self, tool: str, version: str = 'v1') -> str:
        """Load versioned prompt template from data/prompts/{tool}_{version}.txt."""
        path = os.path.join(self._prompts_dir, f'{tool}_{version}.txt')
        if os.path.exists(path):
            with open(path, 'r', encoding='utf-8') as f:
                return f.read()
        return ''

    # ── Analysis ───────────────────────────────────────────────────────────

    def analyze_backtranslation(self, reference: str, lxx_text: str,
                                mt_text: str, dss_text: str = '') -> dict:
        """Return back-translation (Vorlage reconstruction) analysis.

        Returns dict with 'reconstructed_words', 'summary_technical', etc.
        On error: returns {'error': ..., 'reconstructed_words': [], ...}.
        """
        model          = DIVERGENCE_MODEL
        prompt_version = PROMPT_VERSIONS['backtranslation']
        tool           = 'backtranslation'

        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            return cached

        if not self._client:
            return {
                'error': 'No API key configured. Set ANTHROPIC_API_KEY environment variable.',
                'reconstructed_words': [],
                'summary_technical': '',
                'summary_plain': '',
                'bibcrit_assessment': {'title': '', 'reasoning': '', 'plain': '', 'confidence': 0.0},
            }

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            return {
                'error': (
                    f"Monthly analysis budget of ${self._cap_usd:.2f} reached. "
                    "Please try again next month or donate to increase the cap."
                ),
                'reconstructed_words': [],
                'summary_technical': '',
                'summary_plain': '',
                'bibcrit_assessment': {'title': '', 'reasoning': '', 'plain': '', 'confidence': 0.0},
            }

        template = self.load_prompt('backtranslation', prompt_version)
        user_content = (
            template
            .replace('{{REFERENCE}}', reference)
            .replace('{{LXX_TEXT}}', lxx_text)
            .replace('{{MT_TEXT}}',  mt_text)
            .replace('{{DSS_TEXT}}', dss_text or '(none)')
        ) if template else (
            f'Reference: {reference}\nLXX: {lxx_text}\nMT: {mt_text}\n'
            'Reconstruct the Hebrew Vorlage. Return JSON with reconstructed_words array.'
        )

        response = self._client.messages.create(
            model=model,
            max_tokens=8192,
            system=_BACKTRANSLATION_SYSTEM,
            messages=[
                {'role': 'user',      'content': user_content},
            ],
        )

        cost = (response.usage.input_tokens  * _SONNET_COST_IN +
                response.usage.output_tokens * _SONNET_COST_OUT)
        self.record_spend(cost)

        raw  = response.content[0].text
        data = _parse_json_response(raw)
        self.save_cache(reference, tool, prompt_version, model, data)
        return data

    def stream_backtranslation(self, reference: str, lxx_text: str, mt_text: str,
                               dss_text: str = ''):
        """Streaming version of analyze_backtranslation().

        Yields (key, value) pairs as each JSON section completes,
        followed by a final epilogue: ``(None, final_result_dict)``.
        """
        model          = DIVERGENCE_MODEL
        prompt_version = PROMPT_VERSIONS['backtranslation']
        tool           = 'backtranslation'

        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            for key, value in cached.items():
                yield key, value
                time.sleep(0.04)
            yield None, cached
            return

        if not self._client:
            yield None, {'error': 'No API key configured.'}
            return

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            yield None, {'error': 'Monthly budget reached.'}
            return

        template = self.load_prompt('backtranslation', prompt_version)
        user_content = (
            template
            .replace('{{REFERENCE}}', reference)
            .replace('{{LXX_TEXT}}', lxx_text)
            .replace('{{MT_TEXT}}',  mt_text)
            .replace('{{DSS_TEXT}}', dss_text or '(none)')
        ) if template else (
            f'Reference: {reference}\nLXX: {lxx_text}\nMT: {mt_text}\n'
            'Reconstruct the Hebrew Vorlage. Return JSON with reconstructed_words array.'
        )

        sections: dict = {}
        in_tok = out_tok = 0
        full_text = '{'   # safe default if _call_streaming drops its terminal yield
        try:
            for key, value in self._call_streaming(
                system=_BACKTRANSLATION_SYSTEM,
                user_content=user_content,
                model=model,
                max_tokens=8192,
            ):
                if key is None:
                    in_tok, out_tok, full_text = value
                else:
                    sections[key] = value
                    yield key, value
        except Exception as exc:
            yield None, {'error': str(exc)}
            return
        finally:
            self.record_spend(in_tok * _SONNET_COST_IN + out_tok * _SONNET_COST_OUT)

        data = _parse_json_response(full_text)
        if 'parse_error' not in data:
            self.save_cache(reference, tool, prompt_version, model, data)
            yield None, data
        else:
            yield None, (sections if sections else data)

    def analyze_scribal(self, book_name: str, sample_passages: str, measures_text: str = '') -> dict:
        """Return scribal tendency profile for an LXX book.

        Returns dict with 'translator_name', 'dimensions', etc. The measures are
        computed in code and merged at serve time.
        On error: returns {'error': ..., 'dimensions': []}.
        """
        model          = SCRIBAL_MODEL
        prompt_version = PROMPT_VERSIONS['scribal']
        tool           = 'scribal'

        cached = self.get_cached(book_name, tool, prompt_version, model)
        if cached:
            return cached

        if not self._client:
            return {
                'error': 'No API key configured. Set ANTHROPIC_API_KEY environment variable.',
                'book': book_name, 'translator_name': '',
                'dimensions': [], 'overall_assessment': '', 'overall_plain': '',
                'bibcrit_assessment': {'title': '', 'reasoning': '', 'plain': '', 'confidence': 0.0},
            }

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            return {
                'error': (
                    f"Monthly analysis budget of ${self._cap_usd:.2f} reached. "
                    "Please try again next month or donate to increase the cap."
                ),
                'book': book_name, 'translator_name': '',
                'dimensions': [], 'overall_assessment': '', 'overall_plain': '',
                'bibcrit_assessment': {'title': '', 'reasoning': '', 'plain': '', 'confidence': 0.0},
            }

        template = self.load_prompt('scribal', prompt_version)
        user_content = (
            template
            .replace('{{BOOK_NAME}}', book_name)
            .replace('{{SAMPLE_PASSAGES}}', sample_passages)
            .replace('{{MEASURES}}', measures_text)
        ) if template else (
            f'Book: {book_name}\nSample passages:\n{sample_passages}\n'
            'Describe this LXX translation. Return JSON with dimensions.'
        )

        response = self._client.messages.create(
            model=model,
            max_tokens=8192,
            system=_SCRIBAL_SYSTEM,
            messages=[
                {'role': 'user',      'content': user_content},
            ],
        )

        cost = (response.usage.input_tokens  * _SONNET_COST_IN +
                response.usage.output_tokens * _SONNET_COST_OUT)
        self.record_spend(cost)

        raw  = response.content[0].text
        data = _parse_json_response(raw)
        self.save_cache(book_name, tool, prompt_version, model, data)
        return data

    def stream_scribal(self, book_name: str, sample_passages: str, measures_text: str = ''):
        """Streaming version of analyze_scribal().

        Yields (key, value) pairs as each JSON section completes,
        followed by a final epilogue: ``(None, final_result_dict)``.
        """
        model          = SCRIBAL_MODEL
        prompt_version = PROMPT_VERSIONS['scribal']
        tool           = 'scribal'

        cached = self.get_cached(book_name, tool, prompt_version, model)
        if cached:
            for key, value in cached.items():
                yield key, value
                time.sleep(0.04)
            yield None, cached
            return

        if not self._client:
            yield None, {'error': 'No API key configured.'}
            return

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            yield None, {'error': 'Monthly budget reached.'}
            return

        template = self.load_prompt('scribal', prompt_version)
        user_content = (
            template
            .replace('{{BOOK_NAME}}', book_name)
            .replace('{{SAMPLE_PASSAGES}}', sample_passages)
            .replace('{{MEASURES}}', measures_text)
        ) if template else (
            f'Book: {book_name}\nSample passages:\n{sample_passages}\n'
            'Describe this LXX translation. Return JSON with dimensions.'
        )

        sections: dict = {}
        in_tok = out_tok = 0
        full_text = '{'   # safe default if _call_streaming drops its terminal yield
        try:
            for key, value in self._call_streaming(
                system=_SCRIBAL_SYSTEM,
                user_content=user_content,
                model=model,
                max_tokens=8192,
            ):
                if key is None:
                    in_tok, out_tok, full_text = value
                else:
                    sections[key] = value
                    yield key, value
        except Exception as exc:
            yield None, {'error': str(exc)}
            return
        finally:
            self.record_spend(in_tok * _SONNET_COST_IN + out_tok * _SONNET_COST_OUT)

        data = _parse_json_response(full_text)
        if 'parse_error' not in data:
            self.save_cache(book_name, tool, prompt_version, model, data)
            yield None, data
        else:
            yield None, (sections if sections else data)

    def analyze_numerical(self, reference: str, figures_text: str = '') -> dict:
        """Return numerical discrepancy analysis for a passage.

        Returns dict with 'figures', 'systematic_analysis', 'theories', etc.
        sp_text: raw SP corpus text for the passage (improves SP value accuracy).
        On error: returns {'error': ..., 'figures': [], 'theories': []}.
        """
        model          = NUMERICAL_MODEL
        prompt_version = PROMPT_VERSIONS['numerical']
        tool           = 'numerical'

        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            return cached

        if not self._client:
            return {
                'error': 'No API key configured. Set ANTHROPIC_API_KEY environment variable.',
                'reference': reference, 'subject': '',
                'systematic_analysis': {'pattern': '', 'pattern_plain': ''},
                'theories': [], 'overall_assessment': '', 'overall_plain': '',
                'bibcrit_assessment': {'title': '', 'reasoning': '', 'plain': '', 'confidence': 0.0},
            }

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            return {
                'error': (
                    f"Monthly analysis budget of ${self._cap_usd:.2f} reached. "
                    "Please try again next month or donate to increase the cap."
                ),
                'reference': reference, 'subject': '',
                'systematic_analysis': {'pattern': '', 'pattern_plain': ''},
                'theories': [], 'overall_assessment': '', 'overall_plain': '',
                'bibcrit_assessment': {'title': '', 'reasoning': '', 'plain': '', 'confidence': 0.0},
            }

        template = self.load_prompt('numerical', prompt_version)
        user_content = template.replace('{{REFERENCE}}', reference).replace('{{FIGURES}}', figures_text)

        response = self._client.messages.create(
            model=model,
            max_tokens=8192,
            system=_NUMERICAL_SYSTEM,
            messages=[
                {'role': 'user',      'content': user_content},
            ],
        )

        cost = (response.usage.input_tokens  * _SONNET_COST_IN +
                response.usage.output_tokens * _SONNET_COST_OUT)
        self.record_spend(cost)

        raw  = response.content[0].text
        data = _parse_json_response(raw)
        self.save_cache(reference, tool, prompt_version, model, data)
        return data

    def stream_numerical(self, reference: str, figures_text: str = ''):
        """Streaming version of analyze_numerical().

        Yields (key, value) pairs as each JSON section completes,
        followed by a final epilogue: ``(None, final_result_dict)``.
        """
        model          = NUMERICAL_MODEL
        prompt_version = PROMPT_VERSIONS['numerical']
        tool           = 'numerical'

        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            for key, value in cached.items():
                yield key, value
                time.sleep(0.04)
            yield None, cached
            return

        if not self._client:
            yield None, {'error': 'No API key configured.'}
            return

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            yield None, {'error': 'Monthly budget reached.'}
            return

        template = self.load_prompt('numerical', prompt_version)
        user_content = template.replace('{{REFERENCE}}', reference).replace('{{FIGURES}}', figures_text)

        sections: dict = {}
        in_tok = out_tok = 0
        full_text = '{'   # safe default if _call_streaming drops its terminal yield
        try:
            for key, value in self._call_streaming(
                system=_NUMERICAL_SYSTEM,
                user_content=user_content,
                model=model,
                max_tokens=8192,
            ):
                if key is None:
                    in_tok, out_tok, full_text = value
                else:
                    sections[key] = value
                    yield key, value
        except Exception as exc:
            yield None, {'error': str(exc)}
            return
        finally:
            self.record_spend(in_tok * _SONNET_COST_IN + out_tok * _SONNET_COST_OUT)

        data = _parse_json_response(full_text)
        if 'parse_error' not in data:
            self.save_cache(reference, tool, prompt_version, model, data)
            yield None, data
        else:
            yield None, (sections if sections else data)

    def analyze_dss(self, reference: str, mt_text: str = '',
                    lxx_text: str = '', dss_text: str = '',
                    sp_text: str = '', pesh_text: str = '',
                    vul_text: str = '') -> dict:
        """Return DSS bridge analysis comparing MT, LXX, DSS, SP, and Peshitta.

        Returns dict with 'dss_manuscripts', 'sp_witness', 'pesh_witness', 'synthesis', etc.
        sp_text:   raw SP corpus text (Pentateuch only; empty string if not applicable).
        pesh_text: raw Peshitta corpus text (OT-wide; empty string if corpus not yet loaded).
        vul_text: raw Vulgate corpus text (empty string if not applicable).
        On error: returns {'error': ..., 'dss_manuscripts': [], ...}.
        """
        model          = DSS_MODEL
        prompt_version = PROMPT_VERSIONS['dss']
        tool           = 'dss'

        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            return cached

        if not self._client:
            return {
                'error': 'No API key configured. Set ANTHROPIC_API_KEY environment variable.',
                'reference': reference, 'dss_manuscripts': [],
                'synthesis': '', 'synthesis_plain': '', 'textual_history_implication': '',
                'bibcrit_assessment': {'title': '', 'reasoning': '', 'plain': '', 'confidence': 0.0},
            }

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            return {
                'error': (
                    f"Monthly analysis budget of ${self._cap_usd:.2f} reached. "
                    "Please try again next month or donate to increase the cap."
                ),
                'reference': reference, 'dss_manuscripts': [],
                'synthesis': '', 'synthesis_plain': '', 'textual_history_implication': '',
                'bibcrit_assessment': {'title': '', 'reasoning': '', 'plain': '', 'confidence': 0.0},
            }

        template = self.load_prompt('dss', prompt_version)
        user_content = (
            template
            .replace('{{REFERENCE}}', reference)
            .replace('{{MT_TEXT}}',   mt_text)
            .replace('{{LXX_TEXT}}',  lxx_text)
            .replace('{{DSS_TEXT}}',  dss_text)
            .replace('{{SP_TEXT}}',   sp_text)
            .replace('{{PESH_TEXT}}', pesh_text)
            .replace('{{VUL_TEXT}}',  vul_text)
        ) if template else (
            f'Reference: {reference}\nMT: {mt_text}\nLXX: {lxx_text}\n'
            f'Dead Sea Scrolls: {dss_text or "(not attested)"}\n'
            f'SP: {sp_text or "(not applicable)"}\n'
            f'Peshitta: {pesh_text or "(corpus not loaded — use training knowledge)"}\n'
            f'Vulgate: {vul_text or "(corpus not loaded)"}\n'
            'Return JSON with: dss_manuscripts (DSS scrolls only), sp_witness, pesh_witness, '
            'synthesis, synthesis_plain, textual_history_implication, bibcrit_assessment.'
        )

        response = self._client.messages.create(
            model=model,
            max_tokens=_DSS_MAX_TOKENS,
            system=_DSS_SYSTEM,
            messages=[
                {'role': 'user',      'content': user_content},
            ],
        )

        cost = (response.usage.input_tokens  * _SONNET_COST_IN +
                response.usage.output_tokens * _SONNET_COST_OUT)
        self.record_spend(cost)

        raw  = response.content[0].text
        data = _parse_json_response(raw)

        # Fallback: if SP text was provided but Claude omitted sp_witness, build minimal card
        if sp_text and not data.get('sp_witness'):
            data['sp_witness'] = {
                'present': True,
                'analysis_missing': True,
                'sp_text': sp_text,
                'divergences': [],
                'overall_note': (
                    'Samaritan Pentateuch text is available for this passage '
                    'but analysis could not be generated automatically.'
                ),
            }

        # Fallback: if Peshitta corpus text was provided but Claude omitted pesh_witness
        if pesh_text and not data.get('pesh_witness'):
            data['pesh_witness'] = {
                'present': True,
                'analysis_missing': True,
                'pesh_text': pesh_text,
                'divergences': [],
                'overall_note': (
                    'Peshitta text is available for this passage '
                    'but analysis could not be generated automatically.'
                ),
            }

        # Fallback: if Vulgate corpus text was provided but Claude omitted vul_witness
        if vul_text and not data.get('vul_witness'):
            data['vul_witness'] = {
                'present': True,
                'analysis_missing': True,
                'vul_text': vul_text,
                'divergences': [],
                'overall_note': (
                    'Vulgate text is available for this passage '
                    'but analysis could not be generated automatically.'
                ),
            }

        self.save_cache(reference, tool, prompt_version, model, data)
        return data

    def stream_dss(self, reference: str, mt_text: str = '',
                   lxx_text: str = '', dss_text: str = '',
                   sp_text: str = '', pesh_text: str = '',
                   vul_text: str = ''):
        """Streaming version of analyze_dss().

        Yields (key, value) pairs as each JSON section completes,
        followed by a final epilogue: ``(None, final_result_dict)``.
        """
        model          = DSS_MODEL
        prompt_version = PROMPT_VERSIONS['dss']
        tool           = 'dss'

        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            for key, value in cached.items():
                yield key, value
                time.sleep(0.04)
            yield None, cached
            return

        if not self._client:
            yield None, {'error': 'No API key configured.'}
            return

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            yield None, {'error': 'Monthly budget reached.'}
            return

        template = self.load_prompt('dss', prompt_version)
        user_content = (
            template
            .replace('{{REFERENCE}}', reference)
            .replace('{{MT_TEXT}}',   mt_text)
            .replace('{{LXX_TEXT}}',  lxx_text)
            .replace('{{DSS_TEXT}}',  dss_text)
            .replace('{{SP_TEXT}}',   sp_text)
            .replace('{{PESH_TEXT}}', pesh_text)
            .replace('{{VUL_TEXT}}',  vul_text)
        ) if template else (
            f'Reference: {reference}\nMT: {mt_text}\nLXX: {lxx_text}\n'
            f'Dead Sea Scrolls: {dss_text or "(not attested)"}\n'
            f'SP: {sp_text or "(not applicable)"}\n'
            f'Peshitta: {pesh_text or "(corpus not loaded — use training knowledge)"}\n'
            f'Vulgate: {vul_text or "(corpus not loaded)"}\n'
            'Return JSON with: dss_manuscripts (DSS scrolls only), sp_witness, pesh_witness, '
            'synthesis, synthesis_plain, textual_history_implication, bibcrit_assessment.'
        )

        sections: dict = {}
        in_tok = out_tok = 0
        full_text = '{'   # safe default if _call_streaming drops its terminal yield
        try:
            for key, value in self._call_streaming(
                system=_DSS_SYSTEM,
                user_content=user_content,
                model=model,
                max_tokens=_DSS_MAX_TOKENS,
            ):
                if key is None:
                    in_tok, out_tok, full_text = value
                else:
                    sections[key] = value
                    yield key, value
        except Exception as exc:
            yield None, {'error': str(exc)}
            return
        finally:
            self.record_spend(in_tok * _SONNET_COST_IN + out_tok * _SONNET_COST_OUT)

        data = _parse_json_response(full_text)

        # Fallback witnesses (same as analyze_dss)
        if sp_text and not data.get('sp_witness'):
            data['sp_witness'] = {
                'present': True,
                'analysis_missing': True,
                'sp_text': sp_text,
                'divergences': [],
                'overall_note': (
                    'Samaritan Pentateuch text is available for this passage '
                    'but analysis could not be generated automatically.'
                ),
            }

        if pesh_text and not data.get('pesh_witness'):
            data['pesh_witness'] = {
                'present': True,
                'analysis_missing': True,
                'pesh_text': pesh_text,
                'divergences': [],
                'overall_note': (
                    'Peshitta text is available for this passage '
                    'but analysis could not be generated automatically.'
                ),
            }

        if vul_text and not data.get('vul_witness'):
            data['vul_witness'] = {
                'present': True,
                'analysis_missing': True,
                'vul_text': vul_text,
                'divergences': [],
                'overall_note': (
                    'Vulgate text is available for this passage '
                    'but analysis could not be generated automatically.'
                ),
            }

        if 'parse_error' not in data:
            self.save_cache(reference, tool, prompt_version, model, data)
            yield None, data
        else:
            fallback = sections if sections else data
            # Ensure witness fallbacks land in partial-sections path too
            if sp_text and not fallback.get('sp_witness'):
                fallback['sp_witness'] = data.get('sp_witness') or {
                    'present': True, 'analysis_missing': True, 'sp_text': sp_text,
                    'divergences': [], 'overall_note': (
                        'Samaritan Pentateuch text is available for this passage '
                        'but analysis could not be generated automatically.'
                    ),
                }
            if pesh_text and not fallback.get('pesh_witness'):
                fallback['pesh_witness'] = data.get('pesh_witness') or {
                    'present': True, 'analysis_missing': True, 'pesh_text': pesh_text,
                    'divergences': [], 'overall_note': (
                        'Peshitta text is available for this passage '
                        'but analysis could not be generated automatically.'
                    ),
                }
            if vul_text and not fallback.get('vul_witness'):
                fallback['vul_witness'] = data.get('vul_witness') or {
                    'present': True, 'analysis_missing': True, 'vul_text': vul_text,
                    'divergences': [], 'overall_note': (
                        'Vulgate text is available for this passage '
                        'but analysis could not be generated automatically.'
                    ),
                }
            yield None, fallback

    def analyze_theological(self, reference: str, vul_text: str = '', texts: dict = None) -> dict:
        """Return theologically motivated revision analysis for a book or passage.

        Returns dict with 'revisions', 'summary', 'overall_assessment', etc.
        On error: returns {'error': ..., 'revisions': [], ...}.
        """
        model          = THEOLOGICAL_MODEL
        prompt_version = PROMPT_VERSIONS['theological']
        tool           = 'theological'

        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            return cached

        if not self._client:
            return {
                'error': 'No API key configured. Set ANTHROPIC_API_KEY environment variable.',
                'scope': reference, 'revisions': [], 'summary': '', 'summary_plain': '',
                'overall_assessment': '', 'overall_plain': '',
                'bibcrit_assessment': {'title': '', 'reasoning': '', 'plain': '', 'confidence': 0.0},
            }

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            return {
                'error': (
                    f"Monthly analysis budget of ${self._cap_usd:.2f} reached. "
                    "Please try again next month or donate to increase the cap."
                ),
                'scope': reference, 'revisions': [], 'summary': '', 'summary_plain': '',
                'overall_assessment': '', 'overall_plain': '',
                'bibcrit_assessment': {'title': '', 'reasoning': '', 'plain': '', 'confidence': 0.0},
            }

        template = self.load_prompt('theological', prompt_version)
        user_content = (
            template
            .replace('{{REFERENCE}}', reference)
            .replace('{{VUL_TEXT}}',  vul_text)
            .replace('{{MT_TEXT}}',   (texts or {}).get('mt', ''))
            .replace('{{LXX_TEXT}}',  (texts or {}).get('lxx', ''))
            .replace('{{TARG_TEXT}}', (texts or {}).get('targ', ''))
            .replace('{{PESH_TEXT}}', (texts or {}).get('pesh', ''))
            .replace('{{SP_TEXT}}',   (texts or {}).get('sp', ''))
        ) if template else (
            f'Reference: {reference}\nVulgate: {vul_text or "(not loaded)"}\n'
            'Identify theologically motivated textual changes. Return JSON with revisions array.'
        )

        response = self._client.messages.create(
            model=model,
            max_tokens=8192,
            system=_THEOLOGICAL_SYSTEM,
            messages=[
                {'role': 'user',      'content': user_content},
            ],
        )

        cost = (response.usage.input_tokens  * _SONNET_COST_IN +
                response.usage.output_tokens * _SONNET_COST_OUT)
        self.record_spend(cost)

        raw  = response.content[0].text
        data = _parse_json_response(raw)
        self.save_cache(reference, tool, prompt_version, model, data)
        return data

    def stream_theological(self, reference: str, vul_text: str = '', texts: dict = None):
        """Streaming version of analyze_theological().

        Yields (key, value) pairs as each JSON section completes,
        followed by a final epilogue: ``(None, final_result_dict)``.
        The epilogue is always the last item; callers must handle ``key is None``.
        Caches the complete result internally.
        """
        model          = THEOLOGICAL_MODEL
        prompt_version = PROMPT_VERSIONS['theological']
        tool           = 'theological'

        # Cache hit: yield sections then epilogue
        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            for key, value in cached.items():
                yield key, value
                time.sleep(0.04)
            yield None, cached
            return

        if not self._client:
            yield None, {'error': 'No API key configured.'}
            return

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            yield None, {'error': 'Monthly budget reached.'}
            return

        template = self.load_prompt('theological', prompt_version)
        user_content = (
            template
            .replace('{{REFERENCE}}', reference)
            .replace('{{VUL_TEXT}}', vul_text)
            .replace('{{MT_TEXT}}',   (texts or {}).get('mt', ''))
            .replace('{{LXX_TEXT}}',  (texts or {}).get('lxx', ''))
            .replace('{{TARG_TEXT}}', (texts or {}).get('targ', ''))
            .replace('{{PESH_TEXT}}', (texts or {}).get('pesh', ''))
            .replace('{{SP_TEXT}}',   (texts or {}).get('sp', ''))
        ) if template else (
            f'Reference: {reference}\nVulgate: {vul_text or "(not loaded)"}\n'
            'Identify theologically motivated textual changes. Return JSON.'
        )

        sections: dict = {}
        in_tok = out_tok = 0
        full_text = '{'   # safe default if _call_streaming drops its terminal yield
        try:
            for key, value in self._call_streaming(
                system=_THEOLOGICAL_SYSTEM,
                user_content=user_content,
                model=model,
                max_tokens=8192,
            ):
                if key is None:
                    # Epilogue from _call_streaming: (in_tok, out_tok, full_text)
                    in_tok, out_tok, full_text = value
                else:
                    sections[key] = value
                    yield key, value
        except Exception as exc:
            yield None, {'error': str(exc)}
            return
        finally:
            self.record_spend(in_tok * _SONNET_COST_IN + out_tok * _SONNET_COST_OUT)

        data = _parse_json_response(full_text)
        if 'parse_error' not in data:
            self.save_cache(reference, tool, prompt_version, model, data)
            yield None, data
        else:
            # Fallback: reconstruct from yielded sections
            yield None, (sections if sections else data)

    def analyze_patristic(self, reference: str, gnt_text: str = '',
                          mt_text: str = '', lxx_text: str = '') -> dict:
        """Return patristic citation analysis for a passage.

        Returns dict with 'citations', 'transmission_synthesis', etc.
        gnt_text: raw GNT corpus text (NT passages only; empty for OT).
        On error: returns {'error': ..., 'citations': [], ...}.
        """
        model          = PATRISTIC_MODEL
        prompt_version = PROMPT_VERSIONS['patristic']
        tool           = 'patristic'

        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            return cached

        if not self._client:
            return {
                'error': 'No API key configured. Set ANTHROPIC_API_KEY environment variable.',
                'reference': reference, 'citations': [],
                'transmission_synthesis': '', 'transmission_synthesis_plain': '',
                'bibcrit_assessment': {'title': '', 'reasoning': '', 'plain': '', 'confidence': 0.0},
            }

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            return {
                'error': (
                    f"Monthly analysis budget of ${self._cap_usd:.2f} reached. "
                    "Please try again next month or donate to increase the cap."
                ),
                'reference': reference, 'citations': [],
                'transmission_synthesis': '', 'transmission_synthesis_plain': '',
                'bibcrit_assessment': {'title': '', 'reasoning': '', 'plain': '', 'confidence': 0.0},
            }

        template = self.load_prompt('patristic', prompt_version)
        gnt_line = (f'\nGNT (SBLGNT) corpus text: {gnt_text}\n'
                    'Use this as the reference text when comparing Father citations for this NT passage.\n'
                   ) if gnt_text else ''
        user_content = (
            template.replace('{{REFERENCE}}', reference).replace('{{GNT_TEXT}}', gnt_text or '(none)')
            .replace('{{MT_TEXT}}', mt_text or '(none)').replace('{{LXX_TEXT}}', lxx_text or '(none)')
        ) if template else (
            f'Reference: {reference}\n{gnt_line}'
            'Trace patristic citations and text forms. Return JSON with citations array.'
        )

        response = self._client.messages.create(
            model=model,
            max_tokens=8192,
            system=_PATRISTIC_SYSTEM,
            messages=[
                {'role': 'user',      'content': user_content},
            ],
        )

        cost = (response.usage.input_tokens  * _SONNET_COST_IN +
                response.usage.output_tokens * _SONNET_COST_OUT)
        self.record_spend(cost)

        raw  = response.content[0].text
        data = _parse_json_response(raw)
        self.save_cache(reference, tool, prompt_version, model, data)
        return data

    def stream_patristic(self, reference: str, gnt_text: str = '',
                         mt_text: str = '', lxx_text: str = ''):
        """Streaming version of analyze_patristic().

        Yields (key, value) pairs as each JSON section completes,
        followed by a final epilogue: ``(None, final_result_dict)``.
        """
        model          = PATRISTIC_MODEL
        prompt_version = PROMPT_VERSIONS['patristic']
        tool           = 'patristic'

        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            for key, value in cached.items():
                yield key, value
                time.sleep(0.04)
            yield None, cached
            return

        if not self._client:
            yield None, {'error': 'No API key configured.'}
            return

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            yield None, {'error': 'Monthly budget reached.'}
            return

        template = self.load_prompt('patristic', prompt_version)
        user_content = (
            template.replace('{{REFERENCE}}', reference).replace('{{GNT_TEXT}}', gnt_text or '(none)')
            .replace('{{MT_TEXT}}', mt_text or '(none)').replace('{{LXX_TEXT}}', lxx_text or '(none)')
        ) if template else (
            f'Reference: {reference}\n'
            + (f'GNT (SBLGNT) corpus text: {gnt_text}\n' if gnt_text else '')
            + 'Trace patristic citations and text forms. Return JSON with citations array.'
        )

        sections: dict = {}
        in_tok = out_tok = 0
        full_text = '{'   # safe default if _call_streaming drops its terminal yield
        try:
            for key, value in self._call_streaming(
                system=_PATRISTIC_SYSTEM,
                user_content=user_content,
                model=model,
                max_tokens=8192,
            ):
                if key is None:
                    in_tok, out_tok, full_text = value
                else:
                    sections[key] = value
                    yield key, value
        except Exception as exc:
            yield None, {'error': str(exc)}
            return
        finally:
            self.record_spend(in_tok * _SONNET_COST_IN + out_tok * _SONNET_COST_OUT)

        data = _parse_json_response(full_text)
        if 'parse_error' not in data:
            self.save_cache(reference, tool, prompt_version, model, data)
            yield None, data
        else:
            yield None, (sections if sections else data)

    def analyze_genealogy(self, book: str, vul_text: str = '',
                          graph_text: str = '', dss_sigla: str = '') -> dict:
        """Return the model's commentary on the fixed transmission graph of a book.

        The graph itself is built in code (biblical_core.genealogy_graph) and
        merged at serve time; graph_text is its listing for the prompt.
        Returns dict with 'archetype_description', 'key_divergences',
        'transmission_narrative', 'transmission_plain', 'graph_comments',
        'proposed_edges', 'bibcrit_assessment'.
        """
        model          = GENEALOGY_MODEL
        prompt_version = PROMPT_VERSIONS['genealogy']
        tool           = 'genealogy'

        cached = self.get_cached(book, tool, prompt_version, model)
        if cached:
            return cached

        if not self._client:
            return {
                'error': 'No API key configured. Set ANTHROPIC_API_KEY environment variable.',
                'book': book, 'key_divergences': [], 'transmission_narrative': '',
                'transmission_plain': '', 'archetype_description': '',
                'graph_comments': [], 'proposed_edges': [],
                'bibcrit_assessment': {'title': '', 'plain': '', 'confidence': 0.0},
            }

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            return {
                'error': (
                    f"Monthly analysis budget of ${self._cap_usd:.2f} reached. "
                    "Please try again next month or donate to increase the cap."
                ),
                'book': book, 'key_divergences': [], 'transmission_narrative': '',
                'transmission_plain': '', 'archetype_description': '',
                'graph_comments': [], 'proposed_edges': [],
                'bibcrit_assessment': {'title': '', 'plain': '', 'confidence': 0.0},
            }

        if not graph_text:
            from biblical_core.genealogy_graph import build_graph, graph_for_prompt
            graph_text = graph_for_prompt(build_graph(book))
        template = self.load_prompt('genealogy', prompt_version)
        user_content = (
            template
            .replace('{{BOOK}}',      book)
            .replace('{{GRAPH}}',     graph_text)
            .replace('{{DSS_SIGLA}}', dss_sigla or 'none')
            .replace('{{VUL_TEXT}}',  vul_text)
        ) if template else (
            f'Book: {book}\nFixed transmission graph:\n{graph_text}\n'
            'Write commentary on this graph without redrawing it. Return JSON with '
            'archetype_description, key_divergences, transmission_narrative, '
            'transmission_plain, graph_comments, proposed_edges, bibcrit_assessment.'
        )

        response = self._client.messages.create(
            model=model,
            max_tokens=16384,
            system=_GENEALOGY_SYSTEM,
            messages=[
                {'role': 'user',      'content': user_content},
            ],
        )

        cost = (response.usage.input_tokens  * _SONNET_COST_IN +
                response.usage.output_tokens * _SONNET_COST_OUT)
        self.record_spend(cost)

        raw  = response.content[0].text
        data = _parse_json_response(raw)
        if 'parse_error' not in data:
            self.save_cache(book, tool, prompt_version, model, data)
        return data

    def stream_genealogy(self, book: str, vul_text: str = '',
                         graph_text: str = '', dss_sigla: str = ''):
        """Streaming version of analyze_genealogy().

        Yields (key, value) pairs as each JSON section completes,
        followed by a final epilogue: ``(None, final_result_dict)``.
        """
        model          = GENEALOGY_MODEL
        prompt_version = PROMPT_VERSIONS['genealogy']
        tool           = 'genealogy'

        cached = self.get_cached(book, tool, prompt_version, model)
        if cached:
            for key, value in cached.items():
                yield key, value
                time.sleep(0.04)
            yield None, cached
            return

        if not self._client:
            yield None, {'error': 'No API key configured.'}
            return

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            yield None, {'error': 'Monthly budget reached.'}
            return

        if not graph_text:
            from biblical_core.genealogy_graph import build_graph, graph_for_prompt
            graph_text = graph_for_prompt(build_graph(book))
        template = self.load_prompt('genealogy', prompt_version)
        user_content = (
            template
            .replace('{{BOOK}}',      book)
            .replace('{{GRAPH}}',     graph_text)
            .replace('{{DSS_SIGLA}}', dss_sigla or 'none')
            .replace('{{VUL_TEXT}}',  vul_text)
        ) if template else (
            f'Book: {book}\nFixed transmission graph:\n{graph_text}\n'
            'Write commentary on this graph without redrawing it. Return JSON with '
            'archetype_description, key_divergences, transmission_narrative, '
            'transmission_plain, graph_comments, proposed_edges, bibcrit_assessment.'
        )

        sections: dict = {}
        in_tok = out_tok = 0
        full_text = '{'   # safe default if _call_streaming drops its terminal yield
        try:
            for key, value in self._call_streaming(
                system=_GENEALOGY_SYSTEM,
                user_content=user_content,
                model=model,
                max_tokens=16384,
            ):
                if key is None:
                    in_tok, out_tok, full_text = value
                else:
                    sections[key] = value
                    yield key, value
        except Exception as exc:
            yield None, {'error': str(exc)}
            return
        finally:
            self.record_spend(in_tok * _SONNET_COST_IN + out_tok * _SONNET_COST_OUT)

        data = _parse_json_response(full_text)
        if 'parse_error' not in data:
            self.save_cache(book, tool, prompt_version, model, data)
            yield None, data
        else:
            yield None, (sections if sections else data)

    def analyze_targum(self, reference: str, mt_text: str = '',
                       lxx_text: str = '', targ_text: str = '',
                       manuscript: str = 'Onkelos') -> dict:
        """Return Targum comparison analysis for a biblical passage.

        manuscript: 'Onkelos' (Torah) or 'Jonathan' (Prophets).
        Returns dict with 'synthesis', 'rendering_fidelity', 'theological_modifications', etc.
        On error: returns {'error': ..., 'synthesis': '', ...}.
        """
        model          = TARGUM_MODEL
        prompt_version = PROMPT_VERSIONS['targum']
        tool           = 'targum'

        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            return cached

        if not self._client:
            return {
                'error': 'No API key configured. Set ANTHROPIC_API_KEY environment variable.',
                'reference': reference, 'manuscript': manuscript,
                'synthesis': '', 'rendering_fidelity': {}, 'theological_modifications': [],
                'targumic_expansions': [], 'messianic_reinterpretation': {'present': False},
                'lxx_alignment': {}, 'key_divergences': [],
                'assessment': {'title': '', 'reasoning': '', 'plain': '', 'confidence': 0.0, 'next_steps': ''},
                'citations': {'sbl': '', 'bibtex': ''},
            }

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            return {
                'error': (
                    f"Monthly analysis budget of ${self._cap_usd:.2f} reached. "
                    "Please try again next month or donate to increase the cap."
                ),
                'reference': reference, 'manuscript': manuscript,
                'synthesis': '', 'rendering_fidelity': {}, 'theological_modifications': [],
                'targumic_expansions': [], 'messianic_reinterpretation': {'present': False},
                'lxx_alignment': {}, 'key_divergences': [],
                'assessment': {'title': '', 'reasoning': '', 'plain': '', 'confidence': 0.0, 'next_steps': ''},
                'citations': {'sbl': '', 'bibtex': ''},
            }

        template = self.load_prompt('targum', prompt_version)
        user_content = (
            template
            .replace('{{REFERENCE}}',  reference)
            .replace('{{MANUSCRIPT}}', manuscript)
            .replace('{{MT_TEXT}}',    mt_text)
            .replace('{{LXX_TEXT}}',   lxx_text)
            .replace('{{TARG_TEXT}}',  targ_text)
        ) if template else (
            f'Reference: {reference}\nManuscript: {manuscript}\n'
            f'MT: {mt_text}\nLXX: {lxx_text}\nTargum: {targ_text or "(not available)"}\n'
            'Analyze Targum rendering. Return JSON with synthesis, rendering_fidelity, '
            'theological_modifications, targumic_expansions, messianic_reinterpretation, '
            'lxx_alignment, key_divergences, assessment, citations.'
        )

        response = self._client.messages.create(
            model=model,
            max_tokens=8192,
            system=_TARGUM_SYSTEM,
            messages=[
                {'role': 'user',      'content': user_content},
            ],
        )

        cost = (response.usage.input_tokens  * _SONNET_COST_IN +
                response.usage.output_tokens * _SONNET_COST_OUT)
        self.record_spend(cost)

        raw  = response.content[0].text
        data = _parse_json_response(raw)

        # Retry once if JSON parsing failed; never persist a parse error to cache.
        if 'parse_error' in data:
            resp2 = self._client.messages.create(
                model=model, max_tokens=8192, system=_TARGUM_SYSTEM,
                messages=[{'role': 'user', 'content': user_content}],
            )
            self.record_spend(resp2.usage.input_tokens * _SONNET_COST_IN +
                              resp2.usage.output_tokens * _SONNET_COST_OUT)
            data2 = _parse_json_response(resp2.content[0].text)
            if 'parse_error' not in data2:
                data = data2

        if 'parse_error' not in data:
            self.save_cache(reference, tool, prompt_version, model, data)
        return data

    def stream_targum(self, reference: str, mt_text: str = '',
                      lxx_text: str = '', targ_text: str = '',
                      manuscript: str = 'Onkelos'):
        """Streaming version of analyze_targum().

        Yields (key, value) pairs as each JSON section completes,
        followed by a final epilogue: ``(None, final_result_dict)``.
        No JSON parse retry — if parse fails, result is not cached.
        """
        model          = TARGUM_MODEL
        prompt_version = PROMPT_VERSIONS['targum']
        tool           = 'targum'

        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            for key, value in cached.items():
                yield key, value
                time.sleep(0.04)
            yield None, cached
            return

        if not self._client:
            yield None, {'error': 'No API key configured.'}
            return

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            yield None, {'error': 'Monthly budget reached.'}
            return

        template = self.load_prompt('targum', prompt_version)
        user_content = (
            template
            .replace('{{REFERENCE}}',  reference)
            .replace('{{MANUSCRIPT}}', manuscript)
            .replace('{{MT_TEXT}}',    mt_text)
            .replace('{{LXX_TEXT}}',   lxx_text)
            .replace('{{TARG_TEXT}}',  targ_text)
        ) if template else (
            f'Reference: {reference}\nManuscript: {manuscript}\n'
            f'MT: {mt_text}\nLXX: {lxx_text}\nTargum: {targ_text or "(not available)"}\n'
            'Analyze Targum rendering. Return JSON with synthesis, rendering_fidelity, '
            'theological_modifications, targumic_expansions, messianic_reinterpretation, '
            'lxx_alignment, key_divergences, assessment, citations.'
        )

        sections: dict = {}
        in_tok = out_tok = 0
        full_text = '{'   # safe default if _call_streaming drops its terminal yield
        try:
            for key, value in self._call_streaming(
                system=_TARGUM_SYSTEM,
                user_content=user_content,
                model=model,
                max_tokens=8192,
            ):
                if key is None:
                    in_tok, out_tok, full_text = value
                else:
                    sections[key] = value
                    yield key, value
        except Exception as exc:
            yield None, {'error': str(exc)}
            return
        finally:
            self.record_spend(in_tok * _SONNET_COST_IN + out_tok * _SONNET_COST_OUT)

        data = _parse_json_response(full_text)
        if 'parse_error' not in data:
            self.save_cache(reference, tool, prompt_version, model, data)
            yield None, data
        else:
            yield None, (sections if sections else data)

    def analyze_nt_text(self, reference: str, gnt_text: str = '') -> dict:
        """Return NT textual tradition analysis for a New Testament passage.

        Uses SBLGNT corpus data where available.
        Returns dict with 'text_basis', 'witness_groups', 'other_witnesses',
        'text_stability', etc.
        On error: returns {'error': ..., 'synthesis': '', ...}.
        """
        model          = NT_TEXT_MODEL
        prompt_version = PROMPT_VERSIONS['nt_text']
        tool           = 'nt_text'

        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            return cached

        if not self._client:
            return {
                'error': 'No API key configured. Set ANTHROPIC_API_KEY environment variable.',
                'reference': reference, 'text_basis': {}, 'witness_groups': {},
                'other_witnesses': [], 'text_stability': {}, 'variant_register': [],
                'disputed_passage': None,
                'synthesis': '',
                'assessment': {'title': '', 'reasoning': '', 'plain': '', 'confidence': 0.0, 'recommended_reading': '', 'open_questions': ''},
            }

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            return {
                'error': (
                    f"Monthly analysis budget of ${self._cap_usd:.2f} reached. "
                    "Please try again next month or donate to increase the cap."
                ),
                'reference': reference, 'text_basis': {}, 'witness_groups': {},
                'other_witnesses': [], 'text_stability': {}, 'variant_register': [],
                'disputed_passage': None,
                'synthesis': '',
                'assessment': {'title': '', 'reasoning': '', 'plain': '', 'confidence': 0.0, 'recommended_reading': '', 'open_questions': ''},
            }

        template = self.load_prompt('nt_text', prompt_version)
        user_content = (
            template
            .replace('{{REFERENCE}}', reference)
            .replace('{{GNT_TEXT}}',  gnt_text)
        ) if template else (
            f'Reference: {reference}\nGNT: {gnt_text or "(not available)"}\n'
            'Analyze NT textual tradition. Return JSON with text_basis, witness_groups, '
            'other_witnesses, text_stability, variant_register, disputed_passage, synthesis, '
            'assessment.'
        )

        response = self._client.messages.create(
            model=model,
            max_tokens=8192,
            system=_NT_TEXT_SYSTEM,
            messages=[
                {'role': 'user',      'content': user_content},
            ],
        )

        cost = (response.usage.input_tokens  * _SONNET_COST_IN +
                response.usage.output_tokens * _SONNET_COST_OUT)
        self.record_spend(cost)

        raw  = response.content[0].text
        data = _parse_json_response(raw)

        # Retry once if JSON parsing failed; never persist a parse error to cache.
        if 'parse_error' in data:
            resp2 = self._client.messages.create(
                model=model, max_tokens=8192, system=_NT_TEXT_SYSTEM,
                messages=[{'role': 'user', 'content': user_content}],
            )
            self.record_spend(resp2.usage.input_tokens * _SONNET_COST_IN +
                              resp2.usage.output_tokens * _SONNET_COST_OUT)
            data2 = _parse_json_response(resp2.content[0].text)
            if 'parse_error' not in data2:
                data = data2

        if _breaks_caesarean_rule(data):
            return {'rule_violation': 'caesarean'}
        if 'parse_error' not in data:
            self.save_cache(reference, tool, prompt_version, model, data)
        return data

    def analyze_lxx_ms(self, reference: str, lxx_text: str = '') -> dict:
        """Return LXX manuscript-variant analysis for a passage.

        Describes attested divergences among the great uncials (B, Aleph, A)
        from the critical apparatus — NOT a diplomatic transcription.
        Returns dict with 'passage_summary', 'witnesses', 'divergences', 'assessment'.
        On error: returns a populated empty-shape dict.
        """
        model          = LXX_MS_MODEL
        prompt_version = PROMPT_VERSIONS['lxx_ms_variants']
        tool           = 'lxx_ms_variants'

        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            return cached

        _empty = {
            'reference': reference, 'passage_summary': '', 'witnesses': [],
            'divergences': [],
            'assessment': {'synthesis': '', 'overall_confidence': 0.0, 'verify_against': ''},
        }

        if not self._client:
            return {**_empty, 'error': 'No API key configured. Set ANTHROPIC_API_KEY environment variable.'}

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            return {**_empty, 'error': (
                f"Monthly analysis budget of ${self._cap_usd:.2f} reached. "
                "Please try again next month or donate to increase the cap."
            )}

        template = self.load_prompt('lxx_ms_variants', prompt_version)
        user_content = (
            template
            .replace('{{REFERENCE}}', reference)
            .replace('{{LXX_TEXT}}',  lxx_text)
            .replace('{{COVERAGE}}',  coverage_for_prompt(reference))
        ) if template else (
            f'Reference: {reference}\nLXX: {lxx_text or "(not available)"}\n'
            'Analyze LXX manuscript divergences among B, Aleph, A. Return JSON with '
            'passage_summary, witnesses, divergences, assessment.'
        )

        response = self._client.messages.create(
            model=model,
            max_tokens=8192,
            system=_LXX_MS_SYSTEM,
            messages=[
                {'role': 'user', 'content': user_content},
            ],
        )

        cost = (response.usage.input_tokens  * _SONNET_COST_IN +
                response.usage.output_tokens * _SONNET_COST_OUT)
        self.record_spend(cost)

        raw  = response.content[0].text
        data = _parse_json_response(raw)

        # Retry once if JSON parsing failed; never persist a parse error to cache.
        if 'parse_error' in data:
            resp2 = self._client.messages.create(
                model=model, max_tokens=8192, system=_LXX_MS_SYSTEM,
                messages=[{'role': 'user', 'content': user_content}],
            )
            self.record_spend(resp2.usage.input_tokens * _SONNET_COST_IN +
                              resp2.usage.output_tokens * _SONNET_COST_OUT)
            data2 = _parse_json_response(resp2.content[0].text)
            if 'parse_error' not in data2:
                data = data2

        if 'parse_error' not in data:
            self.save_cache(reference, tool, prompt_version, model, data)
        return data

    def analyze_stl(self, reference: str, mt_text: str = '',
                    lxx_text: str = '') -> dict:
        """Return Second Temple Literature bridge analysis for a biblical passage.

        No STL corpus required — uses Claude training knowledge for all five works.
        Returns dict with 'synthesis', 'allusions', 'works_covered', etc.
        On error: returns {'error': ..., 'synthesis': '', 'allusions': [], ...}.
        """
        model          = STL_MODEL
        prompt_version = PROMPT_VERSIONS['stl']
        tool           = 'stl'

        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            return cached

        _empty = {
            'reference': reference, 'synthesis': '', 'allusions': [],
            'works_covered': {
                '1_enoch':  {'present': False, 'passage_count': 0},
                'jubilees': {'present': False, 'passage_count': 0},
                'sirach':   {'present': False, 'passage_count': 0},
                '4_ezra':   {'present': False, 'passage_count': 0},
                'tobit':    {'present': False, 'passage_count': 0},
            },
            'dss_significance': None, 'nt_significance': None,
            'directionality_summary': '',
            'assessment': {'title': '', 'reasoning': '', 'plain': '',
                           'confidence': 0.0, 'next_steps': ''},
            'citations': {'sbl': '', 'bibtex': ''},
        }

        if not self._client:
            return {**_empty, 'error': 'No API key configured. Set ANTHROPIC_API_KEY environment variable.'}

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            return {**_empty, 'error': (
                f"Monthly analysis budget of ${self._cap_usd:.2f} reached. "
                "Please try again next month or donate to increase the cap."
            )}

        template = self.load_prompt('stl', prompt_version)
        user_content = (
            template
            .replace('{{REFERENCE}}', reference)
            .replace('{{MT_TEXT}}',   mt_text)
            .replace('{{LXX_TEXT}}',  lxx_text)
        ) if template else (
            f'Reference: {reference}\nMT: {mt_text}\nLXX: {lxx_text or "(not available)"}\n'
            'Analyze Second Temple Literature connections. Return JSON with synthesis, allusions, '
            'works_covered, dss_significance, nt_significance, directionality_summary, assessment, citations.'
        )

        response = self._client.messages.create(
            model=model,
            max_tokens=16000,
            system=_STL_SYSTEM,
            messages=[{'role': 'user', 'content': user_content}],
        )

        cost = (response.usage.input_tokens  * _SONNET_COST_IN +
                response.usage.output_tokens * _SONNET_COST_OUT)
        self.record_spend(cost)

        raw  = response.content[0].text
        data = _parse_json_response(raw)

        # Retry once if JSON parsing failed; never persist a parse error.
        if 'parse_error' in data:
            resp2 = self._client.messages.create(
                model=model, max_tokens=16000, system=_STL_SYSTEM,
                messages=[{'role': 'user', 'content': user_content}],
            )
            self.record_spend(resp2.usage.input_tokens * _SONNET_COST_IN +
                              resp2.usage.output_tokens * _SONNET_COST_OUT)
            data2 = _parse_json_response(resp2.content[0].text)
            if 'parse_error' not in data2:
                data = data2

        if 'parse_error' not in data:
            self.save_cache(reference, tool, prompt_version, model, data)
        return data

    def stream_stl(self, reference: str, mt_text: str = '',
                   lxx_text: str = ''):
        """Streaming version of analyze_stl().

        Yields (key, value) pairs as each JSON section completes,
        followed by a final epilogue: (None, final_result_dict).
        No JSON parse retry — if parse fails, result is not cached.
        """
        model          = STL_MODEL
        prompt_version = PROMPT_VERSIONS['stl']
        tool           = 'stl'

        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            for key, value in cached.items():
                yield key, value
                time.sleep(0.04)
            yield None, cached
            return

        if not self._client:
            yield None, {'error': 'No API key configured.'}
            return

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            yield None, {'error': 'Monthly budget reached.'}
            return

        template = self.load_prompt('stl', prompt_version)
        user_content = (
            template
            .replace('{{REFERENCE}}', reference)
            .replace('{{MT_TEXT}}',   mt_text)
            .replace('{{LXX_TEXT}}',  lxx_text)
        ) if template else (
            f'Reference: {reference}\nMT: {mt_text}\nLXX: {lxx_text or "(not available)"}\n'
            'Analyze Second Temple Literature connections. Return JSON.'
        )

        sections: dict = {}
        in_tok = out_tok = 0
        full_text = '{'
        try:
            for key, value in self._call_streaming(
                system=_STL_SYSTEM,
                user_content=user_content,
                model=model,
                max_tokens=16000,
            ):
                if key is None:
                    in_tok, out_tok, full_text = value
                else:
                    sections[key] = value
                    yield key, value
        except Exception as exc:
            yield None, {'error': str(exc)}
            return
        finally:
            self.record_spend(in_tok * _SONNET_COST_IN + out_tok * _SONNET_COST_OUT)

        data = _parse_json_response(full_text)
        if 'parse_error' not in data:
            self.save_cache(reference, tool, prompt_version, model, data)
            yield None, data
        else:
            yield None, (sections if sections else data)

    def stream_nt_text(self, reference: str, gnt_text: str = ''):
        """Streaming version of analyze_nt_text().

        Yields (key, value) pairs as each JSON section completes,
        followed by a final epilogue: ``(None, final_result_dict)``.
        No JSON parse retry — if parse fails, result is not cached.
        """
        model          = NT_TEXT_MODEL
        prompt_version = PROMPT_VERSIONS['nt_text']
        tool           = 'nt_text'

        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            for key, value in cached.items():
                yield key, value
                time.sleep(0.04)
            yield None, cached
            return

        if not self._client:
            yield None, {'error': 'No API key configured.'}
            return

        template = self.load_prompt('nt_text', prompt_version)
        user_content = (
            template
            .replace('{{REFERENCE}}', reference)
            .replace('{{GNT_TEXT}}',  gnt_text)
        ) if template else (
            f'Reference: {reference}\nGNT: {gnt_text or "(not available)"}\n'
            'Analyze NT textual tradition. Return JSON with text_basis, witness_groups, '
            'other_witnesses, text_stability, variant_register, disputed_passage, synthesis, '
            'assessment.'
        )

        for attempt in range(2):
            if self.get_budget()['spend_usd'] >= self._cap_usd:
                yield None, {'error': 'Monthly budget reached.'}
                return

            sections: dict = {}
            in_tok = out_tok = 0
            full_text = '{'   # safe default if _call_streaming drops its terminal yield
            try:
                for key, value in self._call_streaming(
                    system=_NT_TEXT_SYSTEM,
                    user_content=user_content + (_CAESAREAN_CORRECTION if attempt else ''),
                    model=model,
                    max_tokens=8192,
                ):
                    if key is None:
                        in_tok, out_tok, full_text = value
                    elif not _breaks_caesarean_rule({key: value}):
                        sections[key] = value
                        yield key, value
            except Exception as exc:
                yield None, {'error': str(exc)}
                return
            finally:
                self.record_spend(in_tok * _SONNET_COST_IN + out_tok * _SONNET_COST_OUT)

            data = _parse_json_response(full_text)
            if 'parse_error' in data:
                yield None, (sections if sections else data)
                return
            if not _breaks_caesarean_rule(data):
                self.save_cache(reference, tool, prompt_version, model, data)
                yield None, data
                return

        yield None, {'rule_violation': 'caesarean'}

    def stream_lxx_ms(self, reference: str, lxx_text: str = ''):
        """Streaming version of analyze_lxx_ms().

        Yields (key, value) pairs as each JSON section completes,
        followed by a final epilogue: ``(None, final_result_dict)``.
        No JSON parse retry — if parse fails, result is not cached.
        """
        model          = LXX_MS_MODEL
        prompt_version = PROMPT_VERSIONS['lxx_ms_variants']
        tool           = 'lxx_ms_variants'

        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            for key, value in cached.items():
                yield key, value
                time.sleep(0.04)
            yield None, cached
            return

        if not self._client:
            yield None, {'error': 'No API key configured.'}
            return

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            yield None, {'error': 'Monthly budget reached.'}
            return

        template = self.load_prompt('lxx_ms_variants', prompt_version)
        user_content = (
            template
            .replace('{{REFERENCE}}', reference)
            .replace('{{LXX_TEXT}}',  lxx_text)
            .replace('{{COVERAGE}}',  coverage_for_prompt(reference))
        ) if template else (
            f'Reference: {reference}\nLXX: {lxx_text or "(not available)"}\n'
            'Analyze LXX manuscript divergences among B, Aleph, A. Return JSON with '
            'passage_summary, witnesses, divergences, assessment.'
        )

        sections: dict = {}
        in_tok = out_tok = 0
        full_text = '{'   # safe default if _call_streaming drops its terminal yield
        try:
            for key, value in self._call_streaming(
                system=_LXX_MS_SYSTEM,
                user_content=user_content,
                model=model,
                max_tokens=8192,
            ):
                if key is None:
                    in_tok, out_tok, full_text = value
                else:
                    sections[key] = value
                    yield key, value
        except Exception as exc:
            yield None, {'error': str(exc)}
            return
        finally:
            self.record_spend(in_tok * _SONNET_COST_IN + out_tok * _SONNET_COST_OUT)

        data = _parse_json_response(full_text)
        if 'parse_error' not in data:
            self.save_cache(reference, tool, prompt_version, model, data)
            yield None, data
        else:
            yield None, (sections if sections else data)

    def analyze_divergence(self, reference: str, mt_text: str,
                           lxx_text: str, dss_text: str = '(none)') -> dict:
        """Return divergence analysis. Checks cache first.

        Returns dict with 'divergences', 'summary_technical', 'summary_plain'.
        On error (no API key, budget exceeded, parse failure): returns {'error': ..., 'divergences': []}.
        """
        model = DIVERGENCE_MODEL
        prompt_version = PROMPT_VERSIONS['divergence']

        cached = self.get_cached(reference, 'divergence', prompt_version, model)
        if cached:
            return cached

        if not self._client:
            return {
                'error': 'No API key configured. Set ANTHROPIC_API_KEY environment variable.',
                'divergences': [],
                'summary_technical': '',
                'summary_plain': '',
            }

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            return {
                'error': (
                    f"Monthly analysis budget of ${self._cap_usd:.2f} reached. "
                    "Please try again next month or donate to increase the cap."
                ),
                'divergences': [],
                'summary_technical': '',
                'summary_plain': '',
            }

        template = self.load_prompt('divergence', prompt_version)
        user_content = (
            template
            .replace('{{REFERENCE}}', reference)
            .replace('{{MT_TEXT}}', mt_text)
            .replace('{{LXX_TEXT}}', lxx_text)
            .replace('{{DSS_TEXT}}', dss_text)
        ) if template else (
            f'Reference: {reference}\nMT: {mt_text}\nLXX: {lxx_text}\n'
            'Analyze divergences. Return JSON with divergences array.'
        )

        response = self._client.messages.create(
            model=model,
            max_tokens=8192,
            system=_DIVERGENCE_SYSTEM,
            messages=[
                {'role': 'user', 'content': user_content},
            ],
        )

        cost = (response.usage.input_tokens * _SONNET_COST_IN +
                response.usage.output_tokens * _SONNET_COST_OUT)
        self.record_spend(cost)

        raw = response.content[0].text  # prepend the pre-filled opening brace
        data = _parse_json_response(raw)
        self.save_cache(reference, 'divergence', prompt_version, model, data)
        return data

    def stream_divergence(self, reference: str, mt_text: str, lxx_text: str,
                          dss_text: str = '(none)'):
        """Streaming version of analyze_divergence().

        Yields (key, value) pairs as each JSON section completes,
        followed by a final epilogue: ``(None, final_result_dict)``.
        """
        model          = DIVERGENCE_MODEL
        prompt_version = PROMPT_VERSIONS['divergence']
        tool           = 'divergence'

        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            for key, value in cached.items():
                yield key, value
                time.sleep(0.04)
            yield None, cached
            return

        if not self._client:
            yield None, {'error': 'No API key configured.'}
            return

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            yield None, {'error': 'Monthly budget reached.'}
            return

        template = self.load_prompt('divergence', prompt_version)
        user_content = (
            template
            .replace('{{REFERENCE}}', reference)
            .replace('{{MT_TEXT}}', mt_text)
            .replace('{{LXX_TEXT}}', lxx_text)
            .replace('{{DSS_TEXT}}', dss_text)
        ) if template else (
            f'Reference: {reference}\nMT: {mt_text}\nLXX: {lxx_text}\n'
            'Analyze divergences. Return JSON with divergences array.'
        )

        sections: dict = {}
        in_tok = out_tok = 0
        full_text = '{'   # safe default if _call_streaming drops its terminal yield
        try:
            for key, value in self._call_streaming(
                system=_DIVERGENCE_SYSTEM,
                user_content=user_content,
                model=model,
                max_tokens=8192,
            ):
                if key is None:
                    in_tok, out_tok, full_text = value
                else:
                    sections[key] = value
                    yield key, value
        except Exception as exc:
            yield None, {'error': str(exc)}
            return
        finally:
            self.record_spend(in_tok * _SONNET_COST_IN + out_tok * _SONNET_COST_OUT)

        data = _parse_json_response(full_text)
        if 'parse_error' not in data:
            self.save_cache(reference, tool, prompt_version, model, data)
            yield None, data
        else:
            yield None, (sections if sections else data)


    def analyze_nt_ot(self, reference: str, nt_text: str = '',
                      ot_context: str = '') -> dict:
        """Return NT use of OT analysis for a NT passage.

        Returns dict with 'allusions', 'summary_technical', 'summary_plain', 'bibcrit_hypothesis'.
        On error: returns {'error': ..., 'allusions': []}.
        """
        model          = NT_OT_MODEL
        prompt_version = PROMPT_VERSIONS['nt_ot']
        tool           = 'nt_ot'

        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            return cached

        if not self._client:
            return {
                'error': 'No API key configured. Set ANTHROPIC_API_KEY environment variable.',
                'allusions': [], 'summary_technical': '', 'summary_plain': '',
                'bibcrit_hypothesis': {'title': '', 'reasoning': '', 'plain': '', 'confidence': 0.0},
            }

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            return {
                'error': (
                    f"Monthly analysis budget of ${self._cap_usd:.2f} reached. "
                    "Please try again next month or donate to increase the cap."
                ),
                'allusions': [], 'summary_technical': '', 'summary_plain': '',
                'bibcrit_hypothesis': {'title': '', 'reasoning': '', 'plain': '', 'confidence': 0.0},
            }

        template = self.load_prompt('nt_ot', prompt_version)
        user_content = (
            template
            .replace('{{NT_REFERENCE}}', reference)
            .replace('{{NT_TEXT}}', nt_text or '')
            .replace('{{OT_REFS}}', ot_context or '')
        ) if template else (
            f'NT Reference: {reference}\nNT Text: {nt_text}\n'
            'Identify OT allusions. Return JSON with allusions array.'
        )

        response = self._client.messages.create(
            model=model,
            max_tokens=8192,
            system=_NT_OT_SYSTEM,
            messages=[
                {'role': 'user',      'content': user_content},
            ],
        )

        cost = (response.usage.input_tokens  * _SONNET_COST_IN +
                response.usage.output_tokens * _SONNET_COST_OUT)
        self.record_spend(cost)

        raw  = response.content[0].text
        data = _parse_json_response(raw)
        self.save_cache(reference, tool, prompt_version, model, data)
        return data

    def identify_ot_references(self, reference: str, nt_text: str = '') -> list:
        """First pass for NT-OT: which Old Testament passages does this NT passage use?

        Lets the main call compare against corpus text. Returns [] on any failure,
        and the main call then says the texts are missing.
        """
        if not self._client or self.get_budget()['spend_usd'] >= self._cap_usd:
            return []
        response = self._client.messages.create(
            model=NT_OT_MODEL,
            max_tokens=400,
            system='Return ONLY raw JSON. The response must start with { and end with }.',
            messages=[{'role': 'user', 'content': (
                f'NT passage: {reference}\nText: {nt_text}\n\n'
                'List the Old Testament passages this text cites or clearly alludes to. '
                'Do not list a passage on shared subject matter alone. Use full English book names and '
                'Hebrew verse numbering (e.g. "Isaiah 40:3", "Psalm 110:1"). At most 8. '
                'Return {"ot_references": ["..."]}, with an empty list if there are none.'
            )}],
        )
        self.record_spend(response.usage.input_tokens * _SONNET_COST_IN +
                          response.usage.output_tokens * _SONNET_COST_OUT)
        data = _parse_json_response(response.content[0].text)
        refs = data.get('ot_references') if isinstance(data, dict) else None
        return [r for r in refs if isinstance(r, str)][:8] if isinstance(refs, list) else []

    def stream_nt_ot(self, reference: str, nt_text: str = '',
                     ot_context: str = ''):
        """Streaming version of analyze_nt_ot().

        Yields (key, value) pairs as each JSON section completes,
        followed by a final epilogue: ``(None, final_result_dict)``.
        """
        model          = NT_OT_MODEL
        prompt_version = PROMPT_VERSIONS['nt_ot']
        tool           = 'nt_ot'

        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            for key, value in cached.items():
                yield key, value
                time.sleep(0.04)
            yield None, cached
            return

        if not self._client:
            yield None, {'error': 'No API key configured.'}
            return

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            yield None, {'error': 'Monthly budget reached.'}
            return

        template = self.load_prompt('nt_ot', prompt_version)
        user_content = (
            template
            .replace('{{NT_REFERENCE}}', reference)
            .replace('{{NT_TEXT}}', nt_text or '')
            .replace('{{OT_REFS}}', ot_context or '')
        ) if template else (
            f'NT Reference: {reference}\nNT Text: {nt_text}\n'
            'Identify OT allusions. Return JSON with allusions array.'
        )

        sections: dict = {}
        in_tok = out_tok = 0
        full_text = '{'   # safe default if _call_streaming drops its terminal yield
        try:
            for key, value in self._call_streaming(
                system=_NT_OT_SYSTEM,
                user_content=user_content,
                model=model,
                max_tokens=8192,
            ):
                if key is None:
                    in_tok, out_tok, full_text = value
                else:
                    sections[key] = value
                    yield key, value
        except Exception as exc:
            yield None, {'error': str(exc)}
            return
        finally:
            self.record_spend(in_tok * _SONNET_COST_IN + out_tok * _SONNET_COST_OUT)

        data = _parse_json_response(full_text)
        if 'parse_error' not in data:
            self.save_cache(reference, tool, prompt_version, model, data)
            yield None, data
        else:
            yield None, (sections if sections else data)

    def analyze_chiasm(self, reference: str, mt_text: str = '') -> dict:
        """Return chiasm/literary structure analysis for a biblical passage.

        Returns dict with 'structure_detected', 'elements', 'pivot', 'correspondences',
        'theological_significance', 'bibcrit_hypothesis'. The route adds the code's
        check of the proposal (biblical_core/chiasm_check.py).
        On error: returns {'error': ..., 'elements': []}.
        """
        model          = CHIASM_MODEL
        prompt_version = PROMPT_VERSIONS['chiasm']
        tool           = 'chiasm'

        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            return cached

        if not self._client:
            return {
                'error': 'No API key configured. Set ANTHROPIC_API_KEY environment variable.',
                'elements': [], 'structure_detected': False, 'structure_type': 'none',
                'pivot': None, 'correspondences': [],
                'theological_significance': '', 'scholarly_citations': '',
                'bibcrit_hypothesis': None,
            }

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            return {
                'error': (
                    f"Monthly analysis budget of ${self._cap_usd:.2f} reached. "
                    "Please try again next month or donate to increase the cap."
                ),
                'elements': [], 'structure_detected': False, 'structure_type': 'none',
                'pivot': None, 'correspondences': [],
                'theological_significance': '', 'scholarly_citations': '',
                'bibcrit_hypothesis': None,
            }

        template = self.load_prompt('chiasm', prompt_version)
        user_content = (
            template
            .replace('{{REFERENCE}}', reference)
            .replace('{{MT_TEXT}}', mt_text or '')
        ) if template else (
            f'Passage: {reference}\nMT Text: {mt_text}\n'
            'Analyze for chiastic structure. Return JSON with elements array.'
        )

        response = self._client.messages.create(
            model=model,
            max_tokens=8192,
            system=_CHIASM_SYSTEM,
            messages=[
                {'role': 'user',      'content': user_content},
            ],
        )

        cost = (response.usage.input_tokens  * _SONNET_COST_IN +
                response.usage.output_tokens * _SONNET_COST_OUT)
        self.record_spend(cost)

        raw  = response.content[0].text
        data = _parse_json_response(raw)
        data.pop('discovery_ready', None)   # never the model's call
        self.save_cache(reference, tool, prompt_version, model, data)
        return data

    def stream_chiasm(self, reference: str, mt_text: str = ''):
        """Streaming version of analyze_chiasm().

        Yields (key, value) pairs as each JSON section completes,
        followed by a final epilogue: ``(None, final_result_dict)``.
        """
        model          = CHIASM_MODEL
        prompt_version = PROMPT_VERSIONS['chiasm']
        tool           = 'chiasm'

        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            for key, value in cached.items():
                yield key, value
                time.sleep(0.04)
            yield None, cached
            return

        if not self._client:
            yield None, {'error': 'No API key configured.'}
            return

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            yield None, {'error': 'Monthly budget reached.'}
            return

        template = self.load_prompt('chiasm', prompt_version)
        user_content = (
            template
            .replace('{{REFERENCE}}', reference)
            .replace('{{MT_TEXT}}', mt_text or '')
        ) if template else (
            f'Passage: {reference}\nMT Text: {mt_text}\n'
            'Analyze for chiastic structure. Return JSON with elements array.'
        )

        sections: dict = {}
        in_tok = out_tok = 0
        full_text = '{'   # safe default if _call_streaming drops its terminal yield
        try:
            for key, value in self._call_streaming(
                system=_CHIASM_SYSTEM,
                user_content=user_content,
                model=model,
                max_tokens=8192,
            ):
                if key is None:
                    in_tok, out_tok, full_text = value
                else:
                    sections[key] = value
                    yield key, value
        except Exception as exc:
            yield None, {'error': str(exc)}
            return
        finally:
            self.record_spend(in_tok * _SONNET_COST_IN + out_tok * _SONNET_COST_OUT)

        data = _parse_json_response(full_text)
        data.pop('discovery_ready', None)   # never the model's call
        if 'parse_error' not in data:
            self.save_cache(reference, tool, prompt_version, model, data)
            yield None, data
        else:
            yield None, (sections if sections else data)

    def analyze_source(self, reference: str, mt_text: str = '') -> dict:
        """Return a Pentateuchal source and redaction analysis for a passage.

        Returns dict with 'observations', three parallel 'readings'
        (documentary, supplementary, compositional), 'points_of_disagreement',
        'contested_criteria', 'synthesis', 'bibcrit_hypothesis'.
        On error: returns {'error': ..., 'readings': []}.
        """
        model          = SOURCE_MODEL
        prompt_version = PROMPT_VERSIONS['source']
        tool           = 'source'

        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            return cached

        if not self._client:
            return {
                'error': 'No API key configured. Set ANTHROPIC_API_KEY environment variable.',
                'scope_note': '', 'observations': [], 'readings': [],
                'points_of_disagreement': [], 'contested_criteria': None,
                'synthesis': '',
                'bibcrit_hypothesis': {'title': '', 'reasoning': '', 'confidence': 0.0},
            }

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            return {
                'error': (
                    f"Monthly analysis budget of ${self._cap_usd:.2f} reached. "
                    "Please try again next month or donate to increase the cap."
                ),
                'scope_note': '', 'observations': [], 'readings': [],
                'points_of_disagreement': [], 'contested_criteria': None,
                'synthesis': '',
                'bibcrit_hypothesis': {'title': '', 'reasoning': '', 'confidence': 0.0},
            }

        template = self.load_prompt('source', prompt_version)
        user_content = (
            template
            .replace('{{REFERENCE}}', reference)
            .replace('{{MT_TEXT}}', mt_text or '')
        ) if template else (
            f'Passage: {reference}\nMT Text: {mt_text}\n'
            'Read this passage under the documentary, supplementary and compositional '
            'models. Return JSON with observations, readings, points_of_disagreement, '
            'contested_criteria, synthesis, bibcrit_hypothesis.'
        )

        response = self._client.messages.create(
            model=model,
            max_tokens=8192,
            system=_SOURCE_SYSTEM,
            messages=[
                {'role': 'user',      'content': user_content},
            ],
        )

        cost = (response.usage.input_tokens  * _SONNET_COST_IN +
                response.usage.output_tokens * _SONNET_COST_OUT)
        self.record_spend(cost)

        raw  = response.content[0].text
        data = _parse_json_response(raw)
        if 'parse_error' not in data:
            self.save_cache(reference, tool, prompt_version, model, data)
        return data

    def stream_source(self, reference: str, mt_text: str = ''):
        """Streaming version of analyze_source().

        Yields (key, value) pairs as each JSON section completes,
        followed by a final epilogue: ``(None, final_result_dict)``.
        """
        model          = SOURCE_MODEL
        prompt_version = PROMPT_VERSIONS['source']
        tool           = 'source'

        cached = self.get_cached(reference, tool, prompt_version, model)
        if cached:
            for key, value in cached.items():
                yield key, value
                time.sleep(0.04)
            yield None, cached
            return

        if not self._client:
            yield None, {'error': 'No API key configured.'}
            return

        budget = self.get_budget()
        if budget['spend_usd'] >= self._cap_usd:
            yield None, {'error': 'Monthly budget reached.'}
            return

        template = self.load_prompt('source', prompt_version)
        user_content = (
            template
            .replace('{{REFERENCE}}', reference)
            .replace('{{MT_TEXT}}', mt_text or '')
        ) if template else (
            f'Passage: {reference}\nMT Text: {mt_text}\n'
            'Read this passage under the documentary, supplementary and compositional '
            'models. Return JSON with observations, readings, points_of_disagreement, '
            'contested_criteria, synthesis, bibcrit_hypothesis.'
        )

        sections: dict = {}
        in_tok = out_tok = 0
        full_text = '{'   # safe default if _call_streaming drops its terminal yield
        try:
            for key, value in self._call_streaming(
                system=_SOURCE_SYSTEM,
                user_content=user_content,
                model=model,
                max_tokens=8192,
            ):
                if key is None:
                    in_tok, out_tok, full_text = value
                else:
                    sections[key] = value
                    yield key, value
        except Exception as exc:
            yield None, {'error': str(exc)}
            return
        finally:
            self.record_spend(in_tok * _SONNET_COST_IN + out_tok * _SONNET_COST_OUT)

        data = _parse_json_response(full_text)
        if 'parse_error' not in data:
            self.save_cache(reference, tool, prompt_version, model, data)
            yield None, data
        else:
            yield None, (sections if sections else data)


_DISCOVERY_TYPES = {'translation_idiom', 'different_vorlage', 'theological_tendency',
                    'omission', 'addition', 'scribal_error'}


def _detect_tool(data: dict) -> str:
    # Disk rows have no tool field, so the tool is read from the row's shape.
    if 'witnesses' in data and 'divergences' in data: return 'lxx_ms_variants'
    if 'divergences' in data:         return 'divergence'
    if 'revisions' in data:           return 'theological'
    if 'dss_manuscripts' in data:     return 'dss'
    if 'back_translations' in data:   return 'backtranslation'
    if 'reconstructed_words' in data: return 'backtranslation'
    if 'figures' in data:             return 'numerical'
    if 'theories' in data:            return 'numerical'
    if 'structure_detected' in data:  return 'chiasm'
    if 'readings' in data:            return 'source'
    if 'directionality_summary' in data: return 'stl'
    if 'allusions' in data:           return 'nt_ot'
    if 'dimensions' in data:          return 'scribal'
    if 'rendering_fidelity' in data:  return 'targum'
    if 'witness_groups' in data:      return 'nt_text'
    if 'metzger_rating' in data:      return 'nt_text'   # legacy nt_text v1
    if 'citations' in data:           return 'patristic'
    if 'stemma_nodes' in data:        return 'genealogy'
    if 'proposed_edges' in data:      return 'genealogy'
    return 'divergence'


def current_rows_filter() -> str:
    """Supabase filter matching rows made with each tool's current prompt and model."""
    return ','.join(f'and(tool.eq.{t},prompt_version.eq.{v},model_version.eq.{TOOL_MODELS[t]})'
                    for t, v in PROMPT_VERSIONS.items())


def _is_current(tool, prompt_version, model_version) -> bool:
    """True if a cached analysis was made with the tool's current prompt and model."""
    return (tool in PROMPT_VERSIONS
            and tool not in DISCOVERY_SUSPENDED
            and prompt_version == PROMPT_VERSIONS[tool]
            and model_version == TOOL_MODELS[tool])


def _extract_cards(reference: str, data: dict, min_confidence: float,
                   tool: str = 'divergence', prompt_version: str = '',
                   model_version: str = '') -> list:
    """Extract discovery cards from a cached analysis dict, for any tool.

    Every card carries the prompt version and model that produced it, so the
    page can show its provenance.
    """
    cards = _extract_cards_for_tool(reference, data, min_confidence, tool)
    for card in cards:
        card['prompt_version'] = prompt_version or data.get('prompt_version', '')
        card['model_version']  = model_version or data.get('model_version', '')
    return cards


def _extract_cards_for_tool(reference: str, data: dict, min_confidence: float,
                            tool: str) -> list:
    if tool == 'divergence':
        return _extract_cards_divergence(reference, data, min_confidence)
    if tool == 'theological':
        return _extract_cards_theological(reference, data, min_confidence)
    if tool == 'patristic':
        return _extract_cards_patristic(reference, data, min_confidence)
    if tool == 'dss':
        return _extract_cards_dss(reference, data, min_confidence)
    if tool == 'backtranslation':
        return _extract_cards_backtranslation(reference, data, min_confidence)
    if tool == 'numerical':
        return _extract_cards_numerical(reference, data, min_confidence)
    if tool == 'scribal':
        return _extract_cards_scribal(reference, data, min_confidence)
    if tool == 'genealogy':
        return _extract_cards_genealogy(reference, data, min_confidence)
    if tool == 'targum':
        return _extract_cards_targum(reference, data, min_confidence)
    if tool == 'nt_text':
        return _extract_cards_nt_text(reference, data, min_confidence)
    return []


def _extract_cards_divergence(reference: str, data: dict, min_confidence: float) -> list:
    cards = []
    for div in data.get('divergences', []):
        dtype = div.get('divergence_type', '')
        if dtype not in _DISCOVERY_TYPES:
            continue
        if div.get('analysis_plain') and div.get('confidence', 0) >= min_confidence:
            cards.append({
                'reference':       reference,
                'tool':            'divergence',
                'card_type':       dtype,
                'divergence_type': dtype,   # keep for backward compat
                'mt_word':         div.get('mt_word', ''),
                'lxx_word':        div.get('lxx_word', ''),
                'headline':        '',
                'analysis_plain':  div.get('analysis_plain', ''),
                'summary_plain':   data.get('summary_plain', ''),
                'confidence':      div.get('confidence', 0.0),
                'cached_at':       data.get('cached_at', ''),
                'link':            f'/divergence?ref={reference}',
            })
    return cards


def _extract_cards_theological(reference: str, data: dict, min_confidence: float) -> list:
    cards = []
    summ = data.get('summary_plain', '')
    for rev in data.get('revisions', []):
        conf = rev.get('confidence', 0)
        plain = rev.get('plain_description', '') or rev.get('plain', '')
        if plain and conf >= min_confidence:
            cards.append({
                'reference':       reference,
                'tool':            'theological',
                'card_type':       rev.get('category', 'theological_revision'),
                'divergence_type': rev.get('category', 'theological_revision'),
                'mt_word':         '',
                'lxx_word':        '',
                'headline':        rev.get('category', '').replace('_', ' ').title(),
                'analysis_plain':  plain,
                'summary_plain':   summ,
                'confidence':      conf,
                'cached_at':       data.get('cached_at', ''),
                'link':            f'/theological?ref={reference}',
            })
    return cards[:3]  # cap at 3 per passage


def _extract_cards_patristic(reference: str, data: dict, min_confidence: float) -> list:
    ass = data.get('bibcrit_assessment', {})
    plain = ass.get('plain', '') or data.get('transmission_synthesis_plain', '')
    conf  = ass.get('confidence', 0) or 0.7
    if not plain or conf < min_confidence:
        return []
    total = len(data.get('citations') or [])
    headline = f'{total} patristic citation{"s" if total != 1 else ""}' if total else 'Patristic citations'
    return [{
        'reference':       reference,
        'tool':            'patristic',
        'card_type':       'patristic_citations',
        'divergence_type': 'patristic_citations',
        'mt_word':         '',
        'lxx_word':        '',
        'headline':        headline,
        'analysis_plain':  plain,
        'summary_plain':   data.get('period_summary', ''),
        'confidence':      conf,
        'cached_at':       data.get('cached_at', ''),
        'link':            f'/patristic?ref={reference}',
    }]


def _extract_cards_dss(reference: str, data: dict, min_confidence: float) -> list:
    ass = data.get('bibcrit_assessment', {})
    plain = ass.get('plain', '') or data.get('synthesis_plain', '')
    conf  = ass.get('confidence', 0) or 0.7
    if not plain or conf < min_confidence:
        return []
    ms_count = len([m for m in data.get('dss_manuscripts', []) if m.get('verse_present')])
    headline = f'{ms_count} DSS scroll{"s" if ms_count != 1 else ""} attest this passage' if ms_count else 'DSS witness'
    return [{
        'reference':       reference,
        'tool':            'dss',
        'card_type':       'dss_witness',
        'divergence_type': 'dss_witness',
        'mt_word':         '',
        'lxx_word':        '',
        'headline':        headline,
        'analysis_plain':  plain,
        'summary_plain':   data.get('synthesis_plain', ''),
        'confidence':      conf,
        'cached_at':       data.get('cached_at', ''),
        'link':            f'/dss?ref={reference}',
    }]


def _extract_cards_backtranslation(reference: str, data: dict, min_confidence: float) -> list:
    ass = data.get('bibcrit_assessment', {})
    plain = ass.get('plain', '')
    conf  = ass.get('confidence', 0)
    if not plain or conf < min_confidence:
        return []
    return [{
        'reference':       reference,
        'tool':            'backtranslation',
        'card_type':       'vorlage_reconstruction',
        'divergence_type': 'vorlage_reconstruction',
        'mt_word':         '',
        'lxx_word':        '',
        'headline':        ass.get('title', 'Vorlage reconstruction'),
        'analysis_plain':  plain,
        'summary_plain':   data.get('summary_plain', ''),
        'confidence':      conf,
        'cached_at':       data.get('cached_at', ''),
        'link':            f'/backtranslation?ref={reference}',
    }]


def _extract_cards_numerical(reference: str, data: dict, min_confidence: float) -> list:
    ass = data.get('bibcrit_assessment', {})
    plain = ass.get('plain', '') or data.get('overall_plain', '')
    conf  = ass.get('confidence', 0) or 0
    if not plain or conf < min_confidence:
        return []
    return [{
        'reference':       reference,
        'tool':            'numerical',
        'card_type':       'numerical_discrepancy',
        'divergence_type': 'numerical_discrepancy',
        'mt_word':         '',
        'lxx_word':        '',
        'headline':        ass.get('title', 'Numerical discrepancy'),
        'analysis_plain':  plain,
        'summary_plain':   data.get('systematic_analysis', {}).get('pattern_plain', ''),
        'confidence':      conf,
        'cached_at':       data.get('cached_at', ''),
        'link':            f'/numerical?ref={reference}',
    }]


def _extract_cards_scribal(reference: str, data: dict, min_confidence: float) -> list:
    # reference is actually the book name for scribal
    ass = data.get('bibcrit_assessment', {})
    plain = ass.get('plain', '') or data.get('overall_plain', '')
    conf  = ass.get('confidence', 0) or 0
    if not plain or conf < min_confidence:
        return []
    return [{
        'reference':       reference,
        'tool':            'scribal',
        'card_type':       'scribal_tendency',
        'divergence_type': 'scribal_tendency',
        'mt_word':         '',
        'lxx_word':        '',
        'headline':        ass.get('title', 'Translation profile'),
        'analysis_plain':  plain,
        'summary_plain':   data.get('overall_plain', ''),
        'confidence':      conf,
        'cached_at':       data.get('cached_at', ''),
        'link':            f'/scribal?book={reference}',
    }]


def _extract_cards_genealogy(reference: str, data: dict, min_confidence: float) -> list:
    ass = data.get('bibcrit_assessment', {})
    plain = ass.get('plain', '') or data.get('transmission_plain', '')
    conf  = ass.get('confidence', 0) or 0
    if not plain or conf < min_confidence:
        return []
    return [{
        'reference':       reference,
        'tool':            'genealogy',
        'card_type':       'transmission_genealogy',
        'divergence_type': 'transmission_genealogy',
        'mt_word':         '',
        'lxx_word':        '',
        'headline':        ass.get('title', 'Transmission genealogy'),
        'analysis_plain':  plain,
        'summary_plain':   data.get('transmission_plain', ''),
        'confidence':      conf,
        'cached_at':       data.get('cached_at', ''),
        'link':            f'/genealogy?book={reference}',
    }]


def _extract_cards_targum(reference: str, data: dict, min_confidence: float) -> list:
    """One card per key_divergence entry — mirrors _extract_cards_theological."""
    ass     = data.get('assessment', {})
    conf    = ass.get('confidence', 0) or 0
    synth   = data.get('synthesis', '')
    ms      = data.get('manuscript', 'Targum')
    cards   = []
    for div in data.get('key_divergences', []):
        explanation = div.get('explanation', '')
        mt_word     = div.get('mt_word', '')
        targ_word   = div.get('targ_word', '')
        div_type    = div.get('type', 'targumic_rendering')
        if not explanation or conf < min_confidence:
            continue
        headline = f'{ms}: {mt_word} → {targ_word}' if mt_word and targ_word else f'{ms} {div_type}'
        cards.append({
            'reference':       reference,
            'tool':            'targum',
            'card_type':       div_type,
            'divergence_type': div_type,
            'mt_word':         '',   # headline carries the MT→Targ pair; avoids LXX styling on Aramaic
            'lxx_word':        '',
            'headline':        headline,
            'analysis_plain':  explanation,
            'summary_plain':   synth,
            'confidence':      conf,
            'cached_at':       data.get('cached_at', ''),
            'link':            f'/targum?ref={reference}',
        })
    # Fallback: if no key_divergences, emit one summary card
    if not cards:
        plain = ass.get('plain', '') or synth
        if plain and conf >= min_confidence:
            divs = data.get('key_divergences', [])
            headline = (f'{len(divs)} targumic divergence{"s" if len(divs) != 1 else ""}'
                        if divs else ass.get('title', 'Targumic rendering'))
            cards.append({
                'reference':       reference,
                'tool':            'targum',
                'card_type':       'targumic_rendering',
                'divergence_type': 'targumic_rendering',
                'mt_word':         '',
                'lxx_word':        '',
                'headline':        headline,
                'analysis_plain':  plain,
                'summary_plain':   synth,
                'confidence':      conf,
                'cached_at':       data.get('cached_at', ''),
                'link':            f'/targum?ref={reference}',
            })
    return cards[:4]  # cap at 4 per passage


def _extract_cards_nt_text(reference: str, data: dict, min_confidence: float) -> list:
    """One card per variant_register entry — mirrors _extract_cards_theological."""
    ass        = data.get('assessment', {})
    conf       = ass.get('confidence', 0) or 0
    synth      = data.get('synthesis', '')
    cards      = []
    for var in data.get('variant_register', []):
        assessment = var.get('assessment', '')
        vtext      = var.get('variant_text', '')
        support    = var.get('manuscript_support', '')
        intrinsic  = var.get('intrinsic_probability', '')
        if not assessment or conf < min_confidence:
            continue
        headline = vtext[:60] + ('…' if len(vtext) > 60 else '') if vtext else 'Textual variant'
        plain = assessment
        if support:
            plain = f'{assessment} (Witnesses: {support})'
        cards.append({
            'reference':       reference,
            'tool':            'nt_text',
            'card_type':       'nt_variant',
            'divergence_type': f'nt_variant_{intrinsic}' if intrinsic else 'nt_variant',
            'mt_word':         '',
            'lxx_word':        '',
            'headline':        headline,
            'analysis_plain':  plain,
            'summary_plain':   synth,
            'confidence':      conf,
            'cached_at':       data.get('cached_at', ''),
            'link':            f'/nt-text?ref={reference}',
        })
    # Fallback: if no variant_register, emit one summary card
    if not cards:
        plain = ass.get('plain', '') or synth
        if plain and conf >= min_confidence:
            headline = ass.get('title', 'NT textual tradition')
            cards.append({
                'reference':       reference,
                'tool':            'nt_text',
                'card_type':       'nt_textual_tradition',
                'divergence_type': 'nt_textual_tradition',
                'mt_word':         '',
                'lxx_word':        '',
                'headline':        headline,
                'analysis_plain':  plain,
                'summary_plain':   synth,
                'confidence':      conf,
                'cached_at':       data.get('cached_at', ''),
                'link':            f'/nt-text?ref={reference}',
            })
    return cards[:4]  # cap at 4 per passage


def _parse_json_response(raw: str) -> dict:
    """Extract JSON from Claude response, handling markdown fences."""
    # 0. Handle double-brace prefill artefact: Claude sometimes re-emits the
    #    prefilled '{', producing '{{...}' which is not valid JSON.
    if raw.startswith('{{'):
        raw = raw[1:]

    # 1. Direct parse
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass
    # 2. Strip code fence
    m = re.search(r'```(?:json)?\s*(.*?)\s*```', raw, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            pass
    # 3. Walk brace depth to find the true outermost {...}
    # (rfind fails when strings contain '}' characters)
    extracted = _extract_outermost_object(raw)
    if extracted:
        try:
            return json.loads(extracted)
        except json.JSONDecodeError:
            pass
    return {
        'divergences': [],
        'summary_technical': '',
        'summary_plain': '',
        'parse_error': raw[:500],
        'parse_error_len': len(raw),
    }


def _extract_outermost_object(text: str) -> str | None:
    """Return the first complete {...} JSON object found in text."""
    start = text.find('{')
    if start == -1:
        return None
    depth = 0
    in_string = False
    escape = False
    for i in range(start, len(text)):
        ch = text[i]
        if escape:
            escape = False
            continue
        if ch == '\\' and in_string:
            escape = True
            continue
        if ch == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return None
