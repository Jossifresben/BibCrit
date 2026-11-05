"""The label on each witness in the Ancient Witness Bridge, worked out here, not by the model.

The model reports variants: whether each is substantive and which traditions share it.
Code turns those into a label and counts. The label is still a suggestion, since it can
be no better than the model's per-variant data, which code does not check against the texts.

Never cached: runs on every response, so a change to the rule needs no regeneration.
"""

MT = 'sides_with_mt'
INDEPENDENT = 'independent'
ABSENT = 'absent'
UNCLEAR = 'unclear'
RENDERING_ONLY = 'rendering_only'

_TECHNIQUE = 'translation_technique'
_TRADITIONS = ('lxx', 'sp', 'pesh', 'vul', 'dss')
_WITNESS_KEYS = ('sp_witness', 'pesh_witness', 'vul_witness')


def derive_label(witness):
    """One witness's label: absent, unclear, rendering_only, sides_with_mt, independent or sides_with_<a>+<b>.

    A union of traditions, so "credited the LXX when the SP was closer" cannot happen.
    Unclear when the data cannot support a label: without this, a missing analysis or an
    unmarked variant would read as agreement with MT.
    """
    if witness.get('verse_present') is False or witness.get('present') is False:
        return ABSENT
    divergences = witness.get('divergences')
    if witness.get('analysis_missing') or not isinstance(divergences, list):
        return UNCLEAR
    if not all(isinstance(d, dict) and isinstance(d.get('substantive'), bool) for d in divergences):
        return UNCLEAR
    all_substantive = [d for d in divergences if d['substantive']]
    if not all_substantive:
        return MT
    # A rendering choice is not evidence of a different source text, nor of agreement with MT.
    substantive = [d for d in all_substantive if d.get('direction') != _TECHNIQUE]
    if not substantive:
        return RENDERING_ONLY
    shared = set()
    for d in substantive:
        names = d.get('shared_with')
        if isinstance(names, list):
            shared.update(str(n).strip().lower() for n in names)
    found = [t for t in _TRADITIONS if t in shared]
    return 'sides_with_' + '+'.join(found) if found else INDEPENDENT


def _label(witness):
    witness['label'] = derive_label(witness)
    divergences = witness.get('divergences')
    divergences = divergences if isinstance(divergences, list) else []
    witness['variant_count'] = len(divergences)
    substantive = [d for d in divergences if isinstance(d, dict) and d.get('substantive') is True]
    witness['substantive_count'] = len(substantive)
    witness['technique_count'] = sum(1 for d in substantive if d.get('direction') == _TECHNIQUE)


def label_manuscripts(manuscripts):
    if isinstance(manuscripts, list):
        for m in manuscripts:
            if isinstance(m, dict):
                _label(m)
    return manuscripts


def apply_labels(result):
    """Add the label and the variant counts to every witness in a result."""
    label_manuscripts(result.get('dss_manuscripts'))
    for key in _WITNESS_KEYS:
        if isinstance(result.get(key), dict):
            _label(result[key])
    return result
