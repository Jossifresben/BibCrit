# BibCrit API Reference

**Base URL:** `http://localhost:5000` (development) or your deployed Render URL (production)

All API endpoints return JSON unless otherwise noted. SSE endpoints return `text/event-stream`.

---

## Table of Contents

1. [Global Conventions](#global-conventions)
   - [SSE Event Schema](#sse-event-schema)
   - [Authentication](#authentication)
   - [Rate Limiting & Budget Cap](#rate-limiting--budget-cap)
   - [Common Error Responses](#common-error-responses)
2. [Page Routes](#page-routes)
   - [GET /](#get-)
   - [GET /divergence](#get-divergence)
   - [GET /backtranslation](#get-backtranslation)
   - [GET /scribal](#get-scribal)
   - [GET /numerical](#get-numerical)
   - [GET /chiasm](#get-chiasm)
   - [GET /source](#get-source)
   - [GET /discovery](#get-discovery)
   - [GET /targum](#get-targum)
   - [GET /nt-text](#get-nt-text)
   - [GET /stl](#get-stl)
3. [Textual Analysis API](#textual-analysis-api)
   - [GET /api/divergence/stream](#get-apidivergencestream)
   - [GET /api/backtranslation/stream](#get-apibacktranslationstream)
   - [GET /api/divergence](#get-apidivergence)
   - [GET /api/divergence/export/sbl](#get-apidivergenceexportsbl)
   - [GET /api/divergence/export/bibtex](#get-apidivergenceexportbibtex)
   - [GET /api/books](#get-apibooks)
   - [GET /api/chapters](#get-apichapters)
   - [GET /api/verses](#get-apiverses)
4. [Hypothesis Voting API](#hypothesis-voting-api)
   - [GET /api/hypothesis/votes](#get-apihypothesisvotes)
   - [POST /api/hypothesis/vote](#post-apihypothesisvote)
5. [Critical Analysis API](#critical-analysis-api)
   - [GET /api/scribal/stream](#get-apiscribalstream)
   - [GET /api/numerical/stream](#get-apinumericalstream)
   - [GET /api/scribal/export/sbl](#get-apiscribalexportsbl)
   - [GET /api/numerical/export/sbl](#get-apinumericalexportsbl)
6. [Literary Analysis API](#literary-analysis-api)
   - [GET /api/chiasm/stream](#get-apichiasmsstream)
   - [GET /api/source/stream](#get-apisourcestream)
7. [Corpus Traditions API (Phase 2)](#corpus-traditions-api-phase-2)
   - [GET /api/targum/stream](#get-apitargumstream)
   - [GET /api/nt-text/stream](#get-apint-textstream)
   - [GET /api/stl/stream](#get-apistlstream)
8. [Discovery API](#discovery-api)
   - [GET /api/discovery/cards](#get-apidiscoverycards)
   - [POST /api/admin/discovery/flag](#post-apiadmindiscoveryflag)
9. [Budget & Health API](#budget--health-api)
   - [GET /api/budget](#get-apibudget)
   - [GET /health](#get-health)

---

## Global Conventions

### SSE Event Schema

All streaming endpoints use [Server-Sent Events (SSE)](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events). Each event is a single `data:` line followed by a blank line:

```
data: {"type": "<event_type>", ...payload...}\n\n
```

There are three event types:

#### `step` — Progress notification

Emitted multiple times during a long-running analysis to indicate current progress stage.

| Field | Type   | Description                          |
|-------|--------|--------------------------------------|
| type  | string | Always `"step"`                      |
| msg   | string | Human-readable progress message      |

```json
{"type": "step", "msg": "Checking analysis cache…"}
```

#### `done` — Final result

Emitted exactly once when analysis is complete. The `data` field contains the full result payload (schema varies by endpoint — see individual endpoint sections).

| Field | Type   | Description                               |
|-------|--------|-------------------------------------------|
| type  | string | Always `"done"`                           |
| data  | object | Full analysis result (endpoint-specific)  |

```json
{"type": "done", "data": { ... }}
```

#### `error` — Terminal error

Emitted when a recoverable or fatal error prevents the analysis from completing. The stream ends after this event.

| Field | Type   | Description                          |
|-------|--------|--------------------------------------|
| type  | string | Always `"error"`                     |
| msg   | string | Human-readable error description     |

```json
{"type": "error", "msg": "No data found for \"Genesis 99:1\". Check spelling — e.g. \"Isaiah 7:14\""}
```

**JavaScript consumption pattern:**

```javascript
const es = new EventSource('/api/divergence/stream?ref=Isaiah+7:14');

es.onmessage = (event) => {
  const payload = JSON.parse(event.data);

  if (payload.type === 'step')  { /* update progress UI */ }
  if (payload.type === 'done')  { es.close(); renderResult(payload.data); }
  if (payload.type === 'error') { es.close(); showError(payload.msg); }
};
```

---

### Authentication

Most endpoints are public. One endpoint requires an admin key:

| Endpoint                          | Auth required        |
|-----------------------------------|----------------------|
| `POST /api/admin/discovery/flag`  | `BIBCRIT_ADMIN_KEY`  |

Pass the key as the `key` query parameter:

```
POST /api/admin/discovery/flag?ref=Isaiah+7:14&ready=true&key=<BIBCRIT_ADMIN_KEY>
```

The `BIBCRIT_ADMIN_KEY` value is set via environment variable on the server. Requests with a missing or incorrect key receive:

```json
HTTP 403
{"error": "Unauthorized"}
```

---

### Rate Limiting & Budget Cap

BibCrit enforces a **monthly Claude API spend cap** to prevent runaway costs. The cap is configured via the `BIBCRIT_API_CAP_USD` environment variable (default: `$20.00`).

- Spend is tracked in a `budget` table in Supabase (falls back to disk at `data/cache/budget.json`).
- When the monthly cap is reached, all SSE stream endpoints return an `error` event with a message indicating the budget is exhausted for the month.
- Cached analyses (already stored in Supabase or disk cache) are always served without calling the Claude API and are **never** subject to the cap.
- The cache key is `sha256(reference | tool | prompt_version | model_version)`. Cache hits are instant.
- The Claude model used for all analysis tools is **`claude-sonnet-4-6`** ($3/MTok input, $15/MTok output).

---

### Common Error Responses

| Status | Body                                                              | Cause                                      |
|--------|-------------------------------------------------------------------|--------------------------------------------|
| 400    | `{"error": "ref parameter required"}`                            | Missing required query parameter           |
| 400    | `{"error": "chapter must be an integer"}`                        | Non-integer value for `chapter`            |
| 400    | `{"error": "offset and limit must be integers"}`                 | Non-integer pagination params              |
| 403    | `{"error": "Unauthorized"}`                                      | Missing/wrong admin key                    |
| 404    | `{"error": "No data found for \"...\". Check spelling"}`         | Reference not in corpus                    |
| 404    | `{"error": "No cached analysis for \"...\". Run ... first."}`    | Export requested before analysis run       |
| 501    | `{"error": "Numerical SBL export not yet implemented"}`          | Feature stub                               |
| 503    | `{"error": "Server not ready — corpus or pipeline not initialized"}` | App still booting or init failed       |

---

## Page Routes

These routes render full HTML pages. They accept optional `lang` and reference query parameters for i18n and pre-population.

### GET /

**Description:** Home / landing page.

| Parameter | Type   | Required | Default | Description             |
|-----------|--------|----------|---------|-------------------------|
| lang      | string | optional | `en`    | UI language code        |

**Example:**
```bash
curl http://localhost:5000/
curl http://localhost:5000/?lang=en
```

---

### GET /divergence

**Description:** MT/LXX Divergence Analyzer page. Optionally pre-populates the reference field.

| Parameter | Type   | Required | Default | Description                             |
|-----------|--------|----------|---------|-----------------------------------------|
| lang      | string | optional | `en`    | UI language code                        |
| ref       | string | optional | `""`    | Biblical reference to pre-load, e.g. `Isaiah 7:14` |

**Example:**
```bash
curl "http://localhost:5000/divergence?ref=Isaiah+7:14"
```

---

### GET /backtranslation

**Description:** Vorlage Back-Translation page. Optionally pre-populates the reference field.

| Parameter | Type   | Required | Default | Description                             |
|-----------|--------|----------|---------|-----------------------------------------|
| lang      | string | optional | `en`    | UI language code                        |
| ref       | string | optional | `""`    | Biblical reference to pre-load          |

**Example:**
```bash
curl "http://localhost:5000/backtranslation?ref=Isaiah+53:4"
```

---

### GET /scribal

**Description:** Scribal Tendency Profiler page. Optionally pre-populates the book selector.

| Parameter | Type   | Required | Default | Description                         |
|-----------|--------|----------|---------|-------------------------------------|
| lang      | string | optional | `en`    | UI language code                    |
| book      | string | optional | `""`    | Book name to pre-select, e.g. `Isaiah` |

**Example:**
```bash
curl "http://localhost:5000/scribal?book=Isaiah"
```

---

### GET /numerical

**Description:** Numerical Discrepancy Modeler page. Optionally pre-populates the reference field.

| Parameter | Type   | Required | Default | Description                             |
|-----------|--------|----------|---------|-----------------------------------------|
| lang      | string | optional | `en`    | UI language code                        |
| ref       | string | optional | `""`    | Biblical reference to pre-load          |

**Example:**
```bash
curl "http://localhost:5000/numerical?ref=Genesis+5:3"
```

---

### GET /chiasm

**Description:** Chiasm & Literary Structure Detector page. Optionally pre-populates the reference field.

| Parameter | Type   | Required | Default | Description                             |
|-----------|--------|----------|---------|-----------------------------------------|
| lang      | string | optional | `en`    | UI language code                        |
| ref       | string | optional | `""`    | Biblical reference to pre-load, e.g. `Amos 5:1-17` |

**Example:**
```bash
curl "http://localhost:5001/chiasm?ref=Amos+5:1-17"
```

---

### GET /source

**Description:** Pentateuchal Source and Redaction Analysis page. Optionally pre-populates the reference field.

| Parameter | Type   | Required | Default | Description                             |
|-----------|--------|----------|---------|-----------------------------------------|
| lang      | string | optional | `en`    | UI language code                        |
| ref       | string | optional | `""`    | Pentateuchal reference to pre-load, e.g. `Genesis 6:1-8` |

**Example:**
```bash
curl "http://localhost:5001/source?ref=Genesis+6:1-8"
```

---

### GET /discovery

**Description:** Discovery page — public-facing, plain-language findings cards. The first 12 cards are server-rendered; additional cards are loaded via the `/api/discovery/cards` endpoint.

| Parameter | Type   | Required | Default | Description      |
|-----------|--------|----------|---------|------------------|
| lang      | string | optional | `en`    | UI language code |

**Example:**
```bash
curl http://localhost:5000/discovery
```

---

## Textual Analysis API

### GET /api/divergence/stream

**Description:** SSE stream. Runs MT/LXX divergence analysis for a single biblical reference, serving from cache when available or calling Claude when not. Streams step-by-step progress then the full result.

**Response format:** `text/event-stream`

**Headers returned:**
- `Cache-Control: no-cache`
- `X-Accel-Buffering: no`

#### Query Parameters

| Parameter | Type   | Required | Description                                          | Example       |
|-----------|--------|----------|------------------------------------------------------|---------------|
| ref       | string | required | Biblical reference in "Book Chapter:Verse" format    | `Isaiah 7:14` |

#### SSE Event Sequence

1. `step` — `"Loading verse text…"`
2. `step` — `"Checking analysis cache…"`
3. `step` — one of:
   - `"Found in cache — loading instantly"` (cache hit)
   - `"Analyzing — new passages typically take 60–90s…"` (cache miss, calls Claude)
4. `done` — full result payload (see below), **or** `error` if anything fails

#### `done` Payload Schema

```json
{
  "type": "done",
  "data": {
    "reference": "Isaiah 7:14",
    "mt_words": [
      {
        "position": 1,
        "word_text": "לָכֵן",
        "lemma": "לָכֵן",
        "morph": "AdvP",
        "strong": "H3651"
      }
    ],
    "lxx_words": [
      {
        "position": 1,
        "word_text": "διὰ",
        "lemma": "διά",
        "morph": "Prep",
        "strong": "G1223"
      }
    ],
    "divergences": [
      {
        "divergence_type": "different_vorlage",
        "mt_text": "הָעַלְמָה",
        "lxx_text": "ἡ παρθένος",
        "confidence": 0.92,
        "explanation": "The LXX renders the Hebrew עַלְמָה as παρθένος ('virgin') rather than the more general 'young woman', suggesting a theological interpretive choice or a different Vorlage.",
        "scholarly_note": "This divergence has been extensively discussed in textual criticism and New Testament scholarship.",
        "references": ["Isa 7:14 LXX", "Matt 1:23"]
      }
    ],
    "summary": "Isaiah 7:14 shows a significant theological divergence…",
    "analysis_plain": "In plain language, the translators of the LXX made a choice here…",
    "hypothesis": "The LXX translator interpreted עַלְמָה in light of messianic expectation…",
    "confidence": 0.88,
    "model": "claude-sonnet-4-6",
    "cached": true
  }
}
```

**`mt_words` / `lxx_words` item schema:**

| Field      | Type    | Description                            |
|------------|---------|----------------------------------------|
| position   | integer | 1-based word position in verse         |
| word_text  | string  | Surface form (Hebrew or Greek)         |
| lemma      | string  | Dictionary/lemma form                  |
| morph      | string  | Morphological tag                      |
| strong     | string  | Strong's number (e.g. `H3651`, `G1223`) |

**`divergences` item schema:**

| Field           | Type    | Description                                             |
|-----------------|---------|---------------------------------------------------------|
| divergence_type | string  | Classification — see type list below                   |
| mt_text         | string  | Hebrew word(s) involved                                 |
| lxx_text        | string  | Greek word(s) involved                                  |
| confidence      | float   | 0.0–1.0 confidence score                                |
| explanation     | string  | Scholarly explanation of the divergence                 |
| scholarly_note  | string  | Additional notes, manuscript references                 |
| references      | array   | List of related reference strings                       |

**Divergence type values:** `different_vorlage`, `theological_tendency`, `scribal_error`, `translation_technique`, `plus`, `minus`, `transposition`, `harmonization`, `other`

#### Example curl

```bash
curl -N -H "Accept: text/event-stream" \
  "http://localhost:5000/api/divergence/stream?ref=Isaiah+7:14"
```

#### Example SSE output

```
data: {"type": "step", "msg": "📖 Loading verse text…"}

data: {"type": "step", "msg": "🔍 Checking analysis cache…"}

data: {"type": "step", "msg": "⚡ Found in cache — loading instantly"}

data: {"type": "done", "data": {"reference": "Isaiah 7:14", "divergences": [...], ...}}
```

---

### GET /api/backtranslation/stream

**Description:** SSE stream. Reconstructs the probable Hebrew Vorlage underlying a given LXX passage using Tov's retroversion methodology. Streams progress then the full result.

**Response format:** `text/event-stream`

**Headers returned:**
- `Cache-Control: no-cache`
- `X-Accel-Buffering: no`

#### Query Parameters

| Parameter | Type   | Required | Description                                          | Example        |
|-----------|--------|----------|------------------------------------------------------|----------------|
| ref       | string | required | Biblical reference in "Book Chapter:Verse" format    | `Isaiah 53:4`  |

#### SSE Event Sequence

1. `step` — `"Loading verse text…"`
2. `step` — `"Checking analysis cache…"`
3. `step` — one of:
   - `"Found in cache — loading instantly"` (cache hit)
   - `"Reconstructing Vorlage — new passages typically take 60–90s…"` (cache miss)
4. `done` — full result payload, **or** `error` if LXX data is not found or analysis fails

**Note:** This endpoint requires LXX data for the reference. If the LXX is unavailable, an `error` event is emitted: `"No LXX data found for \"...\". Check spelling"`. MT data is supplementary and will not cause failure if absent.

#### `done` Payload Schema

```json
{
  "type": "done",
  "data": {
    "reference": "Isaiah 53:4",
    "lxx_words": [ { "position": 1, "word_text": "οὗτος", "lemma": "οὗτος", "morph": "DPro", "strong": "G3778" } ],
    "mt_words":  [ { "position": 1, "word_text": "אָכֵן", "lemma": "אָכֵן", "morph": "Adv", "strong": "H0403" } ],
    "vorlage_reconstructions": [
      {
        "lxx_word": "ἀσθενείας",
        "probable_vorlage": "חֳלָיֵנוּ",
        "confidence": 0.85,
        "retroversion_method": "semantic",
        "note": "LXX reflects the MT reading; no Vorlage difference posited here.",
        "dss_evidence": "1QIsa-a agrees with MT"
      }
    ],
    "overall_assessment": "The LXX translator of Isaiah 53:4 worked from a Vorlage…",
    "analysis_plain": "In plain language, the LXX translator here…",
    "hypothesis": "The divergences suggest the translator interpreted חֳלָיֵנוּ differently…",
    "confidence": 0.82,
    "model": "claude-sonnet-4-6",
    "cached": false
  }
}
```

**`vorlage_reconstructions` item schema:**

| Field               | Type   | Description                                                   |
|---------------------|--------|---------------------------------------------------------------|
| lxx_word            | string | The Greek word being analyzed                                 |
| probable_vorlage    | string | Reconstructed Hebrew Vorlage word                             |
| confidence          | float  | 0.0–1.0 confidence score                                      |
| retroversion_method | string | Method used: `semantic`, `phonetic`, `contextual`, etc.       |
| note                | string | Scholarly justification                                       |
| dss_evidence        | string | Dead Sea Scrolls evidence, if any                             |

#### Example curl

```bash
curl -N -H "Accept: text/event-stream" \
  "http://localhost:5000/api/backtranslation/stream?ref=Isaiah+53:4"
```

---

### GET /api/divergence

**Description:** Synchronous (non-streaming) divergence analysis. Returns the same payload as the `done` event of `/api/divergence/stream` but as a standard JSON response. Prefer the streaming endpoint for UI use — this endpoint is suitable for programmatic/batch use.

**Response format:** `application/json`

#### Query Parameters

| Parameter | Type   | Required | Description                          | Example       |
|-----------|--------|----------|--------------------------------------|---------------|
| ref       | string | required | Biblical reference                   | `Isaiah 7:14` |

#### Example curl

```bash
curl "http://localhost:5000/api/divergence?ref=Isaiah+7:14"
```

#### Example response

```json
{
  "reference": "Isaiah 7:14",
  "mt_words": [ ... ],
  "lxx_words": [ ... ],
  "divergences": [ ... ],
  "summary": "...",
  "analysis_plain": "...",
  "hypothesis": "...",
  "confidence": 0.88,
  "model": "claude-sonnet-4-6",
  "cached": true
}
```

---

### GET /api/divergence/export/sbl

**Description:** Returns SBL-style footnote strings for each divergence in a previously-analyzed passage. The analysis must have been run first (i.e., a cache entry must exist). Intended for copy-paste into academic papers.

**Response format:** `application/json`

#### Query Parameters

| Parameter | Type   | Required | Description              | Example       |
|-----------|--------|----------|--------------------------|---------------|
| ref       | string | required | Biblical reference        | `Isaiah 7:14` |

#### Example curl

```bash
curl "http://localhost:5000/api/divergence/export/sbl?ref=Isaiah+7:14"
```

#### Example response

```json
{
  "reference": "Isaiah 7:14",
  "footnotes": [
    "MT reads הָעַלְמָה; LXX ἡ παρθένος. The Greek translator rendered the Hebrew with παρθένος ('virgin'), a term more specific than the source. Cf. Matt 1:23.",
    "..."
  ]
}
```

**Error — analysis not yet run:**
```json
HTTP 404
{
  "error": "No cached analysis for \"Isaiah 7:14\". Run the Divergence Analyzer first."
}
```

---

### GET /api/divergence/export/bibtex

**Description:** Returns BibTeX entry strings for each divergence in a previously-analyzed passage. The analysis must have been run first.

**Response format:** `application/json`

#### Query Parameters

| Parameter | Type   | Required | Description              | Example       |
|-----------|--------|----------|--------------------------|---------------|
| ref       | string | required | Biblical reference        | `Isaiah 7:14` |

#### Example curl

```bash
curl "http://localhost:5000/api/divergence/export/bibtex?ref=Isaiah+7:14"
```

#### Example response

```json
{
  "reference": "Isaiah 7:14",
  "bibtex": "@misc{Isaiah_7_14_div1,\n  title = {MT/LXX divergence at Isaiah 7:14},\n  note  = {LXX ἡ παρθένος vs. MT הָעַלְמָה. Different Vorlage or theological tendency.}\n}\n\n@misc{..."
}
```

---

### GET /api/books

**Description:** Returns a list of book names available in the corpus for a given textual tradition.

**Response format:** `application/json`

#### Query Parameters

| Parameter  | Type   | Required | Default | Description                        | Example |
|------------|--------|----------|---------|------------------------------------|---------|
| tradition  | string | optional | `MT`    | Textual tradition: `MT`, `LXX`, `DSS`, `SP`, `GNT`, or `PESH`   | `LXX`   |

#### Example curl

```bash
curl "http://localhost:5000/api/books?tradition=MT"
curl "http://localhost:5000/api/books?tradition=LXX"
curl "http://localhost:5000/api/books?tradition=PESH"
curl "http://localhost:5000/api/books?tradition=DSS"
```

#### Example response

```json
{
  "books": ["Genesis", "Exodus", "Leviticus", "Numbers", "Deuteronomy", "Isaiah", "Psalms"]
}
```

**Note:** Returns `{"books": []}` if the corpus is not yet initialized rather than a 503 error.

---

### GET /api/chapters

**Description:** Returns available chapter numbers for a given book and textual tradition.

**Response format:** `application/json`

#### Query Parameters

| Parameter  | Type   | Required | Default | Description                         | Example   |
|------------|--------|----------|---------|-------------------------------------|-----------|
| book       | string | required |         | Book name                           | `Isaiah`  |
| tradition  | string | optional | `MT`    | Textual tradition: `MT`, `LXX`, `DSS`, `SP`, `GNT`, or `PESH`    | `MT`      |

#### Example curl

```bash
curl "http://localhost:5000/api/chapters?book=Isaiah&tradition=MT"
```

#### Example response

```json
{
  "chapters": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
}
```

---

### GET /api/verses

**Description:** Returns available verse numbers for a given book, chapter, and textual tradition.

**Response format:** `application/json`

#### Query Parameters

| Parameter  | Type    | Required | Default | Description                          | Example  |
|------------|---------|----------|---------|--------------------------------------|----------|
| book       | string  | required |         | Book name                            | `Isaiah` |
| chapter    | integer | optional | `1`     | Chapter number (must be an integer)  | `7`      |
| tradition  | string  | optional | `MT`    | Textual tradition: `MT`, `LXX`, `DSS`, `SP`, `GNT`, or `PESH`     | `MT`     |

#### Example curl

```bash
curl "http://localhost:5000/api/verses?book=Isaiah&chapter=7&tradition=MT"
```

#### Example response

```json
{
  "verses": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25]
}
```

---

## Hypothesis Voting API

These endpoints allow users to upvote or downvote the central scholarly hypothesis for a given reference. Votes are stored in Supabase (`hypothesis_votes` table) with a disk fallback at `data/cache/votes.json`.

### GET /api/hypothesis/votes

**Description:** Returns the current upvote and downvote counts for a reference.

**Response format:** `application/json`

#### Query Parameters

| Parameter | Type   | Required | Description        | Example       |
|-----------|--------|----------|--------------------|---------------|
| ref       | string | required | Biblical reference  | `Isaiah 7:14` |

#### Example curl

```bash
curl "http://localhost:5000/api/hypothesis/votes?ref=Isaiah+7:14"
```

#### Example response

```json
{
  "upvotes": 14,
  "downvotes": 2
}
```

---

### POST /api/hypothesis/vote

**Description:** Casts or retracts a single vote on the hypothesis for a reference. Votes are clamped at 0 (cannot go negative). All parameters are passed as query parameters.

**Response format:** `application/json`

#### Query Parameters

| Parameter | Type   | Required | Description                                     | Example       |
|-----------|--------|----------|-------------------------------------------------|---------------|
| ref       | string | required | Biblical reference                               | `Isaiah 7:14` |
| direction | string | required | Vote direction: `up` or `down`                  | `up`          |
| action    | string | optional | `cast` (default) to add, or `retract` to remove | `cast`        |

#### Example curl — cast an upvote

```bash
curl -X POST \
  "http://localhost:5000/api/hypothesis/vote?ref=Isaiah+7:14&direction=up&action=cast"
```

#### Example curl — retract an upvote

```bash
curl -X POST \
  "http://localhost:5000/api/hypothesis/vote?ref=Isaiah+7:14&direction=up&action=retract"
```

#### Example response

```json
{
  "upvotes": 15,
  "downvotes": 2
}
```

**Error — missing or invalid parameters:**
```json
HTTP 400
{"error": "ref and direction (up|down) required"}
```

---

## Critical Analysis API

### GET /api/scribal/stream

**Description:** SSE stream. Profiles the scribal tendencies of the LXX translator of a given biblical book across multiple dimensions (literalness, theological tendency, expansion vs. abbreviation, etc.). Builds sample passages from the corpus where available, then calls Claude.

**Response format:** `text/event-stream`

**Headers returned:**
- `Cache-Control: no-cache`
- `X-Accel-Buffering: no`

#### Query Parameters

| Parameter | Type   | Required | Description                                           | Example   |
|-----------|--------|----------|-------------------------------------------------------|-----------|
| book      | string | required | Biblical book name                                    | `Isaiah`  |

**Books with pre-configured sample passages:** Isaiah, Jeremiah, Psalms, Genesis, Deuteronomy, Exodus, Proverbs, Job, Micah, Zechariah. Other books fall back to Claude's training knowledge.

#### SSE Event Sequence

1. `step` — `"Loading sample passages…"`
2. `step` — `"Checking analysis cache…"`
3. `step` — one of:
   - `"Found in cache — loading instantly"` (cache hit)
   - `"Profiling scribal tendencies — this typically takes 60–90s…"` (cache miss)
4. `done` — full result payload, **or** `error`

#### `done` Payload Schema

```json
{
  "type": "done",
  "data": {
    "book": "Isaiah",
    "translator_name": "Old Greek of Isaiah",
    "measures": {
      "values": {"verses_compared": 1289, "length_correlation": 0.827, "word_ratio": 1.2, "kai_share": 0.941},
      "ranges": {"length_correlation": {"min": 0.295, "median": 0.902, "max": 0.98}}
    },
    "dimensions": [
      {
        "dimension": "literalness",
        "evidence": "clear | debated | none_found",
        "summary": "…",
        "summary_plain": "…",
        "examples": [{"reference": "Isaiah 7:14", "mt_text": null, "lxx_text": null, "note": "…"}]
      }
    ],
    "overall_assessment": "…",
    "overall_plain": "…",
    "bibcrit_assessment": {"title": "…", "reasoning": "…", "plain": "…", "confidence": 0.6}
  }
}
```

`measures` is computed by code (`data/scribal/measures.json`) and also sent as the first `section` event. Prompt `scribal_v2` removed `translator_profile` and every per-dimension `score` (breaking change).

**`dimensions` item schema:**

| Field     | Type   | Description                                               |
|-----------|--------|-----------------------------------------------------------|
| dimension | string | Dimension name, snake_case                                |
| score     | float  | 0.0–1.0 score for this dimension                          |
| summary   | string | Prose summary of the translator's tendency on this axis   |
| examples  | array  | Supporting examples (each has `reference` and `note`)     |

#### Example curl

```bash
curl -N -H "Accept: text/event-stream" \
  "http://localhost:5000/api/scribal/stream?book=Isaiah"
```

---

### GET /api/numerical/stream

**Description:** SSE stream. Models the numerical discrepancies between the MT, LXX, and Samaritan Pentateuch for a given reference (particularly useful for patriarchal chronologies and genealogies). Calls Claude for analysis.

**Response format:** `text/event-stream`

**Headers returned:**
- `Cache-Control: no-cache`
- `X-Accel-Buffering: no`

#### Query Parameters

| Parameter | Type   | Required | Description                                           | Example      |
|-----------|--------|----------|-------------------------------------------------------|--------------|
| ref       | string | required | Biblical reference                                    | `Genesis 5:3` |

#### SSE Event Sequence

1. `step` — `"Checking analysis cache…"`
2. `step` — one of:
   - `"Found in cache — loading instantly"` (cache hit)
   - `"Modeling numerical traditions — this typically takes 30–60s…"` (cache miss)
3. `done` — full result payload, **or** `error`

**Note:** The numbers come from the corpus, read by code, and are sent as a `figures_table` section before any model call. A passage with no numbers of 10 or more returns an `error` event and spends nothing. Prompt `numerical_v4` removed theory `score` and `confidence`, and `is_systematic` (breaking change).

#### `done` Payload Schema

```json
{
  "type": "done",
  "data": {
    "reference": "Genesis 5",
    "subject": "Antediluvian patriarchal ages",
    "figures": [
      {"name": "Genesis 5:3", "subject": "Αδαμ", "mt_value": 130, "lxx_value": 230, "sp_value": 130,
       "divergence_type": "none | differs | count_differs"}
    ],
    "offsets": [{"pair": "LXX−MT", "offset": 100, "count": 6}],
    "systematic_analysis": {"pattern": "…", "pattern_plain": "…"},
    "theories": [
      {"name": "…", "slug": "lxx_inflation", "summary": "…", "summary_plain": "…",
       "supporting_evidence": ["…"], "weaknesses": ["…"]}
    ],
    "overall_assessment": "…",
    "overall_plain": "…",
    "bibcrit_assessment": {"title": "…", "reasoning": "…", "plain": "…", "confidence": 0.6}
  }
}
```

#### Example curl

```bash
curl -N -H "Accept: text/event-stream" \
  "http://localhost:5000/api/numerical/stream?ref=Genesis+5"
```

---

### GET /api/scribal/export/sbl

**Description:** Returns SBL-style footnote strings summarizing each scribal tendency dimension for a previously-analyzed book. The scribal analysis must have been run first.

**Response format:** `application/json`

#### Query Parameters

| Parameter | Type   | Required | Description    | Example  |
|-----------|--------|----------|----------------|----------|
| book      | string | required | Biblical book  | `Isaiah` |

#### Example curl

```bash
curl "http://localhost:5000/api/scribal/export/sbl?book=Isaiah"
```

#### Example response

```json
{
  "book": "Isaiah",
  "footnotes": [
    "LXX Isaiah (Translation Literalness score: 0.72): The translator of Isaiah is moderately literal, with significant freedom in poetic passages. Cf. Isaiah 7:14: παρθένος for עַלְמָה shows interpretive rather than literal translation.",
    "LXX Isaiah (Theological Tendency score: 0.65): Consistent Messianic intensification throughout the book."
  ]
}
```

**Error — analysis not yet run:**
```json
HTTP 404
{"error": "No cached analysis for \"Isaiah\". Run the Scribal Profiler first."}
```

---

### GET /api/numerical/export/sbl

**Description:** SBL export for numerical analysis. **Not yet implemented.**

**Response format:** `application/json`

#### Example response

```json
HTTP 501
{"error": "Numerical SBL export not yet implemented"}
```

---

## Literary Analysis API

### GET /api/chiasm/stream

**Description:** SSE stream. The model proposes a chiastic or concentric structure, parallel panels or an inclusio, or none, and code checks the proposal against the Hebrew text.

**Response format:** `text/event-stream`

**Headers returned:**
- `Cache-Control: no-cache`
- `X-Accel-Buffering: no`

#### Query Parameters

| Parameter | Type   | Required | Description                                          | Example         |
|-----------|--------|----------|------------------------------------------------------|-----------------|
| ref       | string | required | Biblical reference                                   | `Amos 5:1-17`   |
| lang      | string | optional | Response language: `en` or `es`                      | `en`            |

**Verse limit:** 50 verses. Passages exceeding this return an `error` event.

#### SSE Event Sequence

1. `step` — `"📖 Loading passage text…"`
2. `step` — `"🔍 Checking analysis cache…"`
3. `step` — one of:
   - `"⚡ Found in cache — loading instantly"` (cache hit)
   - `"Detecting literary structure — this typically takes 60–90 seconds…"` (cache miss)
4. `done` — full result payload, **or** `error`

#### `done` Payload Schema

The model proposes; `structure_check` is computed by code on every response and is never cached. The model gives no confidence or score.

```json
{
  "type": "done",
  "data": {
    "reference": "Amos 5:1-17",
    "passage": "Amos 5:1-17",
    "structure_detected": true,
    "structure_type": "concentric",
    "evidence_note": "The strongest evidence, and its main weakness",
    "elements": [
      {"label": "A", "verses": "5:1-3", "summary": "Lament over fallen Israel", "text_excerpt": "נָפְלָה לֹא־תֹוסִיף קוּם"}
    ],
    "pivot": {"label": "X", "verses": "5:8-9", "summary": "...", "theological_weight": "..."},
    "correspondences": [{"pair": ["A", "A'"], "evidence": "..."}],
    "theological_significance": "...",
    "scholarly_citations": "...",
    "bibcrit_hypothesis": {"title": "...", "reasoning": "..."},
    "structure_check": {
      "verdict": "not_distinguished",
      "pairs": [{"pair": ["A", "A'"], "verses": ["5:1-3", "5:16-17"], "shared": [], "shared_count": 0}],
      "pairings_total": 15,
      "pairings_compared": 15,
      "pairings_at_least": 8,
      "sampled": false,
      "has_half_verses": false
    }
  }
}
```

**`structure_check.verdict`:**

| Value | Meaning |
|-------|---------|
| `stands_out` | At most 15% of the possible pairings score as well. A working convention, not a significance test. |
| `not_distinguished` | More than 15% of the pairings score as well. |
| `too_few_units` | Fewer than 3 pairs, so too few pairings to compare. |
| `no_shared_words` | No pair shares a content lemma. |
| `not_checkable` | Units could not be read, fall within one verse, or the passage has no Hebrew text. |

`structure_check` is `null` when no structure is proposed. Above 7 pairs, the rank comes from a fixed-seed sample and `sampled` is `true`.

The check counts repeated content lemmas only, leaving out the divine names, "say", "be" and "all". It does not test themes, and the units were chosen by the model after it saw the text. Half-verse units are read as whole verses.

#### Example curl

```bash
curl -N -H "Accept: text/event-stream" \
  "http://localhost:5001/api/chiasm/stream?ref=Amos+5:1-17"
```

---

### GET /api/source/stream

**Description:** SSE stream. Pentateuchal source and redaction analysis (Genesis–Deuteronomy only; other books return an `error` event). There is no consensus model of the Pentateuch's composition, so the result does not give a single verdict. It starts from model-neutral observations and then gives three parallel readings: documentary / neo-documentarian (Friedman; Baden, Stackert, Schwartz), supplementary (Van Seters) and P/non-P compositional (Blum, Schmid, Gertz, Carr), plus the points on which they disagree. Prompt `source_v2`; `source_v1` (single documentary framework) is retired.

**Response format:** `text/event-stream`

**Headers returned:**
- `Cache-Control: no-cache`
- `X-Accel-Buffering: no`

#### Query Parameters

| Parameter | Type   | Required | Description                                          | Example              |
|-----------|--------|----------|------------------------------------------------------|----------------------|
| ref       | string | required | Reference in Genesis–Deuteronomy                     | `Genesis 6:1-8`      |
| lang      | string | optional | Response language: `en` or `es`                      | `en`                 |

**Verse limit:** 60 verses. Passages exceeding this return an `error` event.

#### SSE Event Sequence

1. `step` — `"📖 Loading passage text…"`
2. `step` — `"🔍 Checking analysis cache…"`
3. `step` — one of:
   - `"⚡ Found in cache — loading instantly"` (cache hit)
   - `"Reading the passage under three models of composition — this typically takes 60–90 seconds…"` (cache miss)
4. `section` events, one per top-level key below, as each completes
5. `done` — full result payload, **or** `error`

#### `done` Payload Schema

```json
{
  "type": "done",
  "data": {
    "reference": "Genesis 6:1-8",
    "passage": "Genesis 6:1-8",
    "scope_note": "…",
    "observations": [
      {"verses": "6:5-8", "feature": "divine_name", "description": "YHWH throughout; contrasts with Elohim in 6:9-13."}
    ],
    "readings": [
      {
        "model": "documentary",
        "representatives": "Friedman 2003; Baden 2012",
        "units": [
          {"verses": "6:5-8", "layer": "J", "status": "standard", "basis": "…"}
        ],
        "summary": "…"
      },
      {"model": "supplementary", "representatives": "…", "units": [], "summary": "…"},
      {"model": "compositional", "representatives": "…", "units": [], "summary": "…"}
    ],
    "points_of_disagreement": [
      {"issue": "…", "positions": "…"}
    ],
    "contested_criteria": "…",
    "synthesis": "…",
    "bibcrit_hypothesis": {"title": "…", "reasoning": "…", "confidence": 0.6}
  }
}
```

| Field | Type | Description |
|-------|------|-------------|
| observations[].feature | string | `divine_name`, `doublet`, `narrative_tension`, `resumptive_repetition`, `vocabulary_style`, `chronology`, `other` |
| readings | array | Always three, in this order: `documentary`, `supplementary`, `compositional` |
| readings[].units[].layer | string | The model's own label: `J`, `E`, `D`, `P`, `H`, `R` (documentary); `D`, `J`, `P`, `post-P` (supplementary); `non-P`, `P`, `H`, `D`, `post-P` (compositional) |
| readings[].units[].status | string | `standard` (usual assignment within that model), `debated`, `uncertain` |
| points_of_disagreement | array | Where the models part ways for this passage |
| contested_criteria | string or null | Which contested criteria (existence of E, the divine-name criterion after Exod 3/6, dating, P as source or redaction, H) bear on this passage |
| bibcrit_hypothesis.confidence | float | The model's self-reported confidence, not a calibrated probability |

#### Example curl

```bash
curl -N -H "Accept: text/event-stream" \
  "http://localhost:5001/api/source/stream?ref=Genesis+6:1-8"
```

---

## Corpus Traditions API (Phase 2)

### GET /api/targum/stream

**Description:** SSE stream. Compares any Torah or Prophets reference against Targum Onkelos (Torah) or Targum Jonathan (Prophets) alongside the MT and LXX. Identifies Memra substitutions, anthropomorphism softening, targumic expansions, and messianic reinterpretation absent from MT.

**Corpus dependency:** `data/corpora/targ_sefaria/` — Aramaic text from Sefaria export (CC BY-SA). Torah books use Onkelos; Prophets books use Jonathan. Returns a validation error for Writings (Psalms, Proverbs, Job, etc.).

**Query parameters:**

| Parameter | Type   | Required | Description                                         |
|-----------|--------|----------|-----------------------------------------------------|
| `ref`     | string | Yes      | Verse reference, e.g. `Genesis 22:8`, `Isaiah 53:5` |
| `lang`    | string | No       | `en` (default) or `es`                              |

#### Example curl

```bash
curl -N "http://localhost:5001/api/targum/stream?ref=Genesis+22:8&lang=en"
```

#### Response JSON keys (`done` event)

| Key | Description |
|-----|-------------|
| `synthesis` | 2–3 sentence overview of how the Targum renders the passage |
| `rendering_fidelity` | Word-level comparison: close rendering vs. substitution vs. expansion |
| `theological_modifications` | Memra substitutions, anthropomorphism softening, angelological insertions |
| `targumic_expansions` | Paraphrastic additions absent from MT/LXX |
| `messianic_reinterpretation` | Where Targum introduces messianic reading absent from MT |
| `lxx_alignment` | Where Targum and LXX agree against MT |
| `key_divergences` | Array of `{mt_word, targ_word, type, explanation}` objects |
| `assessment` | BibCrit confidence rating + recommended scholarly next steps |
| `citations` | SBL and BibTeX for Samely, Smelik, McNamara, Grossfeld |

---

### GET /api/nt-text/stream

**Description:** SSE stream. Analyzes the textual tradition of any New Testament passage — support of the main witness groups (Alexandrian, "Western", Byzantine, used as heuristic labels), individual witnesses outside those groups, a model-generated text-stability judgement, and a variant register. Since prompt `nt_text_v2` there is no "Caesarean" group and no Metzger/UBS letter rating; witness lists come from the model's knowledge, not from an apparatus. Includes extended analysis for the six major disputed passages (Mark 16:9–20, John 7:53–8:11, Luke 22:43–44, 1 John 5:7–8, Acts 8:37, Romans 16:25–27).

**Corpus dependency:** `data/corpora/gnt_opengnt/` — SBLGNT Greek New Testament. Returns a validation error for OT references (with a pointer to `/api/dss/stream` for OT manuscript comparison).

**Query parameters:**

| Parameter | Type   | Required | Description                                          |
|-----------|--------|----------|------------------------------------------------------|
| `ref`     | string | Yes      | NT verse reference, e.g. `Mark 16:9`, `1 John 5:7`  |
| `lang`    | string | No       | `en` (default) or `es`                               |

#### Example curl

```bash
curl -N "http://localhost:5001/api/nt-text/stream?ref=Mark+16:9&lang=en"
```

#### Response JSON keys (`done` event)

| Key | Description |
|-----|-------------|
| `text_basis` | SBLGNT reading; note on differences from other editions; flag if known disputed locus |
| `witness_groups` | Object with `alexandrian`, `western`, `byzantine` sub-keys, each `{witnesses, support, note}`; `support` ∈ `supports_printed_text`, `supports_variant`, `divided`, `not_extant`, `uncertain` |
| `other_witnesses` | Array of `{witness, support, note}` for witnesses outside the groups (e.g. P45, 032, 038, f1, f13) |
| `text_stability` | `{level, basis}`; `level` ∈ `stable`, `minor_variation`, `significant_variation`, `major_crux`. BibCrit's model judgement, not a UBS committee rating |
| `variant_register` | Array (up to 5) of `{variant_text, manuscript_support, intrinsic_probability, transcriptional_probability, assessment}` |
| `disputed_passage` | Extended section for the 6 major disputed passages (`scholarly_positions`, `translation_practice`, …); `null` otherwise |
| `synthesis` | 2–3 sentence overview of the passage's text-critical stability |
| `assessment` | BibCrit rating + recommended reading + open questions |
| `citations` | SBL and BibTeX for Metzger, Aland/Aland, Ehrman, Parker |

---

### GET /api/stl/stream

Stream Second Temple Literature Bridge analysis for a biblical passage.

**Query parameters**

| Name | Type | Required | Description | Example |
|------|------|----------|-------------|---------|
| ref  | string | required | Biblical reference | `Genesis 6:1-4` |
| lang | string | optional | Response language (`en` or `es`) | `en` |

**Response** — Server-Sent Events stream

```
data: {"type": "step", "msg": "📖 Loading verse text…"}
data: {"type": "section", "key": "synthesis", "data": "Genesis 6:1-4 narrates…"}
data: {"type": "section", "key": "allusions", "data": [...]}
data: {"type": "section", "key": "works_covered", "data": {...}}
data: {"type": "section", "key": "dss_significance", "data": "..."}
data: {"type": "section", "key": "nt_significance", "data": "..."}
data: {"type": "section", "key": "directionality_summary", "data": "..."}
data: {"type": "section", "key": "assessment", "data": {...}}
data: {"type": "done", "data": { full result object }}
```

**Result object schema**

| Field | Type | Description |
|-------|------|-------------|
| `reference` | string | Normalized biblical reference |
| `synthesis` | string | 2–3 sentence overview of the passage's place in Second Temple discourse |
| `allusions` | array | Up to 10 allusion objects (see below) |
| `works_covered` | object | Keyed by work slug (`1_enoch`, `jubilees`, `sirach`, `4_ezra`, `tobit`): `{present, passage_count}` |
| `dss_significance` | string\|null | 2–3 sentences on DSS relevance |
| `nt_significance` | string\|null | 2–3 sentences on NT relevance |
| `directionality_summary` | string | Overall dependency direction across all allusions |
| `assessment` | object | `{title, reasoning, plain, confidence, next_steps}` |
| `citations` | object | `{sbl, bibtex}` |

**Allusion object schema**

| Field | Type | Description |
|-------|------|-------------|
| `stl_work` | string | Work slug: `1_enoch`, `jubilees`, `sirach`, `4_ezra`, `tobit` |
| `stl_passage` | string | Specific reference (e.g. `1 En 6:1-2`) |
| `stl_content` | string | Brief description of the STL passage |
| `allusion_type` | string | `citation`, `allusion`, `echo`, or `parallel` |
| `directionality` | string | `canonical_to_stl`, `stl_to_canonical`, `shared_tradition`, or `uncertain` |
| `confidence` | number | 0.0–1.0 |
| `canonical_element` | string | The specific word, phrase, or motif echoed |
| `scholarly_note` | string | 2–3 sentences citing Nickelsburg, VanderKam, Collins, or Knibb |
| `relevance_to_dss` | string\|null | 1 sentence on DSS relevance |
| `relevance_to_nt` | string\|null | 1 sentence on NT relevance |

---

## Discovery API

### GET /api/discovery/cards

**Description:** Returns a paginated list of discovery cards — plain-language findings drawn from the analysis cache where `discovery_ready=true`. Designed for infinite-scroll / load-more patterns. The first card (index 0 at offset 0) is selected from the most compelling divergence types (`different_vorlage`, `theological_tendency`, `scribal_error`); remaining cards are shuffled for variety. Requests are capped at 50 cards per page.

**Response format:** `application/json`

#### Query Parameters

| Parameter | Type    | Required | Default | Description                                | Example |
|-----------|---------|----------|---------|--------------------------------------------|---------|
| offset    | integer | optional | `0`     | Number of cards to skip (for pagination)   | `12`    |
| limit     | integer | optional | `12`    | Max cards to return (server cap: 50)       | `12`    |

#### Example curl

```bash
# First page
curl "http://localhost:5000/api/discovery/cards"

# Second page
curl "http://localhost:5000/api/discovery/cards?offset=12&limit=12"
```

#### Example response

```json
{
  "cards": [
    {
      "reference": "Isaiah 7:14",
      "divergence_type": "theological_tendency",
      "analysis_plain": "The Greek translators chose 'virgin' (παρθένος) where the Hebrew has 'young woman' (עַלְמָה), a choice that profoundly shaped later Christian interpretation of this passage.",
      "confidence": 0.92,
      "title": "A Word That Changed History"
    },
    {
      "reference": "Deuteronomy 32:8",
      "divergence_type": "different_vorlage",
      "analysis_plain": "...",
      "confidence": 0.87,
      "title": "..."
    }
  ],
  "offset": 0,
  "limit": 12,
  "total": 34,
  "has_more": true
}
```

**Response fields:**

| Field    | Type    | Description                                            |
|----------|---------|--------------------------------------------------------|
| cards    | array   | Array of discovery card objects (see below)            |
| offset   | integer | Offset used for this response                          |
| limit    | integer | Limit used for this response                           |
| total    | integer | Total number of available cards                        |
| has_more | boolean | Whether more cards exist beyond this page              |

**Discovery card object:**

| Field           | Type   | Description                                               |
|-----------------|--------|-----------------------------------------------------------|
| reference       | string | Biblical reference, e.g. `"Isaiah 7:14"`                  |
| divergence_type | string | Divergence classification (see type list above)           |
| analysis_plain  | string | Plain-language description suitable for general audiences |
| confidence      | float  | 0.0–1.0 confidence score from the original analysis      |
| title           | string | Short display title for the card (if present)             |

**Fallback behavior:** If fewer than 3 `discovery_ready=true` entries exist in the cache, the endpoint falls back to returning all cached analyses with `confidence >= 0.6`. This supports early-content / demo mode.

---

### POST /api/admin/discovery/flag

**Description:** Toggles the `discovery_ready` flag on a cached analysis entry, controlling whether it appears in the public Discovery feed. Requires the `BIBCRIT_ADMIN_KEY` environment variable to be set on the server, and the matching key to be passed as the `key` query parameter.

**Response format:** `application/json`

**Authentication required:** Yes — see [Authentication](#authentication)

#### Query Parameters

| Parameter | Type   | Required | Description                                                         | Example       |
|-----------|--------|----------|---------------------------------------------------------------------|---------------|
| ref       | string | required | Biblical reference to flag                                          | `Isaiah 7:14` |
| ready     | string | optional | `"true"` (default) to publish, `"false"` to unpublish              | `true`        |
| key       | string | required | Must match `BIBCRIT_ADMIN_KEY` environment variable                 | `mySecretKey` |

#### Example curl — publish a card

```bash
curl -X POST \
  "http://localhost:5000/api/admin/discovery/flag?ref=Isaiah+7:14&ready=true&key=mySecretKey"
```

#### Example curl — unpublish a card

```bash
curl -X POST \
  "http://localhost:5000/api/admin/discovery/flag?ref=Isaiah+7:14&ready=false&key=mySecretKey"
```

#### Example response — success

```json
{
  "reference": "Isaiah 7:14",
  "discovery_ready": true
}
```

#### Error responses

```json
HTTP 403
{"error": "Unauthorized"}
```

```json
HTTP 404
{"error": "No cached analysis found for \"Isaiah 7:14\""}
```

```json
HTTP 503
{"error": "Pipeline not initialized"}
```

---

## Budget & Health API

### GET /api/budget

**Description:** Returns the current monthly Claude API spend, the configured cap, and the percentage of cap consumed. Useful for monitoring dashboards.

**Response format:** `application/json`

#### Query Parameters

None.

#### Example curl

```bash
curl http://localhost:5000/api/budget
```

#### Example response

```json
{
  "spend_usd": 1.23,
  "cap_usd": 20.0,
  "pct": 12.3,
  "month": "2026-03"
}
```

**Response fields:**

| Field     | Type   | Description                                                                    |
|-----------|--------|--------------------------------------------------------------------------------|
| spend_usd | float  | Total spend in USD for the current calendar month                              |
| cap_usd   | float  | Configured monthly cap in USD (set via `BIBCRIT_API_CAP_USD`, default `20.0`) |
| pct       | float  | `(spend_usd / cap_usd) * 100`, rounded to 1 decimal place                     |
| month     | string | Current month in `YYYY-MM` format                                              |

**Note:** If the pipeline is not initialized, returns `{"spend_usd": 0.0, "cap_usd": 20.0, "pct": 0.0, "month": ""}` rather than an error.

---

### GET /health

**Description:** Simple health check endpoint. Returns `200 OK` when the server is running.

**Response format:** `application/json`

#### Example curl

```bash
curl http://localhost:5000/health
```

#### Example response

```json
{
  "status": "ok",
  "app": "bibcrit"
}
```

**Note:** This endpoint does not check whether the corpus or pipeline are initialized — it only confirms the Flask application is responding. Use `/api/budget` or attempt an analysis request to verify full readiness.

---

## Environment Variables Summary

| Variable              | Default | Description                                                               |
|-----------------------|---------|---------------------------------------------------------------------------|
| `ANTHROPIC_API_KEY`   | —       | Required for any analysis that is not cached. No default.                 |
| `BIBCRIT_API_CAP_USD` | `20.0`  | Monthly Claude API spend cap in USD                                       |
| `BIBCRIT_ADMIN_KEY`   | —       | Secret key for admin endpoints. If unset, all admin requests return 403.  |
| `SUPABASE_URL`        | `""`    | Supabase project URL for persistent cache and budget tracking             |
| `SUPABASE_KEY`        | `""`    | Supabase service role or anon key                                         |

When `SUPABASE_URL` / `SUPABASE_KEY` are not set, BibCrit falls back to disk-based storage under `data/cache/`.

> **API keys:** Key enforcement is opt-in via `BIBCRIT_API_KEYS_ENFORCE=1`; by default the key-gated endpoints accept anonymous calls, rate-limited by IP.
