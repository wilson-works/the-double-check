(function () {
  'use strict';
  var el = DC.el, $ = DC.$;

  function table(cls, head, rows) {
    var t = el('table', 'w-table ' + cls), tr = el('tr');
    head.forEach(function (h) { var th = el('th', null, h); th.scope = 'col'; tr.appendChild(th); });
    var thead = el('thead'); thead.appendChild(tr); t.appendChild(thead);
    var body = el('tbody');
    rows.forEach(function (r) {
      Array.prototype.forEach.call(r.children, function (td, i) { td.setAttribute('data-col', head[i]); });
      body.appendChild(r);
    });
    t.appendChild(body);
    var box = el('div', 'w-box');
    box.appendChild(t);
    return box;
  }
  function plural(n, one, many) { return n + ' ' + (n === 1 ? one : many); }

  function stayIn(prefix, widget) {
    var was = Array.prototype.map.call(document.querySelectorAll('[data-focus^="' + prefix + '"]'), function (e) { return e.dataset.focus; });
    return function (key) {
      var at = was.indexOf(key), order = was.slice(at + 1).concat(was.slice(0, at).reverse());
      for (var i = 0; i < order.length; i++) {
        var e = document.querySelector('[data-focus="' + order[i].replace(/"/g, '') + '"]');
        if (e) return e;
      }
      return $(widget);
    };
  }

  var FIELDS = [['id_misses', 'ID misses'], ['name_misses', 'Name misses'], ['wrong_mask_rate', 'Wrong masks per 10,000'],
    ['amounts_right', 'Amounts right'], ['unreadable', 'Unreadable']];
  var UP_IS_BETTER = { amounts_right: true };
  var score = null, docs = null, docsError = null;
  function docsFailed() { return 'The documents could not be read: ' + docsError + (/[.!?]$/.test(docsError) ? '' : '.'); }

  function kindName(k) { return k === 'all' ? 'All kinds' : k.toUpperCase(); }
  function kindOrder(a, b) { return a === 'all' ? 1 : b === 'all' ? -1 : a.localeCompare(b); }
  function hasCard(s) { return s && (s.state === 'one' || s.state === 'ready') && s.after; }

  function cardNote(s) {
    if (s && s.state === 'ready') return '';
    if (s && s.state === 'one') return DCWords.scoreNote(s);
    return DCWords.NONE;
  }
  function drawCard() {
    var box = $('card'), s = score;
    box.textContent = '';
    if (s === null || docs === null) { box.appendChild(el('p', 'w-empty', 'Loading')); return; }
    var empty = !docsError && !docs.length && !hasCard(s);

    $('score-sub').hidden = empty;
    $('score-more').hidden = empty;
    $('score-set').textContent = hasCard(s) && s.set_id ? 'Set ' + DC.short(s.set_id) : '';
    if (empty) { box.appendChild(el('p', 'w-empty', 'Nothing is scored yet: no document has been dropped.')); return; }
    if (docsError) box.appendChild(el('p', 'w-note', docsFailed()));
    if (s.error) { box.appendChild(el('p', 'w-note', 'The scorecard could not be read: ' + s.error)); return; }
    var note = cardNote(s);
    if (note) box.appendChild(el('p', 'w-note', note));
    if (!hasCard(s)) return;
    if (s.state === 'ready') {
      var line = el('p', 'w-verdict'), v = s.verdict || 'no change';
      line.appendChild(el('span', 'verdict v-' + v.replace(' ', ''), v === 'refused' ? 'Not compared' : v));
      line.appendChild(document.createTextNode(s.allowed === 'yes' ? ' · this change may be put in use.' : ' · this change is kept but not put in use.'));
      box.appendChild(line);
    }
    var before = s.before || {}, rows = [];
    Object.keys(s.after).sort(kindOrder).forEach(function (k) {
      var tr = el('tr'), b = before[k], a = s.after[k];
      tr.appendChild(el('td', 'kind', kindName(k)));
      FIELDS.forEach(function (f) {
        var was = b ? b[f[0]] : null, now = a[f[0]], cls = '';
        if (was != null && now !== was) cls = (now > was) === !!UP_IS_BETTER[f[0]] ? 'better' : 'worse';
        var txt = (was == null ? '' : was + ' → ') + now + (f[0] === 'amounts_right' && a.amounts_planted ? ' of ' + a.amounts_planted : '');
        var td = el('td', 'num' + (cls ? ' ' + cls : ''), txt);
        if (cls) td.setAttribute('aria-label', txt + ', ' + cls);
        tr.appendChild(td);
      });
      rows.push(tr);
    });
    box.appendChild(table('card', ['Kind'].concat(FIELDS.map(function (f) { return f[1]; })), rows));
    if (s.changes && s.changes.length) {
      var ul = el('ul', 'w-changes');
      s.changes.forEach(function (c) {
        ul.appendChild(el('li', null, String(c.what).replace(/_/g, ' ') + ' (' + kindName(c.kind) + '): ' + c.was + ' to ' + c.now + ', ' + c.direction + '.'));
      });
      box.appendChild(ul);
    }
    if (s.why && s.state === 'ready') box.appendChild(el('p', 'w-sub', String(s.why).replace(/_/g, ' ')));
  }
  function drawHeld() {
    var held = docs.filter(function (d) { return d.held_back; }), body = $('held-rows');
    $('held-sum').textContent = held.length + ' of ' + plural(docs.length, 'document is', 'documents are') + ' kept as a test. Each was picked by chance when it was dropped, and stays one. Test files show how well Double Check does and never teach it.';
    body.textContent = '';
    held.forEach(function (d) {
      var tr = el('tr');
      tr.appendChild(el('td', 'name', d.name));
      tr.appendChild(el('td', 'mono', DC.short(d.sha256)));
      Array.prototype.forEach.call(tr.children, function (td, i) { td.setAttribute('data-col', i ? 'Fingerprint' : 'Document'); });
      body.appendChild(tr);
    });
    if (!held.length) { var tr = el('tr'), td = el('td', null, 'No test files yet.'); td.colSpan = 2; tr.appendChild(td); body.appendChild(tr); }
  }
  function loadScore() {
    DC.get('score').then(function (s) { score = s || {}; drawCard(); },
      function (err) { score = { error: err.message }; drawCard(); });
    DC.get('docs').then(function (r) { docsError = null; docs = r.documents || []; drawHeld(); drawCard(); },
      function (err) { docsError = String(err.message || err); docs = []; $('held-sum').textContent = docsFailed(); drawCard(); });
  }
  function exportShapes() {
    var b = $('export');
    b.setAttribute('aria-disabled', 'true');
    $('export-status').textContent = 'Writing the report.';
    DC.post('export', {}).then(function (rep) {
      b.removeAttribute('aria-disabled');
      var t = rep.totals || {};
      $('export-status').textContent = 'Written: ' + plural(t.edits || 0, 'change', 'changes') + ' from ' + plural(t.documents || 0, 'document.', 'documents.');
      var box = $('shapes');
      box.textContent = '';
      var rows = (rep.shapes || []).map(function (s) {
        var tr = el('tr');
        [s.miss.replace('_', ' '), s.kind, (s.groups || []).join(' · ') || 'none', (s.separators || []).join(', ') || 'none', s.label, s.page_kind, String(s.count)]
          .forEach(function (v) { tr.appendChild(el('td', null, v)); });
        return tr;
      });
      if (!rows.length) { box.appendChild(el('p', 'w-empty', 'No changes yet on documents that teach. Mark some on the Review screen.')); return; }
      box.appendChild(table('shapes', ['Miss', 'Kind', 'Digit groups', 'Separators', 'Label', 'File', 'Count'], rows));
    }, function (err) { b.removeAttribute('aria-disabled'); $('export-status').textContent = 'Not written: ' + err.message; });
  }

  var show = 'open', findings = null;

  function op(sha, body, words) {
    DC.post('docs/' + sha + '/findings', body).then(function () { $('save-status').textContent = words; loadFindings(); },
      function (err) { $('save-status').textContent = 'Not saved: ' + err.message; });
  }
  function drawFindings() {
    var near = stayIn('fx:', 'w-findings');
    DC.keepFocus(function () {
      var list = $('f-list'), shown = 0, open = 0, all = 0;
      list.textContent = '';
      findings.documents.forEach(function (d) {
        all += d.items.length;
        var items = d.items.filter(function (f) { if (f.status === 'open') open++; return show === 'all' || f.status === show; });
        if (!items.length) return;
        shown += items.length;
        var grp = el('div', 'w-group');
        var h = el('h3', 'w-doc', d.name);
        h.appendChild(el('span', 'w-doc-sub', d.doc_kind_label || 'Kind not set'));
        grp.appendChild(h);
        var ul = el('ul', 'w-rows');
        items.forEach(function (f) {
          var li = el('li', 'w-row'), st = el('span', 'status-word');
          st.appendChild(el('span', 'dot ' + (f.status === 'fixed' ? 'd-fixed' : 'd-open')));
          st.appendChild(document.createTextNode((f.status === 'fixed' ? 'FIXED' : 'OPEN') + ' · PAGE ' + (f.picture || f.page || '?')));
          li.appendChild(st);
          var acts = el('span', 'w-row-acts');
          var go = el('a', 'link', 'Open the page');
          go.href = DC.link('index.html', { doc: d.sha256, page: f.picture || f.page || 1 });
          go.setAttribute('aria-label', 'Open page ' + (f.picture || f.page) + ' of ' + d.name);
          acts.appendChild(go);
          var t = el('button', 'link', f.status === 'fixed' ? 'Open again' : 'Mark fixed');
          t.type = 'button'; t.dataset.focus = 'fx:' + d.sha256 + ':' + f.id;
          t.addEventListener('click', function () { op(d.sha256, { op: f.status === 'fixed' ? 'open' : 'fixed', id: f.id }, f.status === 'fixed' ? 'Opened again.' : 'Marked fixed.'); });
          acts.appendChild(t);
          li.appendChild(acts);
          var w = el('span', 'w-what');
          w.appendChild(el('b', null, findings.kinds[f.kind] || f.kind));
          if (f.box) w.appendChild(document.createTextNode(' (a box on the page)'));
          li.appendChild(w);
          if (f.note) li.appendChild(el('span', 'w-text', f.note));
          li.appendChild(el('span', 'w-when', (f.saved_at ? 'Saved for the team ' + f.saved_at.slice(0, 10) + '. ' : '') + 'Noted ' + String(f.at).slice(0, 16).replace('T', ' ') + ' CDT by ' + f.who + '.'));
          ul.appendChild(li);
        });
        grp.appendChild(ul);
        list.appendChild(grp);
      });

      var none = !all;
      $('f-show').hidden = none;
      $('f-save-row').hidden = none;
      list.classList.toggle('is-empty', none || !shown);
      if (none) list.appendChild(el('p', 'w-empty', 'No notes yet: on the Review screen, press Note a problem beside a page.'));
      else if (!shown) list.appendChild(el('p', 'w-empty', show === 'fixed' ? 'No fixed notes yet.' : 'No open notes: every note is marked fixed.'));
      $('f-sum').textContent = none ? '' : plural(open, 'open note', 'open notes');
      document.querySelectorAll('#f-show [data-show]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.dataset.show === show)); });
    }, near, function () { return $('w-findings'); });
  }
  function loadFindings() {
    DC.get('findings').then(function (r) { findings = { documents: r.documents || [], kinds: r.kinds || {} }; drawFindings(); },
      function (err) { $('f-list').textContent = 'Can\'t reach Double Check: ' + err.message; });
  }
  function saveFindings() {
    $('save-status').textContent = 'Saving.';
    DC.post('findings/save', {}).then(function (r) {
      $('save-status').textContent = r.saved ? 'Saved ' + plural(r.saved, 'note', 'notes') + ' for the team as ' + r.file + '.' : 'Nothing new to save: every open note was saved before.';
      loadFindings();
    }, function (err) { $('save-status').textContent = 'Not saved: ' + err.message; });
  }

  var LISTS = [['mask', 'Words to mask'], ['keep', 'Words to keep readable'], ['notes', 'Notes']];
  var kinds = null;

  function remove(kind, list, index, words) {
    DC.post('library/remove', { kind: kind, list: list, index: index }).then(function () { $('l-status').textContent = 'Removed ' + words + '.'; loadLibrary(); },
      function (err) { $('l-status').textContent = 'Not removed: ' + err.message; });
  }
  function drawLibrary() {
    var near = stayIn('rm:', 'w-library');
    DC.keepFocus(function () {
      var list = $('l-list'), total = 0;
      list.textContent = '';
      var filled = 0;
      kinds.forEach(function (k) { var n = k.mask.length + k.keep.length + k.notes.length; total += n; if (n) filled++; });

      $('l-about').hidden = !total;
      list.classList.toggle('is-empty', !total);
      $('l-sum').textContent = total ? plural(total, 'item', 'items') + ' in ' + plural(filled, 'kind', 'kinds') : '';
      if (!total) { list.appendChild(el('p', 'w-empty', 'Nothing taught yet: on the Review screen, set the kind of document and mask or un-mask words.')); return; }
      kinds.forEach(function (k) {
        var n = k.mask.length + k.keep.length + k.notes.length;
        var grp = el('div', 'w-group');
        var h = el('h3', 'w-doc', k.label);
        h.appendChild(el('span', 'w-doc-sub', plural(n, 'item', 'items')));
        grp.appendChild(h);
        if (!n) grp.appendChild(el('p', 'w-empty', 'Nothing taught for this kind now.'));
        LISTS.forEach(function (l) {
          var items = k[l[0]];
          if (!items.length) return;
          grp.appendChild(el('h4', 'w-list-h', l[1]));
          var ul = el('ul', 'w-rows');
          items.forEach(function (e, i) {
            var li = el('li', 'w-row');
            var what = el('span', 'w-what');
            what.appendChild(el('span', 'code' + (e.label ? ' c-' + DC.fam(e.label) : ''), e.label || (l[0] === 'keep' ? 'KEEP' : 'NOTE')));
            what.appendChild(el('span', 'w-taught', e.text));
            li.appendChild(what);
            var b = el('button', 'link danger', 'Remove');
            b.type = 'button'; b.dataset.focus = 'rm:' + k.kind + ':' + l[0] + ':' + i;
            b.setAttribute('aria-label', 'Remove "' + e.text.slice(0, 40) + '" from ' + l[1].toLowerCase());
            b.addEventListener('click', function () { remove(k.kind, l[0], i, '"' + e.text.slice(0, 40) + '"'); });
            var acts = el('span', 'w-row-acts');
            acts.appendChild(b);
            li.appendChild(acts);
            li.appendChild(el('span', 'w-when', 'Taught ' + String(e.at || '').slice(0, 16).replace('T', ' ') + ' CDT, from page ' + String(e.from || '').split(':')[1] + ' of a document.'));
            ul.appendChild(li);
          });
          grp.appendChild(ul);
        });
        list.appendChild(grp);
      });
    }, near, function () { return $('w-library'); });
  }
  function loadLibrary() {
    DC.get('library').then(function (r) { kinds = r.kinds || []; drawLibrary(); },
      function (err) { $('l-list').textContent = 'Can\'t reach Double Check: ' + err.message; });
  }

  function start() {
    DC.nav('performance');

    if (DC.FIXTURE) DC.fake.get = (function (base) {
      return function (path) { return path === 'score' ? { state: 'none' } : base(path); };
    })(DC.fake.get);
    $('export').addEventListener('click', function () { if ($('export').getAttribute('aria-disabled') !== 'true') exportShapes(); });
    document.querySelectorAll('#f-show [data-show]').forEach(function (b) {
      b.addEventListener('click', function () { show = b.dataset.show; if (findings) drawFindings(); });
    });
    $('save').addEventListener('click', saveFindings);
    loadScore();
    loadFindings();
    loadLibrary();
    DC.readout();
    setInterval(DC.readout, 2000);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
