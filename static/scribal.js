/* BibCrit — Scribal Tendency Profiler */

(function () {
  'use strict';

  var selBook    = document.getElementById('sel-book');
  var selBook2   = document.getElementById('sel-book-2');
  var chkCompare = document.getElementById('chk-compare');
  var compareWrap = document.getElementById('compare-wrap');
  var btnAnalyze = document.getElementById('btn-analyze');
  var emptyState = document.getElementById('empty-state');
  var loadState  = document.getElementById('loading-state');
  var loadStep   = document.getElementById('loading-step');
  var loadTimer  = document.getElementById('loading-timer');
  var heading    = document.getElementById('passage-heading');
  var radarArea       = document.getElementById('radar-area');
  var measuresDiv     = document.getElementById('scribal-measures');
  var overallDiv = document.getElementById('scribal-overall');
  var tabsArea   = document.getElementById('tabs-area');
  var tabsNav    = document.getElementById('tabs-nav');
  var tabsBody   = document.getElementById('tabs-body');
  var exportRow  = document.getElementById('export-row');
  var btnSbl     = document.getElementById('btn-sbl');
  var toast      = document.getElementById('toast');

  if (!selBook || !btnAnalyze) return;

  var _es           = null;
  var _timerInt     = null;
  var _data1        = null;
  var _finalHandled = false;
  var _data2      = null;
  var _currentBook = '';
  var _lastData    = null;
  var _partialData    = {};
  var _sectionReceived = false;

  // Color per book when comparing
  var SERIES_COLORS = ['#3a6bc4', '#e67e22'];

  // Five dimensions in display order
  // ── Compare toggle ──────────────────────────────────────────────────────
  if (chkCompare) {
    chkCompare.addEventListener('change', function () {
      if (compareWrap) compareWrap.style.display = this.checked ? '' : 'none';
    });
  }

  // ── Book selector mutual exclusion ──────────────────────────────────────
  // When a book is chosen in one selector, remove it from the other
  // and restore the previously-excluded option if deselected.
  function _syncBookSelectors(changed, other) {
    var chosenVal = changed.value;

    // Collect all canonical book options from sel-book (source of truth)
    var allBooks = [];
    selBook.querySelectorAll('option').forEach(function(opt) {
      if (opt.value) allBooks.push({ value: opt.value, text: opt.text });
    });

    // Rebuild the 'other' selector: all books except the one just chosen
    var prevOtherVal = other.value;
    // Keep placeholder option
    while (other.options.length > 1) other.remove(1);
    allBooks.forEach(function(book) {
      if (book.value !== chosenVal) {
        var opt = document.createElement('option');
        opt.value = book.value;
        opt.textContent = book.text;
        other.appendChild(opt);
      }
    });
    // Restore previous selection if it's still available
    if (prevOtherVal && prevOtherVal !== chosenVal) {
      other.value = prevOtherVal;
    }
  }

  if (selBook && selBook2) {
    selBook.addEventListener('change', function() {
      _syncBookSelectors(selBook, selBook2);
    });
    selBook2.addEventListener('change', function() {
      _syncBookSelectors(selBook2, selBook);
    });
  }

  // ── Featured passage links ──────────────────────────────────────────────
  document.querySelectorAll('.featured-ref[data-book]').forEach(function (a) {
    a.addEventListener('click', function (e) {
      e.preventDefault();
      var b = this.getAttribute('data-book');
      if (b && selBook) selBook.value = b;
      analyze(b);
    });
  });

  // ── Analyze button ──────────────────────────────────────────────────────
  btnAnalyze.addEventListener('click', function () {
    var book = selBook ? selBook.value.trim() : '';
    if (!book) { showToast(window.t('err_select_book', 'Please select a book first.')); return; }
    analyze(book);
  });

  // ── Core analyze function ───────────────────────────────────────────────
  function analyze(book) {
    if (!book) return;
    _currentBook = book;
    _data1 = null;
    _data2 = null;

    if (_es) { _es.close(); _es = null; }
    clearInterval(_timerInt);
    _finalHandled    = false;
    _partialData     = {};
    _sectionReceived = false;

    hide(emptyState);
    loadState.classList.add('is-compact');
    setLoadingStep('Analyzing \u2014 this may take 40\u201360 seconds\u2026');
    show(loadState);
    show(heading);
    heading.innerHTML = '<span class="ph-ref">' + _esc(book) + '</span>';
    show(radarArea);
    show(tabsArea);
    _renderSkeleton();

    var elapsed = 0;
    _timerInt = setInterval(function () {
      elapsed++;
      if (loadTimer) loadTimer.textContent = elapsed + 's';
    }, 1000);

    history.replaceState(null, '', '/scribal?book=' + encodeURIComponent(book));

    _es = new EventSource('/api/scribal/stream?book=' + encodeURIComponent(book) + '&lang=' + (window.bibcritLang || 'en'));

    _es.addEventListener('message', function (e) {
      try {
        var msg = JSON.parse(e.data);
        if (msg.type === 'step') {
          setLoadingStep(msg.msg);
        } else if (msg.type === 'section') {
          _renderSection(msg.key, msg.data);
        } else if (msg.type === 'error') {
          _finalHandled = true;
          clearInterval(_timerInt);
          loadState.classList.remove('is-compact');
          setLoadingStep('❌ ' + msg.msg);
          _es.close();
        } else if (msg.type === 'done') {
          _finalHandled = true;
          clearInterval(_timerInt);
          _es.close();
          _data1 = msg.data;

          // If compare mode is on, fetch second book
          var book2 = chkCompare && chkCompare.checked && selBook2 ? selBook2.value.trim() : '';
          if (book2 && book2 !== book) {
            setLoadingStep(window.t('scribal_loading_comparison', 'Loading comparison book…'));
            fetchSecond(book2, function (d2) {
              _data2 = d2;
              if (_sectionReceived) {
                _finalize(_data1, _data2);
              } else {
                renderScribal(_data1, _data2);
              }
            });
          } else {
            if (_sectionReceived) {
              _finalize(_data1, null);
            } else {
              renderScribal(_data1, null);
            }
          }
        }
      } catch (err) { /* ignore */ }
    });

    _es.onerror = function () {
      if (_finalHandled) return;   // already handled via 'error' or 'done' message
      clearInterval(_timerInt);
      loadState.classList.remove('is-compact');
      setLoadingStep('❌ ' + window.t('err_connection_step', 'Connection error. Please try again.'));
      if (_es) _es.close();
    };
  }

  function fetchSecond(book2, cb) {
    var url = '/api/scribal/stream?book=' + encodeURIComponent(book2) + '&lang=' + (window.bibcritLang || 'en');
    var es2 = new EventSource(url);
    es2.addEventListener('message', function (e) {
      try {
        var msg = JSON.parse(e.data);
        if (msg.type === 'done') { es2.close(); cb(msg.data); }
        else if (msg.type === 'error') { es2.close(); cb(null); }
      } catch (_) { /* ignore */ }
    });
    es2.onerror = function () { es2.close(); cb(null); };
  }

  // ── Skeleton helpers ──────────────────────────────────────────────────────
  function _skelRows(n, widths) {
    var html = '';
    var pcts = widths || [100, 88, 72, 58, 45];
    for (var i = 0; i < n; i++) {
      html += '<div class="dss-skel-row" style="height:12px;width:' + (pcts[i] || 55) + '%"></div>';
    }
    return html;
  }

  function _renderSkeleton() {
    if (tabsNav)   tabsNav.innerHTML  = _skelRows(1, [60]);
    if (tabsBody)  tabsBody.innerHTML =
      '<div class="tab-panel active">' + _skelRows(5, [100, 85, 70, 55, 40]) + '</div>';
  }

  // ── Progressive section rendering ─────────────────────────────────────────
  function _renderSection(key, data) {
    _partialData[key] = data;
    _sectionReceived  = true;

    if (emptyState) emptyState.style.display = 'none';

    if (key === 'measures') {
      renderMeasures({ measures: data, book: _currentBook }, null);
    }

    if (key === 'dimensions') {
      var partial = { dimensions: data || [], book: _currentBook };
      if (heading) {
        heading.innerHTML =
          '<div class="scribal-heading-inner">' +
            '<span class="tradition-badge lxx-badge scribal-heading-badge">LXX</span>' +
            '<div class="scribal-heading-text">' +
              '<h1 class="scribal-heading-title">' + _esc(_currentBook) + '</h1>' +
              '<span class="scribal-heading-sub">' + window.t('scribal_heading_profile', 'Scribal Tendency Profile') + ' \u00b7 ' + _esc(_currentBook) + '</span>' +
            '</div>' +
          '</div>';
      }
      buildTabs(partial, null);
      staggerReveal(tabsArea, 30);
    }

    if (key === 'assessment') {
      var withAssessment = Object.assign({}, _partialData, { bibcrit_assessment: data });
      renderOverall(withAssessment, null);
      if (overallDiv) staggerReveal(overallDiv, 0);
    }
  }

  function _finalize(data, data2) {
    _lastData = data || _partialData;
    loadState.classList.remove('is-compact');
    hide(loadState);
    renderScribal(_lastData, data2);
  }

  // ── Render ──────────────────────────────────────────────────────────────
  function renderScribal(data, data2) {
    _lastData = data;
    hide(loadState);

    // Heading
    show(heading);
    var bookLabel  = data.book || _currentBook;
    var bookLabel2 = data2 ? (data2.book || '') : null;
    var translatorName  = data.translator_name  || bookLabel;
    var translatorName2 = data2 ? (data2.translator_name || bookLabel2) : null;

    if (data2 && !data2.error) {
      heading.innerHTML =
        '<div class="scribal-heading-inner">' +
          '<span class="tradition-badge lxx-badge scribal-heading-badge">LXX</span>' +
          '<div class="scribal-heading-text">' +
            '<h1 class="scribal-heading-title">' +
              '<span style="color:' + SERIES_COLORS[0] + '">' + _esc(translatorName) + '</span>' +
              '<span style="color:var(--muted);font-weight:400;font-size:1.1rem;margin:0 10px">vs</span>' +
              '<span style="color:' + SERIES_COLORS[1] + '">' + _esc(translatorName2) + '</span>' +
            '</h1>' +
            '<span class="scribal-heading-sub">' + window.t('scribal_heading_comparison', 'Scribal Tendency Comparison') + ' · ' + _esc(bookLabel) + ' &amp; ' + _esc(bookLabel2) + '</span>' +
          '</div>' +
        '</div>';
    } else {
      heading.innerHTML =
        '<div class="scribal-heading-inner">' +
          '<span class="tradition-badge lxx-badge scribal-heading-badge">LXX</span>' +
          '<div class="scribal-heading-text">' +
            '<h1 class="scribal-heading-title">' + _esc(translatorName) + '</h1>' +
            '<span class="scribal-heading-sub">' + window.t('scribal_heading_profile', 'Scribal Tendency Profile') + ' · ' + _esc(bookLabel) + '</span>' +
          '</div>' +
        '</div>';
    }

    show(radarArea);
    renderMeasures(data, data2);

    // Overall assessment
    renderOverall(data, data2);

    // Dimension tabs — pass both datasets
    buildTabs(data, data2);

    // Export
    show(tabsArea);
    staggerReveal(tabsArea, 0);
    if (exportRow) show(exportRow);

    // Inject Scholar Rating, Copy, Download into export-row (once only)
    if (window.ResultActions) {
      ResultActions.init({
        toolName: 'scribal',
        getReference: function() { return _currentBook; },
        getResultData: function() { return _lastData || {}; },
        getSvgEl: function() { return null; },
      });
    }

    // Wire BibTeX (once only; SBL already wired below)
    if (exportRow && !exportRow._exportWired) {
      exportRow._exportWired = true;
      var _btnBibtex = document.getElementById('btn-bibtex');
      if (_btnBibtex) {
        _btnBibtex.addEventListener('click', function() {
          fetch('/api/export/bibtex?tool=scribal&ref=' + encodeURIComponent(_currentBook))
            .then(function(r) { return r.json(); })
            .then(function(d) {
              navigator.clipboard.writeText(d.bibtex || '').catch(function(){});
              showToast(window.t('toast_bibtex_copied_short', 'BibTeX copied!'));
            }).catch(function(){});
        });
      }
    }
  }

  // ── Measures computed by code ─────────────────────────────────────────
  var MEASURE_ROWS = [
    ['length_correlation', 'scribal_measure_length', 'Hebrew and Greek verse length (rank correlation)'],
    ['word_ratio',         'scribal_measure_ratio',  'Greek words per Hebrew word'],
    ['kai_share',          'scribal_measure_kai',    'Share of καί among καί and δέ'],
  ];

  function renderMeasures(data, data2) {
    if (!measuresDiv) return;
    var m1 = data && data.measures;
    var m2 = data2 && !data2.error ? data2.measures : null;
    if (!m1) { measuresDiv.innerHTML = '<p class="div-meta">' + _esc(window.t('scribal_measure_none', 'No measures for this book.')) + '</p>'; return; }
    var ranges = m1.ranges;
    var html = '<table class="dim-examples-table"><thead><tr>' +
      '<th>' + _esc(window.t('scribal_measure_col', 'Measure')) + '</th>' +
      '<th style="color:' + SERIES_COLORS[0] + '">' + _esc(data.book || _currentBook) + '</th>' +
      (m2 ? '<th style="color:' + SERIES_COLORS[1] + '">' + _esc(data2.book || '') + '</th>' : '') +
      '<th>' + _esc(window.t('scribal_measure_range', 'All books (min · median · max)')) + '</th>' +
      '</tr></thead><tbody>';
    MEASURE_ROWS.forEach(function (row) {
      var r = ranges[row[0]];
      html += '<tr><td>' + _esc(window.t(row[1], row[2])) + '</td>' +
        '<td><strong>' + _esc(String(m1.values[row[0]])) + '</strong></td>' +
        (m2 ? '<td><strong>' + _esc(String(m2.values[row[0]])) + '</strong></td>' : '') +
        '<td>' + r.min + ' · ' + r.median + ' · ' + r.max + '</td></tr>';
    });
    html += '</tbody></table><p class="div-meta" style="margin-top:10px">' + _esc(window.t('scribal_measure_note', '')) + '</p>';
    measuresDiv.innerHTML = html;
  }

  function renderOverall(data, data2) {
    if (!overallDiv) return;

    function _card(d, color) {
      var ass = d.bibcrit_assessment || {};
      return '<div class="scribal-overall-card" style="border-left-color:' + color + '">' +
        '<div class="scribal-overall-book-label" style="color:' + color + '">' + _esc(d.book || '') + '</div>' +
        (ass.title ? '<h3 class="scribal-overall-title">' + _esc(ass.title) + '</h3>' : '') +
        '<p class="div-analysis">' + _esc(d.overall_plain || '') + '</p>' +
        (ass.plain ? '<p class="div-meta" style="margin-top:8px">' + _esc(ass.plain) + '</p>' : '') +
        '<p class="analysis-model-attr">Performed by ' + _esc(_friendlyModel(d.model_version)) + (_formatCached(d.cached_at) ? ' · ' + _esc(_formatCached(d.cached_at)) : '') + '</p>' +
      '</div>';
    }

    if (data2 && !data2.error) {
      overallDiv.innerHTML =
        '<div class="scribal-overall-compare">' +
          _card(data,  SERIES_COLORS[0]) +
          _card(data2, SERIES_COLORS[1]) +
        '</div>';
    } else {
      var ass = data.bibcrit_assessment || {};
      overallDiv.innerHTML =
        '<div class="scribal-overall-card">' +
          (ass.title ? '<h3 class="scribal-overall-title">' + _esc(ass.title) + '</h3>' : '') +
          '<p class="div-analysis">' + _esc(data.overall_plain || '') + '</p>' +
          (ass.plain ? '<p class="div-meta" style="margin-top:8px">' + _esc(ass.plain) + '</p>' : '') +
          '<p class="analysis-model-attr">Performed by ' + _esc(_friendlyModel(data.model_version)) + (_formatCached(data.cached_at) ? ' · ' + _esc(_formatCached(data.cached_at)) : '') + '</p>' +
        '</div>';
    }
  }

  function _friendlyModel(modelId) {
    if (!modelId) return 'Claude';
    if (modelId.indexOf('opus') !== -1)    return 'Claude Opus';
    if (modelId.indexOf('sonnet') !== -1)  return 'Claude Sonnet';
    if (modelId.indexOf('haiku') !== -1)   return 'Claude Haiku';
    return 'Claude';
  }

  function _formatCached(isoStr) {
    if (!isoStr) return '';
    try {
      var d = new Date(isoStr);
      return d.toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric' });
    } catch (e) { return ''; }
  }

  // ── Tabs ────────────────────────────────────────────────────────────────
  function buildTabs(data, data2) {
    tabsNav.innerHTML = '';
    tabsBody.innerHTML = '';

    var dims1 = data.dimensions || [];

    // Build a lookup map for data2 dimensions by key
    var dims2Map = {};
    if (data2 && !data2.error) {
      (data2.dimensions || []).forEach(function (d) { dims2Map[d.dimension] = d; });
    }

    var comparing = data2 && !data2.error;

    dims1.forEach(function (dim, idx) {
      var panelId  = 'dim-panel-' + idx;
      var label    = _dimLabel(dim.dimension);

      var btn = document.createElement('button');
      btn.className = 'tab-btn' + (idx === 0 ? ' active' : '');
      btn.setAttribute('role', 'tab');
      btn.setAttribute('aria-selected', idx === 0 ? 'true' : 'false');
      btn.setAttribute('data-panel', panelId);

      btn.innerHTML = label;

      btn.addEventListener('click', function () { activateTab(panelId); });
      tabsNav.appendChild(btn);

      // Panel — side-by-side when comparing
      var panel = document.createElement('div');
      panel.id = panelId;
      panel.className = 'tab-panel' + (idx === 0 ? ' active' : '');
      panel.setAttribute('role', 'tabpanel');

      if (comparing) {
        var dim2 = dims2Map[dim.dimension] || {};
        panel.innerHTML =
          '<div class="scribal-compare-panels">' +
            '<div class="scribal-compare-col">' +
              '<div class="scribal-compare-col-label" style="color:' + SERIES_COLORS[0] + '">' + _esc(data.book || '') + '</div>' +
              renderDimPanel(dim) +
            '</div>' +
            '<div class="scribal-compare-col">' +
              '<div class="scribal-compare-col-label" style="color:' + SERIES_COLORS[1] + '">' + _esc(data2.book || '') + '</div>' +
              renderDimPanel(dim2.dimension ? dim2 : { dimension: dim.dimension, summary_plain: window.t('scribal_no_dimension', 'No data for this dimension.'), examples: [] }) +
            '</div>' +
          '</div>';
      } else {
        panel.innerHTML = renderDimPanel(dim);
      }

      tabsBody.appendChild(panel);
    });
  }

  function renderDimPanel(dim) {
    var evidence = dim.evidence ? window.t('scribal_evidence_' + dim.evidence, dim.evidence) : '';
    var html =
      '<div class="bt-group-card">' +
        '<div style="display:flex;align-items:center;gap:10px;margin-bottom:12px">' +
          '<strong style="font-size:16px">' + _dimLabel(dim.dimension) + '</strong>' +
          (evidence ? '<span class="div-meta">' + _esc(evidence) + '</span>' : '') +
        '</div>' +
        '<p class="hyp-card-plain">' + _esc(dim.summary_plain || '') + '</p>' +
        (dim.summary ? '<p class="hyp-card-reasoning">' + _esc(dim.summary) + '</p>' : '');

    // Examples table
    var examples = dim.examples || [];
    if (examples.length) {
      html += '<table class="dim-examples-table"><thead><tr>' +
        '<th>' + window.t('scribal_col_reference', 'Reference') + '</th>' +
        '<th>' + window.t('scribal_col_mt', 'MT') + '</th>' +
        '<th>' + window.t('scribal_col_lxx', 'LXX') + '</th>' +
        '<th>' + window.t('scribal_col_note', 'Note') + '</th>' +
        '</tr></thead><tbody>';
      examples.forEach(function (ex) {
        html += '<tr>' +
          '<td class="dim-ex-ref">' + _esc(ex.reference || '') + '</td>' +
          '<td class="dim-ex-mt">' + _esc(ex.mt_text || '') + '</td>' +
          '<td class="dim-ex-lxx">' + _esc(ex.lxx_text || '') + '</td>' +
          '<td class="dim-ex-note">' + _esc(ex.note || '') + '</td>' +
          '</tr>';
      });
      html += '</tbody></table>';
    }

    html += '</div>';
    return html;
  }

  function activateTab(panelId) {
    tabsNav.querySelectorAll('.tab-btn').forEach(function (b) {
      var active = b.getAttribute('data-panel') === panelId;
      b.classList.toggle('active', active);
      b.setAttribute('aria-selected', active ? 'true' : 'false');
    });
    tabsBody.querySelectorAll('.tab-panel').forEach(function (p) {
      p.classList.toggle('active', p.id === panelId);
    });
  }

  // ── SBL Export ──────────────────────────────────────────────────────────
  if (btnSbl) {
    btnSbl.addEventListener('click', function () {
      if (!_currentBook) return;
      fetch('/api/scribal/export/sbl?book=' + encodeURIComponent(_currentBook))
        .then(function (r) { return r.json(); })
        .then(function (data) {
          var text = (data.footnotes || []).join('\n\n');
          if (!text) { showToast(window.t('scribal_no_footnotes', 'No footnotes generated.')); return; }
          navigator.clipboard.writeText(text).then(function () {
            showToast(window.t('toast_sbl_copied_short', 'SBL footnotes copied!'));
          });
        })
        .catch(function () { showToast(window.t('scribal_export_failed', 'Export failed.')); });
    });
  }

  // ── Helpers ─────────────────────────────────────────────────────────────
  function setLoadingStep(msg) {
    if (loadStep) loadStep.textContent = msg;
  }

  function show(el) { if (el) el.style.display = ''; }
  function hide(el) { if (el) el.style.display = 'none'; }

  function showToast(msg, ms) {
    if (!toast) return;
    toast.textContent = msg;
    show(toast);
    setTimeout(function () { hide(toast); }, ms || 2500);
  }

  function _esc(s) {
    return String(s || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function _dimLabel(key) {
    var map = {
      literalness:                'scribal_dim_literalness',
      anthropomorphism_reduction: 'scribal_dim_anthropomorphism',
      messianic_heightening:      'scribal_dim_messianic',
      harmonization:              'scribal_dim_harmonization',
      paraphrase_rate:            'scribal_dim_paraphrase',
    };
    var fallbacks = {
      literalness:                'Literalness',
      anthropomorphism_reduction: 'Anthropomorphism Reduction',
      messianic_heightening:      'Messianic Heightening',
      harmonization:              'Harmonization',
      paraphrase_rate:            'Paraphrase Rate',
    };
    if (map[key]) return window.t(map[key], fallbacks[key]);
    return (key || '').replace(/_/g, ' ').replace(/\b\w/g, function (c) { return c.toUpperCase(); });
  }

  // ── Public API ───────────────────────────────────────────────────────────
  window.scribal = { analyze: analyze };

})();
