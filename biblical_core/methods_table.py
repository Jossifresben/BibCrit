"""What each tool's results rest on, for the /methods page and the paper.

Hand-written from the code and prompts, so keep it in step with them. Model and
prompt version are read from the pipeline's registries. A test fails if a tool
in PROMPT_VERSIONS has no row here.
"""

from biblical_core.claude_pipeline import PROMPT_VERSIONS, TOOL_MODELS

HYBRID = 'hybrid'
MODEL = 'model'

REVISED = 'revised'
PARTLY = 'partly'
NOT_YET = 'not_yet'

_NO_CHECK = {'en': 'Nothing. The output is not checked.', 'es': 'Nada. El resultado no se comprueba.'}

TOOLS = [
    {
        'key': 'divergence', 'path': 'divergence', 'i18n': 'tool_divergence_title', 'tier': HYBRID, 'status': REVISED,
        'code': _NO_CHECK,
        'text': {'en': 'MT, LXX, and any scroll text in the corpus.', 'es': 'TM, LXX y el texto de los rollos que haya en el corpus.'},
        'model': {'en': 'Classification of each divergence, hypotheses, citations and confidence.',
                  'es': 'Clasificación de cada divergencia, hipótesis, citas y confianza.'},
    },
    {
        'key': 'backtranslation', 'path': 'backtranslation', 'i18n': 'tool_backtrans_title', 'tier': HYBRID, 'status': REVISED,
        'code': {'en': 'Compares each suggested Hebrew word with the MT and the scrolls in the corpus, and corrects false claims of agreement. Shows the status the model first gave.',
                 'es': 'Compara cada palabra hebrea sugerida con el TM y los rollos del corpus, y corrige las falsas afirmaciones de concordancia. Muestra el estado que dio primero el modelo.'},
        'text': {'en': 'MT, LXX, and any scroll text in the corpus.', 'es': 'TM, LXX y el texto de los rollos que haya en el corpus.'},
        'model': {'en': 'The suggested Hebrew, its basis and reasoning. Scrolls outside the corpus, marked as such.',
                  'es': 'El hebreo sugerido, su base y razonamiento. Rollos fuera del corpus, marcados como tales.'},
    },
    {
        'key': 'dss', 'path': 'dss', 'i18n': 'tool_dss_title', 'tier': HYBRID, 'status': REVISED,
        'code': {'en': "Works out each witness's label and variant counts from the model's per-variant data, and marks which scrolls are in the corpus. Does not check that data against the texts.",
                 'es': 'Deduce la etiqueta de cada testimonio y el recuento de variantes a partir de los datos por variante del modelo, y marca qué rollos están en el corpus. No comprueba esos datos con los textos.'},
        'text': {'en': 'MT, LXX, Dead Sea Scrolls, Samaritan Pentateuch, Peshitta and Vulgate, where the corpus has them.',
                 'es': 'TM, LXX, Rollos del Mar Muerto, Pentateuco Samaritano, Peshitta y Vulgata, donde el corpus los tenga.'},
        'model': {'en': 'Each variant, its type, whether it is substantive and which traditions share it. Two self-reported confidences, the argument and the assessment.',
                  'es': 'Cada variante, su tipo, si es sustantiva y qué tradiciones la comparten. Dos confianzas autodeclaradas, el argumento y la valoración.'},
    },
    {
        'key': 'scribal', 'path': 'scribal', 'i18n': 'tool_scribal_title', 'tier': HYBRID, 'status': REVISED,
        'code': {'en': 'Per book: verse-length correlation, Greek words per Hebrew segment and share of καί. Rough measures of unaligned text.',
                 'es': 'Por libro: correlación de longitud de versículos, palabras griegas por segmento hebreo y proporción de καί. Medidas aproximadas de texto no alineado.'},
        'text': {'en': 'Sample MT and LXX passages, and the computed measures.', 'es': 'Pasajes de muestra del TM y la LXX, y las medidas calculadas.'},
        'model': {'en': 'Evidence labels (clear, debated, none found), notes on examples, and named scholars.',
                  'es': 'Etiquetas de evidencia (clara, debatida, no hallada), notas sobre ejemplos y especialistas nombrados.'},
    },
    {
        'key': 'numerical', 'path': 'numerical', 'i18n': 'tool_numerical_title', 'tier': HYBRID, 'status': REVISED,
        'code': {'en': 'Every number: reads the figures from the MT, LXX and SP, then computes the differences and repeated offsets. One text per tradition; numbers under 10 are left out.',
                 'es': 'Todas las cifras: lee los números del TM, la LXX y el PS, y calcula las diferencias y los desfases repetidos. Un texto por tradición; se omiten los números menores que 10.'},
        'text': {'en': 'The computed table, not the passage.', 'es': 'La tabla calculada, no el pasaje.'},
        'model': {'en': 'Competing explanations, unranked.', 'es': 'Explicaciones en competencia, sin jerarquía.'},
    },
    {
        'key': 'theological', 'path': 'theological', 'i18n': 'tool_theological_title', 'tier': MODEL, 'status': REVISED,
        'code': _NO_CHECK,
        'text': {'en': 'For a passage: MT, LXX, Targum, Peshitta, Samaritan Pentateuch and Vulgate, where the corpus has them. For a whole book: none.',
                 'es': 'Para un pasaje: TM, LXX, Targum, Peshitta, Pentateuco Samaritano y Vulgata, donde el corpus los tenga. Para un libro entero: ninguno.'},
        'model': {'en': 'Whether motive explains a difference better than technique, source or copying, and citations and confidence. For a whole book, every reading is from memory.',
                  'es': 'Si el motivo explica una diferencia mejor que la técnica, la fuente o la copia, además de citas y confianza. Para un libro entero, cada lectura es de memoria.'},
    },
    {
        'key': 'patristic', 'path': 'patristic', 'i18n': 'tool_patristic_title', 'tier': MODEL, 'status': REVISED,
        'code': {'en': 'Counts the citations listed and their text forms. Does not verify them.',
                 'es': 'Cuenta las citas de la lista y sus formas textuales. No las verifica.'},
        'text': {'en': 'MT and LXX, or the SBLGNT for New Testament passages, as reference.',
                 'es': 'TM y LXX, o el SBLGNT para pasajes del Nuevo Testamento, como referencia.'},
        'model': {'en': 'Every Father, work, location, paraphrase and text form. BibCrit has no patristic corpus.',
                  'es': 'Cada Padre, obra, ubicación, paráfrasis y forma textual. BibCrit no tiene corpus patrístico.'},
    },
    {
        'key': 'genealogy', 'path': 'genealogy', 'i18n': 'tool_genealogy_title', 'tier': HYBRID, 'status': REVISED,
        'code': {'en': 'Draws a hand-curated diagram with a published source for each edge, lists the scrolls in the corpus, and rejects invalid edges the model proposes. The model cannot change the diagram.',
                 'es': 'Dibuja un diagrama curado a mano con una fuente publicada para cada arista, enumera los rollos del corpus y rechaza las aristas inválidas que propone el modelo. El modelo no puede cambiar el diagrama.'},
        'text': {'en': 'The diagram, the scroll list and the first verse of the Vulgate.',
                 'es': 'El diagrama, la lista de rollos y el primer versículo de la Vulgata.'},
        'model': {'en': 'Commentary, key divergences and any proposed edges.', 'es': 'Comentario, divergencias clave y aristas propuestas.'},
    },
    {
        'key': 'chiasm', 'path': 'chiasm', 'i18n': 'tool_chiasm_title', 'tier': HYBRID, 'status': REVISED,
        'code': {'en': 'Counts the content lemmas each paired unit shares and ranks the pairing against every other pairing of the same units. Tests repeated words only, not themes.',
                 'es': 'Cuenta los lemas de contenido que comparte cada par de unidades y compara ese emparejamiento con todos los demás de las mismas unidades. Solo evalúa palabras repetidas, no temas.'},
        'text': {'en': 'MT.', 'es': 'TM.'},
        'model': {'en': 'Whether there is a structure, the units, the centre, the evidence and named scholars.',
                  'es': 'Si hay una estructura, las unidades, el centro, la evidencia y los especialistas nombrados.'},
    },
    {
        'key': 'source', 'path': 'source', 'i18n': 'source_tool_title', 'tier': HYBRID, 'status': REVISED,
        'code': _NO_CHECK,
        'text': {'en': 'MT.', 'es': 'TM.'},
        'model': {'en': 'Observations, and separate readings under the documentary, supplementary and compositional frameworks.',
                  'es': 'Observaciones y lecturas separadas según los marcos documentario, suplementario y compositivo.'},
    },
    {
        'key': 'targum', 'path': 'targum', 'i18n': 'tool_targum_title', 'tier': HYBRID, 'status': REVISED,
        'code': {'en': 'Refuses a passage with no Targum text in the corpus, without calling the model. Otherwise checks nothing.',
                 'es': 'Rechaza un pasaje sin texto del Targum en el corpus, sin llamar al modelo. En lo demás no comprueba nada.'},
        'text': {'en': 'MT, LXX and the Targum (Torah and Prophets).', 'es': 'TM, LXX y el Targum (Torá y Profetas).'},
        'model': {'en': 'Comparison, categories of change and confidence.', 'es': 'Comparación, categorías de cambio y confianza.'},
    },
    {
        'key': 'nt_text', 'path': 'nt-text', 'i18n': 'tool_nt_text_title', 'tier': MODEL, 'status': REVISED,
        'code': _NO_CHECK,
        'text': {'en': 'SBLGNT only. No apparatus, ECM data or manuscript transcriptions.',
                 'es': 'Solo el SBLGNT. Sin aparato crítico, datos de la ECM ni transcripciones de manuscritos.'},
        'model': {'en': 'All manuscript evidence and the judgement of how settled the text is.',
                  'es': 'Toda la evidencia manuscrita y el juicio sobre la estabilidad del texto.'},
    },
    {
        'key': 'nt_ot', 'path': 'nt-ot', 'i18n': 'nt_ot_tool_title', 'tier': HYBRID, 'status': REVISED,
        'code': {'en': 'Looks up the MT and Rahlfs text of each passage the model names and shows that text. Does not check the alignment.',
                 'es': 'Busca el texto del TM y de Rahlfs de cada pasaje que nombra el modelo y muestra ese texto. No comprueba la alineación.'},
        'text': {'en': 'The New Testament passage, then the MT and LXX of the passages named in a first call.',
                 'es': 'El pasaje del Nuevo Testamento y luego el TM y la LXX de los pasajes nombrados en una primera llamada.'},
        'model': {'en': 'Which Old Testament texts are used, alignment and confidence. Greek revisions are from memory.',
                  'es': 'Qué textos del Antiguo Testamento se usan, alineación y confianza. Las revisiones griegas son de memoria.'},
    },
    {
        'key': 'stl', 'path': 'stl', 'i18n': 'tool_stl_title', 'tier': MODEL, 'status': REVISED,
        'code': {'en': 'Counts the allusions listed per work. Does not verify them.',
                 'es': 'Cuenta las alusiones de la lista por obra. No las verifica.'},
        'text': {'en': 'MT and LXX. No Second Temple texts.', 'es': 'TM y LXX. Ningún texto del Segundo Templo.'},
        'model': {'en': 'Every allusion and everything said about the Second Temple works, with confidence.',
                  'es': 'Cada alusión y todo lo dicho sobre las obras del Segundo Templo, con confianza.'},
    },
    {
        'key': 'lxx_ms_variants', 'path': 'lxx-witnesses', 'i18n': 'tool_lxx_ms_title', 'tier': MODEL, 'status': REVISED,
        'code': {'en': 'Works out which codices survive at the passage, overrides the model on this, and flags readings given for a lost codex.',
                 'es': 'Determina qué códices se conservan en el pasaje, corrige al modelo en esto y señala las lecturas atribuidas a un códice perdido.'},
        'text': {'en': "Rahlfs' edition only. No text of Vaticanus, Sinaiticus or Alexandrinus.",
                 'es': 'Solo la edición de Rahlfs. Ningún texto del Vaticano, el Sinaítico ni el Alejandrino.'},
        'model': {'en': 'Every reading of the three codices, from memory, and confidence.', 'es': 'Cada lectura de los tres códices, de memoria, y la confianza.'},
    },
]

