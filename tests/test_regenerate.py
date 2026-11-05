# -*- coding: utf-8 -*-
"""Regeneration goes through the live routes and stays away from production."""
import json
import os

import pytest

from biblical_core.claude_pipeline import ClaudePipeline, PROMPT_VERSIONS
from scripts import regenerate as r


def _body(*events):
    return ''.join(f'data: {json.dumps(e)}\n\n' for e in events)


def test_every_tool_has_a_real_route():
    from app import app
    assert set(r.ROUTES) == set(PROMPT_VERSIONS)
    rules = {str(rule) for rule in app.url_map.iter_rules()}
    for route, param in r.ROUTES.values():
        assert route in rules and param in ('ref', 'book')


def test_cache_key_matches_the_pipeline():
    p = ClaudePipeline(data_dir='data', api_key='', cap_usd=0)
    assert r.cache_key('Isaiah 7:14', 'dss', 'v14', 'm') == p._cache_key('Isaiah 7:14', 'dss', 'v14', 'm')


@pytest.mark.parametrize('body,error', [
    (_body({'type': 'step'}, {'type': 'done', 'data': {'a': 1}}), None),
    (_body({'type': 'error', 'msg': 'too long'}), 'too long'),
    (_body({'type': 'done', 'data': {'error': 'budget'}}), 'budget'),
    (_body({'type': 'done', 'data': {'parse_error': True}}), 'parse_error'),
    (_body({'type': 'step'}), 'stream ended without a result'),
    (': keepalive\n\n', 'stream ended without a result'),
])
def test_outcome(body, error):
    assert r.outcome(body)[0] == error


def test_refuses_to_run_without_every_prompt(tmp_path):
    prompts = tmp_path / 'prompts'
    prompts.mkdir()
    (prompts / 'dss_v14.txt').write_text('x')
    with pytest.raises(SystemExit, match='targum_v2.txt'):
        r.prepare_data_dir(str(tmp_path / 'out'), str(prompts), {'dss': 'v14', 'targum': 'v2'})


def _run(tmp_path, rows, fetch, spend=lambda: 0.0, limit=5.0):
    def path_for(tool, ref):
        return str(tmp_path / f'{tool}_{ref}.json')
    log = []
    counts, records = r.run_rows(rows, fetch, path_for, spend, limit, log.append)
    return counts, records, '\n'.join(log)


def test_resumes_and_retries_failures(tmp_path):
    (tmp_path / 'dss_done.json').write_text('{}')
    calls = []

    def fetch(tool, ref):
        calls.append(ref)
        if ref == 'bad':
            return _body({'type': 'error', 'msg': 'nope'})
        (tmp_path / f'{tool}_{ref}.json').write_text('{}')
        return _body({'type': 'done', 'data': {}})

    counts, _, log = _run(tmp_path, [('dss', 'done'), ('dss', 'new'), ('dss', 'bad')], fetch)
    assert calls == ['new', 'bad']
    assert counts == {'skipped': 1, 'saved': 1, 'error': 1}
    assert 'nope' in log and '"done"' not in log
    assert _run(tmp_path, [('dss', 'new'), ('dss', 'bad')], fetch)[0] == {'skipped': 1, 'error': 1}


def test_a_result_with_no_saved_file_is_not_reported_as_saved(tmp_path):
    fetch = lambda t, x: _body({'type': 'done', 'data': {'no_corpus_text': True}})
    counts, records, _ = _run(tmp_path, [('targum', 'x')], fetch)
    assert counts == {'not_saved': 1}
    assert records[0]['flags'] == ['no_corpus_text']


def test_starts_no_row_past_the_limit(tmp_path):
    spent = [0.0]
    calls = []

    def fetch(tool, ref):
        calls.append(ref)
        spent[0] += 2.0
        (tmp_path / f'{tool}_{ref}.json').write_text('{}')
        return _body({'type': 'done', 'data': {}})

    counts, records, _ = _run(tmp_path, [('dss', str(i)) for i in range(5)], fetch, lambda: spent[0], 3.0)
    assert calls == ['0', '1']
    assert counts == {'saved': 2, 'over_limit': 3}
    assert records[0]['cost_usd'] == 2.0


def test_a_crash_in_one_row_does_not_lose_the_run(tmp_path):
    def fetch(tool, ref):
        if ref == 'boom':
            raise ValueError('broken')
        (tmp_path / f'{tool}_{ref}.json').write_text('{}')
        return _body({'type': 'done', 'data': {}})

    counts, records, _ = _run(tmp_path, [('dss', 'boom'), ('dss', 'ok')], fetch)
    assert counts == {'error': 1, 'saved': 1}
    assert 'ValueError' in records[0]['message']


def test_connect_has_no_production_connection(tmp_path, monkeypatch):
    import state
    monkeypatch.setenv('SUPABASE_URL', 'https://example.invalid')
    monkeypatch.setenv('SUPABASE_KEY', 'x')
    monkeypatch.setenv('BIBCRIT_API_KEYS_ENFORCE', '1')
    for name in ('corpus', 'pipeline', 'i18n'):
        monkeypatch.setattr(state, name, getattr(state, name))
    import app as app_module
    from biblical_core.rate_limit import limiter
    monkeypatch.setattr(app_module, '_initialized', app_module._initialized)
    monkeypatch.setattr(limiter, 'enabled', limiter.enabled)
    data_dir = r.prepare_data_dir(str(tmp_path), os.path.join(r.ROOT, 'data', 'prompts'), PROMPT_VERSIONS)
    _, pipeline = r.connect(data_dir, '', 1.0)
    assert pipeline._supabase is None
    assert pipeline._cache_dir == os.path.join(data_dir, 'cache')
    assert 'SUPABASE_URL' not in os.environ and 'BIBCRIT_API_KEYS_ENFORCE' not in os.environ


def test_check_finds_problems_without_spending(tmp_path, monkeypatch):
    import state
    import app as app_module
    from biblical_core.rate_limit import limiter
    for name in ('SUPABASE_URL', 'SUPABASE_KEY', 'BIBCRIT_API_KEYS_ENFORCE'):
        monkeypatch.delenv(name, raising=False)
    for name in ('corpus', 'pipeline', 'i18n'):
        monkeypatch.setattr(state, name, getattr(state, name))
    monkeypatch.setattr(app_module, '_initialized', app_module._initialized)
    monkeypatch.setattr(limiter, 'enabled', limiter.enabled)
    data_dir = r.prepare_data_dir(str(tmp_path), os.path.join(r.ROOT, 'data', 'prompts'), PROMPT_VERSIONS)
    app, pipeline = r.connect(data_dir, '', 1.0)
    problems = r.check_rows(app, pipeline, [
        ('divergence', 'Isaiah 7:14'),           # fine
        ('source', 'Jonah 1:16'),                # the route refuses it
        ('dss', '2 Chr 26:8'),                   # the abbreviation finds no text
    ])
    assert [(t, ref) for t, ref, _ in problems] == [('source', 'Jonah 1:16'), ('dss', '2 Chr 26:8')]
    assert 'Pentateuch' in problems[0][2] and 'no Hebrew or Greek' in problems[1][2]
    assert pipeline.get_budget()['spend_usd'] == 0


def test_log_lines_reach_the_file(tmp_path):
    path = str(tmp_path / 'run.jsonl')
    r.append_line(path, 'a')
    r.append_line(path, 'b')
    assert open(path).read() == 'a\nb\n'
