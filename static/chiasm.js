/**
 * chiasm.js — BibCrit Chiasm & Literary Structure Detector
 *
 * Responsibilities:
 *   - Corpus browser: cascading book/chapter/verse selects (MT tradition)
 *   - Fetch and render chiasm analysis from /api/chiasm/stream
 *   - Show the code's check of the proposal, then the proposed A-B-C-X-C'-B'-A' diagram
 *   - Render correspondences table and theological significance
 *   - BibCrit hypothesis card
 */

(function () {
  'use strict';

  var LANG = window.BIBCRIT_LANG || document.documentElement.lang || 'en';

  // ── Structure color config ────────────────────────────────────────────────
  var STRUCT_COLORS = {
    'A': '#2563eb', 'B': '#7c3aed', 'C': '#059669', 'D': '#d97706',
    'E': '#dc2626', 'F': '#0891b2',
    "A'": '#2563eb', "B'": '#7c3aed', "C'": '#059669', "D'": '#d97706',
    "E'": '#dc2626', "F'": '#0891b2',
    'X': '#1e1e3a',
  };

  // ── DOM refs ──────────────────────────────────────────────────────────────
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
    selChapter.innerHTML = '<option value="">Ch\u2026</option>';
    selChapter.disabled = true;
    selVerse.innerHTML = '<option value="">Vs\u2026</option>';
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
    selVerse.innerHTML = '<option value="">Vs\u2026</option>';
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
        sec > 5 ? sec + 's elapsed' : '';
    }, 1000);
    _timer = timerInterval;
    _renderSkeleton();

    var url = '/api/chiasm/stream?ref=' + encodeURIComponent(ref) + '&lang=' + LANG;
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
        showToast(msg.msg);
        show(emptyState);
      } else if (msg.type === 'done') {
        _finalHandled = true;
        _hideCompactSpinner(); es.close();
        if (_sectionReceived) {
          _finalize(msg.data, ref);
        } else {
          renderResults(msg.data, ref);
        }
      }
    };

    es.onerror = function () {
      if (_finalHandled) return;
      _hideCompactSpinner(); es.close();
      showToast('Connection error. Please try again.');
      show(emptyState);
    };
  }

  // ── Progressive section rendering ─────────────────────────────────────────
  function _renderSection(key, data) {
    _partialData[key] = data;
    _sectionReceived  = true;

    if (key === 'structure') {
      // Hide loading and reveal results only when content is ready to show
      if (emptyState)   emptyState.style.display   = 'none';
      if (resultsArea)  resultsArea.style.display  = '';
      if (passageHdr) {
        passageHdr.innerHTML = '<span class="ph-ref">' + escHtml(_currentRef) + '</span>';
        show(passageHdr);
      }
      // Render structure diagram early with partial data
      var partial = Object.assign({ structure_detected: !!(data && (data.elements || data.structure_detected)) }, data || {});
      renderResults(partial, _currentRef);
    }

    if (key === 'parallel_analysis') {
      // Re-render with accumulated data (correspondences may be in here)
      var acc = Object.assign({}, _partialData.structure || {}, { correspondences: Array.isArray(data) ? data : (data && data.correspondences) || [] });
      renderResults(acc, _currentRef);
    }

    if (key === 'literary_function') {
      var sigData = Object.assign({}, _partialData.structure || {}, {
        theological_significance: typeof data === 'string' ? data : (data && (data.theological_significance || data.plain || '')),
      });
      renderResults(sigData, _currentRef);
    }

    if (key === 'assessment') {
      var hypData = Object.assign({}, _partialData.structure || {}, {
        bibcrit_hypothesis: data,
      });
      renderResults(hypData, _currentRef);
    }
  }

  function _finalize(data, ref) {
    _hideCompactSpinner();
    renderResults(data || _partialData, ref || _currentRef);
  }

  // ── Render ────────────────────────────────────────────────────────────────
  function renderResults(data, ref) {
    passageHdr.innerHTML = '<span class="ph-ref">' + escHtml(data.passage || ref) + '</span>';
    show(passageHdr);

    resultsArea.innerHTML = '';

    if (!data.structure_detected) {
      resultsArea.innerHTML = '<div class="result-card"><p class="muted">' +
        escHtml(data.theological_significance || window.t('chiasm_none', 'No literary structure proposed for this passage.')) +
        '</p></div>';
      show(resultsArea);
      if (window.staggerReveal) staggerReveal(resultsArea, 0);
      return;
    }

    var check = data.structure_check;
    if (check) resultsArea.appendChild(_renderCheck(check));

    // ── Structure diagram ─────────────────────────────────────────────────
    var diagramDiv = document.createElement('div');
    diagramDiv.className = 'result-card';
    diagramDiv.innerHTML = '<h3 class="result-section-title">' + window.t('chiasm_proposed', 'AI-proposed structure') + ' — ' +
      escHtml(window.t('chiasm_type_' + (data.structure_type || 'concentric'), capitalise(data.structure_type || 'concentric'))) + '</h3>';

    var diagram = document.createElement('div');
    diagram.className = 'chiasm-diagram';

    var els = data.elements || [];
    var pivotLabel = data.pivot ? data.pivot.label : null;
    var maxIndent  = Math.floor(els.length / 2);

    els.forEach(function (el, i) {
      var isPivot = el.label === pivotLabel;
      var indent  = isPivot ? maxIndent : Math.min(i, els.length - 1 - i);
      var color   = STRUCT_COLORS[el.label] || '#6b7280';

      var row = document.createElement('div');
      row.className = 'chiasm-row' + (isPivot ? ' chiasm-pivot' : '');
      row.style.paddingLeft = (indent * 24) + 'px';

      var badge = document.createElement('span');
      badge.className = 'chiasm-label';
      badge.textContent = el.label;
      badge.style.background = color;

      var content = document.createElement('div');
      content.className = 'chiasm-content';

      var verses = document.createElement('span');
      verses.className = 'chiasm-verses';
      verses.textContent = el.verses;

      var summary = document.createElement('span');
      summary.className = 'chiasm-summary';
      summary.textContent = el.summary;

      content.appendChild(verses);
      content.appendChild(summary);
      row.appendChild(badge);
      row.appendChild(content);
      diagram.appendChild(row);
    });

    diagramDiv.appendChild(diagram);

    // ── Pivot note ────────────────────────────────────────────────────────
    if (data.pivot) {
      var pivotNote = document.createElement('div');
      pivotNote.className = 'chiasm-pivot-note';
      pivotNote.innerHTML = '<strong>' + escHtml(data.pivot.label) + ' — ' +
        escHtml(data.pivot.summary) + '</strong> ' +
        escHtml(data.pivot.theological_weight || '');
      diagramDiv.appendChild(pivotNote);
    }

    if (data.evidence_note) {
      var noteRow = document.createElement('p');
      noteRow.className = 'muted chiasm-evidence-note';
      noteRow.textContent = data.evidence_note;
      diagramDiv.appendChild(noteRow);
    }

    resultsArea.appendChild(diagramDiv);

    // ── Correspondences ───────────────────────────────────────────────────
    var corrRows = _corrRows(data.correspondences || [], check);
    if (corrRows.length) {
      var corrDiv = document.createElement('div');
      corrDiv.className = 'result-card';
      corrDiv.innerHTML = '<h3 class="result-section-title">' + window.t('chiasm_corr', 'Correspondences') + '</h3>';
      var table = document.createElement('table');
      table.className = 'chiasm-corr-table';
      table.innerHTML = '<thead><tr><th>' + window.t('chiasm_pair', 'Pair') + '</th><th>' +
        window.t('chiasm_shared', 'Shared words (counted by code)') + '</th><th>' +
        window.t('chiasm_ai_evidence', "The AI's evidence") + '</th></tr></thead>';
      var tbody = document.createElement('tbody');
      corrRows.forEach(function (c) {
        var tr = document.createElement('tr');
        tr.innerHTML = '<td><strong>' + escHtml(c.label) + '</strong></td>' +
          '<td>' + c.shared + '</td>' +
          '<td>' + escHtml(c.evidence) + '</td>';
        tbody.appendChild(tr);
      });
      table.appendChild(tbody);
      corrDiv.appendChild(table);
      resultsArea.appendChild(corrDiv);
    }

    // ── Theological significance + scholarly citations ─────────────────────
    if (data.theological_significance || data.scholarly_citations) {
      var sigDiv = document.createElement('div');
      sigDiv.className = 'result-card';
      sigDiv.innerHTML = '<h3 class="result-section-title">' + window.t('chiasm_significance', 'Significance, if the structure holds') + '</h3>';
      if (data.theological_significance) {
        var p = document.createElement('p');
        p.textContent = data.theological_significance;
        sigDiv.appendChild(p);
      }
      if (data.scholarly_citations) {
        var schol = document.createElement('p');
        schol.className = 'muted';
        schol.textContent = window.t('chiasm_scholars', 'Scholars named by the AI, not checked:') + ' ' + data.scholarly_citations;
        sigDiv.appendChild(schol);
      }
      resultsArea.appendChild(sigDiv);
    }

    // ── BibCrit hypothesis card ────────────────────────────────────────────
    var hyp = data.bibcrit_hypothesis;
    if (hyp && hyp.title) {
      var hypDiv = document.createElement('div');
      hypDiv.className = 'result-card bibcrit-hypothesis';
      hypDiv.innerHTML = '<h3 class="result-section-title">' + window.t('chiasm_hypothesis', 'AI hypothesis') + '</h3>' +
        '<p class="hyp-title">' + escHtml(hyp.title) + '</p>' +
        '<p>' + escHtml(hyp.reasoning || '') + '</p>';
      resultsArea.appendChild(hypDiv);
    }

    show(resultsArea);
    if (window.staggerReveal) staggerReveal(resultsArea, 90);

  }

  // ── Code check of the proposal ────────────────────────────────────────────
  function _renderCheck(check) {
    var card = document.createElement('div');
    card.className = 'result-card chiasm-check chiasm-check-' + check.verdict;
    var fallback = {
      stands_out:        'The repeated words favour this pairing.',
      not_distinguished: 'The repeated words do not favour this pairing over other ways of pairing the same units.',
      too_few_units:     'Too few paired units to compare, so this check cannot say whether the repeated words favour this pairing.',
      no_shared_words:   'The paired units share no content words. Any link between them rests on the AI’s reading.',
      not_checkable:     'BibCrit could not check this proposal against the Hebrew text.',
    };
    var html = '<h3 class="result-section-title">' + window.t('chiasm_check_title', 'Code check of the repeated words') + '</h3>' +
      '<p class="chiasm-check-verdict">' + window.t('chiasm_verdict_' + check.verdict, fallback[check.verdict] || '') + '</p>';
    if (check.pairings_total && check.verdict !== 'not_checkable' && check.verdict !== 'too_few_units') {
      var rank = check.sampled
        ? window.t('chiasm_rank_sampled', 'In a sample of {compared} of the {total} possible pairings of these units, {n} score at least as well as this one.')
        : window.t('chiasm_rank', 'Of the {total} ways to pair these units, {n} score at least as well as this one (this one included).');
      html += '<p>' + rank.replace('{total}', check.pairings_total.toLocaleString(LANG))
        .replace('{compared}', (check.pairings_compared || 0).toLocaleString(LANG))
        .replace('{n}', (check.pairings_at_least || 0).toLocaleString(LANG)) + '</p>';
    }
    html += '<p class="muted">' + window.t('chiasm_check_limits',
      'This counts repeated lemmas only, leaving out the divine names and \u201csay\u201d, so it neither proves nor rules out a structure. It does not test themes, and the AI chose the units after reading the text. “Favour” means at most 15% of the pairings score as well: a working convention, not a significance test.') + '</p>';
    if (check.has_half_verses) {
      html += '<p class="muted">' + window.t('chiasm_check_half', 'Half-verse units are read here as whole verses.') + '</p>';
    }
    card.innerHTML = html;
    return card;
  }

  function _pairKey(label) {
    return String(label || '').replace(/\s*\(.*?\)/g, '').replace(/[′ʹ’`´']/g, '').trim();
  }

  function _sharedHtml(p) {
    if (!p) return '—';
    if (!p.shared.length) return '<span class="muted">' + window.t('chiasm_shared_none', 'None') + '</span>';
    return '<span lang="he" dir="rtl">' + p.shared.map(escHtml).join(' · ') + '</span>';
  }

  function _corrRows(corrList, check) {
    var checked = {};
    ((check && check.pairs) || []).forEach(function (p) { checked[_pairKey(p.pair[0])] = p; });
    var rows = corrList.map(function (c) {
      var pair = Array.isArray(c.pair) ? c.pair : [c.pair];
      var key = _pairKey(pair[0]);
      var found = checked[key];
      delete checked[key];
      return { label: pair.join(' / '), shared: _sharedHtml(found), evidence: c.evidence || '' };
    });
    Object.keys(checked).forEach(function (key) {
      rows.push({ label: checked[key].pair.join(' / '), shared: _sharedHtml(checked[key]), evidence: '' });
    });
    return rows;
  }

  // ── Helpers ───────────────────────────────────────────────────────────────
  function show(el) { if (el) el.style.display = ''; }
  function hide(el) { if (el) el.style.display = 'none'; }
  function capitalise(s) { return s ? s.charAt(0).toUpperCase() + s.slice(1) : s; }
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

  // Expose for autoload from template
  window.chiasm = { analyze: analyze };

}());