CORPORA = [
    ('MT', 'ETCBC / BHSA', 'https://github.com/ETCBC/bhsa'),
    ('LXX', 'Rahlfs 1935 (eliranwong)', 'https://github.com/eliranwong/LXX-Rahlfs-1935'),
    ('DSS', 'ETCBC / DSS', 'https://github.com/ETCBC/dss'),
    ('SP', 'dt-ucph / sp', 'https://github.com/dt-ucph/sp'),
    ('GNT', 'SBLGNT via MorphGNT', 'https://github.com/morphgnt/sblgnt'),
    ('PESH', 'ETCBC / peshitta', 'https://github.com/ETCBC/peshitta'),
    ('TARG', 'Sefaria (Onkelos, Jonathan)', 'https://www.sefaria.org'),
    ('VUL', 'Clementine Vulgate (scrollmapper)', 'https://github.com/scrollmapper/bible_databases'),
]


def rows_for(lang: str) -> list:
    """The table in one language, with model and prompt read from the pipeline."""
    lang = 'es' if lang == 'es' else 'en'
    return [{
        'path': t['path'], 'i18n': t['i18n'], 'tier': t['tier'], 'status': t['status'],
        'code': t['code'][lang], 'text': t['text'][lang], 'model': t['model'][lang],
        'prompt': f"{t['key']} {PROMPT_VERSIONS[t['key']]}", 'model_id': TOOL_MODELS[t['key']],
    } for t in TOOLS]
