/* BibCrit — DSS Bridge Tool */

(function () {
  'use strict';

  var selBook    = document.getElementById('sel-book');
  var selChapter = document.getElementById('sel-chapter');
  var selVerse   = document.getElementById('sel-verse');
  var refInput   = document.getElementById('ref-input');
  var btnAnalyze = document.getElementById('btn-analyze');
  var emptyState = document.getElementById('empty-state');
  var loadState  = document.getElementById('loading-state');
  var loadStep   = document.getElementById('loading-step');
  var loadTimer  = document.getElementById('loading-timer');
  var heading    = document.getElementById('passage-heading');
  var results    = document.getElementById('dss-results');
  var msList     = document.getElementById('manuscript-list');
  var synthSec   = document.getElementById('synthesis-section');
  var synthBody  = document.getElementById('synthesis-body');
  var bibSec     = document.getElementById('bibcrit-assessment');
  var bibBody    = document.getElementById('bibcrit-body');
  var exportRow  = document.getElementById('export-row');
  var btnShare   = document.getElementById('btn-share');
  var toast      = document.getElementById('toast');

  if (!btnAnalyze) return;

  var _es           = null;
  var _timer        = null;
  var _currentRef   = '';
  var _finalHandled = false;
  var _lastData     = null;
  var _partialData    = {};
  var _sectionReceived = false;

  // ── DSS coverage: books and chapters with known DSS witnesses ─────────
  // Chapters listed are those with at least one attested DSS fragment.
  var _DSS_COVERAGE = {
    // Torah — substantial coverage across multiple 4Q/1Q manuscripts
    'Genesis':      [1,2,3,4,5,6,7,8,9,10,11,12,17,18,19,22,24,25,26,27,28,29,30,31,32,35,36,37,38,39,40,41,42,43,44,45,46,47,48,49,50],
    'Exodus':       [1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31,32,33,34,35,36,37,38,39,40],
    'Leviticus':    [1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27],
    'Numbers':      [1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31,32,33,34,35,36],
    'Deuteronomy':  [1,2,4,5,6,7,8,9,10,11,12,13,14,17,20,22,23,24,25,26,27,28,29,30,31,32,33,34],
    // Former Prophets — fragmentary
    'Joshua':       [2,3,4,5,6,7,8,10,17],
    'Judges':       [6,8,9,19,21],
    'Ruth':         [1,2,3,4],
    '1 Samuel':     [1,2,16,18,19,21,23,25],
    '2 Samuel':     [2,5,6,14,15,16,22,23],
    '1 Kings':      [7,8,12,22],
    '2 Kings':      [5,6,7,19,23],
    // Latter Prophets — 1QIsa-a is nearly complete for Isaiah
    'Isaiah':       (function(){var a=[];for(var i=1;i<=66;i++)a.push(i);return a;}()),
    'Jeremiah':     [7,8,9,10,12,15,17,19,22,25,26,27,28,29,30,31,32,33,43,44,46,47,48,49,50,51],
    'Ezekiel':      [1,4,5,7,10,11,13,16,23,24,41],
    // Minor Prophets (Nahal Hever scroll and Qumran fragments)
    'Hosea':        [1,2,3,4,5,6,7,8,9,10,11,12,13,14],
    'Joel':         [1,2,3],
    'Amos':         [1,2,3,4,5,6,7,8,9],
    'Jonah':        [1,2,3,4],
    'Micah':        [1,2,3,4,5,6,7],
    'Nahum':        [1,2,3],
    'Habakkuk':     [1,2,3],
    'Zephaniah':    [1,2,3],
    'Haggai':       [1,2],
    'Zechariah':    [1,2,3,4,5,6,7,8,9,10,11,12,13,14],
    'Malachi':      [1,2,3,4],
    // Writings
    'Psalms':       [1,2,5,6,7,8,9,11,12,13,14,15,16,17,18,19,22,23,24,25,26,27,28,29,30,31,32,33,35,37,38,39,40,41,45,49,51,52,53,54,56,57,59,62,63,66,67,68,69,71,77,78,81,86,88,89,91,92,93,94,95,96,97,98,99,100,101,102,103,104,105,106,107,109,112,113,114,116,118,119,120,121,122,123,124,125,126,127,128,129,130,131,132,133,134,135,138,139,141,143,144,145,146,147,148,149,150],
    'Proverbs':     [1,2,3,4,5,6,7,8,9,12,13,14,15],
    'Job':          [3,4,8,9,13,14,17,19,21,26,27,28,31,33,35,36,37,38,39,40,41,42],
    'Song of Songs':[1,2,3,4,5,6,7,8],
    'Lamentations': [1,2,3,4,5],
    'Ecclesiastes': [1,2,3,4,5,6,7,8,9,10,11,12],
    'Ezra':         [4,5,6],
    'Daniel':       [1,2,3,4,5,6,7,8,9,10,11,12],
    '1 Chronicles': [26,27,28,29],
    '2 Chronicles': [27,28,29,32,33,34,35],
  };

  // ── Standard verse counts per chapter (MT/Protestant versification) ────
  var _VERSE_COUNTS = {
    'Genesis':      [31,25,24,26,32,22,24,22,29,32,32,20,18,24,21,16,27,33,38,18,34,24,20,67,34,35,46,22,35,43,55,32,20,31,29,43,36,30,23,23,57,38,34,34,28,34,31,22,33,26],
    'Exodus':       [22,25,22,31,23,30,25,32,35,29,10,51,22,31,27,36,16,27,25,26,36,31,33,18,40,37,21,43,46,38,18,35,23,35,35,38,29,31,43,38],
    'Leviticus':    [17,16,17,35,19,30,38,36,24,20,47,8,59,57,33,34,16,30,24,33,3,17,17,10,22,21,28],
    'Numbers':      [54,34,51,49,31,27,89,26,23,36,35,16,33,45,41,50,13,32,22,29,35,41,30,25,18,65,23,31,40,16,54,42,56,29,34,13],
    'Deuteronomy':  [46,37,29,49,33,25,26,20,29,22,32,32,18,29,23,22,20,22,21,20,23,30,25,22,19,19,26,68,29,20,30,52,29,12],
    'Joshua':       [18,24,17,24,15,27,26,35,27,43,23,24,33,15,63,10,18,28,51,9,45,34,16,33],
    'Judges':       [36,23,31,24,31,40,25,35,57,18,40,15,25,20,20,31,13,31,30,48,25],
    'Ruth':         [22,23,18,22],
    '1 Samuel':     [28,36,21,22,12,21,17,22,27,27,15,25,23,52,35,23,58,30,24,42,15,23,29,22,44,25,12,25,11,31,13],
    '2 Samuel':     [27,32,39,12,25,23,29,18,13,19,27,31,39,33,37,23,29,33,43,26,22,51,39,25],
    '1 Kings':      [53,46,28,34,18,38,51,66,28,29,43,33,34,31,34,34,24,46,21,43,29,53],
    '2 Kings':      [18,25,27,44,27,33,20,29,37,36,21,21,25,29,38,20,41,37,37,21,26,20,37,20,30],
    'Isaiah':       [31,22,26,6,30,13,25,22,21,34,16,6,22,32,9,14,14,7,25,6,17,25,18,23,12,21,13,29,24,33,9,20,24,17,10,22,38,22,8,31,29,25,28,28,25,13,15,22,26,11,23,15,12,17,13,12,21,14,21,22,11,12,19,12,25,24],
    'Jeremiah':     [19,37,25,31,31,30,34,22,26,25,23,17,27,22,21,21,27,23,15,18,14,30,40,10,38,24,22,17,32,24,40,44,26,22,19,32,21,28,18,16,18,22,13,30,5,28,7,47,39,46,64,34],
    'Ezekiel':      [28,10,27,21,45,13,12,20,72,30,23,16,20,28,26,16,24,22,26,15,24,22,23,17,17,14,29,35,11,24,17,21,26,17,22,19,30,19,26,28,20,28,18,39,40,34,16,34],
    'Hosea':        [11,23,5,19,15,11,16,14,17,15,12,14,16,9],
    'Joel':         [20,32,21],
    'Amos':         [15,16,15,13,27,14,17,14,15],
    'Jonah':        [17,10,10,11],
    'Micah':        [16,13,12,13,15,16,20],
    'Nahum':        [15,13,19],
    'Habakkuk':     [17,20,19],
    'Zephaniah':    [18,15,20],
    'Haggai':       [15,23],
    'Zechariah':    [21,13,10,14,11,15,14,23,17,12,17,14,9,21],
    'Malachi':      [14,17,18,6],
    'Psalms':       [6,12,8,8,12,10,17,9,20,18,7,8,6,7,5,11,15,50,14,9,13,31,6,10,22,12,14,9,11,12,24,11,22,22,28,12,40,22,13,17,13,11,5,26,17,11,9,14,20,23,19,9,6,7,23,13,11,11,17,12,8,12,11,10,13,20,7,35,36,5,24,20,28,23,10,12,20,72,13,19,16,8,18,12,13,17,7,18,52,17,16,15,5,23,11,13,12,9,9,5,8,28,22,35,45,48,43,13,31,7,10,10,9,8,18,19,2,29,176,7,8,9,4,8,5,6,5,8,8,3,18,3,3,21,26,9,8,24,14,10,8,12,15,21,10,20,14,9,6],
    'Proverbs':     [33,22,35,27,23,35,27,36,18,32,31,28,25,35,33,33,28,24,29,30,31,29,35,34,28,28,27,28,27,33,31],
    'Job':          [22,17,16,21,17,21,11,16,22,16,16,13,17,19,14,14,19,34,19,15,22,18,20,23,20,18,21,14,21,20,25,31,31,30,31,24,26,20,25,25,22,23],
    'Song of Songs':[17,17,11,16,16,13,13,14],
    'Lamentations': [22,22,66,22,22],
    'Ecclesiastes': [18,26,22,16,20,12,29,17,18,20,10,14],
    'Ezra':         [11,70,13,24,17,22,28,36,15,44],
    'Daniel':       [21,49,30,37,31,28,28,27,27,21,45,13],
    '1 Chronicles': [54,55,24,43,26,81,40,40,44,14,47,40,14,17,29,43,27,17,19,8,30,19,32,31,31,32,34,21,30],
    '2 Chronicles': [17,18,17,22,14,42,22,18,31,19,23,16,22,15,19,14,19,34,11,37,20,12,21,27,28,23,9,27,36,27,21,33,25,33,27,23],
  };

  // ── Book/Chapter/Verse cascade (uses hardcoded DSS data, no corpus API) ─
  if (selBook) {
    Object.keys(_DSS_COVERAGE).forEach(function (b) {
      var opt = document.createElement('option');
      opt.value = b; opt.textContent = b;
      selBook.appendChild(opt);
    });
  }

  if (selBook) {
    selBook.addEventListener('change', function () {
      var book = this.value;
      _resetSelect(selChapter, 'Ch…');
      _resetSelect(selVerse, 'Vs…');
      // Clear the text input so the dropdown selection takes precedence
      if (refInput) refInput.value = '';
      if (!book) return;
      var chapters = _DSS_COVERAGE[book] || [];
      chapters.forEach(function (ch) {
        var opt = document.createElement('option');
        opt.value = ch; opt.textContent = ch;
        selChapter.appendChild(opt);
      });
      if (chapters.length) selChapter.disabled = false;
    });
  }

  if (selChapter) {
    selChapter.addEventListener('change', function () {
      var book = selBook ? selBook.value : '';
      var ch   = parseInt(this.value, 10);
      _resetSelect(selVerse, 'Vs…');
      // Clear the text input so the dropdown selection takes precedence
      if (refInput) refInput.value = '';
      if (!book || !ch) return;
      var counts = _VERSE_COUNTS[book] || [];
      var total  = counts[ch - 1] || 30;
      for (var v = 1; v <= total; v++) {
        var opt = document.createElement('option');
        opt.value = v; opt.textContent = v;
        selVerse.appendChild(opt);
      }
      selVerse.disabled = false;
    });
  }

  if (selVerse) {
    selVerse.addEventListener('change', function () {
      // Clear the text input so the dropdown selection takes precedence
      if (refInput) refInput.value = '';
    });
  }

  function _resetSelect(sel, placeholder) {
    if (!sel) return;
    sel.innerHTML = '<option value="">' + placeholder + '</option>';
    sel.disabled = true;
  }

  function _buildRefFromSelectors() {
    var book = selBook ? selBook.value : '';
    var ch   = selChapter ? selChapter.value : '';
    var vs   = selVerse ? selVerse.value : '';
    if (book && ch && vs) return book + ' ' + ch + ':' + vs;
    if (book && ch)       return book + ' ' + ch;
    return '';
  }

  // ── Featured passage links ──────────────────────────────────────────────
  document.querySelectorAll('.featured-ref[data-ref]').forEach(function (a) {
    a.addEventListener('click', function (e) {
      e.preventDefault();
      var ref = this.getAttribute('data-ref');
      if (ref && refInput) refInput.value = ref;
      analyze(ref);
    });
  });

  // ── Analyze button ──────────────────────────────────────────────────────
  btnAnalyze.addEventListener('click', function () {
    var ref = (refInput ? refInput.value.trim() : '') || _buildRefFromSelectors();
    if (!ref) { showToast(window.t('err_enter_passage', 'Please enter or select a passage.')); return; }
    analyze(ref);
  });

  if (refInput) {
    refInput.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') btnAnalyze.click();
    });
  }

  // ── Core analyze ────────────────────────────────────────────────────────
  // ── Skeleton helpers ─────────────────────────────────────────────────────
  function _skelRows(n, widths) {
    var html = '', pcts = widths || [100, 88, 72, 58, 45];
    for (var i = 0; i < n; i++) {
      html += '<div class="dss-skel-row" style="height:12px;width:' + (pcts[i] || 55) + '%"></div>';
    }
    return html;
  }

  function _skelCard() {
    return '<div class="dss-ms-card" style="max-width:900px;margin:0 auto 1rem;opacity:0.6">' +
      '<div style="padding:1rem 1.25rem">' +
        '<div class="dss-skel-row" style="height:16px;width:40%"></div>' +
        '<div style="margin-top:0.75rem">' + _skelRows(3, [95, 80, 65]) + '</div>' +
      '</div></div>';
  }

  function _renderSkeleton() {
    // Remove any old verse panel
    if (_versePanelEl && _versePanelEl.parentNode) {
      _versePanelEl.parentNode.removeChild(_versePanelEl);
      _versePanelEl = null;
    }
    // Verse-panel skeleton inserted before msList
    var vskel = document.createElement('div');
    vskel.className = 'bt-group-card dss-verse-panel';
    vskel.style.cssText = 'max-width:900px;margin:0 auto 1.25rem;padding:1rem 1.25rem;';
    vskel.innerHTML =
      '<div style="font-size:0.7rem;font-weight:700;letter-spacing:.07em;text-transform:uppercase;color:var(--muted);margin-bottom:.75rem">' +
        (window.t ? window.t('dss_verse_texts', 'Verse Texts') : 'Verse Texts') +
      '</div>' +
      '<div style="display:grid;grid-template-columns:1fr 1fr;gap:1rem">' +
        '<div>' + _skelRows(3, [90, 75, 60]) + '</div>' +
        '<div>' + _skelRows(3, [85, 68, 55]) + '</div>' +
      '</div>';
    if (msList && msList.parentNode) {
      msList.parentNode.insertBefore(vskel, msList);
    }
    _versePanelEl = vskel;

    // Manuscript card skeletons (3 cards)
    if (msList) {
      msList.innerHTML = _skelCard() + _skelCard() + _skelCard();
    }
    // Synthesis skeleton
    if (synthBody && synthSec) {
      synthBody.innerHTML = _skelRows(4, [100, 90, 78, 60]);
      show(synthSec);
    }
    // Assessment skeleton
    if (bibBody && bibSec) {
      bibBody.innerHTML = '<div class="bt-group-card" style="padding:1rem 1.25rem">' + _skelRows(3, [95, 82, 65]) + '</div>';
      show(bibSec);
    }
  }

  function _hideCompactSpinner() {
    if (loadState) { loadState.classList.remove('is-compact'); loadState.style.display = 'none'; }
    clearInterval(_timer);
  }

  function analyze(ref) {
    if (!ref) return;
    if (window.BibCrit_checkPassageLength && window.BibCrit_checkPassageLength(ref)) return;
    if (window.BibCrit_requireVerse && window.BibCrit_requireVerse(ref)) return;
    _currentRef = ref;

    if (_es) { _es.close(); _es = null; }
    clearInterval(_timer);
    _finalHandled    = false;
    _partialData     = {};
    _sectionReceived = false;

    // Show results + compact spinner + skeleton immediately
    hide(emptyState);
    if (exportRow) exportRow.style.display = 'none';
    if (results) results.style.display = '';
    if (loadState) {
      loadState.classList.add('is-compact');
      loadState.style.display = 'block';
    }
    if (heading) {
      heading.innerHTML = '<span class="ph-ref">' + _esc(ref) + '</span>';
      show(heading);
    }
    setLoadingStep(window.t ? window.t('step_loading', 'Analyzing…') : 'Analyzing…');

    var elapsed = 0;
    _timer = setInterval(function () {
      elapsed++;
      if (loadTimer) loadTimer.textContent = elapsed + 's';
    }, 1000);

    _renderSkeleton();

    history.replaceState(null, '', '/dss?ref=' + encodeURIComponent(ref));

    _es = new EventSource('/api/dss/stream?ref=' + encodeURIComponent(ref) + '&lang=' + (window.bibcritLang || 'en'));

    _es.addEventListener('message', function (e) {
      try {
        var msg = JSON.parse(e.data);
        if (msg.type === 'step') {
          setLoadingStep(msg.msg);
        } else if (msg.type === 'section') {
          _renderSection(msg.key, msg.data);
        } else if (msg.type === 'error') {
          _finalHandled = true;
          _hideCompactSpinner();
          setLoadingStep('❌ ' + msg.msg);
          _es.close();
        } else if (msg.type === 'done') {
          _finalHandled = true;
          _es.close();
          if (_sectionReceived) {
            _finalize(msg.data);
          } else {
            _hideCompactSpinner();
            renderDSS(msg.data);
          }
        }
      } catch (_) { /* ignore */ }
    });

    _es.onerror = function () {
      if (_finalHandled) return;
      _hideCompactSpinner();
      setLoadingStep('❌ ' + window.t('err_connection_step', 'Connection error. Please try again.'));
      if (_es) _es.close();
    };
  }

  // ── Progressive section rendering ─────────────────────────────────────────
  // Results + skeleton are already visible. Each handler replaces skeleton content.
  function _renderSection(key, data) {
    _partialData[key] = data;
    _sectionReceived  = true;

    // ── _corpus: verse texts come from the database — replace skeleton instantly
    if (key === '_corpus') {
      // _renderVersePanel expects the full data object; pass what we have so far
      _renderVersePanel({ _corpus: data });
      return;
    }

    // ── dss_manuscripts: replace skeleton cards with real manuscript cards ────
    if (key === 'dss_manuscripts' || key === 'witness_comparison') {
      var rawMs = (key === 'dss_manuscripts') ? data : ((data && data.dss_manuscripts) || data);
      var manuscripts = (rawMs || []).slice().sort(function (a, b) {
        var aE = (a.verse_present && a.alignment !== 'absent') ? 0 : 1;
        var bE = (b.verse_present && b.alignment !== 'absent') ? 0 : 1;
        if (aE !== bE) return aE - bE;
        // Corpus witnesses before model-supplied ones
        return ((a.source === 'model') ? 1 : 0) - ((b.source === 'model') ? 1 : 0);
      });
      if (msList) {
        msList.innerHTML = '';
        manuscripts.forEach(function (ms, idx) { msList.appendChild(_buildManuscriptCard(ms, idx)); });
      }
      staggerReveal(msList, 30);
    }

    // ── synthesis: replace skeleton rows with real synthesis text ────────────
    if (key === 'synthesis' || key === 'synthesis_plain' || key === 'transmission_history') {
      var synth = (key === 'transmission_history')
        ? (data && (data.synthesis_plain || data.synthesis)) || ''
        : (data || '');
      if (synth && synthBody) {
        synthBody.innerHTML =
          '<div class="bt-group-card"><p class="div-analysis">' + _safe(synth) + '</p></div>';
        show(synthSec);
        staggerReveal(synthSec, 0);
      }
    }

    // ── bibcrit_assessment: replace skeleton with real assessment ─────────────
    if (key === 'bibcrit_assessment' || key === 'assessment') {
      renderAssessment({ bibcrit_assessment: data, model_version: _partialData.model_version });
      if (bibSec) staggerReveal(bibSec, 0);
    }
  }

  function _finalize(data) {
    _lastData = data || _partialData;
    _hideCompactSpinner();
    renderDSS(_lastData);
  }

  // ── Render ───────────────────────────────────────────────────────────────
  function renderDSS(data) {
    _lastData = data;
    _hideCompactSpinner();

    show(heading);
    heading.innerHTML = '<span class="ph-ref">' + _esc(data.reference || _currentRef) + '</span>';

    // Verse panel (corpus texts)
    _renderVersePanel(data);

    // Manuscript cards — extant first, absent last
    if (msList) msList.innerHTML = '';
    var manuscripts = (data.dss_manuscripts || []).slice().sort(function (a, b) {
      var aExtant = (a.verse_present && a.alignment !== 'absent') ? 0 : 1;
      var bExtant = (b.verse_present && b.alignment !== 'absent') ? 0 : 1;
      if (aExtant !== bExtant) return aExtant - bExtant;
      // Corpus witnesses before model-supplied ones
      return ((a.source === 'model') ? 1 : 0) - ((b.source === 'model') ? 1 : 0);
    });

    manuscripts.forEach(function (ms, idx) {
      var card = _buildManuscriptCard(ms, idx);
      if (msList) msList.appendChild(card);
    });

    if (!manuscripts.length) {
      if (msList) msList.innerHTML =
        '<div class="bt-group-card" style="max-width:900px;margin:0 auto 1rem;text-align:center;padding:2rem 1.5rem">' +
          '<span class="material-symbols-outlined" style="font-size:2.5rem;color:var(--muted);display:block;margin-bottom:0.75rem">hide_source</span>' +
          '<p style="font-weight:600;margin:0 0 0.4rem;font-size:1rem">' + window.t('dss_no_scroll_title', 'No Dead Sea Scroll Attests This Passage') + '</p>' +
          '<p style="color:var(--muted);margin:0;font-size:0.875rem">' + window.t('dss_no_scroll_body', 'No Dead Sea Scrolls manuscript attests this passage. The passage may fall in a lacuna, or no scroll preserving this section has been identified.') + '</p>' +
        '</div>';
    }

    // SP witness card (Samaritan Pentateuch)
    if (data.sp_witness && data.sp_witness.present) {
      var spCard = _buildSPWitnessCard(data.sp_witness);
      if (msList) msList.appendChild(spCard);
    }

    // Peshitta witness card (Syriac OT)
    if (data.pesh_witness && data.pesh_witness.present) {
      var peshCard = _buildPeshWitnessCard(data.pesh_witness);
      if (msList) msList.appendChild(peshCard);
    }

    // Vulgate witness card (Latin)
    if (data.vul_witness && data.vul_witness.present) {
      var vulCard = _buildVulWitnessCard(data.vul_witness);
      if (msList) msList.appendChild(vulCard);
    }

    // Synthesis — allow basic HTML tags (<b>, <em>, <i>) from Claude
    var synth = data.synthesis_plain || data.synthesis || '';
    if (synth && synthSec && synthBody) {
      synthBody.innerHTML =
        '<div class="bt-group-card">' +
          '<p class="div-analysis">' + _safe(synth) + '</p>' +
          (data.synthesis && data.synthesis !== synth
            ? '<p class="div-meta" style="margin-top:8px;font-style:italic">' + _safe(data.synthesis) + '</p>'
            : '') +
          (data.textual_history_implication
            ? '<p style="margin-top:8px;font-size:0.875rem;color:var(--fg)">' + _safe(data.textual_history_implication) + '</p>'
            : '') +
        '</div>';
      show(synthSec);
    }

    // BibCrit assessment
    renderAssessment(data);

    show(results);
    if (exportRow) show(exportRow);

    // Inject Scholar Rating, Copy, Download into export-row (once only)
    if (window.ResultActions) {
      ResultActions.init({
        toolName: 'dss',
        getReference: function() { return _currentRef; },
        getResultData: function() { return _lastData || {}; },
      });
    }

    // Wire SBL/BibTeX (once only)
    if (exportRow && !exportRow._exportWired) {
      exportRow._exportWired = true;
      var _btnSbl    = document.getElementById('btn-sbl');
      var _btnBibtex = document.getElementById('btn-bibtex');

      if (_btnSbl) {
        _btnSbl.addEventListener('click', function() {
          fetch('/api/export/sbl?tool=dss&ref=' + encodeURIComponent(_currentRef))
            .then(function(r) { return r.json(); })
            .then(function(d) {
              var text = (d.footnotes || [d.footnote]).join('\n\n');
              navigator.clipboard.writeText(text).catch(function(){});
              showToast(window.t('toast_sbl_copied_short', 'SBL footnotes copied!'));
            }).catch(function(){});
        });
      }
      if (_btnBibtex) {
        _btnBibtex.addEventListener('click', function() {
          fetch('/api/export/bibtex?tool=dss&ref=' + encodeURIComponent(_currentRef))
            .then(function(r) { return r.json(); })
            .then(function(d) {
              navigator.clipboard.writeText(d.bibtex || '').catch(function(){});
              showToast(window.t('toast_bibtex_copied_short', 'BibTeX copied!'));
            }).catch(function(){});
        });
      }
    }

    staggerReveal(results, 90);
  }

  // ── Verse panel ──────────────────────────────────────────────────────────
  var _versePanelEl = null;

  function _renderVersePanel(data) {
    // Remove any previous panel
    if (_versePanelEl && _versePanelEl.parentNode) {
      _versePanelEl.parentNode.removeChild(_versePanelEl);
    }
    _versePanelEl = null;

    var corpus = data._corpus || {};
    var mt     = corpus.mt  || '';
    var lxx    = corpus.lxx || '';

    // Also pull DSS text from first extant manuscript, SP, and Peshitta
    var dssMs    = (data.dss_manuscripts || []).filter(function(m) {
      return m.verse_present && m.alignment !== 'absent' && m.dss_text;
    });
    var dssText  = dssMs.length ? dssMs[0].dss_text : '';
    var spText   = (data.sp_witness  && data.sp_witness.present  && data.sp_witness.sp_text)
                     ? data.sp_witness.sp_text : '';
    var peshText = (data.pesh_witness && data.pesh_witness.present && data.pesh_witness.pesh_text)
                     ? data.pesh_witness.pesh_text : '';

    if (!mt && !lxx && !dssText && !spText && !peshText) return;

    var panel = document.createElement('div');
    panel.className = 'bt-group-card dss-verse-panel';
    panel.style.cssText = 'max-width:900px;margin:0 auto 1.25rem;padding:1rem 1.25rem;';

    // Toggle header
    var hdr = document.createElement('div');
    hdr.style.cssText = 'display:flex;align-items:center;justify-content:space-between;cursor:pointer;user-select:none;';
    hdr.setAttribute('role', 'button');
    hdr.setAttribute('aria-expanded', 'true');
    var hdrLeft = document.createElement('span');
    hdrLeft.style.cssText = 'font-size:0.7rem;font-weight:700;letter-spacing:.07em;text-transform:uppercase;color:var(--muted)';
    hdrLeft.textContent = window.t ? window.t('dss_verse_texts', 'Verse Texts') : 'Verse Texts';
    var toggle = document.createElement('span');
    toggle.style.cssText = 'font-size:0.75rem;color:var(--muted)';
    toggle.textContent = '▲ Hide';
    hdr.appendChild(hdrLeft);
    hdr.appendChild(toggle);

    // Collapsible body — open by default
    var body = document.createElement('div');
    body.className = 'dss-ms-body';
    body.style.marginTop = '0.75rem';

    function rowHtml(label, text, dir) {
      var sz = dir === 'rtl' ? '1.3rem' : '1.15rem';
      return '<div style="margin-bottom:0.75rem">' +
        '<span style="font-size:0.7rem;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--muted);display:block;margin-bottom:0.2rem">' +
          _esc(label) +
        '</span>' +
        '<div style="direction:' + (dir || 'ltr') + ';text-align:' + (dir === 'rtl' ? 'right' : 'left') + ';' +
             'font-family:serif;font-size:' + sz + ';line-height:1.7;word-break:break-word">' +
          _esc(text) +
        '</div>' +
      '</div>';
    }

    var inner = '';
    if (mt)       inner += rowHtml('Hebrew (MT)',  mt,      'rtl');
    if (lxx)      inner += rowHtml('Greek (LXX)',  lxx,     'ltr');
    dssMs.forEach(function(m) {
      inner += rowHtml('DSS (' + (m.siglum || '') + ')', m.dss_text, 'rtl');
    });
    if (spText)   inner += rowHtml('Samaritan Pentateuch (SP)', spText, 'rtl');
    if (peshText) inner += rowHtml('Peshitta (Syriac)', peshText, 'rtl');
    body.innerHTML = inner;

    hdr.addEventListener('click', function() {
      var nowOpen = !body.classList.contains('collapsed');
      body.classList.toggle('collapsed', nowOpen);
      hdr.setAttribute('aria-expanded', nowOpen ? 'false' : 'true');
      toggle.textContent = nowOpen ? '▼ Show' : '▲ Hide';
    });

    panel.appendChild(hdr);
    panel.appendChild(body);

    // Insert before manuscript list
    if (msList && msList.parentNode) {
      msList.parentNode.insertBefore(panel, msList);
    } else if (results) {
      results.insertBefore(panel, results.firstChild);
    }
    _versePanelEl = panel;
  }

  function _buildManuscriptCard(ms, idx) {
    var card = document.createElement('div');
    card.className = 'dss-ms-card';
    card.style.maxWidth = '900px';
    card.style.margin = '0 auto 1rem';

    var alignment = ms.alignment || 'absent';
    var present   = ms.verse_present;
    var conf      = ms.alignment_confidence || 0;
    var pct       = Math.round(conf * 100);
    var confCls   = conf >= 0.75 ? 'badge-high' : conf >= 0.45 ? 'badge-medium' : 'badge-low';

    var header = document.createElement('div');
    header.className = 'dss-ms-header';
    header.setAttribute('role', 'button');
    header.setAttribute('aria-expanded', idx === 0 ? 'true' : 'false');
    header.innerHTML =
      '<span class="dss-ms-siglum">' + _esc(ms.siglum || '') + '</span>' +
      '<span class="dss-ms-fullname">' + _esc(ms.full_name || '') + '</span>' +
      (ms.source === 'model'
        ? '<span class="dss-ms-source-badge" title="' + _esc(window.t('dss_model_supplied_tip', 'Supplied from the model’s training, not the project corpus. Not a corpus witness — verify against the critical editions before use.')) + '" style="margin-left:6px;padding:1px 7px;border:1px solid #c47f17;border-radius:10px;background:#fdf3e3;color:#8a5a00;font-size:0.72rem;font-weight:600;white-space:nowrap;vertical-align:middle">' + _esc(window.t('dss_model_supplied_badge', 'model-supplied · verify')) + '</span>'
        : '') +
      _alignmentBadge(alignment) +
      (present && conf ? '<span class="conf-badge ' + confCls + '" style="margin-left:4px">' + pct + '%</span>' : '') +
      '<span class="dss-ms-toggle">' + (idx === 0 ? '▲' : '▼') + '</span>';

    var body = document.createElement('div');
    body.className = 'dss-ms-body' + (idx === 0 ? '' : ' collapsed');

    if (!present || alignment === 'absent') {
      body.innerHTML = '<p class="dss-absent-note">' + window.t('dss_absent_note', 'This passage is not extant in {siglum}.').replace('{siglum}', _esc(ms.siglum || 'this manuscript')) + '</p>';
    } else {
      var inner = '';
      if (ms.source === 'model') {
        inner += '<p class="dss-model-note" style="margin:0 0 0.6rem;padding:8px 10px;border-left:3px solid #c47f17;background:#fdf3e3;color:#6b4a00;font-size:0.8rem;border-radius:4px">' +
          _esc(window.t('dss_model_supplied_note', 'This reading is supplied from the language model’s training, not from the project corpus, and is not a corpus witness. Treat it as a hypothesis to verify against the critical editions before use.')) + '</p>';
      }
      if (ms.dss_text) {
        inner += '<div class="dss-ms-text">' + _esc(ms.dss_text) + '</div>';
      }

      var divs = ms.divergences || [];
      if (divs.length) {
        var hasSP = divs.some(function (d) { return d.sp_reading != null; });
        inner +=
          '<table class="dss-div-table"><thead><tr>' +
          '<th>#</th><th>MT</th><th>LXX</th><th>DSS</th>' +
          (hasSP ? '<th style="color:var(--sp-color,#2c7c5f)">SP</th>' : '') +
          '<th>Type</th><th>Implication</th>' +
          '</tr></thead><tbody>';
        divs.forEach(function (d) {
          inner += '<tr>' +
            '<td>' + _esc(String(d.word_position || '')) + '</td>' +
            '<td>' + _esc(d.mt_reading  || '—') + '</td>' +
            '<td>' + _esc(d.lxx_reading || '—') + '</td>' +
            '<td><strong>' + _esc(d.dss_reading || '—') + '</strong></td>' +
            (hasSP ? '<td><span style="color:var(--sp-color,#2c7c5f)">' + _esc(d.sp_reading || '—') + '</span></td>' : '') +
            '<td><span class="theo-type-badge">' + _esc(d.classification || '') + '</span></td>' +
            '<td>' + _esc(d.textual_implication || '') + '</td>' +
            '</tr>';
        });
        inner += '</tbody></table>';
      }

      if (ms.overall_note) {
        inner += '<p class="dss-overall-note">' + _esc(ms.overall_note) + '</p>';
      }

      body.innerHTML = inner;
    }

    header.addEventListener('click', function () {
      var isOpen = !body.classList.contains('collapsed');
      body.classList.toggle('collapsed', isOpen);
      header.setAttribute('aria-expanded', isOpen ? 'false' : 'true');
      var toggle = header.querySelector('.dss-ms-toggle');
      if (toggle) toggle.textContent = isOpen ? '▼' : '▲';
    });

    card.appendChild(header);
    card.appendChild(body);
    return card;
  }

  function _buildSPWitnessCard(sp) {
    var card = document.createElement('div');
    card.className = 'dss-ms-card';
    card.style.maxWidth = '900px';
    card.style.margin = '0 auto 1rem';
    card.style.borderLeft = '3px solid var(--sp-color, #2c7c5f)';

    var conf    = sp.alignment_confidence || 0;
    var pct     = Math.round(conf * 100);
    var confCls = conf >= 0.75 ? 'badge-high' : conf >= 0.45 ? 'badge-medium' : 'badge-low';

    var header = document.createElement('div');
    header.className = 'dss-ms-header';
    header.setAttribute('role', 'button');
    header.setAttribute('aria-expanded', 'true');
    header.innerHTML =
      '<span class="dss-ms-siglum" style="color:var(--sp-color,#2c7c5f)">SP</span>' +
      '<span class="dss-ms-fullname">Samaritan Pentateuch (Chester Beatty 751)</span>' +
      _alignmentBadge(sp.alignment || 'independent') +
      (conf ? '<span class="conf-badge ' + confCls + '" style="margin-left:4px">' + pct + '%</span>' : '') +
      '<span class="dss-ms-toggle">▲</span>';

    var body = document.createElement('div');
    body.className = 'dss-ms-body';

    var inner = '';
    if (sp.sp_text) {
      inner += '<div class="dss-ms-text" style="direction:rtl;text-align:right;font-family:serif;font-size:1.1rem">' + _esc(sp.sp_text) + '</div>';
    }

    var divs = sp.divergences || [];
    if (divs.length) {
      inner +=
        '<table class="dss-div-table"><thead><tr>' +
        '<th>#</th><th>MT</th><th style="color:var(--sp-color,#2c7c5f)">SP</th>' +
        '<th>Type</th><th>Implication</th>' +
        '</tr></thead><tbody>';
      divs.forEach(function (d) {
        inner += '<tr>' +
          '<td>' + _esc(String(d.word_position || '')) + '</td>' +
          '<td>' + _esc(d.mt_reading  || '—') + '</td>' +
          '<td><strong style="color:var(--sp-color,#2c7c5f)">' + _esc(d.sp_reading || '—') + '</strong></td>' +
          '<td><span class="theo-type-badge">' + _esc(d.classification || '') + '</span></td>' +
          '<td>' + _esc(d.textual_implication || '') + '</td>' +
          '</tr>';
      });
      inner += '</tbody></table>';
    }

    if (!divs.length && sp.present) {
      inner += '<p class="dss-overall-note" style="opacity:0.7;font-style:italic">No individual divergences identified for this passage.</p>';
    }

    if (sp.overall_note) {
      inner += '<p class="dss-overall-note">' + _safe(sp.overall_note) + '</p>';
    }

    body.innerHTML = inner;

    header.addEventListener('click', function () {
      var isOpen = !body.classList.contains('collapsed');
      body.classList.toggle('collapsed', isOpen);
      header.setAttribute('aria-expanded', isOpen ? 'false' : 'true');
      var toggle = header.querySelector('.dss-ms-toggle');
      if (toggle) toggle.textContent = isOpen ? '▼' : '▲';
    });

    card.appendChild(header);
    card.appendChild(body);
    return card;
  }

  function _buildPeshWitnessCard(pesh) {
    var card = document.createElement('div');
    card.className = 'dss-ms-card';
    card.style.maxWidth  = '900px';
    card.style.margin    = '0 auto 1rem';
    card.style.borderLeft = '3px solid var(--pesh-color, #7B5EA7)';

    var conf    = pesh.alignment_confidence || 0;
    var pct     = Math.round(conf * 100);
    var confCls = conf >= 0.75 ? 'badge-high' : conf >= 0.45 ? 'badge-medium' : 'badge-low';

    var header = document.createElement('div');
    header.className = 'dss-ms-header';
    header.setAttribute('role', 'button');
    header.setAttribute('aria-expanded', 'true');
    header.innerHTML =
      '<span class="dss-ms-siglum" style="color:var(--pesh-color,#7B5EA7)">PESH</span>' +
      '<span class="dss-ms-fullname">Peshitta (Syriac Old Testament)</span>' +
      _alignmentBadge(pesh.alignment || 'independent') +
      (conf ? '<span class="conf-badge ' + confCls + '" style="margin-left:4px">' + pct + '%</span>' : '') +
      '<span class="dss-ms-toggle">▲</span>';

    var body = document.createElement('div');
    body.className = 'dss-ms-body';

    var inner = '';
    if (pesh.pesh_text) {
      inner += '<div class="dss-ms-text" style="direction:rtl;text-align:right;font-family:serif;font-size:1.1rem">' + _esc(pesh.pesh_text) + '</div>';
    }

    var divs = pesh.divergences || [];
    if (divs.length) {
      var hasLxx = divs.some(function(d) { return d.lxx_reading != null; });
      inner +=
        '<table class="dss-div-table"><thead><tr>' +
        '<th>#</th><th>MT</th>' +
        (hasLxx ? '<th>LXX</th>' : '') +
        '<th style="color:var(--pesh-color,#7B5EA7)">PESH</th>' +
        '<th>Type</th><th>Implication</th>' +
        '</tr></thead><tbody>';
      divs.forEach(function(d) {
        inner += '<tr>' +
          '<td>' + _esc(String(d.word_position || '')) + '</td>' +
          '<td>' + _esc(d.mt_reading   || '—') + '</td>' +
          (hasLxx ? '<td>' + _esc(d.lxx_reading || '—') + '</td>' : '') +
          '<td><strong style="color:var(--pesh-color,#7B5EA7)">' + _esc(d.pesh_reading || '—') + '</strong></td>' +
          '<td><span class="theo-type-badge">' + _esc(d.classification || '') + '</span></td>' +
          '<td>' + _esc(d.textual_implication || '') + '</td>' +
          '</tr>';
      });
      inner += '</tbody></table>';
    }

    if (!divs.length && pesh.present) {
      inner += '<p class="dss-overall-note" style="opacity:0.7;font-style:italic">No individual divergences identified for this passage.</p>';
    }

    if (pesh.overall_note) {
      inner += '<p class="dss-overall-note">' + _safe(pesh.overall_note) + '</p>';
    }

    body.innerHTML = inner;

    header.addEventListener('click', function() {
      var isOpen = !body.classList.contains('collapsed');
      body.classList.toggle('collapsed', isOpen);
      header.setAttribute('aria-expanded', isOpen ? 'false' : 'true');
      var toggle = header.querySelector('.dss-ms-toggle');
      if (toggle) toggle.textContent = isOpen ? '▼' : '▲';
    });

    card.appendChild(header);
    card.appendChild(body);
    return card;
  }

  function _buildVulWitnessCard(vul) {
    var VUL_COLOR = '#8B7355';  // parchment brown
    var card = document.createElement('div');
    card.className = 'dss-ms-card';
    card.style.maxWidth   = '900px';
    card.style.margin     = '0 auto 1rem';
    card.style.borderLeft = '3px solid ' + VUL_COLOR;

    var conf    = vul.alignment_confidence || 0;
    var pct     = Math.round(conf * 100);
    var confCls = conf >= 0.75 ? 'badge-high' : conf >= 0.45 ? 'badge-medium' : 'badge-low';

    var header = document.createElement('div');
    header.className = 'dss-ms-header';
    header.setAttribute('role', 'button');
    header.setAttribute('aria-expanded', 'true');
    header.innerHTML =
      '<span class="dss-ms-siglum" style="color:' + VUL_COLOR + '">VUL</span>' +
      '<span class="dss-ms-fullname">Vulgate (Latin Clementine)</span>' +
      _alignmentBadge(vul.alignment || 'independent') +
      (conf ? '<span class="conf-badge ' + confCls + '" style="margin-left:4px">' + pct + '%</span>' : '') +
      '<span class="dss-ms-toggle">▲</span>';

    var body = document.createElement('div');
    body.className = 'dss-ms-body';

    var inner = '';
    if (vul.vul_text) {
      inner += '<div class="dss-ms-text" style="font-family:serif;font-size:1.05rem;font-style:italic">' + _esc(vul.vul_text) + '</div>';
    }

    var readings = vul.key_readings || [];
    if (readings.length) {
      inner +=
        '<table class="dss-div-table"><thead><tr>' +
        '<th>#</th><th>MT</th>' +
        '<th style="color:' + VUL_COLOR + '">VUL</th>' +
        '<th>Type</th><th>Note</th>' +
        '</tr></thead><tbody>';
      readings.forEach(function(r) {
        inner += '<tr>' +
          '<td>' + _esc(String(r.word_position || '')) + '</td>' +
          '<td>' + _esc(r.mt_reading || '—') + '</td>' +
          '<td><strong style="color:' + VUL_COLOR + ';font-style:italic">' + _esc(r.vul_reading || '—') + '</strong></td>' +
          '<td><span class="theo-type-badge">' + _esc(r.classification || '') + '</span></td>' +
          '<td>' + _esc(r.note || r.textual_implication || '') + '</td>' +
          '</tr>';
      });
      inner += '</tbody></table>';
    }

    if (!readings.length && vul.present) {
      inner += '<p class="dss-overall-note" style="opacity:0.7;font-style:italic">No individual key readings identified for this passage.</p>';
    }

    if (vul.overall_note) {
      inner += '<p class="dss-overall-note">' + _safe(vul.overall_note) + '</p>';
    }

    body.innerHTML = inner;

    header.addEventListener('click', function() {
      var isOpen = !body.classList.contains('collapsed');
      body.classList.toggle('collapsed', isOpen);
      header.setAttribute('aria-expanded', isOpen ? 'false' : 'true');
      var toggle = header.querySelector('.dss-ms-toggle');
      if (toggle) toggle.textContent = isOpen ? '▼' : '▲';
    });

    card.appendChild(header);
    card.appendChild(body);
    return card;
  }

  function _alignmentBadge(alignment) {
    var labels = {
      sides_with_mt:   window.t('dss_align_mt',          'Sides with MT'),
      sides_with_lxx:  window.t('dss_align_lxx',         'Sides with LXX'),
      sides_with_sp:   window.t('dss_align_sp',          'Sides with SP'),
      sides_with_pesh: window.t('dss_align_pesh',        'Sides with PESH'),
      sides_with_vul:  window.t('dss_align_vul',         'Sides with VUL'),
      independent:     window.t('dss_align_independent',  'Independent'),
      absent:          window.t('dss_align_absent',       'Not extant'),
    };
    var classes = {
      sides_with_mt:   'dss-align-mt',
      sides_with_lxx:  'dss-align-lxx',
      sides_with_sp:   'dss-align-sp',
      sides_with_pesh: 'dss-align-pesh',
      sides_with_vul:  'dss-align-vul',
      independent:     'dss-align-ind',
      absent:          'dss-align-abs',
    };
    var label = labels[alignment] || alignment;
    var cls   = classes[alignment] || 'dss-align-abs';
    return '<span class="dss-align-badge ' + cls + '">' + _esc(label) + '</span>';
  }

  function renderAssessment(data) {
    var ass = data.bibcrit_assessment || {};

    // Normalise: Claude sometimes returns different field names across versions.
    // 'plain' might come as 'assessment', 'summary', or 'composition_layer' etc.
    var title   = ass.title   || ass.heading       || '';
    var plain   = ass.plain   || ass.assessment    || ass.summary || '';
    var reason  = ass.reasoning || ass.analysis    || '';
    var conf    = ass.confidence || 0;

    // Fall back to top-level synthesis if assessment is entirely absent
    if (!title && !plain) {
      plain = data.overall_plain || data.overall_assessment || '';
    }
    if (!plain) return;

    var pct     = Math.round(conf * 100);
    var confCls = conf >= 0.75 ? 'badge-high' : conf >= 0.45 ? 'badge-medium' : 'badge-low';

    if (bibBody) {
      bibBody.innerHTML =
        '<div class="bt-group-card">' +
          (title ? '<h3 style="margin:0 0 12px;font-size:16px">' + _esc(title) + '</h3>' : '') +
          '<p class="div-analysis">' + _esc(plain) + '</p>' +
          (reason ? '<p class="div-meta" style="font-style:italic;margin-top:8px">' + _esc(reason) + '</p>' : '') +
          (pct ? '<p style="margin-top:10px"><span class="conf-badge ' + confCls + '">' + window.t('dss_confidence_label', 'Confidence:') + ' ' + pct + '%</span></p>' : '') +
          '<p class="analysis-model-attr">Performed by ' + _esc(_friendlyModel(data.model_version)) + (_formatCached(data.cached_at) ? ' · ' + _esc(_formatCached(data.cached_at)) : '') + '</p>' +
        '</div>';
    }
    if (bibSec) show(bibSec);
  }

  // ── Share button ─────────────────────────────────────────────────────────
  if (btnShare) {
    btnShare.addEventListener('click', function () {
      var shareToggle = document.getElementById('share-toggle');
      if (shareToggle) shareToggle.click();
    });
  }

  // ── Helpers ──────────────────────────────────────────────────────────────
  function setLoadingStep(msg) { if (loadStep) loadStep.textContent = msg; }
  function show(el) { if (el) el.style.display = ''; }
  function hide(el) { if (el) el.style.display = 'none'; }

  function showToast(msg) {
    if (!toast) return;
    toast.textContent = msg;
    show(toast);
    setTimeout(function () { hide(toast); }, 2500);
  }

  function _esc(s) {
    // Guard: only stringify scalars; objects/arrays become '' to prevent "[object Object]"
    if (s !== null && s !== undefined && typeof s === 'object') return '';
    return String(s || '')
      .replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  // Like _esc but also renders markdown **bold** / *italic* and safe HTML tags.
  // Processing order:
  //   1. Replace markdown with sentinels (before escaping corrupts the asterisks)
  //   2. HTML-escape everything else
  //   3. Restore sentinels as real HTML tags
  //   4. Restore any literal <b>/<em>/<i> tags Claude may have emitted
  var _MD_BOLD_RE   = /\*\*([^*\n]+?)\*\*/g;
  var _MD_ITALIC_RE = /(?<!\*)\*([^*\n]+?)\*(?!\*)/g;
  var _S1 = '\x02STRONG\x03'; var _S1C = '\x02/STRONG\x03';
  var _S2 = '\x02EM\x03';     var _S2C = '\x02/EM\x03';

  function _safe(s) {
    if (typeof s !== 'string') return '';
    // 1. Convert markdown to sentinels
    s = s.replace(_MD_BOLD_RE,   _S1 + '$1' + _S1C);
    s = s.replace(_MD_ITALIC_RE, _S2 + '$1' + _S2C);
    // 2. Escape HTML
    s = _esc(s);
    // 3. Restore sentinels
    s = s.replace(/\x02STRONG\x03/g, '<strong>').replace(/\x02\/STRONG\x03/g, '</strong>');
    s = s.replace(/\x02EM\x03/g,     '<em>').replace(/\x02\/EM\x03/g,         '</em>');
    // 4. Restore explicit tags Claude may have emitted
    s = s
      .replace(/&lt;b&gt;/g, '<b>').replace(/&lt;\/b&gt;/g, '</b>')
      .replace(/&lt;strong&gt;/g, '<strong>').replace(/&lt;\/strong&gt;/g, '</strong>')
      .replace(/&lt;em&gt;/g, '<em>').replace(/&lt;\/em&gt;/g, '</em>')
      .replace(/&lt;i&gt;/g, '<i>').replace(/&lt;\/i&gt;/g, '</i>');
    return s;
  }

  function _friendlyModel(modelId) {
    if (!modelId) return 'Claude';
    if (modelId.indexOf('opus')   !== -1) return 'Claude Opus';
    if (modelId.indexOf('sonnet') !== -1) return 'Claude Sonnet';
    if (modelId.indexOf('haiku')  !== -1) return 'Claude Haiku';
    return 'Claude';
  }

  function _formatCached(isoStr) {
    if (!isoStr) return '';
    try {
      var d = new Date(isoStr);
      return d.toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric' });
    } catch (e) { return ''; }
  }

  // ── Public API ───────────────────────────────────────────────────────────
  window.dss = { analyze: analyze };

})();
