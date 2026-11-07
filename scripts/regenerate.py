#!/usr/bin/env python3
"""Regenerate stored analyses through the live routes, into a local folder.

Each row goes through the tool's real streaming route, so it gets the same corpus
text, figures and code checks a visitor's request gets. precache_all.py calls the
pipeline directly and skips most of those inputs: do not use it for regeneration.

Nothing here touches production. The pipeline has no Supabase connection, so rows
and spend go to <out>/data/cache only. Main's Discovery reads every stored row with
no version filter, so these rows must not be uploaded before the merge.

Re-running resumes: a row with a saved file is skipped, and a failed row is retried.

    ANTHROPIC_API_KEY=... python scripts/regenerate.py \\
        --refs refs.json --out /some/folder --limit-usd 3 --workers 1

refs.json is {"tool": ["reference", ...]}. Per-row cost is only recorded with
--workers 1, since spend cannot be attributed to a row when rows overlap.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# tool -> (route, query parameter)
ROUTES = {
    'divergence':      ('/api/divergence/stream', 'ref'),
    'backtranslation': ('/api/backtranslation/stream', 'ref'),
    'scribal':         ('/api/scribal/stream', 'book'),
    'numerical':       ('/api/numerical/stream', 'ref'),
    'dss':             ('/api/dss/stream', 'ref'),
    'theological':     ('/api/theological/stream', 'ref'),
    'patristic':       ('/api/patristic/stream', 'ref'),
    'genealogy':       ('/api/genealogy/stream', 'book'),
    'targum':          ('/api/targum/stream', 'ref'),
    'nt_text':         ('/api/nt-text/stream', 'ref'),
    'lxx_ms_variants': ('/api/lxx-ms/stream', 'ref'),
    'stl':             ('/api/stl/stream', 'ref'),
    'nt_ot':           ('/api/nt-ot/stream', 'ref'),
    'chiasm':          ('/api/chiasm/stream', 'ref'),
    'source':          ('/api/source/stream', 'ref'),
}

# Book-level or figures-only prompts: no passage text is expected in them.
NO_PASSAGE_TEXT = {'genealogy', 'numerical', 'theological'}


def cache_key(reference, tool, prompt_version, model):
    return hashlib.sha256(f'{reference}|{tool}|{prompt_version}|{model}'.encode('utf-8')).hexdigest()


def prepare_data_dir(out, prompts_dir, versions):
    """Make <out>/data with its own cache and the real prompts. Stops if a prompt is missing,
    because the pipeline would otherwise run on a bare fallback prompt without saying so."""
    missing = [f'{t}_{v}.txt' for t, v in versions.items()
               if not os.path.exists(os.path.join(prompts_dir, f'{t}_{v}.txt'))]
    if missing:
        raise SystemExit(f'Missing prompt files: {", ".join(missing)}')
    data_dir = os.path.join(out, 'data')
    os.makedirs(os.path.join(data_dir, 'cache'), exist_ok=True)
    link = os.path.join(data_dir, 'prompts')
    if not os.path.islink(link):
        os.symlink(prompts_dir, link)
    return data_dir


def outcome(body):
    """(error message or None, final result) from a route's event stream."""
    done = None
    for line in body.splitlines():
        if not line.startswith('data: '):
            continue
        event = json.loads(line[6:])
        if event.get('type') == 'error':
            return event.get('msg') or 'error', None
        if event.get('type') == 'done':
            done = event.get('data')
    if done is None:
        return 'stream ended without a result', None
    if isinstance(done, dict) and (done.get('error') or done.get('parse_error')):
        return str(done.get('error') or 'parse_error'), done
    return None, done


def append_line(path, line):
    """Open and close per record. A log handle held open across a run lost everything
    on the Google Drive path this repo lives on."""
    with open(path, 'a', encoding='utf-8') as f:
        f.write(line + '\n')


def run_rows(rows, fetch, path_for, spend, limit_usd, write_log, workers=1):
    """Run (tool, reference) rows. fetch returns a route's body, path_for a row's saved file,
    spend the total so far. Starts no new row once spend reaches the limit."""
    log_lock = threading.Lock()
    counts = {}
    # Work out the cost across a row only when rows cannot overlap.
    per_row = workers == 1

    def one(row):
        tool, reference = row
        path = path_for(tool, reference)
        rec = {'tool': tool, 'reference': reference, 'key': os.path.basename(path)[:-5]}
        if os.path.exists(path):
            rec['status'] = 'skipped'
        elif spend() >= limit_usd:
            rec['status'] = 'over_limit'
        else:
            before, start = spend(), time.time()
            try:
                error, result = outcome(fetch(tool, reference))
            except Exception as exc:  # one bad row must not lose the run
                error, result = f'{type(exc).__name__}: {exc}', None
            rec['seconds'] = round(time.time() - start, 1)
            if per_row:
                rec['cost_usd'] = round(spend() - before, 4)
            if error:
                rec.update(status='error', message=error[:300])
            elif os.path.exists(path):
                rec['status'] = 'saved'
            else:
                # e.g. a Targum request with no Targum text makes no model call.
                flags = [k for k, v in (result or {}).items() if k.startswith('no_') and v]
                rec.update(status='not_saved', flags=flags)
        with log_lock:
            counts[rec['status']] = counts.get(rec['status'], 0) + 1
            if rec['status'] != 'skipped':
                write_log(json.dumps(rec, ensure_ascii=False))
                print(rec['status'].ljust(10), tool.ljust(16), reference, rec.get('cost_usd', ''),
                      rec.get('message', ''), flush=True)
        return rec

    with ThreadPoolExecutor(workers) as pool:
        records = list(pool.map(one, rows))
    return counts, records


