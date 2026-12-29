(function () {
  'use strict';
  var MONEY = /^\(?-?\$?\s*-?[\d,]*\.?\d+\)?(?:\s*(?:CR|DR|-))?$/i;

  function cents(v) {
    if (typeof v === 'number') return isFinite(v) ? Math.round(v * 100) : null;
    var s = String(v == null ? '' : v).trim();
    if (!s || !MONEY.test(s)) return null;
    var neg = /^\(|^-|-\s*$|\bDR$|^\$?\s*-/i.test(s.replace(/\s+CR$/i, ''));
    var n = parseFloat(s.replace(/[^\d.]/g, ''));
    return isFinite(n) ? (neg ? -1 : 1) * Math.round(n * 100) : null;
  }
  function money(c) {
    var s = (Math.abs(c) / 100).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    return (c < 0 ? '-' : '') + s;
  }
  function shown(v) { return v == null || v === '' ? '' : DC.saidIn(String(v)); }
  function total(rows, amountOf) {
    var sum = 0, odd = 0;
    rows.forEach(function (r) { var c = amountOf(r).c; if (c == null) odd += 1; else sum += c; });
    return { sum: sum, odd: odd };
  }
  function totalWords(t) {
    return money(t.sum) + (t.odd ? ' (' + t.odd + (t.odd === 1 ? ' amount is' : ' amounts are') + ' not a plain figure and not added)' : '');
  }
  var FIGURE = /\d\.\d{2}(?!\d)/;
  function has(b) { return !!b && typeof b.x === 'number'; }

  window.DCFigures = function (api) {
    var el = DC.el, S = api.S, H = {};
    var undo = null;
    var PHONE = window.matchMedia ? window.matchMedia('(max-width: 600px)') : { matches: false };

    function rowsOf(pg) { return pg.flagged ? [] : (pg.rows || []).map(function (r) { return Object.assign({ pg: pg }, r); }); }
    function leftOut() { return S.doc.meta.text_left_out_pages || []; }

    function amountOf(r) {
      var c0 = cents(r.amount), got = { c: c0, text: shown(r.amount), fixed: false };
      if (c0 == null || !S.history) return got;
      var line = (r.pg.lines || [])[r.line] || '';
      DC.effective(S.history).live.forEach(function (e) {
        if (e.op !== 'fix_amount' || e.page !== r.pg.n || e.line !== r.line || got.fixed) return;
        var was = cents(line.slice(e.start, e.end)), now = cents(e.value);
        if (was == null || now == null || Math.abs(was) !== Math.abs(c0)) return;
        var c = (was < 0 || now < 0) ? now : (c0 < 0 ? -Math.abs(now) : Math.abs(now));
        got = { c: c, text: (c / 100).toFixed(2), fixed: true, read: shown(r.amount) };
      });
      return got;
    }

    function mapKey() { return S.doc.meta.sha256 + ':' + S.history.length; }
    function loadMap() {
      var key = mapKey();
      if (S.figMap && S.figMap.key === key) return;
      S.figMap = { key: key, data: null, error: null };
      DC.get('docs/' + S.doc.meta.sha256 + '/map').then(function (m) {
        if (!S.figMap || S.figMap.key !== key) return;
        S.figMap.data = m;
        if (waiting && lastHost && S.view === 'figures') { waiting = false; draw(lastHost); return; }
        if (S.figSel) light(false);
      }, function (err) {
        if (!S.figMap || S.figMap.key !== key) return;
        S.figMap.error = err.message || 'no answer'; if (S.figSel) light(false);
      });
    }
    function spotOf(n, line, start) {
      if (start != null) {
        var vals = (S.figMap && S.figMap.data && S.figMap.data.values) || [];
        for (var j = 0; j < vals.length; j++) {
          var f = vals[j];
          if (f.copy_page === n && f.line === line && f.start === start) return has(f) ? { page: f.page, amount: f } : { why: f.why || 'the map gives none' };
        }
        return null;
      }
      var rows = (S.figMap && S.figMap.data && S.figMap.data.rows) || [];
      for (var i = 0; i < rows.length; i++) if (rows[i].copy_page === n && rows[i].copy_line === line) return rows[i];
      return null;
    }
    function viewKey(v) { return String(v.pic || (v.pages[0] || {}).n || 0) + (v.loose ? '-loose' : ''); }

    function placeBox(node, b, pad) {
      node.style.left = 'calc(' + (b.x * 100) + '% - ' + pad + 'px)';
      node.style.top = 'calc(' + (b.y * 100) + '% - ' + pad + 'px)';
      node.style.width = 'calc(' + (b.w * 100) + '% + ' + (2 * pad) + 'px)';
      node.style.height = 'calc(' + (b.h * 100) + '% + ' + (2 * pad) + 'px)';
    }
    function words(spot) {
      if (S.figMap && S.figMap.error) return 'Where this line sits could not be found: ' + S.figMap.error + '.';
      if (!S.figMap || !S.figMap.data) return 'Finding where this line sits on the page...';
      if (!spot) return S.figSel && S.figSel.start != null ? 'This figure has no spot on the picture.' : 'This line has no spot on the picture: it is not among the lines a send for books writes.';
      if (spot.why) return 'This line has no spot on the picture: ' + spot.why + '.';
      var a = amountBox(spot), said;
      if (spot.changed) said = has(a) ? 'A person changed this amount; the outline shows where the figure as first read sits on the picture of page ' + spot.page + '.'
        : 'A person changed this amount, and the figure as first read has no spot on the picture: ' + (a.why || 'the map gives none') + '.';
      else if (has(a)) said = 'Its amount is outlined on the picture of page ' + spot.page + '.';
      else said = 'Its amount has no spot on the picture: ' + (a.why || 'the map gives none') + '.';
      if (has(spot.date)) said += ' The dashed outline is its date.';
      if (has(spot.line)) said += ' The shaded band is its line, as the scan reader saw it.';
      return said;
    }

    function amountBox(spot) { return (spot.changed ? spot.original : spot.amount) || {}; }
    function marks(spot) {
      return [['line', spot.line, 'fig-band', 0], ['date', spot.date, 'fig-date', 1], ['amount', amountBox(spot), 'fig-spot', 2]]
        .filter(function (k) { return has(k[1]); });
    }
    function clear() {
      Object.keys(H).forEach(function (k) {
        var h = H[k];
        if (h.ov) h.ov.textContent = '';
        if (h.note) { h.go.hidden = true; h.x.hidden = true; h.say.textContent = ''; wait(h.zoom); h.note.classList.remove('open', 'up'); h.note.style.top = ''; }
      });
      document.querySelectorAll('#figures tr.on').forEach(function (tr) { tr.classList.remove('on'); });
      document.querySelectorAll('#figures .rowgo[aria-pressed="true"]').forEach(function (b) { b.setAttribute('aria-pressed', 'false'); });
    }

    function wait(zoom) { zoom.textContent = ''; zoom.appendChild(el('p', 'fig-zoom-wait', 'The amount of the line you press shows here, larger.')); }

    function closeUp(zoom, spot, got) {
      var x0 = 1, y0 = 1, x1 = 0, y1 = 0;
      got.forEach(function (k) { var b = k[1]; x0 = Math.min(x0, b.x); y0 = Math.min(y0, b.y); x1 = Math.max(x1, b.x + b.w); y1 = Math.max(y1, b.y + b.h); });
      var mid = (x0 + x1) / 2, half = Math.max(0.16, (x1 - x0) / 2 + 0.04), cy = (y0 + y1) / 2;
      x0 = Math.max(0, mid - half); x1 = Math.min(1, mid + half);
      zoom.textContent = '';
      var size = ((S.figMap.data.pages || {})[String(spot.page)] || {}).size_pt, tall = size ? size[1] / size[0] : 792 / 612;
      var wide = zoom.clientWidth / (x1 - x0), high = wide * tall, slot = zoom.clientHeight;
      var page = el('div', 'fig-zoom-page'), img = el('img'), ov = el('div', 'fig-ov');
      page.style.width = wide + 'px'; page.style.height = high + 'px';
      page.style.left = (-x0 * wide) + 'px'; page.style.top = Math.min(0, Math.max(slot - high, slot / 2 - cy * high)) + 'px';
      img.alt = ''; img.draggable = false; img.src = DC.picture(S.doc.meta.sha256, spot.page);
      page.appendChild(img);
      var masks = el('div', 'fig-masks');
      api.masks(spot.page).forEach(function (n) { masks.appendChild(n); });
      page.appendChild(masks);
      got.forEach(function (k) { var box = el('div', k[2]); placeBox(box, k[1], k[3] + 1); ov.appendChild(box); });
      page.appendChild(ov);
      zoom.appendChild(page);
    }
    function paint(scroll) {
      clear();
      var sel = S.figSel;
      if (!sel) return;
      var go = document.querySelector('#figures .rowgo[data-focus="' + focusOf(sel) + '"]');
      if (go) { go.setAttribute('aria-pressed', 'true'); go.closest('tr').classList.add('on'); }
      var spot = spotOf(sel.n, sel.line, sel.start), home = H[sel.view];
      if (home && home.note) { home.go.hidden = false; home.x.hidden = false; home.say.textContent = words(spot); home.zoom.textContent = ''; home.note.classList.add('open'); }
      if (!spot || !spot.page) return;
      var h = H[String(spot.page)], got = marks(spot), first = null;
      if (!h || !h.ov) return;
      got.forEach(function (k) {
        var box = el('div', k[2]);
        placeBox(box, k[1], k[3]);
        h.ov.appendChild(box);
        if (k[0] === 'amount' || !first) first = box;
      });
      if (got.length && home && home.zoom) { closeUp(home.zoom, spot, got); return; }
      if (scroll && first) {
        var r = first.getBoundingClientRect(), bench = document.getElementById('bench'), b = bench ? bench.getBoundingClientRect() : { top: 0, bottom: innerHeight };
        if (r.top < b.top || r.bottom > b.bottom) first.scrollIntoView({ block: 'center', inline: 'nearest' });
      }
    }

    function keepStill(tr, top) {
      var d = tr.getBoundingClientRect().top - top, bench = document.getElementById('bench');
      if (Math.abs(d) < 1) return;
      if (bench && bench.scrollHeight > bench.clientHeight) bench.scrollTop += d; else window.scrollBy(0, d);
    }

    function barBottom() { var bar = document.querySelector('#bench .viewbar'); return bar ? Math.max(0, bar.getBoundingClientRect().bottom) : 0; }
    function place() {
      var bar = document.querySelector('#bench .viewbar'), fig = document.getElementById('figures');
      if (fig && bar) fig.style.setProperty('--bar-h', bar.offsetHeight + 'px');
      var sel = S.figSel, home = sel && H[sel.view];
      if (!home || !home.note || !PHONE.matches) return;
      var go = document.querySelector('#figures .rowgo[data-focus="' + focusOf(sel) + '"]'), tr = go && go.closest('tr');
      if (!tr) return;
      var note = home.note, r = tr.getBoundingClientRect(), nh = note.offsetHeight, top = barBottom() + 8, low = innerHeight - 8 - nh;
      if (r.bottom <= low) return;
      if (r.top - 8 >= top + nh) { note.classList.add('up'); note.style.top = top + 'px'; return; }
      window.scrollBy(0, r.bottom - low + 8);
    }
    function show(tr, top, scroll) { paint(scroll); if (tr) keepStill(tr, top); place(); }
    function light(scroll) { show(null, 0, scroll); }
    window.addEventListener('resize', function () { if (S.figSel && S.view === 'figures') light(false); });
    window.addEventListener('scroll', function () {
      var up = document.querySelector('#figures .money-where.up');
      if (up) up.style.top = (barBottom() + 8) + 'px';
    }, { passive: true });
    function focusOf(sel) { return 'fig:' + sel.n + ':' + sel.line + (sel.start != null ? ':' + sel.start : ''); }
    function press(v, pg, r, tr, top) {
      var same = S.figSel && S.figSel.n === pg.n && S.figSel.line === r.line && S.figSel.start === r.start;
      S.figSel = same ? null : { n: pg.n, line: r.line, start: r.start, view: viewKey(v) };
      show(tr, top, true);
    }

    function table(v, rows, pg) {
      var t = el('table', 'money');
      var cap = el('caption', 'sr', 'Lines with a date and an amount on ' + api.label(v).toLowerCase());
      t.appendChild(cap);
      var head = el('thead'), hr = el('tr');
      [['Date', ''], ['Description', ''], ['Amount', 'num'], ['Balance', 'num']].forEach(function (c) {
        var th = el('th', c[1], c[0]); th.scope = 'col'; hr.appendChild(th);
      });
      head.appendChild(hr); t.appendChild(head);
      var body = el('tbody');
      rows.forEach(function (r) {

        var tr = el('tr', 'go'), go = el('button', 'rowgo', shown(r.date) || 'Line ' + (r.line + 1));
        var a = amountOf(r), c = a.c;
        go.type = 'button';
        go.dataset.focus = 'fig:' + pg.n + ':' + r.line;
        go.setAttribute('aria-pressed', 'false');
        go.setAttribute('aria-label', [shown(r.date) || 'No date', shown(r.description), a.text].filter(Boolean).join(', ')
          + (a.fixed ? ' (changed by a person)' : '') + ', line ' + (r.line + 1) + ': show where its amount is on the page picture');
        tr.addEventListener('click', function (e) {
          var top = tr.getBoundingClientRect().top;
          if (e.detail > 1) {
            if (e.detail === 2 && undo) { S.figSel = undo.sel; show(tr, top, false); }
            undo = null;
            return;
          }
          var picked = window.getSelection && String(window.getSelection());
          if (picked && e.target !== go) return;
          undo = { sel: S.figSel };
          press(v, pg, r, tr, top);
          if (e.target !== go) go.focus({ preventScroll: true });
        });
        var td0 = el('td'); td0.appendChild(go); tr.appendChild(td0);
        tr.appendChild(el('td', 'desc', shown(r.description)));
        var am = el('td', 'num' + (c != null && c < 0 ? ' out' : '') + (c == null ? ' odd' : '') + (a.fixed ? ' fixed' : ''), a.text);
        if (c == null && a.text) am.title = 'Not a plain figure: not added to the total';
        if (a.fixed) am.appendChild(el('span', 'was', 'changed by a person; read as ' + a.read));
        tr.appendChild(am);
        tr.appendChild(el('td', 'num bal', shown(r.balance)));
        if (r.reading) tr.title = 'Read from: ' + r.reading;
        body.appendChild(tr);
      });
      t.appendChild(body);
      var foot = el('tfoot'), fr = el('tr'), t0 = total(rows, amountOf);
      var lab = el('th', null, 'Page total, ' + rows.length + (rows.length === 1 ? ' line' : ' lines'));
      lab.scope = 'row'; lab.colSpan = 2;
      fr.appendChild(lab);
      fr.appendChild(el('td', 'num', money(t0.sum)));
      fr.appendChild(el('td', 'num bal', t0.odd ? t0.odd + ' not added' : ''));
      foot.appendChild(fr); t.appendChild(foot);
      return t;
    }

    var LAYOUT_TAIL = /,*\s*f\d+ p\d+ r\d+\s*$/, AT = /@[a-z]\b,?/g;
    function plain(line) { return String(line || '').replace(LAYOUT_TAIL, '').replace(AT, '').replace(/^"|"$/g, '').replace(/,+$/, '').trim(); }

    function tidy(line) {
      return plain(line).replace(/\$?\(?-?\d[\d,]*\.\d{2}\)?/g, ' ').replace(/["\u201c\u201d]/g, ' ')
        .replace(/\s*,[\s,]*/g, ', ').replace(/\s+/g, ' ').replace(/^[\s,\/$]+|[\s,\/$]+$/g, '').replace(/\s\d{1,3}$/, '');
    }
    function figuresOf(pg) {
      var vals = (S.figMap && S.figMap.data && S.figMap.data.values) || [];
      return vals.filter(function (f) { return f.copy_page === pg.n; }).map(function (f) {
        var line = pg.lines[f.line] || '', text = line.slice(f.start, f.end);
        var own = tidy(line.slice(0, f.start) + ' ' + line.slice(f.end));
        var label = /[A-Za-z]{3}/.test(own) ? own : tidy(pg.lines[f.line - 1] || '') || 'Line ' + (f.line + 1);
        return { line: f.line, start: f.start, amount: text, description: label, placed: has(f) };
      });
    }
    function figTable(v, figs, pg) {
      var t = el('table', 'money figs');
      t.appendChild(el('caption', 'sr', 'Figures on ' + api.label(v).toLowerCase()));
      var head = el('thead'), hr = el('tr');
      [['What it is', ''], ['Figure', 'num']].forEach(function (c) { var th = el('th', c[1], c[0]); th.scope = 'col'; hr.appendChild(th); });
      head.appendChild(hr); t.appendChild(head);
      var body = el('tbody');
      figs.forEach(function (r) {
        var tr = el('tr', 'go'), go = el('button', 'rowgo', r.description);
        go.type = 'button';
        go.dataset.focus = focusOf({ n: pg.n, line: r.line, start: r.start });
        go.setAttribute('aria-pressed', 'false');
        go.setAttribute('aria-label', r.description + ', ' + r.amount + ': show where it is on the page picture');
        tr.addEventListener('click', function () { press(v, pg, r, tr, tr.getBoundingClientRect().top); });
        var td0 = el('td', 'desc'); td0.appendChild(go); tr.appendChild(td0);
        var c = cents(r.amount);
        tr.appendChild(el('td', 'num' + (r.placed ? '' : ' odd'), c == null ? r.amount : money(c)));
        body.appendChild(tr);
      });
      t.appendChild(body);
      return t;
    }
    var lastHost = null, waiting = false;

    function noteFor(key) {
      var note = el('div', 'money-where'), say = el('p', 'money-where-say'), text = el('button', 'btn money-where-go', 'Show this line in the text');
      var zoom = el('div', 'fig-zoom');
      zoom.setAttribute('aria-hidden', 'true');
      wait(zoom);
      say.setAttribute('role', 'status');
      text.type = 'button'; text.hidden = true;
      text.addEventListener('click', function () { if (S.figSel) api.showLine(S.figSel.n, S.figSel.line); });
      var shut = el('button', 'btn money-where-x', 'Close');
      shut.type = 'button'; shut.hidden = true;
      shut.addEventListener('click', function () {
        var sel = S.figSel, go = sel && document.querySelector('#figures .rowgo[data-focus="' + focusOf(sel) + '"]');
        S.figSel = null; light(false);
        if (go) go.focus({ preventScroll: true });
      });
      note.appendChild(zoom); note.appendChild(say); note.appendChild(text); note.appendChild(shut);
      H[key] = H[key] || {};
      H[key].note = note; H[key].say = say; H[key].go = text; H[key].zoom = zoom; H[key].x = shut;
      return note;
    }

    function draw(host) {
      lastHost = host;
      host.textContent = '';
      H = {};
      loadMap();
      var all = [];
      S.views.forEach(function (v) { v.pages.forEach(function (p) { all = all.concat(rowsOf(p)); }); });
      var top = el('div', 'money-top'), t = total(all, amountOf);
      top.appendChild(el('p', 'money-sum', all.length
        ? 'This file: ' + all.length + (all.length === 1 ? ' line' : ' lines') + ' with a date and an amount. Total of the amounts: ' + totalWords(t) + '.'
        : (S.figMap && S.figMap.data && (S.figMap.data.values || []).length)
          ? 'This file is not a statement, so its figures are listed page by page. Check each one against the picture.'
          : 'No lines with a date and an amount were found in this file.'));
      if (all.length) top.appendChild(el('p', 'money-hint', 'Check each line against the picture. Press a line to outline its amount on the page picture.'));
      host.appendChild(top);
      S.views.forEach(function (v) {
        var key = viewKey(v);
        var sec = el('section', 'pg money-pg'), id = 'fig-h-' + key;
        sec.setAttribute('aria-labelledby', id);
        var h = el('h2', 'pg-title', api.label(v) + (v.pic ? ' of ' + (S.doc.run.pictures || S.views.length) : ''));
        h.id = id;
        var head = el('div', 'pg-head'); head.appendChild(h); sec.appendChild(head);
        var row = el('div', 'pg-row' + (v.pic ? ' has-pic' : ''));
        if (v.pic) {
          var pic = el('div', 'pic money-pic'), img = el('img'), masks = el('div', 'fig-masks'), ov = el('div', 'fig-ov');
          img.alt = 'Picture of page ' + v.pic; img.loading = 'lazy'; img.draggable = false;
          img.src = DC.picture(S.doc.meta.sha256, v.pic);
          api.masks(v.pic).forEach(function (n) { masks.appendChild(n); });
          masks.setAttribute('aria-hidden', 'true');
          ov.setAttribute('aria-hidden', 'true');
          pic.appendChild(img); pic.appendChild(masks); pic.appendChild(ov); row.appendChild(pic);
          H[String(v.pic)] = H[String(v.pic)] || {};
          H[String(v.pic)].ov = ov;
        }
        var col = el('div', 'money-col'), any = false;
        col.appendChild(noteFor(key));
        v.pages.forEach(function (p) {
          var rows = rowsOf(p);
          if (rows.length) { col.appendChild(table(v, rows, p)); any = true; }
        });
        if (!any && !v.inLoose) {
          if (!S.figMap || !S.figMap.data) { if (!(S.figMap && S.figMap.error)) { waiting = true; col.appendChild(el('p', 'say say-plain', 'Finding the figures on this page...')); any = true; } }
          else v.pages.forEach(function (p) {
            if (p.flagged) return;
            var figs = figuresOf(p);
            if (!figs.length) return;
            col.appendChild(el('p', 'money-hint', figs.length + (figs.length === 1 ? ' figure' : ' figures') + ' on this page. Press one to outline it on the picture.'));
            col.appendChild(figTable(v, figs, p)); any = true;
          });
        }
        if (!any) {
          var read = v.pages.filter(function (p) { return !p.flagged; });
          var said = v.inLoose ? 'Its lines are with the scanned pages read as one piece, after the last page.'
            : !read.length ? 'Nothing was read on this page, so no lines were found.'
            : read.some(function (p) { return p.lines.some(function (l) { return FIGURE.test(l); }); })
              ? 'No lines with a date and an amount were found on this page.'
              : 'This page has no figures.';
          col.appendChild(el('p', 'say ' + (said.indexOf('No lines') === 0 ? 'say-check' : 'say-plain'), said));
        }
        if (v.pic && v.pages.some(function (p) { return p.covers && !p.flagged && p.scanned; }))
          col.insertBefore(el('p', 'say say-plain', 'Masks are shown in the text for scanned pages'), col.firstChild);
        if (leftOut().indexOf(v.pic || (v.pages[0] || {}).n) >= 0 && any)
          col.insertBefore(el('p', 'say say-check', 'This page\'s text is left out, so books does not get these lines.'), col.firstChild);
        row.appendChild(col); sec.appendChild(row);
        host.appendChild(sec);
      });
      if (S.figSel) light(false); else place();
    }

    return { draw: draw, cents: cents };
  };
})();
