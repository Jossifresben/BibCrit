# tests/test_nt_text_rule.py
"""Code enforces what the NT Text prompt asks: "Caesarean" never reaches a reader or the cache."""
import json
import os

import pytest

from biblical_core.claude_pipeline import (
    ClaudePipeline, _breaks_caesarean_rule, NT_TEXT_MODEL, PROMPT_VERSIONS,
)

BAD  = {'text_basis': {'dispute_note': 'parts of the Caesarean-type tradition'}}
GOOD = {'text_basis': {'dispute_note': 'W (032) and family 13 differ here'}}


@pytest.mark.parametrize('value,breaks', [
    ({'a': 'parts of the Caesarean-type tradition'}, True),
    ({'a': ['x', {'b': 'the pre-Caesarean text of P45'}]}, True),
    ({'a': 'CAESAREAN witnesses'}, True),
    ({'a': 'the Cæsarean group'}, True),
    ({'a': 'the Cesarean group'}, True),
    ({'caesarean': ['038']}, True),
    ({'a': 'Hurtado, Text-Critical Methodology and the Pre-Caesarean Text, and the Caesarean group'}, True),
    ({'a': 'Origen worked at Caesarea in Palestine'}, False),
    ({'a': 'Hurtado, Text-Critical Methodology and the Pre-Caesarean Text (1981)'}, False),
    ({'a': 'W (032), Θ (038), family 1'}, False),
])
def test_what_breaks_the_rule(value, breaks):
    assert _breaks_caesarean_rule(value) is breaks


def _pipeline(tmp_path, answers):
    """A pipeline whose model gives each of `answers` in turn, one per call."""
    (tmp_path / 'cache').mkdir()
    p = ClaudePipeline(data_dir=str(tmp_path), api_key='', cap_usd=5.0)
    p._client = object()
    p.calls = []
    remaining = list(answers)

    def fake_stream(system, user_content, model, max_tokens):
        p.calls.append(user_content)
        answer = remaining.pop(0)
        for key, value in answer.items():
            yield key, value
        yield None, (1000, 1000, json.dumps(answer))

    p._call_streaming = fake_stream
    return p


def _saved(p):
    return p.get_cached('Matthew 1:16', 'nt_text', PROMPT_VERSIONS['nt_text'], NT_TEXT_MODEL)


def _run(p):
    events = list(p.stream_nt_text('Matthew 1:16', 'x'))
    return [e for e in events if e[0] is not None], events[-1][1]


def test_a_clean_answer_makes_one_call(tmp_path):
    p = _pipeline(tmp_path, [GOOD])
    sections, final = _run(p)
    assert len(p.calls) == 1
    assert final['text_basis'] == GOOD['text_basis']
    assert _saved(p)['text_basis'] == GOOD['text_basis']
    assert sections == [('text_basis', GOOD['text_basis'])]


def test_a_bad_answer_is_held_back_and_retried_with_the_reason(tmp_path):
    p = _pipeline(tmp_path, [BAD, GOOD])
    sections, final = _run(p)
    assert len(p.calls) == 2
    assert 'Caesarean' not in p.calls[0]
    assert 'Caesarean' in p.calls[1]
    assert sections == [('text_basis', GOOD['text_basis'])]
    assert final['text_basis'] == GOOD['text_basis']
    assert _saved(p)['text_basis'] == GOOD['text_basis']


def test_both_attempts_count_toward_spend(tmp_path):
    (tmp_path / 'one').mkdir()
    (tmp_path / 'two').mkdir()
    one = _pipeline(tmp_path / 'one', [GOOD])
    two = _pipeline(tmp_path / 'two', [BAD, GOOD])
    _run(one)
    _run(two)
    assert two.get_budget()['spend_usd'] == pytest.approx(2 * one.get_budget()['spend_usd'])


def test_two_bad_answers_save_nothing_and_show_nothing(tmp_path):
    p = _pipeline(tmp_path, [BAD, BAD])
    sections, final = _run(p)
    assert len(p.calls) == 2
    assert sections == []
    assert final == {'rule_violation': 'caesarean'}
    assert _saved(p) is None
    assert os.listdir(tmp_path / 'cache') == ['budget.json']


def test_no_retry_past_the_budget(tmp_path):
    p = _pipeline(tmp_path, [BAD, GOOD])
    p._cap_usd = 0.0001  # nothing spent yet, so the first call goes ahead and uses it all
    _, final = _run(p)
    assert len(p.calls) == 1
    assert final == {'error': 'Monthly budget reached.'}
    assert _saved(p) is None


def test_the_non_streaming_path_saves_no_bad_row(tmp_path):
    (tmp_path / 'cache').mkdir()
    p = ClaudePipeline(data_dir=str(tmp_path), api_key='', cap_usd=5.0)

    class Usage:
        input_tokens = output_tokens = 10

    class Text:
        text = json.dumps(BAD)

    class Response:
        usage = Usage()
        content = [Text()]

    class Client:
        class messages:
            create = staticmethod(lambda **kw: Response())

    p._client = Client()
    assert p.analyze_nt_text('Matthew 1:16', 'x') == {'rule_violation': 'caesarean'}
    assert _saved(p) is None


@pytest.mark.parametrize('lang,expected', [('en', 'Caesarean'), ('es', 'cesarense')])
def test_the_route_reports_it_in_the_reader_language(lang, expected, monkeypatch):
    import app as app_module
    import state
    from biblical_core.rate_limit import limiter

    class Corpus:
        def get_passage_words(self, reference, name):
            return []

    class Pipeline:
        def get_cached(self, *a):
            return None

        def get_cached_es(self, *a):
            return None

        def stream_nt_text(self, reference, text):
            yield None, {'rule_violation': 'caesarean'}

    monkeypatch.setattr(app_module, '_initialized', True)
    monkeypatch.setattr(limiter, 'enabled', False)
    monkeypatch.setattr(state, 'corpus', Corpus())
    monkeypatch.setattr(state, 'pipeline', Pipeline())
    monkeypatch.delenv('BIBCRIT_API_KEYS_ENFORCE', raising=False)

    body = app_module.app.test_client().get(
        '/api/nt-text/stream', query_string={'ref': 'Matthew 1:16', 'lang': lang},
    ).get_data(as_text=True)
    events = [json.loads(l[6:]) for l in body.splitlines() if l.startswith('data: ')]
    assert events[-1]['type'] == 'error'
    assert expected in events[-1]['msg']
    assert not [e for e in events if e['type'] == 'done']