class _Stop(Exception):
    pass


class _RecordingClient:
    """Stands in for the Anthropic client: keeps each request and spends nothing."""

    def __init__(self):
        self.requests = []
        self.messages = self

    def stream(self, **kwargs):
        self.requests.append(kwargs)
        raise _Stop('check only')

    create = stream


def check_rows(app, pipeline, rows):
    """Send rows through the routes with no model behind them, and return what would go wrong:
    a crash, a route that refuses the row, or a prompt with no Hebrew or Greek in it."""
    client = pipeline._client = _RecordingClient()
    problems = []
    for tool, reference in rows:
        client.requests.clear()
        route, param = ROUTES[tool]
        try:
            body = app.test_client().get(route, query_string={param: reference}).get_data(as_text=True)
        except Exception as exc:
            problems.append((tool, reference, f'crash: {type(exc).__name__}: {exc}'))
            continue
        if not client.requests:
            problems.append((tool, reference, f'no model call: {(outcome(body)[0] or "no error")[:100]}'))
        elif tool not in NO_PASSAGE_TEXT:
            text = client.requests[-1]['messages'][0]['content']
            if not re.search('[\u05d0-\u05ea\u03b1-\u03c9]', text):
                problems.append((tool, reference, 'prompt has no Hebrew or Greek'))
    return problems


def connect(data_dir, api_key, limit_usd):
    """Point the real app at an isolated pipeline, with no Supabase and no rate limit."""
    for name in ('SUPABASE_URL', 'SUPABASE_KEY', 'BIBCRIT_API_KEYS_ENFORCE'):
        os.environ.pop(name, None)

    import app as app_module
    import state
    from biblical_core.claude_pipeline import ClaudePipeline
    from biblical_core.corpus import BiblicalCorpus
    from biblical_core.rate_limit import limiter

    real_data = os.path.join(ROOT, 'data')
    with open(os.path.join(real_data, 'i18n.json'), encoding='utf-8') as f:
        state.i18n = json.load(f)
    state.corpus = BiblicalCorpus()
    state.corpus.set_data_dir(real_data)
    state.corpus.load_all()
    state.pipeline = ClaudePipeline(data_dir=data_dir, api_key=api_key, cap_usd=limit_usd)
    assert state.pipeline._supabase is None
    app_module._initialized = True  # keeps _init() from replacing this pipeline
    limiter.enabled = False
    return app_module.app, state.pipeline


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--refs', required=True, help='JSON file: {"tool": ["reference", ...]}')
    ap.add_argument('--out', required=True, help='Folder for rows, spend and the log')
    ap.add_argument('--limit-usd', type=float, required=True, help='Start no new row past this total')
    ap.add_argument('--workers', type=int, default=1)
    ap.add_argument('--dry-run', action='store_true', help='List the rows and stop')
    ap.add_argument('--check', action='store_true',
                    help='Send every row through its route with no model behind it. Spends nothing.')
    args = ap.parse_args()

    from biblical_core.claude_pipeline import PROMPT_VERSIONS, TOOL_MODELS

    with open(args.refs, encoding='utf-8') as f:
        refs = json.load(f)
    unknown = sorted(set(refs) - set(ROUTES))
    if unknown:
        raise SystemExit(f'No route for: {", ".join(unknown)}')
    rows = [(tool, r) for tool, rs in refs.items() for r in rs]
    print(f'{len(rows)} rows, limit ${args.limit_usd:.2f}, {args.workers} worker(s)')
    if args.dry_run:
        return

    if args.check:
        data_dir = prepare_data_dir(args.out, os.path.join(ROOT, 'data', 'prompts'), PROMPT_VERSIONS)
        app, pipeline = connect(data_dir, '', args.limit_usd)
        problems = check_rows(app, pipeline, rows)
        for problem in problems:
            print(*problem, sep='  ')
        print(f'{len(problems)} problem(s) in {len(rows)} rows')
        return

    api_key = os.environ.get('ANTHROPIC_API_KEY', '')
    if not api_key:
        raise SystemExit('ANTHROPIC_API_KEY is not set.')
    data_dir = prepare_data_dir(args.out, os.path.join(ROOT, 'data', 'prompts'), PROMPT_VERSIONS)
    app, pipeline = connect(data_dir, api_key, args.limit_usd)

    def path_for(tool, reference):
        key = cache_key(reference, tool, PROMPT_VERSIONS[tool], TOOL_MODELS[tool])
        return os.path.join(data_dir, 'cache', f'{key}.json')

    def fetch(tool, reference):
        route, param = ROUTES[tool]
        response = app.test_client().get(route, query_string={param: reference})
        return response.get_data(as_text=True)

    log_path = os.path.join(args.out, 'run.jsonl')
    counts, _ = run_rows(rows, fetch, path_for, lambda: pipeline.get_budget()['spend_usd'],
                         args.limit_usd, lambda line: append_line(log_path, line), args.workers)
    print(counts, f"total spend ${pipeline.get_budget()['spend_usd']:.2f}")


if __name__ == '__main__':
    main()
