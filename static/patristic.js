/* BibCrit — Patristic Citation Tracker */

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
  var results    = document.getElementById('patristic-results');
  var distSection  = document.getElementById('distribution-section');
  var distBar      = document.getElementById('distribution-bar');
  var periodSection = document.getElementById('period-section');
  var periodBody    = document.getElementById('period-body');
  var filterChips  = document.getElementById('filter-chips');
  var citationList = document.getElementById('citation-list');
  var variantsSec  = document.getElementById('variants-section');
  var variantsBody = document.getElementById('variants-body');
  var synthSec     = document.getElementById('synthesis-section');
  var synthBody    = document.getElementById('synthesis-body');
  var bibSec     = document.getElementById('bibcrit-assessment');
  var bibBody    = document.getElementById('bibcrit-body');
  var exportRow  = document.getElementById('export-row');
  var btnShare   = document.getElementById('btn-share');
  var suggestions  = document.getElementById('pat-suggestions');
  var corpusPanel  = document.getElementById('pat-corpus-panel');
  var toast      = document.getElementById('toast');

  if (!btnAnalyze) return;

  // ── Corpus browser ──────────────────────────────────────────────────────────
  if (selBook) {
    fetch('/api/books?tradition=MT')
      .then(function (r) { return r.json(); })
      .then(function (data) {
        (data.books || []).forEach(function (book) {
          var opt = document.createElement('option');
          opt.value = book; opt.textContent = book;
          selBook.appendChild(opt);
        });
      }).catch(function () {});

    selBook.addEventListener('change', function () {
      var book = selBook.value;
      selChapter.innerHTML = '<option value="">' + (window.t ? window.t('passage_ch', 'Ch\u2026') : 'Ch\u2026') + '</option>';
      selChapter.disabled = !book;
      selVerse.innerHTML = '<option value="">' + (window.t ? window.t('passage_vs', 'Vs\u2026') : 'Vs\u2026') + '</option>';
      selVerse.disabled = true;
      if (!book) return;
      fetch('/api/chapters?book=' + encodeURIComponent(book) + '&tradition=MT')
        .then(function (r) { return r.json(); })
        .then(function (data) {
          (data.chapters || []).forEach(function (ch) {
            var opt = document.createElement('option');
            opt.value = ch; opt.textContent = ch;
            selChapter.appendChild(opt);
          });
          selChapter.disabled = false;
        });
    });

    selChapter.addEventListener('change', function () {
      var book = selBook.value, ch = selChapter.value;
      selVerse.innerHTML = '<option value="">' + (window.t ? window.t('passage_vs', 'Vs\u2026') : 'Vs\u2026') + '</option>';
      selVerse.disabled = !ch;
      if (!ch) return;
      fetch('/api/verses?book=' + encodeURIComponent(book) + '&chapter=' + ch + '&tradition=MT')
        .then(function (r) { return r.json(); })
        .then(function (data) {
          (data.verses || []).forEach(function (v) {
            var opt = document.createElement('option');
            opt.value = v; opt.textContent = v;
            selVerse.appendChild(opt);
          });
          selVerse.disabled = false;
        });
    });

    selVerse.addEventListener('change', function () {
      if (selBook.value && selChapter.value && selVerse.value) {
        refInput.value = selBook.value + ' ' + selChapter.value + ':' + selVerse.value;
      }
    });
  }

  var _es           = null;
  var _timer        = null;
  var _currentRef   = '';
  var _finalHandled = false;
  var _activeFilter = '';
  var _lastData     = null;
  var _partialData    = {};
  var _sectionReceived = false;

  // ── Skeleton helpers ──────────────────────────────────────────────────────
  function _skelRows(n, widths) {
    var html = '', pcts = widths || [100, 88, 72, 58, 45];
    for (var i = 0; i < n; i++)
      html += '<div class="dss-skel-row" style="height:12px;width:' + (pcts[i] || 55) + '%"></div>';
    return html;
  }
  function _hideCompactSpinner() {
    if (loadState) { loadState.classList.remove('is-compact'); loadState.style.display = 'none'; }
    clearInterval(_timer);
  }
  function _skelCard() {
    return '<div class="dss-ms-card" style="max-width:900px;margin:0 auto 1rem;opacity:0.6">' +
      '<div style="padding:1rem 1.25rem">' +
      '<div class="dss-skel-row" style="height:16px;width:40%"></div>' +
      '<div style="margin-top:0.75rem">' + _skelRows(3, [95, 80, 65]) + '</div>' +
      '</div></div>';
  }
  function _renderSkeleton() {
    var citList = document.getElementById('citation-list');
    // Write skeleton into child body refs — not into parent sections —
    // so module-level body references (distBar, synthBody, bibBody) stay attached.
    if (distSection) distSection.style.display = '';
    if (distBar)     distBar.innerHTML = '<div style="padding:1rem">' + _skelRows(2, [70, 50]) + '</div>';
    if (citList)     { citList.style.display = ''; citList.innerHTML = _skelCard() + _skelCard() + _skelCard(); }
    if (synthSec)    synthSec.style.display = '';
    if (synthBody)   synthBody.innerHTML = '<div style="padding:1rem">' + _skelRows(4, [100, 88, 75, 60]) + '</div>';
    if (bibSec)      bibSec.style.display = '';
    if (bibBody)     bibBody.innerHTML = '<div style="padding:1rem">' + _skelRows(3, [95, 80, 65]) + '</div>';
  }

  // ── Suggestion chips ────────────────────────────────────────────────────
  document.querySelectorAll('.num-sug-chip[data-ref]').forEach(function (chip) {
    chip.addEventListener('click', function () {
      var ref = this.getAttribute('data-ref');
      if (!ref) return;
      if (refInput) refInput.value = ref;
      analyze(ref);
    });
  });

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
    var ref = refInput ? refInput.value.trim() : '';
    if (!ref) { showToast(window.t('err_enter_ref', 'Please enter a passage reference.')); return; }
    analyze(ref);
  });

  if (refInput) {
    refInput.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') btnAnalyze.click();
    });
    refInput.addEventListener('input', function () {
      if (this.value.trim() === '') {
        var resVisible  = results  && results.style.display  !== 'none';
        var loadVisible = loadState && loadState.style.display !== 'none';
        if (!resVisible && !loadVisible) {
          show(suggestions);
          show(emptyState);
        }
      }
    });
  }

  // ── Core analyze ────────────────────────────────────────────────────────
  function analyze(ref) {
    if (!ref) return;
    if (window.BibCrit_checkPassageLength && window.BibCrit_checkPassageLength(ref)) return;
    if (window.BibCrit_requireVerse && window.BibCrit_requireVerse(ref)) return;
    _currentRef  = ref;
    _activeFilter = '';

    if (_es) { _es.close(); _es = null; }
    clearInterval(_timer);
    _finalHandled    = false;
    _partialData     = {};
    _sectionReceived = false;

    hide(suggestions);
    hide(emptyState);
    if (corpusPanel) { corpusPanel.innerHTML = ''; corpusPanel.style.display = 'none'; }
    var citList = document.getElementById('citation-list');
    if (distBar) distBar.innerHTML = '';   // clear content without destroying child ref
    if (citList) citList.innerHTML = '';
    if (results) results.style.display = '';
    if (loadState) {
      loadState.classList.add('is-compact');
      loadState.style.display = 'block';
    }
    if (heading) {
      heading.innerHTML = '<span class="ph-ref">' + _esc(_currentRef) + '</span>';
      show(heading);
    }
    setLoadingStep(window.t('loading_preparing', 'Preparing…'));

    var elapsed = 0;
    _timer = setInterval(function () {
      elapsed++;
      if (loadTimer) loadTimer.textContent = elapsed + 's';
    }, 1000);
    _renderSkeleton();

    history.replaceState(null, '', '/patristic?ref=' + encodeURIComponent(ref));

    _es = new EventSource('/api/patristic/stream?ref=' + encodeURIComponent(ref) + '&lang=' + (window.bibcritLang || 'en'));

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
          _hideCompactSpinner();
          _es.close();
          if (_sectionReceived) {
            _finalize(msg.data);
          } else {
            renderPatristic(msg.data);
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

  function _renderCorpusPanel(mtText, lxxText, gntText) {
    if (!corpusPanel) return;
    var rows = [];
    if (mtText)  rows.push({ label: 'Hebrew (MT)',  text: mtText,  cls: 'hebrew-text' });
    if (lxxText) rows.push({ label: 'Greek (LXX)',  text: lxxText, cls: 'greek-text'  });
    if (gntText) rows.push({ label: 'Greek (GNT)',  text: gntText, cls: 'greek-text'  });
    if (!rows.length) return;
    var html = '<div class="bt-group-card" style="max-width:900px;margin:0 auto 1rem;padding:1rem 1.25rem;">';
    rows.forEach(function (r, i) {
      html += '<div style="font-size:0.7rem;font-weight:700;letter-spacing:.06em;text-transform:uppercase;'
            + 'color:var(--muted);margin-bottom:0.4rem">' + r.label + '</div>'
            + '<div class="' + r.cls + ' verse-text"'
            + (i < rows.length - 1 ? ' style="margin-bottom:0.9rem"' : '') + '>'
            + _esc(r.text) + '</div>';
    });
    html += '</div>';
    corpusPanel.innerHTML = html;
    corpusPanel.style.display = '';
  }

  // ── Progressive section rendering ─────────────────────────────────────────
  function _renderSection(key, data) {
    _partialData[key] = data;
    _sectionReceived  = true;

    if (key === '_corpus') {
      _renderCorpusPanel(data.mt_text || '', data.lxx_text || '', data.gnt_text || '');
      return;
    }

    if (emptyState)  emptyState.style.display  = 'none';
    if (results)     results.style.display     = '';

    if (key === 'citations') {
      var citations = data || [];
      if (heading) {
        show(heading);
        var total = citations.length;
        heading.innerHTML = '<span class="ph-ref">' + _esc(_currentRef) + '</span>' +
          (total ? ' <span class="ph-meta">\u2014 ' + total + ' citation' + (total === 1 ? '' : 's') + ' found</span>' : '');
      }
      if (citationList) {
        citationList.innerHTML = '';
        citations.forEach(function (cit) { citationList.appendChild(_buildCitationCard(cit)); });
        if (!citations.length) {
          citationList.innerHTML = '<p style="padding:1rem;color:var(--muted);text-align:center">' + window.t('pat_no_citations', 'No patristic citations found for this passage.') + '</p>';
        }
      }
      staggerReveal(results, 30);
    }

    if (key === 'text_form_distribution') {
      renderDistributionBar({ text_form_distribution: data });
    }

    if (key === 'transmission_synthesis') {
      var synth = (data && (data.transmission_synthesis_plain || data.transmission_synthesis)) ||
                  (typeof data === 'string' ? data : '');
      if (synth && synthSec && synthBody) {
        synthBody.innerHTML =
          '<div class="bt-group-card"><p class="div-analysis">' + _esc(synth) + '</p></div>';
        show(synthSec);
        staggerReveal(synthSec, 0);
      }
    }

    if (key === 'assessment') {
      renderAssessment({ bibcrit_assessment: data, model_version: _partialData.model_version });
      if (bibSec) staggerReveal(bibSec, 0);
    }
  }

  function _finalize(data) {
    // The counts are computed on the server and arrive only with the final result.
    renderDistributionBar(data || {});
    _lastData = data || _partialData;
    _hideCompactSpinner();
    if (exportRow) show(exportRow);
    staggerReveal(results, 90);

    if (window.ResultActions) {
      ResultActions.init({
        toolName: 'patristic',
        getReference: function() { return _currentRef; },
        getResultData: function() { return _lastData || {}; },
      });
    }

    if (exportRow && !exportRow._exportWired) {
      exportRow._exportWired = true;
      var _btnSbl    = document.getElementById('btn-sbl');
      var _btnBibtex = document.getElementById('btn-bibtex');

      if (_btnSbl) {
        _btnSbl.addEventListener('click', function() {
          fetch('/api/export/sbl?tool=patristic&ref=' + encodeURIComponent(_currentRef))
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
          fetch('/api/export/bibtex?tool=patristic&ref=' + encodeURIComponent(_currentRef))
            .then(function(r) { return r.json(); })
            .then(function(d) {
              navigator.clipboard.writeText(d.bibtex || '').catch(function(){});
              showToast(window.t('toast_bibtex_copied_short', 'BibTeX copied!'));
            }).catch(function(){});
        });
      }
    }
  }

  // ── Render ───────────────────────────────────────────────────────────────
  function renderPatristic(data) {
    _lastData = data;
    _hideCompactSpinner();

    show(heading);
    var total = data.total_citations_found || (data.citations || []).length;
    var _hRef  = _esc(data.reference || _currentRef);
    var _hMeta = total ? ' <span class="ph-meta">— ' + total + ' citation' + (total === 1 ? '' : 's') + ' found</span>' : '';
    heading.innerHTML = '<span class="ph-ref">' + _hRef + '</span>' + _hMeta;

    // Distribution bar
    renderDistributionBar(data);

    // Period summary
    var period = data.period_summary || '';
    if (period && periodSection && periodBody) {
      periodBody.innerHTML = '<div class="bt-group-card"><p class="div-analysis">' + _esc(period) + '</p></div>';
      show(periodSection);
    }

    // Citations
    var citations = data.citations || [];

    // Build filter chips
    var forms = [];
    citations.forEach(function (c) {
      var f = c.text_form || '';
      if (f && forms.indexOf(f) === -1) forms.push(f);
    });

    if (filterChips && forms.length > 1) {
      filterChips.innerHTML = '';
      var allBtn = document.createElement('button');
      allBtn.className = 'theo-filter-chip active';
      allBtn.textContent = window.t('filter_all', 'All');
      allBtn.addEventListener('click', function () {
        _activeFilter = '';
        _updateFilterChips(filterChips, '');
        _applyFilter(citations);
      });
      filterChips.appendChild(allBtn);

      forms.forEach(function (f) {
        var btn = document.createElement('button');
        btn.className = 'theo-filter-chip';
        btn.textContent = _textFormLabel(f);
        btn.setAttribute('data-form', f);
        btn.addEventListener('click', function () {
          _activeFilter = f;
          _updateFilterChips(filterChips, f);
          _applyFilter(citations);
        });
        filterChips.appendChild(btn);
      });
      show(filterChips);
    }

    if (citationList) {
      citationList.innerHTML = '';
      citations.forEach(function (cit) {
        citationList.appendChild(_buildCitationCard(cit));
      });
    }

    if (!citations.length && citationList) {
      citationList.innerHTML = '<p style="padding:1rem;color:var(--muted);text-align:center">' + window.t('pat_no_citations', 'No patristic citations found for this passage.') + '</p>';
    }

    // Notable variants
    renderNotableVariants(data);

    // Synthesis
    var synth = data.transmission_synthesis_plain || data.transmission_synthesis || '';
    if (synth && synthSec && synthBody) {
      synthBody.innerHTML =
        '<div class="bt-group-card">' +
          '<p class="div-analysis">' + _esc(synth) + '</p>' +
          (data.transmission_synthesis && data.transmission_synthesis !== synth
            ? '<p class="div-meta" style="margin-top:8px;font-style:italic">' + _esc(data.transmission_synthesis) + '</p>'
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
        toolName: 'patristic',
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
          fetch('/api/export/sbl?tool=patristic&ref=' + encodeURIComponent(_currentRef))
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
          fetch('/api/export/bibtex?tool=patristic&ref=' + encodeURIComponent(_currentRef))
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

  // ── Distribution bar ─────────────────────────────────────────────────────
  function renderDistributionBar(data) {
    if (!distBar) return;

    var dist = data.text_form_distribution || {};
    var total = 0;
    var FORMS = ['closer_to_lxx', 'closer_to_mt', 'greek_revision', 'old_latin', 'agrees_gnt', 'differs_gnt',
                 'mixed', 'independent', 'uncertain'];
    var COLORS = {
      closer_to_lxx:  '#3a6bc4',
      closer_to_mt:   '#c0892a',
      greek_revision: '#2c7c5f',
      old_latin:      '#a0522d',
      agrees_gnt:     '#3a6bc4',
      differs_gnt:    '#c0892a',
      mixed:         '#8e44ad',
      independent:   '#e67e22',
      uncertain:     '#95a5a6',
    };

    FORMS.forEach(function (f) { total += (dist[f] || 0); });

    if (!total) {
      distBar.innerHTML = '<p style="color:var(--muted);font-size:0.875rem">' + window.t('pat_no_distribution', 'No distribution data available.') + '</p>';
      return;
    }

    var bar = document.createElement('div');
    bar.className = 'pat-dist-bar';

    var legend = document.createElement('div');
    legend.className = 'pat-dist-legend';

    FORMS.forEach(function (f) {
      var count = dist[f] || 0;
      if (!count) return;
      var pct = Math.round((count / total) * 100);

      var seg = document.createElement('div');
      seg.className = 'pat-dist-segment';
      seg.style.flex = String(count);
      seg.style.background = COLORS[f] || '#888';
      seg.title = _textFormLabel(f) + ': ' + count;
      if (pct >= 15) seg.textContent = pct + '%';
      bar.appendChild(seg);

      var li = document.createElement('div');
      li.className = 'pat-dist-legend-item';
      li.innerHTML =
        '<span class="pat-dist-swatch" style="background:' + (COLORS[f] || '#888') + '"></span>' +
        '<span>' + _esc(_textFormLabel(f)) + ': <strong>' + count + '</strong></span>';
      legend.appendChild(li);
    });

    distBar.innerHTML = '';
    distBar.appendChild(bar);
    distBar.appendChild(legend);
    if (distSection) show(distSection);
  }

  // ── Citation cards ────────────────────────────────────────────────────────
  function _buildCitationCard(cit) {
    var card = document.createElement('div');
    card.className = 'pat-citation-card';
    card.setAttribute('data-form', cit.text_form || '');

    var tfBadgeClass = 'pat-tf-' + (cit.text_form || 'uncertain').replace(/[^a-z_]/g, '_');

    card.innerHTML =
      '<div class="pat-card-header">' +
        '<span class="pat-father-name">' + _esc(cit.father || '') + '</span>' +
        '<span class="pat-dates">' + _esc(cit.dates_ce || '') + '</span>' +
        '<span class="pat-region-badge">' + _esc(cit.region || '') + '</span>' +
        '<span class="pat-text-form-badge ' + tfBadgeClass + '">' + _esc(_textFormLabel(cit.text_form || '')) + '</span>' +
      '</div>' +

      '<p class="pat-work-ref">' +
        _esc(cit.work || '') +
        (cit.chapter_section ? ' ' + _esc(cit.chapter_section) : '') +
      '</p>' +

      (cit.paraphrase
        ? '<div class="pat-cited-text"><span class="pat-subfield-label">' + window.t('pat_paraphrase', 'AI paraphrase, not a quotation') + '</span> ' + _esc(cit.paraphrase) + '</div>'
        : '') +
      '<p class="div-meta">' + window.t('pat_not_checked', 'Not checked against the source.') + '</p>' +

      '<div class="pat-subfields">' +
        (cit.text_form_note
          ? '<span class="pat-subfield-label">' + window.t('pat_text_form_note', 'Text Form Note') + '</span>' + _esc(cit.text_form_note)
          : '') +
        (cit.theological_use
          ? '<span class="pat-subfield-label">' + window.t('pat_theological_use', 'Theological Use') + '</span>' + _esc(cit.theological_use)
          : '') +
        (cit.transmission_implication
          ? '<span class="pat-subfield-label">' + window.t('pat_transmission_impl', 'Transmission Implication') + '</span>' + _esc(cit.transmission_implication)
          : '') +
      '</div>';

    // BiblIndex deep-link (verse-level references only)
    var biblUrl = _buildBiblIndexUrl(_currentRef);
    if (biblUrl) {
      var link = document.createElement('a');
      link.href = biblUrl;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.className = 'biblindex-link';
      link.textContent = window.t('biblindex_link_label', 'Search BiblIndex \u2192');
      card.appendChild(link);
    }

    return card;
  }

  // ── Notable variants ──────────────────────────────────────────────────────
  function renderNotableVariants(data) {
    var variants = data.notable_variants || [];
    if (!variants.length || !variantsSec || !variantsBody) return;

    variantsBody.innerHTML = '';
    variants.forEach(function (v) {
      var card = document.createElement('div');
      card.className = 'pat-variant-card';

      var tfBadgeClass = 'pat-tf-' + (v.text_form_alignment || 'uncertain').replace(/[^a-z_]/g, '_');
      var readBy = (v.fathers_reading_it || []).join(', ');
      var reportedBy = (v.fathers_reporting_it || []).join(', ');

      card.innerHTML =
        '<div class="pat-variant-reading">' + _esc(v.reading || '') + '</div>' +
        (readBy ? '<p class="pat-variant-fathers">' + window.t('pat_read_by', 'Read by:') + ' ' + _esc(readBy) + '</p>' : '') +
        (reportedBy ? '<p class="pat-variant-fathers">' + window.t('pat_reported_by', 'Reported, not adopted, by:') + ' ' + _esc(reportedBy) + '</p>' : '') +
        '<span class="pat-text-form-badge ' + tfBadgeClass + '">' + _esc(_textFormLabel(v.text_form_alignment || '')) + '</span>' +
        (v.significance ? '<p style="font-size:0.875rem;margin-top:0.5rem;line-height:1.7;color:var(--fg)">' + _esc(v.significance) + '</p>' : '');

      variantsBody.appendChild(card);
    });
    show(variantsSec);
  }

  function _updateFilterChips(container, activeForm) {
    container.querySelectorAll('.theo-filter-chip').forEach(function (btn) {
      var f = btn.getAttribute('data-form') || '';
      var isAll = !f;
      btn.classList.toggle('active', activeForm === '' ? isAll : f === activeForm);
    });
  }

  function _applyFilter(citations) {
    if (!citationList) return;
    citationList.querySelectorAll('.pat-citation-card').forEach(function (card, idx) {
      if (!_activeFilter) {
        card.classList.remove('hidden');
      } else {
        var cit = citations[idx];
        card.classList.toggle('hidden', !cit || cit.text_form !== _activeFilter);
      }
    });
  }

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
          (pct ? '<p style="margin-top:10px"><span class="conf-badge ' + confCls + '">' + window.t('num_confidence_label', 'Confidence:') + ' ' + pct + '%</span></p>' : '') +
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
  function _textFormLabel(slug) {
    var map = {
      closer_to_lxx: 'pat_form_closer_lxx',
      closer_to_mt:  'pat_form_closer_mt',
      greek_revision: 'pat_form_greek_revision',
      old_latin:      'pat_form_old_latin',
      agrees_gnt:     'pat_form_agrees_gnt',
      differs_gnt:    'pat_form_differs_gnt',
      mixed:         'pat_form_mixed',
      independent:   'pat_form_independent',
      uncertain:     'pat_form_uncertain',
    };
    var fallbacks = {
      closer_to_lxx: 'Closer to LXX',
      closer_to_mt:  'Closer to MT',
      greek_revision: 'Revised Greek text',
      old_latin:      'Old Latin',
      agrees_gnt:     'Agrees with SBLGNT',
      differs_gnt:    'Differs from SBLGNT',
      mixed:         'Mixed',
      independent:   'Independent',
      uncertain:     'Uncertain',
    };
    if (map[slug]) return window.t(map[slug], fallbacks[slug]);
    return (slug || '').replace(/_/g, ' ').replace(/\b\w/g, function (c) { return c.toUpperCase(); });
  }

  // Build a BiblIndex search URL for a verse-level reference (e.g. "Isaiah 7:14").
  // Returns null for book-level or chapter-only references.
  function _buildBiblIndexUrl(ref) {
    if (!ref) return null;
    var m = ref.match(/^(.+?)\s+(\d+):(\d+)$/);
    if (!m) return null;
    var book = m[1].toLowerCase().replace(/\s+/g, '-');
    var ch   = m[2];
    var vs   = m[3];
    return 'https://www.biblindex.org/en/biblical-text/' + encodeURIComponent(book) + '/' + ch + '/' + vs;
  }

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
  window.patristic = { analyze: analyze };

})();
