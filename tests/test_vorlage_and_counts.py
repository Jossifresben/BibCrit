# tests/test_vorlage_and_counts.py
"""Back-Translation v2, Patristic v4, STL counts and chiasm v2."""
import json
from pathlib import Path
from types import SimpleNamespace

from biblical_core.claude_pipeline import PROMPT_VERSIONS
from biblical_core.vorlage_check import check_reconstruction, check_status, dss_for_prompt, UNDECIDABLE

ROOT = Path(__file__).resolve().parent.parent


def _prompt(tool):
    return (ROOT / 'data' / 'prompts' / f'{tool}_{PROMPT_VERSIONS[tool]}.txt').read_text()


def _word(vorlage, mt, status):
    return {'vorlage_word': vorlage, 'mt_equivalent': mt, 'status': status}


# ── Back-Translation ───────────────────────────────────────────────────────

def test_same_consonants_is_agrees_mt_whatever_the_model_said():
    w = check_status(_word('הָעַלְמָה', 'העלמה', 'unattested'), '')
    assert w['status'] == 'agrees_mt' and w['status_from_model'] == 'unattested'


def test_spelling_only_difference_still_agrees():
    assert check_status(_word('ילוד', 'ילד', 'agrees_mt'), '')['status'] == 'agrees_mt'


def test_initial_waw_is_a_real_difference():
    assert check_status(_word('ויאמר', 'יאמר', 'agrees_mt'), '')['status'] == UNDECIDABLE


def test_model_cannot_claim_agreement_with_mt_when_the_text_differs():
    w = check_status(_word('אור', 'עמל', 'agrees_mt'), '')
    assert w['status'] == UNDECIDABLE and w['status_from_model'] == 'agrees_mt'


def test_agrees_dss_needs_the_reading_in_the_corpus_scroll():
    assert check_status(_word('אור', 'עמל', 'agrees_dss'), 'יראהאורישבע')['status'] == 'agrees_dss'
    assert check_status(_word('אור', 'עמל', 'agrees_dss'), '')['status'] == UNDECIDABLE


def test_reading_found_in_a_scroll_is_recognised_even_if_the_model_missed_it():
    assert check_status(_word('אור', 'עמל', 'unattested'), 'יראהאור')['status'] == 'agrees_dss'


def test_unattested_is_kept_when_justified_and_idiom_when_no_hebrew():
    assert check_status(_word('אור', 'עמל', 'unattested'), '')['status'] == 'unattested'
    assert check_status(_word(None, None, 'idiom_only'), '')['status'] == 'idiom_only'


def test_check_reconstruction_records_the_scrolls():
    words = [SimpleNamespace(word_text='אור', manuscript='1QIsaA')]
    out = check_reconstruction({'reconstructed_words': [_word('אור', 'עמל', 'unattested')]}, words)
    assert out['dss_in_corpus'] == ['1QIsaA'] and out['reconstructed_words'][0]['status'] == 'agrees_dss'
    assert dss_for_prompt(words) == '(1QIsaA) אור'
    assert dss_for_prompt([]) == '(none)'


def test_backtranslation_prompt():
    text = _prompt('backtranslation')
    assert '{{DSS_TEXT}}' in text and 'translator_or_vorlage_undecidable' in text
    assert 'HIGH' not in text and 'dss_witness' not in text


# ── Patristic ──────────────────────────────────────────────────────────────

def test_patristic_prompt_gets_the_texts_and_does_not_ask_for_counts_or_quotes():
    text = _prompt('patristic')
    for placeholder in ('{{GNT_TEXT}}', '{{MT_TEXT}}', '{{LXX_TEXT}}'):
        assert placeholder in text
    for field in ('total_citations_found', 'text_form_distribution', 'cited_text', 'text_form_confidence', 'at least'):
        assert field not in text
    for slug in ('greek_revision', 'old_latin', 'agrees_gnt'):
        assert slug in text


def test_patristic_counts_come_from_the_list():
    from blueprints.critical import _count_patristic
    out = _count_patristic({'total_citations_found': 99, 'text_form_distribution': {'mixed': 99},
                            'citations': [{'text_form': 'old_latin'}, {'text_form': 'old_latin'}, {}]})
    assert out['total_citations_found'] == 3
    assert out['text_form_distribution'] == {'old_latin': 2, 'uncertain': 1}


# ── STL ────────────────────────────────────────────────────────────────────

def test_stl_counts_come_from_the_list():
    from blueprints.stl import _count_works
    out = _count_works({'works_covered': {'tobit': {'present': True, 'passage_count': 50}},
                        'allusions': [{'stl_work': '1_enoch'}, {'stl_work': '1_enoch'}]})
    assert out['works_covered']['1_enoch'] == {'present': True, 'passage_count': 2}
    assert out['works_covered']['tobit'] == {'present': False, 'passage_count': 0}


# ── Chiasm ─────────────────────────────────────────────────────────────────

def test_chiasm_prompt_does_not_flag_itself_for_discovery():
    text = _prompt('chiasm')
    assert 'discovery_ready' not in text
    json.loads(text[text.index('{\n  "passage"'):text.index('If no structure')])


# ── Spanish ────────────────────────────────────────────────────────────────

def test_new_strings_have_spanish():
    d = json.loads((ROOT / 'data' / 'i18n.json').read_text())
    for key in ('status_undecidable', 'bt_basis_conjecture', 'pat_paraphrase', 'pat_not_checked',
                'scribal_measure_note', 'num_method_note', 'scribal_evidence_debated'):
        assert d['en'][key] and d['es'][key] and d['en'][key] != d['es'][key]


def test_translation_keeps_status_slugs_in_english():
    from biblical_core import claude_pipeline
    assert 'status, status_from_model, basis' in claude_pipeline._TRANSLATION_SYSTEM


def test_undecidable_is_kept_even_when_the_hebrew_equals_the_mt():
    """Isaiah 53:11 πλάσαι: the Hebrew suggested is the MT's, and the question stays open."""
    w = check_status(_word('ישבע', 'ישבע', UNDECIDABLE), 'ישבע')
    assert w['status'] == UNDECIDABLE and 'status_from_model' not in w


class _W:
    def __init__(self, word_text):
        self.word_text = word_text


def test_join_words_attaches_prefixes_and_maqaf():
    from biblical_core.hebrew_text import join_words
    words = [_W(t) for t in ['הִנֵּה', 'הָ', 'עַלְמָה', 'הָרָה', 'וּ', 'לְ', 'שָׁלוֹם', 'אֵין־', 'קֵץ', 'ס']]
    assert join_words(words) == 'הִנֵּה הָעַלְמָה הָרָה וּלְשָׁלוֹם אֵין־קֵץ ס'
    assert join_words([]) == ''


def test_patristic_prompt_separates_readers_from_reporters():
    text = open('data/prompts/patristic_v4.txt', encoding='utf-8').read()
    assert 'fathers_reading_it' in text and 'fathers_reporting_it' in text and 'fathers_using_it' not in text
