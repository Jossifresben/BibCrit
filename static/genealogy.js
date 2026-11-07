/* BibCrit — Manuscript Transmission */

(function () {
  'use strict';

  var selBook    = document.getElementById('sel-book');
  var refInput   = document.getElementById('ref-input');
  var btnAnalyze = document.getElementById('btn-analyze');
  var emptyState = document.getElementById('empty-state');
  var suggestions = document.getElementById('genealogy-suggestions');
  var loadState  = document.getElementById('loading-state');
  var loadStep   = document.getElementById('loading-step');
  var loadTimer  = document.getElementById('loading-timer');
  var heading    = document.getElementById('passage-heading');
  var results    = document.getElementById('genealogy-results');
  var bibSec     = document.getElementById('bibcrit-assessment');
  var bibBody    = document.getElementById('bibcrit-body');
  var exportRow  = document.getElementById('export-row');
  var btnShare   = document.getElementById('btn-share');
  var toast      = document.getElementById('toast');

  if (!btnAnalyze) return;

  // ── Book select → text input sync ──────────────────────────────────────
  if (selBook) {
    selBook.addEventListener('change', function() {
      var book = this.value;
      if (book && refInput) refInput.value = book;
    });
  }

  // If pre-filled from URL, sync the select
  if (refInput && refInput.value && selBook) {
    var preBook = refInput.value.trim();
    for (var i = 0; i < selBook.options.length; i++) {
      if (selBook.options[i].value === preBook) {
        selBook.selectedIndex = i;
        break;
      }
    }
  }

  var _es           = null;
  var _timer        = null;
  var _currentBook  = '';
  var _finalHandled = false;
  var _lastData     = null;
  var _partialData    = {};
  var _sectionReceived = false;

  // ── Suggestion chips ────────────────────────────────────────────────────
  document.querySelectorAll('.num-sug-chip[data-book]').forEach(function (chip) {
    chip.addEventListener('click', function () {
      var book = this.getAttribute('data-book');
      if (!book) return;
      if (refInput) refInput.value = book;
      // Sync the select
      if (selBook) {
        for (var i = 0; i < selBook.options.length; i++) {
          if (selBook.options[i].value === book) { selBook.selectedIndex = i; break; }
        }
      }
      analyze(book);
    });
  });

  // ── Analyze button ──────────────────────────────────────────────────────
  btnAnalyze.addEventListener('click', function () {
    var book = refInput ? refInput.value.trim() : '';
    if (!book) { showToast(window.t('err_enter_book', 'Please enter a book name.')); return; }
    analyze(book);
  });

  if (refInput) {
    refInput.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') btnAnalyze.click();
    });
    refInput.addEventListener('input', function () {
      if (this.value.trim() === '') {
        var resVisible  = results   && results.style.display   !== 'none';
        var loadVisible = loadState && loadState.style.display !== 'none';
        if (!resVisible && !loadVisible) {
          show(suggestions);
          show(emptyState);
        }
      }
    });
  }

  // ── Core analyze ────────────────────────────────────────────────────────
  function analyze(book) {
    if (!book) return;
    _currentBook  = book;

    if (_es) { _es.close(); _es = null; }
    clearInterval(_timer);
    _finalHandled    = false;
    _partialData     = {};
    _sectionReceived = false;

    hide(suggestions);
    hide(emptyState);
    loadState.classList.add('is-compact');
    setLoadingStep(window.t('gen_analyzing', 'Building the diagram and writing the commentary\u2026'));
    show(loadState);
    show(heading);
    heading.innerHTML = '<span class="ph-ref">' + _esc(book) + '</span>';
    show(results);
    _renderSkeleton();

    var elapsed = 0;
    _timer = setInterval(function () {
      elapsed++;
      if (loadTimer) loadTimer.textContent = elapsed + 's';
    }, 1000);

    history.replaceState(null, '', '/genealogy?book=' + encodeURIComponent(book));

    _es = new EventSource('/api/genealogy/stream?book=' + encodeURIComponent(book) + '&lang=' + (window.bibcritLang || 'en'));

    _es.addEventListener('message', function (e) {
      try {
        var msg = JSON.parse(e.data);
        if (msg.type === 'step') {
          setLoadingStep(msg.msg);
        } else if (msg.type === 'section') {
          _renderSection(msg.key, msg.data);
        } else if (msg.type === 'error') {
          _finalHandled = true;
          clearInterval(_timer);
          loadState.classList.remove('is-compact');
          setLoadingStep('❌ ' + msg.msg);
          _es.close();
        } else if (msg.type === 'done') {
          _finalHandled = true;
          clearInterval(_timer);
          _es.close();
          if (_sectionReceived) {
            _finalize(msg.data);
          } else {
            renderGenealogy(msg.data);
          }
        }
      } catch (_) { /* ignore */ }
    });

    _es.onerror = function () {
      if (_finalHandled) return;
      clearInterval(_timer);
      loadState.classList.remove('is-compact');
      setLoadingStep('❌ ' + window.t('err_connection_step', 'Connection error. Please try again.'));
      if (_es) _es.close();
    };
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
    var stemmaSec = document.getElementById('stemma-section');
    if (stemmaSec) {
      var svg = document.getElementById('stemma-svg');
      if (svg) svg.innerHTML = _skelRows(3, [100, 75, 50]);
      stemmaSec.style.display = '';
    }
    var archSec  = document.getElementById('archetype-section');
    var archBody = document.getElementById('archetype-body');
    if (archSec && archBody) {
      archBody.innerHTML = '<div class="bt-group-card">' + _skelRows(3, [100, 88, 72]) + '</div>';
      archSec.style.display = '';
    }
    var narSec  = document.getElementById('narrative-section');
    var narBody = document.getElementById('narrative-body');
    if (narSec && narBody) {
      narBody.innerHTML = '<div class="bt-group-card">' + _skelRows(4, [100, 90, 78, 60]) + '</div>';
      narSec.style.display = '';
    }
  }

  // ── Progressive section rendering ─────────────────────────────────────────
  function _renderSection(key, data) {
    _partialData[key] = data;
    _sectionReceived  = true;

    if (emptyState) emptyState.style.display = 'none';

    // Archetype description — pipeline key: 'archetype_description'
    if (key === 'archetype_description') {
      if (heading) {
        heading.innerHTML = '<span class="ph-ref">' + _esc(_currentBook) + '</span>' +
          '<span class="ph-meta"> \u2014 ' + window.t('genealogy_ms_transmission', 'Manuscript Transmission') + '</span>';
        show(heading);
      }
      var archSec  = document.getElementById('archetype-section');
      var archBody = document.getElementById('archetype-body');
      var desc = typeof data === 'string' ? data : '';
      if (desc && archSec && archBody) {
        archBody.innerHTML =
          '<div class="bt-group-card"><p class="div-analysis">' + _esc(desc) + '</p></div>';
        show(archSec);
        staggerReveal(archSec, 0);
      }
    }

    // The fixed, hand-curated graph — built in code, sent before any model output
    if (key === 'stemma_graph' && data) {
      _partialData.stemma_nodes = data.nodes || [];
      _partialData.stemma_edges = data.edges || [];
      _partialData.graph_notes  = data.notes || [];
      _partialData.graph_status = data.status || '';
      renderStemma(_partialData);
      renderGraphInfo(_partialData);
    }

    if (key === 'graph_comments') renderGraphInfo(Object.assign({}, _partialData, { graph_comments: data }));

    // Transmission narrative — pipeline keys: 'transmission_narrative' and 'transmission_plain'
    if (key === 'transmission_narrative' || key === 'transmission_plain') {
      var narSec  = document.getElementById('narrative-section');
      var narBody = document.getElementById('narrative-body');
      // Prefer plain for display; fall back to narrative
      var text = (_partialData.transmission_plain || _partialData.transmission_narrative) || '';
      if (typeof data === 'string' && data) text = data;
      if (text && narSec && narBody) {
        narBody.innerHTML =
          '<div class="bt-group-card"><p class="div-analysis">' + _esc(text) + '</p></div>';
        show(narSec);
        staggerReveal(narSec, 0);
      }
    }

    // Key divergences — pipeline key: 'key_divergences'
    if (key === 'key_divergences') {
      var divSec  = document.getElementById('divergences-section');
      var divList = document.getElementById('divergences-list');
      var divs = Array.isArray(data) ? data : [];
      if (divs.length && divSec && divList) {
        divList.innerHTML = '';
        divs.forEach(function (d) {
          var card = document.createElement('div');
          card.className = 'genealogy-card';
          card.innerHTML =
            (d.title   ? '<div class="div-card-title">'   + _esc(d.title)   + '</div>' : '') +
            (d.passage ? '<div class="div-card-passage">' + _esc(d.passage) + '</div>' : '') +
            (d.plain   ? '<p class="div-analysis">'       + _esc(d.plain)   + '</p>'   : '') +
            ((d.technical || d.detail) ? '<p class="div-meta" style="font-style:italic;margin-top:6px">' + _esc(d.technical || d.detail) + '</p>' : '');
          divList.appendChild(card);
        });
        show(divSec);
        staggerReveal(divSec, 0);
      }
    }

    // BibCrit assessment — pipeline key: 'bibcrit_assessment'
    if (key === 'bibcrit_assessment') {
      renderAssessment({ bibcrit_assessment: data, model_version: _partialData.model_version });
      if (bibSec) staggerReveal(bibSec, 0);
    }
  }

  function _finalize(data) {
    _lastData = data || _partialData;
    loadState.classList.remove('is-compact');
    hide(loadState);
    renderGenealogy(_lastData);
  }

  // ── Render ───────────────────────────────────────────────────────────────
  function renderGenealogy(data) {
    _lastData = data;
    hide(loadState);

    // Heading
    show(heading);
    heading.innerHTML = '<span class="ph-ref">' + _esc(data.book || _currentBook) + '</span>' +
      '<span class="ph-meta"> — ' + window.t('genealogy_ms_transmission', 'Manuscript Transmission') + '</span>';

    // Stemma visualization
    renderStemma(data);
    renderGraphInfo(data);

    // Archetype description
    var archSec  = document.getElementById('archetype-section');
    var archBody = document.getElementById('archetype-body');
    if (data.archetype_description && archSec && archBody) {
      archBody.innerHTML =
        '<div class="bt-group-card">' +
          '<p class="div-analysis">' + _esc(data.archetype_description) + '</p>' +
        '</div>';
      show(archSec);
    }

    // Key divergences
    var divSec  = document.getElementById('divergences-section');
    var divList = document.getElementById('divergences-list');
    var divs    = data.key_divergences || [];
    if (divs.length && divSec && divList) {
      divList.innerHTML = '';
      divs.forEach(function (d) {
        var card = document.createElement('div');
        card.className = 'genealogy-card';
        card.innerHTML =
          (d.title    ? '<div class="div-card-title">'   + _esc(d.title)   + '</div>' : '') +
          (d.passage  ? '<div class="div-card-passage">' + _esc(d.passage) + '</div>' : '') +
          (d.plain    ? '<p class="div-analysis">'       + _esc(d.plain)   + '</p>'   : '') +
          ((d.technical || d.detail) ? '<p class="div-meta" style="font-style:italic;margin-top:6px">' + _esc(d.technical || d.detail) + '</p>' : '');
        divList.appendChild(card);
      });
      show(divSec);
    }

    // Transmission narrative
    var narSec  = document.getElementById('narrative-section');
    var narBody = document.getElementById('narrative-body');
    var plain   = data.transmission_plain || '';
    if (plain && narSec && narBody) {
      narBody.innerHTML =
        '<div class="bt-group-card">' +
          '<p class="div-analysis">' + _esc(plain) + '</p>' +
        '</div>';
      show(narSec);
    }

    // BibCrit assessment
    renderAssessment(data);

    show(results);
    if (exportRow) show(exportRow);

    // Inject Scholar Rating, Copy, Download into export-row (once only)
    if (window.ResultActions) {
      ResultActions.init({
        toolName: 'genealogy',
        getReference: function() { return _currentBook; },
        getResultData: function() { return _lastData || {}; },
        getSvgEl: function() { return document.getElementById('stemma-svg'); },
      });
    }

    // Wire SBL/BibTeX (once only)
    if (exportRow && !exportRow._exportWired) {
      exportRow._exportWired = true;
      var _btnSbl    = document.getElementById('btn-sbl');
      var _btnBibtex = document.getElementById('btn-bibtex');

      if (_btnSbl) {
        _btnSbl.addEventListener('click', function() {
          fetch('/api/export/sbl?tool=genealogy&ref=' + encodeURIComponent(_currentBook))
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
          fetch('/api/export/bibtex?tool=genealogy&ref=' + encodeURIComponent(_currentBook))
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

  // ── Stemma SVG helpers ────────────────────────────────────────────────────

  function _nodeWidth(label, date) {
    var labelW = Math.max((label || '').length * 7, (date || '').length * 6);
    return Math.max(110, Math.min(200, labelW + 24));
  }

  function _splitLabel(label) {
    var parenIdx = label.indexOf('(');
    if (parenIdx > 0 && parenIdx < label.length - 1) {
      return [label.slice(0, parenIdx).trim(), label.slice(parenIdx).trim()];
    }
    if (label.length > 20) {
      var mid = Math.floor(label.length / 2);
      var spaceIdx = label.indexOf(' ', mid);
      if (spaceIdx > 0) return [label.slice(0, spaceIdx), label.slice(spaceIdx + 1)];
    }
    return [label];
  }

  // ── Stemma SVG ────────────────────────────────────────────────────────────
  function renderStemma(data) {
    var svg = document.getElementById('stemma-svg');
    if (!svg) return;
    svg.innerHTML = '';

    var nodes = data.stemma_nodes || [];
    var edges = data.stemma_edges || [];
    if (!nodes.length) return;

    // Tradition colors
    var TRAD_COLORS = {
      MT:           { fill: '#fef3c7', stroke: '#d97706', text: '#92400e' },
      LXX:          { fill: '#dbeafe', stroke: '#2563eb', text: '#1e40af' },
      DSS:          { fill: '#f3e8ff', stroke: '#9333ea', text: '#7e22ce' },
      SP:           { fill: '#d1fae5', stroke: '#059669', text: '#065f46' },
      Peshitta:     { fill: '#ffedd5', stroke: '#ea580c', text: '#9a3412' },
      Targum:       { fill: '#fee2e2', stroke: '#dc2626', text: '#991b1b' },
      Vulgate:      { fill: '#f1f5f9', stroke: '#64748b', text: '#334155' },
      archetype:    { fill: '#1e293b', stroke: '#1e293b', text: '#fff'    },
      intermediate: { fill: '#e2e8f0', stroke: '#94a3b8', text: '#334155' },
      recension:    { fill: '#ede9fe', stroke: '#7c3aed', text: '#4c1d95' },
      edition:      { fill: '#f0fdf4', stroke: '#16a34a', text: '#14532d' },
      translation:  { fill: '#fff7ed', stroke: '#c2410c', text: '#7c2d12' },
    };

    // Pre-compute per-node widths and line splits
    var nodeWidths = {};
    var nodeLines  = {};
    nodes.forEach(function (n) {
      var rawLabel = n.label || n.id;
      nodeLines[n.id]  = _splitLabel(rawLabel);
      nodeWidths[n.id] = _nodeWidth(rawLabel, n.date);
    });

    // Layout: a node sits below every parent it descends from, was revised
    // toward or was compiled from (longest path). Influence and correction
    // edges are drawn but do not move nodes.
    var LAYOUT_RELATIONS = { derived_from: 1, translated_from: 1, revised_toward: 1, compiled_in: 1 };
    var parentsOf = {};
    nodes.forEach(function (n) { parentsOf[n.id] = []; });
    edges.forEach(function (e) {
      var rel = e.relation || 'derived_from';
      if (LAYOUT_RELATIONS[rel] && e.origin !== 'model' && parentsOf[e.to] && parentsOf[e.from]) {
        parentsOf[e.to].push(e.from);
      }
    });
    var depth = {};
    var maxDepth = 0;
    function depthOf(id, seen) {
      if (depth[id] !== undefined) return depth[id];
      if (seen[id]) return 0;            // defensive: the graph is validated as acyclic
      seen[id] = true;
      var d = 0;
      (parentsOf[id] || []).forEach(function (p) { d = Math.max(d, depthOf(p, seen) + 1); });
      depth[id] = d;
      if (d > maxDepth) maxDepth = d;
      return d;
    }
    nodes.forEach(function (n) { depthOf(n.id, {}); });

    // Group by depth level
    var levels = {};
    nodes.forEach(function (n) {
      var d = depth[n.id] || 0;
      if (!levels[d]) levels[d] = [];
      levels[d].push(n);
    });

    // Layout constants
    var H_GAP = 20, V_GAP = 70, PADDING = 20;
    var ROW_H = 52; // max node height (two-line)

    // Compute minimum SVG width based on widest level
    var minSvgW = 900;
    for (var dl = 0; dl <= maxDepth; dl++) {
      var ln = levels[dl] || [];
      var levelTotalW = ln.reduce(function (acc, n) { return acc + (nodeWidths[n.id] || 110); }, 0);
      levelTotalW += (ln.length - 1) * H_GAP + PADDING * 2;
      if (levelTotalW > minSvgW) minSvgW = levelTotalW;
    }

    // Assign x,y positions using per-node widths
    var positions = {};
    for (var d = 0; d <= maxDepth; d++) {
      var levelNodes = levels[d] || [];
      var totalW = levelNodes.reduce(function (acc, n) { return acc + (nodeWidths[n.id] || 110); }, 0);
      totalW += (levelNodes.length - 1) * H_GAP;
      var startX = (minSvgW - totalW) / 2;
      var y      = PADDING + d * (ROW_H + V_GAP);
      var cx     = startX;
      levelNodes.forEach(function (n) {
        positions[n.id] = { x: cx, y: y };
        cx += (nodeWidths[n.id] || 110) + H_GAP;
      });
    }

    // Compute actual content width (rightmost node edge + padding)
    var maxX = 0;
    nodes.forEach(function (n) {
      var pos = positions[n.id];
      if (pos) maxX = Math.max(maxX, pos.x + (nodeWidths[n.id] || 110));
    });
    var contentW = Math.max(minSvgW, maxX + PADDING);
    var svgH     = (maxDepth + 1) * (ROW_H + V_GAP) + PADDING * 2;

    // Set SVG dimensions — scale to fit container on mobile
    svg.setAttribute('viewBox', '0 0 ' + contentW + ' ' + svgH);
    svg.setAttribute('width',  '100%');
    svg.removeAttribute('height');
    svg.style.maxWidth  = contentW + 'px';
    svg.style.height    = 'auto';
    svg.style.minWidth  = '';
    svg.style.display   = 'block';
    svg.style.margin    = '0 auto';

    var ns = 'http://www.w3.org/2000/svg';

    // Arrowheads, one per edge style
    var EDGE_STYLE = {
      derived_from:      { cls: 'edge-descent' },
      translated_from:   { cls: 'edge-descent' },
      revised_toward:    { cls: 'edge-revised' },
      compiled_in:       { cls: 'edge-compiled' },
      corrected_against: { cls: 'edge-corrected' },
      influenced_by:     { cls: 'edge-influence' },
    };
    var defs = document.createElementNS(ns, 'defs');
    ['edge-descent', 'edge-revised', 'edge-compiled', 'edge-corrected', 'edge-influence', 'edge-model'].forEach(function (cls) {
      var marker = document.createElementNS(ns, 'marker');
      marker.setAttribute('id', 'arrow-' + cls);
      marker.setAttribute('viewBox', '0 0 10 10');
      marker.setAttribute('refX', '9');
      marker.setAttribute('refY', '5');
      marker.setAttribute('markerWidth', '7');
      marker.setAttribute('markerHeight', '7');
      marker.setAttribute('orient', 'auto-start-reverse');
      var tip = document.createElementNS(ns, 'path');
      tip.setAttribute('d', 'M0,0 L10,5 L0,10 z');
      tip.setAttribute('class', 'stemma-arrow ' + cls);
      marker.appendChild(tip);
      defs.appendChild(marker);
    });
    svg.appendChild(defs);

    // Draw edges first (behind nodes)
    edges.forEach(function (e) {
      var from = positions[e.from];
      var to   = positions[e.to];
      if (!from || !to) return;
      var fromH = (nodeLines[e.from] || []).length > 1 ? 52 : 44;
      var toH   = (nodeLines[e.to]   || []).length > 1 ? 52 : 44;
      var x1 = from.x + (nodeWidths[e.from] || 110) / 2;
      var x2 = to.x   + (nodeWidths[e.to]   || 110) / 2;
      var y1, y2;
      if (to.y > from.y)      { y1 = from.y + fromH; y2 = to.y; }
      else if (to.y < from.y) { y1 = from.y;         y2 = to.y + toH; }
      else                    { y1 = from.y + fromH; y2 = to.y + toH; }
      var cy = (to.y === from.y) ? from.y + fromH + 40 : (y1 + y2) / 2;
      var cls = e.origin === 'model' ? 'edge-model' : (EDGE_STYLE[e.relation] || EDGE_STYLE.derived_from).cls;
      var path = document.createElementNS(ns, 'path');
      path.setAttribute('d',
        'M' + x1 + ',' + y1 +
        ' C' + x1 + ',' + cy +
        ' ' + x2 + ',' + cy +
        ' ' + x2 + ',' + y2
      );
      path.setAttribute('class', 'stemma-edge ' + cls + (e.debated ? ' edge-debated' : ''));
      path.setAttribute('marker-end', 'url(#arrow-' + cls + ')');
      var tipText = (e.relation_label || e.relation || '') +
        (e.origin === 'model' ? ' — ' + window.t('gen_legend_model', 'model suggestion, not verified') : '') +
        (e.note ? '\n' + e.note : '');
      var title = document.createElementNS(ns, 'title');
      title.textContent = tipText;
      path.appendChild(title);
      svg.appendChild(path);
    });

    // Draw nodes
    nodes.forEach(function (n) {
      var pos = positions[n.id];
      if (!pos) return;

      var trad     = n.tradition || n.type || 'intermediate';
      var colors   = TRAD_COLORS[trad] || TRAD_COLORS['intermediate'];
      var nw       = nodeWidths[n.id] || 110;
      var lines    = nodeLines[n.id]  || [n.label || n.id];
      var twoLine  = lines.length > 1;
      var nodeH    = twoLine ? 52 : 44;

      var g = document.createElementNS(ns, 'g');
      g.setAttribute('class', 'stemma-node');
      g.setAttribute('transform', 'translate(' + pos.x + ',' + pos.y + ')');

      // Tooltip via title
      if (n.description) {
        var title = document.createElementNS(ns, 'title');
        title.textContent = n.description;
        g.appendChild(title);
      }

      var rect = document.createElementNS(ns, 'rect');
      rect.setAttribute('width',        nw);
      rect.setAttribute('height',       nodeH);
      rect.setAttribute('rx',           6);
      rect.setAttribute('fill',         colors.fill);
      rect.setAttribute('stroke',       colors.stroke);
      rect.setAttribute('stroke-width', '1.5');
      g.appendChild(rect);

      if (twoLine) {
        var l1 = document.createElementNS(ns, 'text');
        l1.setAttribute('x',           nw / 2);
        l1.setAttribute('y',           14);
        l1.setAttribute('text-anchor', 'middle');
        l1.setAttribute('fill',        colors.text);
        l1.setAttribute('font-family', "'Space Grotesk', sans-serif");
        l1.setAttribute('font-size',   '11');
        l1.setAttribute('font-weight', '700');
        l1.textContent = lines[0];
        g.appendChild(l1);

        var l2 = document.createElementNS(ns, 'text');
        l2.setAttribute('x',           nw / 2);
        l2.setAttribute('y',           26);
        l2.setAttribute('text-anchor', 'middle');
        l2.setAttribute('fill',        colors.text);
        l2.setAttribute('font-family', "'Space Grotesk', sans-serif");
        l2.setAttribute('font-size',   '11');
        l2.setAttribute('font-weight', '700');
        l2.textContent = lines[1];
        g.appendChild(l2);

        if (n.date) {
          var dateText = document.createElementNS(ns, 'text');
          dateText.setAttribute('x',           nw / 2);
          dateText.setAttribute('y',           38);
          dateText.setAttribute('text-anchor', 'middle');
          dateText.setAttribute('fill',        '#888');
          dateText.setAttribute('font-family', "'Space Grotesk', sans-serif");
          dateText.setAttribute('font-size',   '9');
          dateText.textContent = n.date;
          g.appendChild(dateText);
        }
      } else {
        var label = document.createElementNS(ns, 'text');
        label.setAttribute('x',           nw / 2);
        label.setAttribute('y',           16);
        label.setAttribute('text-anchor', 'middle');
        label.setAttribute('fill',        colors.text);
        label.setAttribute('font-family', "'Space Grotesk', sans-serif");
        label.setAttribute('font-size',   '11');
        label.setAttribute('font-weight', '700');
        label.textContent = lines[0];
        g.appendChild(label);

        if (n.date) {
          var dateText = document.createElementNS(ns, 'text');
          dateText.setAttribute('x',           nw / 2);
          dateText.setAttribute('y',           30);
          dateText.setAttribute('text-anchor', 'middle');
          dateText.setAttribute('fill',        '#888');
          dateText.setAttribute('font-family', "'Space Grotesk', sans-serif");
          dateText.setAttribute('font-size',   '9');
          dateText.textContent = n.date;
          g.appendChild(dateText);
        }
      }

      svg.appendChild(g);
    });

    // Show section
    var sec = document.getElementById('stemma-section');
    if (sec) sec.style.display = '';
  }

  // ── Stemma fullscreen button ─────────────────────────────────────────────
  var fsBtn      = document.getElementById('stemma-fullscreen-btn');
  var stemmaWrap = document.getElementById('stemma-wrap');
  var fsCloseBtn = document.getElementById('stemma-fs-close');
  if (fsBtn && stemmaWrap) {
    var fsIcon = fsBtn.querySelector('.material-symbols-outlined');

    function enterFs() {
      stemmaWrap.classList.add('stemma-fs');
      fsIcon.textContent = 'fullscreen_exit';
      if (fsCloseBtn) fsCloseBtn.style.display = '';
    }
    function exitFs() {
      stemmaWrap.classList.remove('stemma-fs');
      fsIcon.textContent = 'fullscreen';
      if (fsCloseBtn) fsCloseBtn.style.display = 'none';
      if (document.fullscreenElement) document.exitFullscreen().catch(function(){});
    }

    fsBtn.addEventListener('click', function () {
      if (stemmaWrap.classList.contains('stemma-fs')) {
        exitFs();
      } else {
        // Try native fullscreen, fall back to CSS overlay
        var req = stemmaWrap.requestFullscreen || stemmaWrap.webkitRequestFullscreen;
        if (req) {
          var p = req.call(stemmaWrap);
          if (p && p.then) {
            p.then(function () { fsIcon.textContent = 'fullscreen_exit'; })
             .catch(function () { enterFs(); });
          } else {
            enterFs();
          }
        } else {
          enterFs();
        }
      }
    });

    document.addEventListener('fullscreenchange', function () {
      if (!document.fullscreenElement && !stemmaWrap.classList.contains('stemma-fs')) {
        fsIcon.textContent = 'fullscreen';
      }
    });

    if (fsCloseBtn) fsCloseBtn.addEventListener('click', exitFs);

    // Close CSS overlay on Escape
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && stemmaWrap.classList.contains('stemma-fs')) exitFs();
    });
  }

  // ── Graph status, legend, sources, model comments ────────────────────────
  var RELATION_KEYS = ['derived_from', 'translated_from', 'revised_toward',
                       'compiled_in', 'corrected_against', 'influenced_by'];
  var REASON_FALLBACK = {
    unknown_node:      'refers to a node that is not in the diagram',
    unknown_relation:  'uses an unknown relation',
    self_loop:         'connects a node to itself',
    duplicate:         'duplicates a curated link',
    descends_from_hexapla: 'makes a text descend from the Hexapla',
    jewish_revision_from_lxx_tradition: 'makes a Jewish revision depend on the Christian Septuagint tradition',
    cycle:             'would create a cycle',
  };

  function renderGraphInfo(data) {
    var el = document.getElementById('graph-info');
    if (!el) return;
    var edges = data.stemma_edges || [];
    var html = '';

    if (data.graph_status) {
      html += '<div class="gen-status"><strong>' + _esc(window.t('gen_graph_status_label', 'Diagram status')) +
        ':</strong> ' + _esc(data.graph_status) + '. ' +
        _esc(window.t('gen_graph_status_explain', 'The diagram is drawn from a hand-curated file in which every link cites a published source. The model writes only the commentary.')) +
        ' <a href="/genealogy/skeleton.json" target="_blank" rel="noopener">' +
        _esc(window.t('gen_view_skeleton', 'View the curated file (JSON)')) + '</a></div>';
    }

    html += '<div class="gen-legend">';
    RELATION_KEYS.forEach(function (r) {
      var cls = (r === 'derived_from' || r === 'translated_from') ? 'edge-descent'
              : r === 'revised_toward' ? 'edge-revised'
              : r === 'compiled_in' ? 'edge-compiled'
              : r === 'corrected_against' ? 'edge-corrected' : 'edge-influence';
      html += '<span class="gen-legend-item"><svg width="34" height="10"><line x1="0" y1="5" x2="34" y2="5" class="stemma-edge ' +
        cls + '"/></svg> ' + _esc(window.t('gen_rel_' + r, r.replace('_', ' '))) + '</span>';
    });
    html += '<span class="gen-legend-item"><svg width="34" height="10"><line x1="0" y1="5" x2="34" y2="5" class="stemma-edge edge-model"/></svg> ' +
      _esc(window.t('gen_legend_model', 'model suggestion, not verified')) + '</span></div>';

    (data.graph_notes || []).forEach(function (n) {
      html += '<p class="gen-note">' + _esc(n.text) + '</p>';
    });

    var comments = (data.graph_comments || []).filter(function (c) { return c && String(c).trim(); });
    if (comments.length) {
      html += '<div class="gen-comments"><strong>' + _esc(window.t('gen_graph_comments', "The model's comments on the diagram")) +
        '</strong><ul>' + comments.map(function (c) { return '<li>' + _esc(c) + '</li>'; }).join('') + '</ul></div>';
    }

    var curated = edges.filter(function (e) { return e.origin !== 'model'; });
    if (curated.length) {
      var labelOf = {};
      (data.stemma_nodes || []).forEach(function (n) { labelOf[n.id] = n.label; });
      html += '<details class="gen-sources"><summary>' + _esc(window.t('gen_sources_title', 'Sources for each link')) + '</summary><ul>';
      curated.forEach(function (e) {
        html += '<li><strong>' + _esc(labelOf[e.from] || e.from) + ' → ' + _esc(labelOf[e.to] || e.to) +
          '</strong> (' + _esc(e.relation_label || e.relation) + ')' +
          (e.note ? '. ' + _esc(e.note) : '') + '<br>' +
          (e.sources || []).map(function (src) {
            return _esc(src.citation) + ', ' + _esc(src.locus) +
              (e.locus_checked ? '' : ' <span class="muted">(' + _esc(window.t('gen_locus_unchecked', 'page not yet checked')) + ')</span>');
          }).join('<br>') + '</li>';
      });
      html += '</ul></details>';
    }

    var rejected = data.rejected_edges || [];
    if (rejected.length) {
      html += '<details class="gen-sources"><summary>' + _esc(window.t('gen_rejected_title', 'Model suggestions rejected by the validator')) +
        ' (' + rejected.length + ')</summary><ul>';
      rejected.forEach(function (e) {
        html += '<li>' + _esc(e.from) + ' → ' + _esc(e.to) + ' (' + _esc(e.relation) + '): ' +
          _esc(window.t('gen_reject_' + e.reason, REASON_FALLBACK[e.reason] || e.reason)) + '</li>';
      });
      html += '</ul></details>';
    }

    el.innerHTML = html;
    el.style.display = html ? '' : 'none';
  }

  // ── BibCrit assessment ───────────────────────────────────────────────────
  function renderAssessment(data) {
    var ass = data.bibcrit_assessment || {};
    if (!ass.title && !ass.plain) return;

    var conf    = ass.confidence || 0;
    var pct     = Math.round(conf * 100);
    var confCls = conf >= 0.75 ? 'badge-high' : conf >= 0.45 ? 'badge-medium' : 'badge-low';

    if (bibBody) {
      bibBody.innerHTML =
        '<div class="bt-group-card">' +
          (ass.title ? '<h3 style="margin:0 0 12px;font-size:16px">' + _esc(ass.title) + '</h3>' : '') +
          '<p class="div-analysis">' + _esc(ass.plain || '') + '</p>' +
          (ass.reasoning ? '<p class="div-meta" style="font-style:italic;margin-top:8px">' + _esc(ass.reasoning) + '</p>' : '') +
          (pct ? '<p style="margin-top:10px"><span class="conf-badge ' + confCls + '">' + _esc(window.t('gen_self_reported_confidence', 'Self-reported confidence: {n}%').replace('{n}', pct)) + '</span></p>' : '') +
          '<p class="analysis-model-attr">' + _esc(window.t('gen_commentary_by', 'Commentary by {model}').replace('{model}', _friendlyModel(data.model_version))) + (_formatCached(data.cached_at) ? ' · ' + _esc(_formatCached(data.cached_at)) : '') + '</p>' +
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
    return String(s || '')
      .replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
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
  window.genealogy = { analyze: analyze };

})();
