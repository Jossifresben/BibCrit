/* BibCrit: where a result came from, shown the same way on every tool page.
 *
 * Self-reported confidence: every badge or bar showing a model's own figure gets
 * the same tooltip, including those added after the page loads.
 *
 * Provenance footer: each tool script opens its own EventSource and handles "done".
 * Rather than repeat this in all of them, EventSource is wrapped here (this file
 * loads before the tool scripts) and the footer reads the same "done" event.
 */
(function () {
  'use strict';

  var LANG = window.BIBCRIT_LANG || document.documentElement.lang || 'en';

  // ── Self-reported confidence ─────────────────────────────────────────────
  // The Peshitta Correspondences page reuses .confidence-badge for probabilities
  // computed by its statistical aligner, so it is left alone.
  var COMPUTED_PAGE = location.pathname.indexOf('/translation-technique') === 0;
  var SELECTOR = '.confidence-badge:not([data-self-reported]),' +
                 '.confidence-bar:not([data-self-reported]),' +
                 '.conf-badge:not([data-self-reported])';

  function labelConfidence() {
    var note = window.t('prov_self_reported', 'Model self-reported, not a calibrated probability.');
    document.querySelectorAll(SELECTOR).forEach(function (el) {
      el.setAttribute('data-self-reported', '');
      el.title = el.title ? el.title + ' — ' + note : note;
      el.setAttribute('aria-label', (el.textContent.trim() + ' ' + note).trim());
    });
  }

  if (!COMPUTED_PAGE && window.MutationObserver) {
    var pending = false;
    new MutationObserver(function () {
      if (pending) return;
      pending = true;
      // A timer, not requestAnimationFrame, which never fires in a background tab
      setTimeout(function () { pending = false; labelConfidence(); }, 50);
    }).observe(document.documentElement, { childList: true, subtree: true });
    document.addEventListener('DOMContentLoaded', labelConfidence);
  }

  // ── Provenance footer ────────────────────────────────────────────────────
  function hasConfidence(value) {
    if (Array.isArray(value)) return value.some(hasConfidence);
    if (!value || typeof value !== 'object') return false;
    return Object.keys(value).some(function (k) {
      return (/confidence$/.test(k) && typeof value[k] === 'number') || hasConfidence(value[k]);
    });
  }

  function formatDate(iso) {
    var d = new Date(iso);
    if (!iso || isNaN(d)) return '';
    return d.toLocaleDateString(LANG, { year: 'numeric', month: 'short', day: 'numeric' });
  }

  function addItem(parent, label, value) {
    if (!value) return;
    var item = document.createElement('span');
    item.className = 'provenance-item';
    item.textContent = label + ' ';
    var code = document.createElement('code');
    code.textContent = value;
    item.appendChild(code);
    parent.appendChild(item);
  }

  function renderProvenance(data, toolSlug) {
    var slot = document.getElementById('provenance-footer');
    if (!slot || !data || !(data.model_version || data.prompt_version)) return;
    slot.innerHTML = '';

    var line = document.createElement('p');
    addItem(line, window.t('prov_model', 'Model:'), data.model_version);
    addItem(line, window.t('prov_prompt', 'Prompt:'),
            data.prompt_version ? toolSlug + ' ' + data.prompt_version : '');
    addItem(line, window.t('prov_date', 'Generated:'), formatDate(data.cached_at));
    var link = document.createElement('a');
    link.href = '/methods?lang=' + encodeURIComponent(LANG) + '#' + location.pathname.replace(/^\/+/, '');
    link.textContent = window.t('prov_how', 'How this tool works');
    line.appendChild(link);
    slot.appendChild(line);

    var notes = [];
    if (LANG === 'es') notes.push(window.t('prov_translated', 'Spanish text is an AI translation of the English result.'));
    if (hasConfidence(data)) notes.push(window.t('prov_confidence_note', "Confidence figures are the model's own estimates, not calibrated probabilities."));
    if (notes.length) {
      var p = document.createElement('p');
      p.className = 'muted';
      p.textContent = notes.join(' ');
      slot.appendChild(p);
    }
    slot.hidden = false;
  }

  var NativeEventSource = window.EventSource;
  if (!NativeEventSource) return;

  function ProvenanceEventSource(url, config) {
    var es = new NativeEventSource(url, config);
    var match = /\/api\/(?:v1\/)?([^/]+)\/stream/.exec(String(url));
    if (match) {
      var slot = document.getElementById('provenance-footer');
      if (slot) slot.hidden = true;   // a new analysis: the old footer no longer applies
      es.addEventListener('message', function (e) {
        var msg;
        try { msg = JSON.parse(e.data); } catch (err) { return; }
        if (msg && msg.type === 'done') renderProvenance(msg.data, match[1]);
      });
    }
    return es;
  }
  ProvenanceEventSource.prototype = NativeEventSource.prototype;
  ['CONNECTING', 'OPEN', 'CLOSED'].forEach(function (k) { ProvenanceEventSource[k] = NativeEventSource[k]; });
  window.EventSource = ProvenanceEventSource;
}());
