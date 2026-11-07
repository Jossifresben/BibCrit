/**
 * source.js — BibCrit Pentateuchal Source and Redaction Analysis
 *
 * Responsibilities:
 *   - Corpus browser: cascading book/chapter/verse selects (MT tradition)
 *   - Fetch and render the analysis from /api/source/stream
 *   - Render model-neutral observations, three parallel readings
 *     (documentary, supplementary, compositional), points of disagreement
 *   - BibCrit hypothesis card
 */

(function () {
  'use strict';

  var LANG = window.BIBCRIT_LANG || document.documentElement.lang || 'en';

  var SOURCE_COLORS = {
    'J': { bg: '#fef9c3', border: '#ca8a04', text: '#92400e', badge: '#d97706' },
    'E': { bg: '#dcfce7', border: '#16a34a', text: '#14532d', badge: '#16a34a' },
    'D': { bg: '#dbeafe', border: '#2563eb', text: '#1e40af', badge: '#2563eb' },
    'P': { bg: '#f3e8ff', border: '#7c3aed', text: '#4c1d95', badge: '#7c3aed' },
    'H': { bg: '#fce7f3', border: '#db2777', text: '#831843', badge: '#db2777' },
    'non-P':  { bg: '#ffedd5', border: '#ea580c', text: '#7c2d12', badge: '#ea580c' },
    'post-P': { bg: '#e0f2fe', border: '#0284c7', text: '#0c4a6e', badge: '#0284c7' },
    'R': { bg: '#f1f5f9', border: '#64748b', text: '#334155', badge: '#64748b' },
  };

  var selBook      = document.getElementById('sel-book');
  var selChapter   = document.getElementById('sel-chapter');
  var selVerse     = document.getElementById('sel-verse');
  var refInput     = document.getElementById('ref-input');
  var btnAnalyze   = document.getElementById('btn-analyze');
  var emptyState   = document.getElementById('empty-state');
  var loadingState = document.getElementById('loading-state');
  var resultsArea  = document.getElementById('results-area');
  var passageHdr   = document.getElementById('passage-heading');

  if (!selBook || !btnAnalyze) return;

  var _finalHandled   = false;
  var _partialData    = {};
  var _sectionReceived = false;
  var _currentRef     = '';
  var _timer          = null;

  // ── Skeleton helpers ──────────────────────────────────────────────────────
  function _skelRows(n, widths) {
    var html = '', pcts = widths || [100, 88, 72, 58, 45];
    for (var i = 0; i < n; i++)
      html += '<div class="dss-skel-row" style="height:12px;width:' + (pcts[i] || 55) + '%"></div>';
    return html;
  }
  function _hideCompactSpinner() {
    if (loadingState) { loadingState.classList.remove('is-compact'); loadingState.style.display = 'none'; }
    clearInterval(_timer);
  }
  function _renderSkeleton() {
    var ra = document.getElementById('results-area');
    if (!ra) return;
    ra.style.display = '';
    ra.innerHTML =
      '<div style="padding:1.5rem 1rem">' +
      '<div class="dss-skel-row" style="height:18px;width:55%;margin-bottom:1.5rem"></div>' +
      _skelRows(4, [100, 90, 78, 65]) +
      '<div class="dss-skel-row" style="height:14px;width:35%;margin-top:1.5rem;margin-bottom:.75rem"></div>' +
      _skelRows(3, [95, 82, 68]) +
      '</div>';
  }

  fetchBooks();

  document.querySelectorAll('.featured-ref').forEach(function (el) {
    el.addEventListener('click', function (e) {
      e.preventDefault();
      refInput.value = el.dataset.ref;
      analyze(el.dataset.ref);
    });
  });

  btnAnalyze.addEventListener('click', function () { analyze(refInput.value.trim()); });
  refInput.addEventListener('keydown', function (e) {
    if (e.key === 'Enter') analyze(refInput.value.trim());
  });

  // ── Corpus browser ────────────────────────────────────────────────────────
  function fetchBooks() {
    fetch('/api/books?tradition=MT')
      .then(function (r) { return r.json(); })
      .then(function (d) {
        (d.books || []).forEach(function (b) {
          var o = document.createElement('option');
          o.value = b; o.textContent = b;
          selBook.appendChild(o);
        });
      }).catch(function () {});
  }

  selBook.addEventListener('change', function () {
    selChapter.innerHTML = '<option value="">' + escHtml(_t('passage_ch', 'Ch\u2026')) + '</option>';
    selChapter.disabled = true;
    selVerse.innerHTML = '<option value="">' + escHtml(_t('passage_vs', 'Vs\u2026')) + '</option>';
    selVerse.disabled = true;
    if (!selBook.value) return;
    fetch('/api/chapters?tradition=MT&book=' + encodeURIComponent(selBook.value))
      .then(function (r) { return r.json(); })
      .then(function (d) {
        (d.chapters || []).forEach(function (c) {
          var o = document.createElement('option');
          o.value = c; o.textContent = c;
          selChapter.appendChild(o);
        });
        selChapter.disabled = false;
      }).catch(function () {});
  });

  selChapter.addEventListener('change', function () {
    selVerse.innerHTML = '<option value="">' + escHtml(_t('passage_vs', 'Vs\u2026')) + '</option>';
    selVerse.disabled = true;
    if (!selBook.value || !selChapter.value) return;
    refInput.value = selBook.value + ' ' + selChapter.value;
    fetch('/api/verses?tradition=MT&book=' + encodeURIComponent(selBook.value) +
          '&chapter=' + encodeURIComponent(selChapter.value))
      .then(function (r) { return r.json(); })
      .then(function (d) {
        (d.verses || []).forEach(function (v) {
          var o = document.createElement('option');
          o.value = v; o.textContent = v;
          selVerse.appendChild(o);
        });
        selVerse.disabled = false;
      }).catch(function () {});
  });

  selVerse.addEventListener('change', function () {
    if (selBook.value && selChapter.value && selVerse.value) {
      refInput.value = selBook.value + ' ' + selChapter.value + ':' + selVerse.value;
    }
  });

  // ── SSE analysis ──────────────────────────────────────────────────────────
  function analyze(ref) {
    if (!ref) return;
    if (window.BibCrit_checkPassageLength && window.BibCrit_checkPassageLength(ref)) return;
    if (window.BibCrit_requireVerse && window.BibCrit_requireVerse(ref)) return;
    _currentRef      = ref;
    _finalHandled    = false;
    _partialData     = {};
    _sectionReceived = false;
    clearInterval(_timer);
    hide(emptyState);
    if (loadingState) {
      loadingState.classList.add('is-compact');
      loadingState.style.display = 'block';
    }
    if (passageHdr) {
      passageHdr.innerHTML = '<span class="ph-ref">' + escHtml(ref) + '</span>';
      show(passageHdr);
    }
    document.getElementById('loading-step').textContent = '\u2026';
    document.getElementById('loading-timer').textContent = '';

    var startTime = Date.now();
    var timerInterval = setInterval(function () {
      var sec = Math.floor((Date.now() - startTime) / 1000);
      document.getElementById('loading-timer').textContent =
        sec > 5 ? _t('source_elapsed', '{n}s elapsed').replace('{n}', sec) : '';
    }, 1000);
    _timer = timerInterval;
    _renderSkeleton();

    var url = '/api/source/stream?ref=' + encodeURIComponent(ref) + '&lang=' + LANG;
    var es = new EventSource(url);

    es.onmessage = function (e) {
      var msg = JSON.parse(e.data);
      if (msg.type === 'step') {
        document.getElementById('loading-step').textContent = msg.msg;
      } else if (msg.type === 'section') {
        _renderSection(msg.key, msg.data);
      } else if (msg.type === 'error') {
        _finalHandled = true;
        _hideCompactSpinner(); es.close();
        showToast(msg.msg); show(emptyState);
      } else if (msg.type === 'done') {
        _finalHandled = true;
        _hideCompactSpinner(); es.close();
        if (_sectionReceived) {
          _finalize(msg.data, ref);
        } else {
          renderResults(msg.data, ref, true);
        }
      }
    };

    es.onerror = function () {
      if (_finalHandled) return;
      _hideCompactSpinner(); es.close();
      showToast(_t('source_connection_error', 'Connection error. Please try again.'));
      show(emptyState);
    };
  }

  // ── Progressive section rendering ─────────────────────────────────────────
  // Every top-level key of the analysis arrives as its own section; re-render
  // the accumulated result so each part appears as soon as it is complete.
  function _renderSection(key, data) {
    _partialData[key] = data;
    _sectionReceived  = true;
    renderResults(_partialData, _currentRef, false);
  }

  function _finalize(data, ref) {
    _hideCompactSpinner();
    renderResults(data || _partialData, ref || _currentRef, true);
  }

  // ── Render ────────────────────────────────────────────────────────────────
  var MODEL_ORDER = ['documentary', 'supplementary', 'compositional'];
  var MODEL_FALLBACK = {
    documentary:   'Documentary / neo-documentarian',
    supplementary: 'Supplementary',
    compositional: 'Compositional (P / non-P)',
  };
  var STATUS_FALLBACK = {
    standard: 'Usual assignment',
    debated:  'Debated within this model',
    uncertain: 'Uncertain',
  };
  var FEATURE_FALLBACK = {
    divine_name:           'Divine name',
    doublet:               'Doublet',
    narrative_tension:     'Narrative tension',
    resumptive_repetition: 'Resumptive repetition',
    vocabulary_style:      'Vocabulary and style',
    chronology:            'Chronology',
    other:                 'Other',
  };

  function _t(key, fb) { return window.t ? window.t(key, fb) : fb; }

  function _card(titleKey, titleFb, extraClass) {
    var div = document.createElement('div');
    div.className = 'result-card' + (extraClass ? ' ' + extraClass : '');
    div.innerHTML = '<h3 class="result-section-title">' + escHtml(_t(titleKey, titleFb)) + '</h3>';
    return div;
  }

  function _layerBadge(layer) {
    var colors = SOURCE_COLORS[layer] || SOURCE_COLORS['R'];
    return '<span class="src-badge" style="background:' + colors.badge + ';color:#fff">' +
      escHtml(layer || '?') + '</span>';
  }

  function _readingHtml(r) {
    var units = r.units || [];
    var html = '<div class="source-reading">' +
      '<h4 class="source-reading-title">' +
      escHtml(_t('source_model_' + r.model, MODEL_FALLBACK[r.model] || r.model || '')) + '</h4>';
    if (r.representatives) {
      html += '<p class="source-meta"><strong>' + escHtml(_t('source_representatives', 'Following')) +
        ':</strong> ' + escHtml(r.representatives) + '</p>';
    }
    if (units.length) {
      units.forEach(function (u) {
        var colors = SOURCE_COLORS[u.layer] || SOURCE_COLORS['R'];
        html += '<div class="source-unit" style="border-left-color:' + colors.border +
          ';background:' + colors.bg + '">' +
          '<div class="source-unit-header">' + _layerBadge(u.layer) +
          '<span class="source-unit-verses">' + escHtml(u.verses || '') + '</span>' +
          '<span class="source-unit-conf source-status-' + escHtml(u.status || 'uncertain') + '">' +
          escHtml(_t('source_status_' + u.status, STATUS_FALLBACK[u.status] || u.status || '')) +
          '</span></div>' +
          '<p>' + escHtml(u.basis || '') + '</p></div>';
      });
    } else {
      html += '<p class="muted">' + escHtml(_t('source_no_units',
        'This model has no unit-by-unit assignment for this passage.')) + '</p>';
    }
    if (r.summary) html += '<p>' + escHtml(r.summary) + '</p>';
    return html + '</div>';
  }

  function renderResults(data, ref, isFinal) {
    passageHdr.innerHTML = '<span class="ph-ref">' + escHtml(data.passage || ref) + '</span>';
    show(passageHdr);
    resultsArea.innerHTML = '';

    // ── Framework notice: part of every result, not a page footnote ─────────
    var notice = document.createElement('div');
    notice.className = 'result-card source-framework-notice';
    notice.innerHTML = '<p>' + escHtml(_t('source_framework_notice',
      'There is no consensus model of how the Pentateuch was composed. Each result gives three parallel readings.')) +
      (data.scope_note ? '</p><p class="muted">' + escHtml(data.scope_note) : '') + '</p>';
    resultsArea.appendChild(notice);

    // ── Model-neutral observations ────────────────────────────────────────
    var obs = data.observations || [];
    if (obs.length) {
      var obsDiv = _card('source_observations', 'Textual observations');
      obs.forEach(function (o) {
        var row = document.createElement('div');
        row.className = 'doublet-row';
        row.innerHTML = '<strong>' + escHtml(o.verses || '') + '</strong> · ' +
          '<span class="muted">' + escHtml(_t('source_feature_' + o.feature,
            FEATURE_FALLBACK[o.feature] || o.feature || '')) + '</span><br>' +
          escHtml(o.description || '');
        obsDiv.appendChild(row);
      });
      resultsArea.appendChild(obsDiv);
    }

    // ── Three parallel readings ───────────────────────────────────────────
    var readings = (data.readings || []).slice().sort(function (a, b) {
      return MODEL_ORDER.indexOf(a.model) - MODEL_ORDER.indexOf(b.model);
    });
    if (readings.length) {
      var rDiv = _card('source_readings', 'Three readings of the passage');
      var note = document.createElement('p');
      note.className = 'muted';
      note.textContent = _t('source_readings_note',
        'Each model divides and assigns the passage in its own terms. None of them is a consensus position.');
      rDiv.appendChild(note);
      var grid = document.createElement('div');
      grid.className = 'source-readings-grid';
      grid.innerHTML = readings.map(_readingHtml).join('');
      rDiv.appendChild(grid);
      resultsArea.appendChild(rDiv);
    }

    // ── Where the models disagree ─────────────────────────────────────────
    var points = data.points_of_disagreement || [];
    if (points.length || data.contested_criteria) {
      var pDiv = _card('source_points_of_disagreement', 'Where the models disagree');
      points.forEach(function (pt) {
        var row = document.createElement('div');
        row.className = 'competing-position';
        row.innerHTML = '<strong>' + escHtml(pt.issue || '') + '</strong><br>' + escHtml(pt.positions || '');
        pDiv.appendChild(row);
      });
      if (data.contested_criteria) {
        var cc = document.createElement('p');
        cc.className = 'muted';
        cc.innerHTML = '<strong>' + escHtml(_t('source_contested_criteria', 'Contested criteria')) +
          ':</strong> ' + escHtml(data.contested_criteria);
        pDiv.appendChild(cc);
      }
      resultsArea.appendChild(pDiv);
    }

    // ── Synthesis ─────────────────────────────────────────────────────────
    if (data.synthesis) {
      var synthDiv = _card('source_synthesis', 'Synthesis');
      var synthP = document.createElement('p');
      synthP.textContent = data.synthesis;
      synthDiv.appendChild(synthP);
      resultsArea.appendChild(synthDiv);
    }

    // ── BibCrit hypothesis ────────────────────────────────────────────────
    var hyp = data.bibcrit_hypothesis;
    if (hyp && hyp.title) {
      var hypDiv = _card('source_bibcrit_hypothesis', 'BibCrit hypothesis', 'bibcrit-hypothesis');
      hypDiv.innerHTML += '<p class="hyp-title">' + escHtml(hyp.title) + '</p>' +
        '<p>' + escHtml(hyp.reasoning || '') + '</p>';
      if (hyp.confidence) {
        hypDiv.innerHTML += '<p class="muted">' + escHtml(
          _t('source_self_reported_confidence', 'Self-reported confidence: {n}%')
            .replace('{n}', Math.round(hyp.confidence * 100))) + '</p>';
      }
      resultsArea.appendChild(hypDiv);
    }

    show(resultsArea);
    if (isFinal === false) return;
    if (window.staggerReveal) staggerReveal(resultsArea, 90);
  }

  // ── Helpers ───────────────────────────────────────────────────────────────
  function show(el) { if (el) el.style.display = ''; }
  function hide(el) { if (el) el.style.display = 'none'; }
  function escHtml(s) {
    return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
                    .replace(/"/g, '&quot;');
  }
  function showToast(msg) {
    var t = document.getElementById('toast');
    if (!t) return;
    t.textContent = msg; t.style.display = 'block';
    setTimeout(function () { t.style.display = 'none'; }, 4000);
  }

  window.sourceCrit = { analyze: analyze };

}());
