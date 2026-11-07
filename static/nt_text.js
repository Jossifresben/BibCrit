/* BibCrit — NT Textual Tradition Analyzer */

(function () {
  'use strict';

  var _NT_BOOKS = {
    'Matthew': 28, 'Mark': 16, 'Luke': 24, 'John': 21, 'Acts': 28,
    'Romans': 16, '1 Corinthians': 16, '2 Corinthians': 13,
    'Galatians': 6, 'Ephesians': 6, 'Philippians': 4, 'Colossians': 4,
    '1 Thessalonians': 5, '2 Thessalonians': 3, '1 Timothy': 6,
    '2 Timothy': 4, 'Titus': 3, 'Philemon': 1, 'Hebrews': 13,
    'James': 5, '1 Peter': 5, '2 Peter': 3, '1 John': 5,
    '2 John': 1, '3 John': 1, 'Jude': 1, 'Revelation': 22,
  };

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
  var results    = document.getElementById('nt-text-results');
  var toast      = document.getElementById('toast');

  if (!btnAnalyze) return;

  var _timer = null;
  var _currentRef = '';
  var _finalHandled   = false;
  var _partialData    = {};
  var _sectionReceived = false;

  if (selBook) {
    Object.keys(_NT_BOOKS).forEach(function (b) {
      var opt = document.createElement('option');
      opt.value = b; opt.textContent = b;
      selBook.appendChild(opt);
    });
  }

  function _resetSelect(el, ph) {
    while (el.options.length > 1) el.remove(1);
    el.options[0].text = ph;
    el.disabled = true; el.value = '';
  }

  if (selBook) {
    selBook.addEventListener('change', function () {
      _resetSelect(selChapter, 'Ch\u2026');
      _resetSelect(selVerse, 'Vs\u2026');
      var n = _NT_BOOKS[this.value] || 0;
      for (var i = 1; i <= n; i++) {
        var o = document.createElement('option');
        o.value = i; o.textContent = i; selChapter.appendChild(o);
      }
      if (n) selChapter.disabled = false;
    });
  }

  if (selChapter) {
    selChapter.addEventListener('change', function () {
      _resetSelect(selVerse, 'Vs\u2026');
      for (var v = 1; v <= 30; v++) {
        var o = document.createElement('option');
        o.value = v; o.textContent = v; selVerse.appendChild(o);
      }
      selVerse.disabled = false;
    });
  }

  if (selVerse) {
    selVerse.addEventListener('change', function () {
      var b = selBook ? selBook.value : '';
      var c = selChapter ? selChapter.value : '';
      if (b && c && this.value) refInput.value = b + ' ' + c + ':' + this.value;
    });
  }

  document.querySelectorAll('.featured-ref').forEach(function (a) {
    a.addEventListener('click', function (e) {
      e.preventDefault();
      var ref = this.dataset.ref;
      if (ref) { refInput.value = ref; analyze(ref); }
    });
  });

  btnAnalyze.addEventListener('click', function () {
    var ref = (refInput ? refInput.value : '').trim();
    if (!ref) { showToast(window.t ? window.t('err_enter_passage', 'Please enter a passage') : 'Please enter a passage'); return; }
    analyze(ref);
  });

  if (refInput) refInput.addEventListener('keydown', function (e) { if (e.key === 'Enter') btnAnalyze.click(); });

  function showToast(msg, dur) {
    if (!toast) return;
    toast.textContent = msg; toast.style.display = 'block';
    setTimeout(function () { toast.style.display = 'none'; }, dur || 3000);
  }

  function setLoading(on) {
    if (on && emptyState) emptyState.style.display = 'none'; // only hide; renderResult shows results explicitly
    if (loadState)  loadState.style.display  = on ? 'block' : 'none';
    if (results)    results.style.display    = on ? 'none' : 'block';
    if (on && _timer) clearInterval(_timer);
    if (on && loadTimer) {
      var s = 0; loadTimer.textContent = '';
      _timer = setInterval(function () { loadTimer.textContent = (++s) + 's'; }, 1000);
    } else if (loadTimer) { loadTimer.textContent = ''; }
  }

  function _hideCompactSpinner() {
    if (_timer) { clearInterval(_timer); _timer = null; }
    if (loadTimer) loadTimer.textContent = '';
    if (loadState) { loadState.classList.remove('is-compact'); loadState.style.display = 'none'; }
  }

  function _skelRows(n, widths) {
    var html = '';
    var pcts = widths || [100, 88, 72, 58, 45];
    for (var i = 0; i < n; i++) {
      html += '<div class="dss-skel-row" style="height:12px;width:' + (pcts[i % pcts.length] || 55) + '%"></div>';
    }
    return html;
  }

  function _renderSkeleton() {
    var gntSec = document.getElementById('gnt-text-display');
    var gntEl  = document.getElementById('gnt-text-body');
    if (gntEl)  gntEl.innerHTML  = _skelRows(4, [100, 88, 76, 60]);
    if (gntSec) gntSec.style.display = '';

    var stEl  = document.getElementById('stability-body');
    var stSec = document.getElementById('stability-section');
    if (stEl)  stEl.innerHTML  = _skelRows(2, [100, 70]);
    if (stSec) stSec.style.display = '';

    var mfSec = document.getElementById('ms-families-section');
    var mfEl  = document.getElementById('ms-families-body');
    if (mfEl)  mfEl.innerHTML  = _skelRows(4, [100, 80, 100, 80]);
    if (mfSec) mfSec.style.display = '';

    var synSec = document.getElementById('synthesis-section');
    var synEl  = document.getElementById('synthesis-body');
    if (synEl)  synEl.innerHTML  = _skelRows(3, [100, 85, 65]);
    if (synSec) synSec.style.display = '';
  }

  function esc(s) {
    return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
  }

  function _t(key, fb) { return window.t ? window.t(key, fb) : fb; }

  var _SUPPORT_FALLBACK = {
    supports_printed_text: 'Supports printed text',
    supports_variant:      'Supports a variant',
    divided:               'Divided',
    not_extant:            'Not extant',
    uncertain:             'Uncertain',
  };
  var _GROUP_FALLBACK = {
    alexandrian: 'Alexandrian',
    western:     '“Western”',
    byzantine:   'Byzantine',
  };
  var _STABILITY_FALLBACK = {
    stable:                'Stable',
    minor_variation:       'Minor variation',
    significant_variation: 'Significant variation',
    major_crux:            'Major crux',
  };

  function _supportLabel(s) {
    return _t('nt_support_' + s, _SUPPORT_FALLBACK[s] || (s || '').replace(/_/g, ' '));
  }

  function _supportPill(s) {
    return '<span class="ms-support support-' + esc((s || 'uncertain').replace(/_/g, '-')) + '">' +
      esc(_supportLabel(s)) + '</span>';
  }

  function _stabilityHtml(ts) {
    if (!ts || !ts.level) return '';
    return '<div class="nt-stability-row">' +
      '<span class="nt-stability-pill stability-' + esc(ts.level.replace(/_/g, '-')) + '">' +
        esc(_t('nt_stability_' + ts.level, _STABILITY_FALLBACK[ts.level] || ts.level)) + '</span>' +
      '<span class="nt-stability-basis">' + esc(ts.basis || '') + '</span>' +
    '</div>';
  }

  function _groupsHtml(wg) {
    if (!wg) return '';
    var html = '';
    ['alexandrian', 'western', 'byzantine'].forEach(function (g) {
      var fm = wg[g];
      if (!fm) return;
      html += '<div class="ms-family-row">' +
        '<div class="ms-family-header">' +
          '<span class="ms-family-name">' + esc(_t('nt_group_' + g, _GROUP_FALLBACK[g])) + '</span>' +
          _supportPill(fm.support) +
        '</div>' +
        (fm.witnesses && fm.witnesses.length
          ? '<div class="ms-family-witnesses">' + esc(fm.witnesses.join(', ')) + '</div>' : '') +
        '<p class="ms-family-note">' + esc(fm.note || '') + '</p>' +
      '</div>';
    });
    return html;
  }

  function _otherHtml(arr) {
    if (!arr || !arr.length) return '';
    return arr.map(function (w) {
      return '<div class="ms-family-row">' +
        '<div class="ms-family-header">' +
          '<span class="ms-family-name">' + esc(w.witness || '') + '</span>' +
          _supportPill(w.support) +
        '</div>' +
        '<p class="ms-family-note">' + esc(w.note || '') + '</p>' +
      '</div>';
    }).join('');
  }

  function _variantsHtml(arr) {
    if (!arr || !arr.length) return '';
    return arr.map(function (v, i) {
      return '<div class="variant-card">' +
        '<div class="vc-type">' + esc(_t('nt_variant', 'Variant')) + ' ' + (i + 1) + '</div>' +
        '<p class="vc-text">' + esc(v.variant_text || '') + '</p>' +
        '<div class="vc-pair"><span class="vc-label">' + esc(_t('nt_support', 'Support')) + ':</span> ' + esc(v.manuscript_support || '') + '</div>' +
        '<div class="vc-pair">' +
          '<span class="vc-label">' + esc(_t('nt_intrinsic', 'Intrinsic')) + ':</span> ' + esc(v.intrinsic_probability || '') +
          ' &nbsp;|&nbsp; <span class="vc-label">' + esc(_t('nt_transcriptional', 'Transcriptional')) + ':</span> ' + esc(v.transcriptional_probability || '') +
        '</div>' +
        '<p class="vc-note">' + esc(v.assessment || '') + '</p></div>';
    }).join('');
  }

  function _disputedHtml(dp) {
    if (!dp) return '';
    function row(key, fb, val) {
      return '<div class="dp-row"><strong>' + esc(_t(key, fb)) + ':</strong> ' + esc(val || '') + '</div>';
    }
    return '<div class="disputed-designation">' + esc(dp.designation || '') + '</div>' +
      row('nt_dp_for',          'Evidence for inclusion', dp.manuscript_evidence_for) +
      row('nt_dp_against',      'Evidence against',       dp.manuscript_evidence_against) +
      row('nt_dp_internal',     'Internal evidence',      dp.internal_evidence) +
      row('nt_dp_positions',    'Scholarly positions',    dp.scholarly_positions) +
      row('nt_dp_translations', 'In major translations',  dp.translation_practice);
  }

  // Fill a section body and show it; returns true if anything was rendered.
  function _fill(sectionId, bodyId, html, reveal) {
    var body = document.getElementById(bodyId);
    var sec  = document.getElementById(sectionId);
    if (body) body.innerHTML = html;
    if (sec && html) {
      sec.style.display = '';
      if (reveal) staggerReveal(sec, 0);
    }
    return !!html;
  }

  function renderResult(data) {
    if (_timer) { clearInterval(_timer); _timer = null; }
    if (loadTimer) loadTimer.textContent = '';
    setLoading(false);
    if (heading) { heading.innerHTML = '<span class="ph-ref">' + esc(data.reference || _currentRef) + '</span>'; heading.style.display = ''; }

    // GNT text
    if (data.gnt_text) {
      var gntEl = document.getElementById('gnt-text-body');
      var gntSec = document.getElementById('gnt-text-display');
      if (gntEl) gntEl.textContent = data.gnt_text;
      if (gntSec) gntSec.style.display = '';
    }

    _fill('stability-section', 'stability-body', _stabilityHtml(data.text_stability));
    _fill('ms-families-section', 'ms-families-body', _groupsHtml(data.witness_groups));
    _fill('other-witnesses-section', 'other-witnesses-body', _otherHtml(data.other_witnesses));
    _fill('variant-section', 'variant-body', _variantsHtml(data.variant_register));
    _fill('disputed-section', 'disputed-body', _disputedHtml(data.disputed_passage));

    // Synthesis
    if (data.synthesis) {
      var synEl  = document.getElementById('synthesis-body');
      var synSec = document.getElementById('synthesis-section');
      if (synEl) synEl.textContent = data.synthesis;
      if (synSec) synSec.style.display = '';
    }

    // Assessment
    if (data.assessment) {
      var a = data.assessment;
      var aHtml = '';
      if (a.title)    aHtml += '<h3 class="bc-title">' + esc(a.title) + '</h3>';
      if (a.plain)    aHtml += '<p class="bc-plain">' + esc(a.plain) + '</p>';
      if (a.reasoning) aHtml += '<p>' + esc(a.reasoning) + '</p>';
      if (a.recommended_reading) aHtml += '<p><strong>' + esc(_t('nt_recommended_edition', 'Recommended edition')) + ':</strong> ' + esc(a.recommended_reading) + '</p>';
      if (a.open_questions) aHtml += '<p><strong>' + esc(_t('nt_open_questions', 'Open questions')) + ':</strong> ' + esc(a.open_questions) + '</p>';
      if (typeof a.confidence === 'number') {
        aHtml += '<div class="confidence-bar"><div class="confidence-fill" style="width:' + (a.confidence * 100).toFixed(0) + '%"></div></div>';
      }
      var bibBody = document.getElementById('bibcrit-body');
      var bibSec  = document.getElementById('bibcrit-assessment');
      if (bibBody) bibBody.innerHTML = aHtml;
      if (bibSec)  bibSec.style.display = '';
    }

    var exportRow = document.getElementById('export-row');
    if (exportRow) exportRow.style.display = '';
    if (results)   results.style.display   = '';
    _wireExport(data);
  }

  function _wireExport(data) {
    var btnSbl    = document.getElementById('btn-sbl');
    var btnBibtex = document.getElementById('btn-bibtex');
    var btnShare  = document.getElementById('btn-share');
    if (btnSbl) {
      btnSbl.onclick = function () {
        fetch('/api/export/sbl?tool=nt_text&ref=' + encodeURIComponent(_currentRef))
          .then(function (r) { return r.json(); })
          .then(function (d) {
            navigator.clipboard.writeText(d.footnote || '');
            showToast(window.t ? window.t('toast_sbl_copied_short', 'SBL copied!') : 'SBL copied!');
          });
      };
    }
    if (btnBibtex) {
      btnBibtex.onclick = function () {
        fetch('/api/export/bibtex?tool=nt_text&ref=' + encodeURIComponent(_currentRef))
          .then(function (r) { return r.json(); })
          .then(function (d) {
            navigator.clipboard.writeText(d.bibtex || '');
            showToast(window.t ? window.t('toast_bibtex_copied_short', 'BibTeX copied!') : 'BibTeX copied!');
          });
      };
    }
    if (btnShare) {
      btnShare.onclick = function () {
        var url = window.location.origin + '/nt-text?ref=' + encodeURIComponent(_currentRef);
        navigator.clipboard.writeText(url); showToast(window.t ? window.t('toast_link_copied', 'Link copied!') : 'Link copied!');
      };
    }
  }

  // ── Progressive section rendering ─────────────────────────────────────────
  function _renderSection(key, data) {
    _partialData[key] = data;
    _sectionReceived  = true;

    if (emptyState)  emptyState.style.display  = 'none';

    if (key === 'text_stability') {
      _fill('stability-section', 'stability-body', _stabilityHtml(data), true);
    }

    if (key === '_corpus') {
      var gntEl  = document.getElementById('gnt-text-body');
      var gntSec = document.getElementById('gnt-text-display');
      if (gntEl && data.gnt_text) {
        gntEl.textContent = data.gnt_text;
        if (gntSec) { gntSec.style.display = ''; staggerReveal(gntSec, 0); }
      }
      return;
    }

    if (key === 'witness_groups') {
      _fill('ms-families-section', 'ms-families-body', _groupsHtml(data), true);
    }

    if (key === 'other_witnesses') {
      _fill('other-witnesses-section', 'other-witnesses-body', _otherHtml(data), true);
    }

    if (key === 'variant_register') {
      _fill('variant-section', 'variant-body', _variantsHtml(Array.isArray(data) ? data : []), true);
    }

    if (key === 'disputed_passage') {
      _fill('disputed-section', 'disputed-body', _disputedHtml(data), true);
    }

    if (key === 'synthesis') {
      var synText = typeof data === 'string' ? data : (data && (data.synthesis || data.plain || ''));
      var synEl  = document.getElementById('synthesis-body');
      var synSec = document.getElementById('synthesis-section');
      if (synEl) synEl.textContent = synText || '';
      if (synSec && synText) { synSec.style.display = ''; staggerReveal(synSec, 0); }
    }

    if (key === 'assessment') {
      var a = data || {};
      var aHtml = '';
      if (a.title)    aHtml += '<h3 class="bc-title">' + esc(a.title) + '</h3>';
      if (a.plain)    aHtml += '<p class="bc-plain">' + esc(a.plain) + '</p>';
      if (a.reasoning) aHtml += '<p>' + esc(a.reasoning) + '</p>';
      if (a.recommended_reading) aHtml += '<p><strong>' + esc(_t('nt_recommended_edition', 'Recommended edition')) + ':</strong> ' + esc(a.recommended_reading) + '</p>';
      if (a.open_questions) aHtml += '<p><strong>' + esc(_t('nt_open_questions', 'Open questions')) + ':</strong> ' + esc(a.open_questions) + '</p>';
      if (typeof a.confidence === 'number') {
        aHtml += '<div class="confidence-bar"><div class="confidence-fill" style="width:' + (a.confidence * 100).toFixed(0) + '%"></div></div>';
      }
      var bibBodyEl = document.getElementById('bibcrit-body');
      var bibSecEl  = document.getElementById('bibcrit-assessment');
      if (bibBodyEl) bibBodyEl.innerHTML = aHtml;
      if (bibSecEl)  { bibSecEl.style.display = ''; staggerReveal(bibSecEl, 0); }
    }
  }

  function _finalize(data) {
    _partialData = Object.assign(_partialData, data || {});
    _hideCompactSpinner();
    renderResult(_partialData);
  }

  function analyze(ref) {
    if (!ref) return;
    if (window.BibCrit_requireVerse && window.BibCrit_requireVerse(ref)) return;
    _currentRef      = ref;
    _finalHandled    = false;
    _partialData     = {};
    _sectionReceived = false;

    if (emptyState) emptyState.style.display = 'none';

    // Compact spinner strip at top
    if (_timer) clearInterval(_timer);
    if (loadState) {
      loadState.classList.add('is-compact');
      loadState.style.display = 'block';
    }
    if (loadStep) loadStep.textContent = window.t ? window.t('step_generating', 'Analyzing \u2014 this may take 40\u201360 seconds\u2026') : 'Analyzing \u2014 this may take 40\u201360 seconds\u2026';
    if (loadTimer) {
      var s = 0; loadTimer.textContent = '';
      _timer = setInterval(function () { loadTimer.textContent = (++s) + 's'; }, 1000);
    }

    // Show heading and results immediately
    if (heading) {
      heading.innerHTML = '<span class="ph-ref">' + ref + '</span>';
      heading.style.display = '';
    }
    if (results) results.style.display = 'block';

    // Hide non-skeleton sections
    ['other-witnesses-section', 'variant-section', 'disputed-section', 'bibcrit-assessment', 'export-row'].forEach(function (id) {
      var el = document.getElementById(id);
      if (el) el.style.display = 'none';
    });

    _renderSkeleton();

    var lang = new URLSearchParams(window.location.search).get('lang') || 'en';
    var url  = '/api/nt-text/stream?ref=' + encodeURIComponent(ref) + '&lang=' + lang;
    var es   = new EventSource(url);

    es.onmessage = function (e) {
      try {
        var msg = JSON.parse(e.data);
        if (msg.type === 'step') {
          if (loadStep) loadStep.textContent = msg.msg;
        } else if (msg.type === 'section') {
          _renderSection(msg.key, msg.data);
        } else if (msg.type === 'done') {
          _finalHandled = true;
          es.close();
          if (_sectionReceived) {
            _finalize(msg.data);
          } else {
            _hideCompactSpinner();
            renderResult(msg.data);
          }
        } else if (msg.type === 'error') {
          _finalHandled = true;
          es.close(); _hideCompactSpinner(); showToast(msg.msg || 'Error', 5000);
        }
      } catch (_) {}
    };

    es.onerror = function () {
      if (_finalHandled) return;
      es.close(); _hideCompactSpinner();
      showToast(window.t ? window.t('err_connection', 'Connection error') : 'Connection error', 5000);
    };
  }

  window.ntText = { analyze: analyze };
}());
