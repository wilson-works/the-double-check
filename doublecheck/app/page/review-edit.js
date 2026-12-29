(function () {
  'use strict';

  var AMOUNT = /-?(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}|(?:\$\s?)(?:\d{1,3}(?:,\d{3})+|\d+)|-?\d{1,3}(?:,\d{3})+/g;

  window.DCReviewEdit = function (api) {
    var el = DC.el, $ = DC.$, S = api.S;
    var open = null;

    function amounts(text) {
      var out = [], m;
      AMOUNT.lastIndex = 0;
      while ((m = AMOUNT.exec(text))) {
        var s = m.index, e = s + m[0].length, before = text.charAt(s - 1), after = text.charAt(e);
        if (m[0].charAt(0) === '$') s += m[0].search(/\d/);

        var cents = DC.alone() && /\.\d{2}$/.test(m[0]), parted = DC.alone() && /\.\d{2},$/.test(text.slice(0, s));
        if (m[0].charAt(0) !== '$' && (/[A-Za-z0-9.\/-]/.test(before) || (before === ',' && !parted && /\d/.test(text.charAt(s - 2))))) continue;
        if (/[A-Za-z0-9]/.test(after) || (after === '.' && /\d/.test(text.charAt(e + 1))) || (after === ',' && !cents && /\d/.test(text.charAt(e + 1)))) continue;
        out.push({ s: s, e: e });
      }
      return out;
    }

    function columnsAt(line) {
      var n = DC.alone() ? (line.match(/@[a-z]+/g) || []).length : 0;
      var m = n && new RegExp('(?:,-?\\d+\\.\\d{2}){' + n + '}(?=,*\\s*f\\d+(?:\\s+[ps]\\d+)?\\s+r\\d+\\s*$)').exec(line);
      return m ? m.index - (line.charAt(0) === '"' && line.charAt(m.index - 1) === '"' ? 1 : 0) : -1;
    }
    function plain(line, s, e, n, i) {
      var cut = columnsAt(line);
      if (s < cut && cut < e) return plain(line, s, cut, n, i).concat(plain(line, cut, e, n, i));
      var t = line.slice(s, e), nodes = [], at = 0;
      amounts(t).forEach(function (a) {
        if (a.s > at) words(t.slice(at, a.s), s + at, false);
        var b = span(t.slice(a.s, a.e), s + a.s, 'tok amt');
        control(b, 'amt:' + n + ':' + i + ':' + (s + a.s), 'Amount ' + t.slice(a.s, a.e) + ', line ' + (i + 1) + ': correct it');
        b.dataset.amt = n + ':' + i + ':' + (s + a.s) + ':' + (s + a.e);
        nodes.push(b);
        at = a.e;
      });
      if (at < t.length) words(t.slice(at), s + at, e === line.length);
      return nodes;
      function words(x, off, last) {
        DC.quiet(x, last).forEach(function (q) { nodes.push(span(q[0], off, q[1] ? 'quiet' : null)); off += q[0].length; });
      }
    }

    function settle(tx, line) {
      var marks = [].slice.call(tx.querySelectorAll('.quiet')).filter(function (q) { return /@/.test(q.textContent); });
      var kids = [].slice.call(tx.children), end = kids[kids.length - 1];
      function unquote() {
        if (line.charAt(0) === '"' && !kids[0].classList.contains('tok')) { kids[0].textContent = kids[0].textContent.replace(/^"/, ''); kids[0].dataset.off = +kids[0].dataset.off + 1; }
      }
      if (!marks.length) { if (end && end.classList.contains('quiet') && end.textContent.charAt(0) === '"') unquote(); return; }
      var tail = kids.slice(kids.indexOf(marks[marks.length - 1]) + 1);
      var figures = tail.filter(function (k) { return k.classList.contains('amt') || k.classList.contains('fixed'); }).slice(-marks.length);
      if (figures.length !== marks.length) return;
      var before = figures[0].previousElementSibling;
      tx.dataset.quoted = line.charAt(0) === '"' ? '1' : '';
      figures.forEach(function (f, j) {
        var changed = f.nextElementSibling;
        around(marks[j]);
        tx.insertBefore(f, marks[j]);
        if (changed && changed.classList.contains('fixval')) tx.insertBefore(changed, marks[j]);
      });
      if (!before.classList.contains('tok')) before.textContent = before.textContent.replace(/"?,$/, '');
      tail.forEach(function (k) { if (/^"?,*$/.test(k.textContent)) k.classList.add('quiet'); });
      unquote();
      if (tx.dataset.quoted) [].slice.call(tx.children).forEach(function (k) {
        for (var at; !k.classList.contains('tok') && !k.classList.contains('quiet') && (at = k.textContent.indexOf('""')) >= 0;) {
          var off = +k.dataset.off + at + 1, rest = span(k.textContent.slice(at + 2), off + 1, null);
          k.textContent = k.textContent.slice(0, at + 1);
          tx.insertBefore(span('"', off, 'quiet'), k.nextSibling); tx.insertBefore(rest, k.nextSibling.nextSibling);
          k = rest;
        }
      });
    }

    function around(q) {
      var m = /^(CR|DR)?@[a-z]+((?:CR|DR)?)(,?)$/.exec(q.textContent), off = +q.dataset.off;
      if (!m) return;
      var end = off + q.textContent.length - m[3].length, quoted = q.parentNode.dataset.quoted === '1';
      if (m[1]) q.parentNode.insertBefore(span(m[1], off, null), q);
      var rest = m[2] + (quoted ? m[3] : '');
      if (rest) q.parentNode.insertBefore(span(rest, end - m[2].length, null), q.nextSibling);
    }
    function span(t, off, cls) { var x = el('span', cls || null, t); x.dataset.off = off; return x; }

    function control(x, focusKey, name) {
      x.setAttribute('role', 'button');
      x.tabIndex = 0;
      x.dataset.focus = focusKey;
      x.setAttribute('aria-label', name);
      x.setAttribute('aria-haspopup', 'dialog');
      return x;
    }

    function doubt(t, off, n, i, w) {
      var x = control(span(t, off, 'tok doubt'), 'dbt:' + n + ':' + i + ':' + w.start, DC.who('May still show the client, ') + w.why + ': ' + t + ', line ' + (i + 1) + '. Mask it');
      x.title = DC.who('May still show the client: ') + w.why + '. Press to mask it.';
      x.dataset.page = n;
      x.dataset.doubt = [i, w.start, w.end, w.kind].join(':');
      return x;
    }

    function numberOf(k) { var b = el('span', 'mno', String(k.no)); b.setAttribute('aria-hidden', 'true'); return b; }
    function rowOf(n, key) { return document.getElementById('mrow-' + n + '-' + key.replace(':', '-')); }
    function mark(pg, k) {
      S.sel = pg.n + '/' + k.key;
      api.setCur(api.viewOfPage(pg.n));
      api.render();
      var r = rowOf(pg.n, k.key);
      if (r) r.scrollIntoView({ block: 'nearest' });
    }

    function maskOf(pg, key) { return api.model(pg).masks.filter(function (x) { return x.key === key; })[0]; }
    function liveRec(n) { return DC.effective(S.history).live.filter(function (r) { return r.n === n; })[0]; }
    function removalOf(pg, k) {
      return DC.effective(S.history).live.filter(function (r) { return r.op === 'remove_mask' && r.page === pg.n && r.line === k.line && r.start === k.start; })[0];
    }
    function onPress(e) {
      if (S.view !== 'review') return false;
      var t = e.target.closest('.tok.mask, .cover, .cover-tag, .tok.amt, .tok.doubt, .tok.fixed, .fixval, .tok.yours[data-rec]');
      if (!t) return false;
      var sel = window.getSelection();
      if (e.type === 'click' && sel && !sel.isCollapsed && t.closest('.sheet')) return false;
      e.preventDefault();
      var pg = api.pageByN(+t.dataset.page || +(t.closest('[data-page]') || {}).dataset.page), at = t.getBoundingClientRect();
      if (!pg) return false;
      api.setCur(api.viewOfPage(pg.n));
      if (t.dataset.key) {
        var k = maskOf(pg, t.dataset.key);
        if (!k) return false;
        mark(pg, k);
        if (t.classList.contains('cover-tag')) return true;
        show(subject(pg, k, t.dataset.focus || ('tok:' + pg.n + ':' + k.key)), at);
        return true;
      }
      if (t.dataset.rec) {
        var rec = liveRec(+t.dataset.rec);
        if (rec) show({ what: rec.op === 'fix_amount' ? 'fixed' : 'yours', pg: pg, rec: rec, focusKey: t.dataset.focus }, at);
        return true;
      }
      if (t.dataset.doubt) {
        var w = t.dataset.doubt.split(':');
        api.maskWords({ page: pg.n, line: +w[0], start: +w[1], end: +w[2], kind: w[3] }, t);
        return true;
      }
      if (t.dataset.amt) {
        var a = t.dataset.amt.split(':').map(Number);
        show({ what: 'amount', pg: pg, amt: { line: a[1], start: a[2], end: a[3], text: pg.lines[a[1]].slice(a[2], a[3]) }, focusKey: t.dataset.focus }, at);
        return true;
      }
      return false;
    }
    function onKey(e) {
      if ((e.key === 'Enter' || e.key === ' ') && e.target.getAttribute && e.target.getAttribute('role') === 'button' && e.target.closest('.sheet')) onPress(e);
    }

    function subject(pg, k, key) {
      return k.unsure ? { what: 'unsure', pg: pg, k: k, focusKey: key, amt: { line: k.line, start: k.start, end: k.end, text: '' } } : { what: 'mask', pg: pg, k: k, focusKey: key };
    }
    function readings(pg, k, from) {
      var key = from.dataset.focus, at = from.getBoundingClientRect();
      mark(pg, k);
      show(subject(pg, k, key), (document.querySelector('[data-focus="' + key + '"]') || { getBoundingClientRect: function () { return at; } }).getBoundingClientRect());
    }
    function readOf(pg, line) { return DC.alone() && ((pg.held || []).filter(function (h) { return h.line === line && h.read; })[0] || {}).read; }

    function drawReads(o, line) {
      var two = readOf(o.pg, line), dl = $('reads'), box = $('reads-pic'), v = S.views[api.viewOfPage(o.pg.n)];
      $('editor').classList.toggle('with-reads', !!two);
      dl.textContent = ''; box.textContent = '';
      dl.hidden = !two;
      box.hidden = !two || !v.pic || !window.matchMedia('(max-width: 760px)').matches;
      if (!two) return;
      (two[0] ? two : [two[1], '']).forEach(function (t, j) {
        dl.appendChild(el('dt', null, j ? 'The other read' : 'One read'));
        dl.appendChild(el('dd', t ? null : 'none', t || 'Nothing on this line'));
      });
      if (box.hidden) return;
      var img = el('img'), at = ((o.pg.scan_places || [])[line] || {}).box, y = at ? (at[1] + at[3]) / 2 : (line + .5) / o.pg.lines.length;
      img.alt = 'Picture of page ' + v.pic;
      img.addEventListener('load', function () { box.scrollTop = y * img.clientHeight - box.clientHeight / 2; });
      img.src = DC.picture(S.doc.meta.sha256, v.pic);
      box.appendChild(img);
    }
    function hideBtn(n, w, key) {
      var b = el('button', key === 'hide:' ? 'hide-word' : 'link', key === 'hide:' ? 'Hide \u201c' + w.text + '\u201d' : 'Hide it');
      b.type = 'button'; b.dataset.focus = key + n + ':' + w.line + ':' + w.start;
      b.setAttribute('aria-label', 'Hide \u201c' + w.text + '\u201d, line ' + (w.line + 1));
      b.addEventListener('click', function () { api.hideWord(n, w); });
      return b;
    }
    function nextHide(key) {
      var cut = key.indexOf(':') + 1, was = key.slice(cut).split(':').map(Number);
      var all = [].slice.call(document.querySelectorAll('[data-focus^="' + key.slice(0, cut) + '"]'));
      return all.filter(function (b) {
        var x = b.dataset.focus.slice(cut).split(':').map(Number);
        return x[0] - was[0] || x[1] - was[1] || x[2] - was[2] ? (x[0] - was[0] || x[1] - was[1] || x[2] - was[2]) > 0 : false;
      })[0] || all[0] || document.querySelector('#ln-' + was[0] + '-' + was[1] + ' .tok.yours') || $('bench');
    }

    function heldBack() { return !!S.doc.meta.held_back; }
    function teaches() { return !heldBack() && !!S.doc.meta.doc_kind; }
    function plainAmount(t) { return t.replace(/[$,\s]/g, ''); }
    function show(o, from) {
      api.closeAll();
      open = o;
      var f = $('editor'), why = $('editor-why-row'), amt = $('editor-amt-row');
      var del = $('editor-del'), go = $('editor-go');
      $('editor-err').textContent = '';
      $('editor-input').removeAttribute('aria-invalid');
      $('editor-why').value = '';
      var line = (o.k ? o.k.line : o.rec ? o.rec.line : o.amt.line) + 1, h, note, now = '', offers = false;
      why.hidden = true; amt.hidden = true; del.hidden = true; go.hidden = false;
      $('editor-now-lbl').hidden = $('editor-now').hidden = o.what === 'unsure';
      $('editor-input-lbl').textContent = o.what === 'unsure' ? 'If it is an amount, type it here' : 'The right amount';
      go.className = 'btn primary';
      $('editor-cancel').textContent = o.what === 'unsure' ? 'Close' : 'Cancel';
      drawReads(o, line - 1);
      if (o.what === 'mask') {
        var gone = o.k.removed;
        h = 'Mask ' + o.k.no + ' · ' + DC.word(o.k.kind) + ', line ' + line;
        note = gone ? 'You un-masked this. Mask it again to put Double Check\'s mask back.' : 'Double Check masked this: ' + DCWords.whyMasked(o.k.rule, o.k.kind).toLowerCase().replace('social security', 'Social Security') + '.';
        go.textContent = gone ? 'Mask it again' : 'Un-mask';
        offers = !gone;
        $('editor-why-lbl').textContent = 'Why, for training (if you like)';
      } else if (o.what === 'unsure') {
        h = 'Not sure, line ' + line;
        note = 'The two readers did not agree. Look at the page to see what it says.';
        amt.hidden = false;
        $('editor-input').value = '';
        go.textContent = 'Save the amount'; go.className = 'btn';
      } else if (o.what === 'yours') {
        h = 'Your mask · ' + DC.word(o.rec.kind) + ', line ' + line;
        note = 'You masked this. Delete takes your mask off.';
        go.textContent = 'Delete';
      } else {
        var fixed = o.what === 'fixed', read = fixed ? S.doc.run.pages.filter(function (p) { return p.n === o.pg.n; })[0].lines[o.rec.line].slice(o.rec.start, o.rec.end) : o.amt.text;
        now = fixed ? o.rec.value : read;
        h = 'Amount, line ' + line;
        note = !fixed ? 'As Double Check read it.' : readOf(o.pg, o.rec.line) && DC.saidIn(read) === '[NOT SURE]' ? 'The two readers did not agree. You typed this amount.' : 'Double Check read ' + DC.saidIn(read) + '. You corrected it.';
        amt.hidden = false;
        $('editor-now').textContent = now;
        $('editor-input').value = plainAmount(now);
        go.textContent = 'Save';
        del.hidden = !fixed;
        offers = fixed;
        $('editor-why-lbl').textContent = 'If you delete it: why, for training (if you like)';
      }
      $('editor-h').textContent = h;
      $('editor-note').textContent = note;

      why.hidden = !(offers && teaches());
      var wont = heldBack() ? S.site.edition === 'standalone' ? '' : 'This file is held back to score Double Check, so nothing you change here teaches it.'
        : offers && !S.doc.meta.doc_kind ? 'No kind of document is chosen for this file, so this does not teach Double Check. Choose its kind on the right to teach.' : '';
      $('editor-held').textContent = wont;
      $('editor-held').hidden = !wont;
      api.placePop(f, from.getBoundingClientRect ? from.getBoundingClientRect() : from);
      var first = o.what === 'unsure' ? f : !amt.hidden ? $('editor-input') : !why.hidden ? $('editor-why') : go;
      first.focus();
      if (first === $('editor-input')) first.select();
    }
    function close(back) {
      if (!open) return;
      var key = open.focusKey;
      open = null;
      $('editor').hidden = true;
      if (back === false) return;
      var to = (key && document.querySelector('[data-focus="' + key + '"]')) || $('bench');
      if (to) to.focus();
    }

    function takeBack(rec) {
      if (!DC.effective(S.history).live.some(function (r) { return r.n === rec.n; })) return Promise.reject(new Error('That change is already taken back.'));
      return DC.post('docs/' + S.doc.meta.sha256 + '/edits', { op: 'take_back', of: rec.n });
    }
    var late = api.late || function (file, words) { api.say(file.name + ': ' + words); };
    function after(words, p, file) {
      return p.then(function () { return file.here() ? api.reload() : null; }).then(function () {
        if (!file.here()) { late(file, words, true); return; }
        var n = DC.effective(S.history).live.length;
        api.say(words + ' ' + n + (n === 1 ? ' change' : ' changes') + ' saved on this computer.');
      }, function (err) {
        if (!file.here()) { late(file, 'Nothing changed. ' + err.message); return; }
        api.reload(); api.say('Nothing changed. ' + err.message);
      });
    }
    function onGo(e) {
      e.preventDefault();
      var o = open, file = DC.asked(S);
      if (!o) return;
      if (o.what === 'mask' && !o.k.removed) {
        var why = $('editor-why').value.trim(), teach = teaches();
        close();
        var pg = o.pg, k = o.k, v = S.views[api.viewOfPage(pg.n)];
        api.edit({ op: 'remove', page: pg.n, line: k.line, start: k.start, end: k.end, teach: teach }, DC.word(k.kind) + ' un-masked.').then(function () {
          if (!why || !teach) return;
          var body = { op: 'add', kind: 'wrong_mask', note: why, teach: teach }, made = file.here() ? S.history[S.history.length - 1] : null;
          if (made && made.op === 'remove_mask' && made.line === k.line && made.start === k.start) body.edit = made.n;
          if (v && v.pic) body.picture = v.pic; else body.page = pg.n;
          return DC.post('docs/' + file.sha + '/findings', body).then(function (r) {
            if (!file.here()) { late(file, 'Your why is kept with it.', true); return; }
            S.notes = r.items; api.render();
            api.say(DC.word(k.kind) + ' un-masked. Your why is kept with this document' + (teach ? ' and teaches Double Check.' : '.'));
          }, function (err) {
            var words = 'Un-masked, but the why was not kept: ' + err.message;
            if (file.here()) api.say(words); else late(file, words);
          });
        });
        return;
      }
      if (o.what === 'mask') { var r = removalOf(o.pg, o.k); close(); after(DC.word(o.k.kind) + ' masked again.', r ? takeBack(r) : Promise.reject(new Error('That un-mask is already taken back.')), file); return; }
      if (o.what === 'yours') { close(); after('Your ' + DC.word(o.rec.kind) + ' mask is taken off.', takeBack(o.rec), file); return; }
      var inp = $('editor-input'), val = inp.value.trim().replace(/^\$/, '').replace(/,/g, '');
      if (/^\(.*\)$/.test(val)) val = '-' + val.slice(1, -1);
      if (!/^-?\d{1,12}(\.\d{1,2})?$/.test(val)) {
        inp.setAttribute('aria-invalid', 'true');
        $('editor-err').textContent = 'Type the amount as a number, for example 5120.00.';
        inp.focus();
        return;
      }
      if (o.what === 'amount' || o.what === 'unsure') {
        close();
        api.edit({ op: 'fix', page: o.pg.n, line: o.amt.line, start: o.amt.start, end: o.amt.end, value: val }, 'Amount on line ' + (o.amt.line + 1) + ' corrected to ' + val + '.');
        return;
      }
      if (val === o.rec.value) { close(); return; }
      var rec = o.rec;
      close();
      after('Amount on line ' + (rec.line + 1) + ' corrected to ' + val + '.', takeBack(rec).then(function () {
        return DC.post('docs/' + file.sha + '/edits', { op: 'fix', page: rec.page, line: rec.line, start: rec.start, end: rec.end, value: val });
      }), file);
    }
    function onDelete() {
      var o = open, file = DC.asked(S);
      if (!o || o.what !== 'fixed') return;
      var why = teaches() ? $('editor-why').value.trim() : '', rec = o.rec, v = S.views[api.viewOfPage(o.pg.n)];
      close();
      after('Your correction on line ' + (rec.line + 1) + ' is deleted: the amount is back as Double Check read it.' + (why ? ' Your why is kept and teaches Double Check.' : ''),
        takeBack(rec).then(function () {
          if (!why) return;
          var body = { op: 'add', kind: 'other', note: 'Amount on line ' + (rec.line + 1) + ' was read right: ' + why, teach: true };
          if (v && v.pic) body.picture = v.pic; else body.page = rec.page;
          return DC.post('docs/' + file.sha + '/findings', body).then(function (r) { if (file.here()) S.notes = r.items; });
        }), file);
    }

    var ZOOM = [1, 1.5, 2, 3, 4], GUT = 30, TAG = 22, GAP = 2, SVG = 'http://www.w3.org/2000/svg';
    var F = [];
    S.zoomAt = S.zoomAt || 0;
    function picCol(i, pic, img) {
      var col = el('div', 'pg-col pic-col'), frame = el('div', 'pic-frame'), stage = el('div', 'pic-stage'), gutter = el('div', 'pic-gutter');
      var lines = document.createElementNS(SVG, 'svg');
      lines.setAttribute('class', 'pic-lines'); lines.setAttribute('aria-hidden', 'true'); gutter.setAttribute('aria-hidden', 'true');
      frame.tabIndex = 0;
      frame.setAttribute('aria-label', 'Picture of ' + api.label(S.views[i]).toLowerCase() + '. Plus and minus zoom it, 0 fits it.');
      stage.appendChild(lines); stage.appendChild(gutter); stage.appendChild(pic); frame.appendChild(stage);
      col.appendChild(frame);
      var f = F[i] = { frame: frame, stage: stage, gutter: gutter, lines: lines, pic: pic, img: img, items: null, panX: 0 };
      img.addEventListener('load', function () { size(i); });
      frame.addEventListener('scroll', function () {
        if (frame.scrollLeft === f.panX) return;
        f.panX = frame.scrollLeft;
        pan(i);
      }, { passive: true });
      return col;
    }
    function zoomState() {
      var lvl = $('zoom-lvl');
      if (!lvl) return;
      lvl.textContent = S.zoomAt ? Math.round(ZOOM[S.zoomAt] * 100) + '%' : '';
      var off = S.view !== 'review';
      [['zoom-out', !S.zoomAt], ['zoom-fit', !S.zoomAt], ['zoom-in', S.zoomAt === ZOOM.length - 1]].forEach(function (z) {
        if (off || z[1]) $(z[0]).setAttribute('aria-disabled', 'true'); else $(z[0]).removeAttribute('aria-disabled');
      });
    }
    function size(i) {
      var f = F[i];
      if (!f || !f.img.naturalWidth || !f.frame.clientHeight) return;
      var aw = f.frame.clientWidth - GUT - 6, ah = f.frame.clientHeight - 6, r = f.img.naturalWidth / f.img.naturalHeight;
      var w = Math.round(Math.max(120, Math.min(aw, ah * r)) * ZOOM[S.zoomAt]);
      f.pic.style.width = w + 'px';
      f.stage.style.width = (w + GUT) + 'px';
      f.panX = f.frame.scrollLeft;
      tags(i);
    }
    function zoom(d) {
      if (S.view !== 'review') return;
      var to = d === 0 ? 0 : Math.max(0, Math.min(ZOOM.length - 1, S.zoomAt + d));
      if (to === S.zoomAt) return;
      var f = F[S.cur], keep = f && f.frame.scrollWidth ? [(f.frame.scrollLeft + f.frame.clientWidth / 2) / f.frame.scrollWidth,
        (f.frame.scrollTop + f.frame.clientHeight / 2) / f.frame.scrollHeight] : null;
      S.zoomAt = to;
      F.forEach(function (x, i) { if (x) size(i); });
      if (f && keep) { f.frame.scrollLeft = keep[0] * f.frame.scrollWidth - f.frame.clientWidth / 2; f.frame.scrollTop = keep[1] * f.frame.scrollHeight - f.frame.clientHeight / 2; }
      zoomState();
      api.say(to ? 'Pictures at ' + Math.round(ZOOM[to] * 100) + '%: scroll inside the picture to move around it.' : 'Pictures fit the whole page.');
    }
    function zoomKey(e) {
      var k = e.key === '=' ? '+' : e.key === '_' ? '-' : e.key;
      if (S.view !== 'review' || ['+', '-', '0'].indexOf(k) < 0) return false;
      e.preventDefault();
      zoom(k === '+' ? 1 : k === '-' ? -1 : 0);
      return true;
    }
    function tags(i, items) {
      var f = F[i];
      if (!f) return;
      if (items) f.items = items;
      if (!f.items) return;
      f.gutter.textContent = '';
      var H = f.pic.clientHeight, W = f.pic.clientWidth;
      if (!H) return;
      var list = f.items.map(function (t) { var cy = (t.box[1] + t.box[3]) / 2 * H; return { t: t, want: cy - TAG / 2, cy: cy, bx: t.box[0] * W }; })
        .sort(function (a, b) { return a.want - b.want || a.bx - b.bx; });
      var next = 0;
      list.forEach(function (x) { x.y = Math.max(x.want, next); next = x.y + TAG + GAP; });
      var tall = Math.max(H, next);
      f.stage.style.height = tall + 'px';
      f.lines.setAttribute('width', GUT + W); f.lines.setAttribute('height', tall);
      list.forEach(function (x) { x.t.el.style.top = Math.round(x.y) + 'px'; f.gutter.appendChild(x.t.el); });
      f.placed = list;
      pan(i);
    }
    function pan(i) {
      var f = F[i];
      if (!f || !f.placed) return;
      f.gutter.style.transform = f.panX ? 'translateX(' + f.panX + 'px)' : '';
      f.lines.textContent = '';
      f.placed.forEach(function (x) {
        if (Math.abs(x.y - x.want) < 4) return;
        var ln = document.createElementNS(SVG, 'path');
        ln.setAttribute('d', 'M' + (f.panX + GUT - 3) + ' ' + Math.round(x.y + TAG / 2) + ' L' + Math.round(GUT + x.bx) + ' ' + Math.round(x.cy));
        ln.setAttribute('class', x.t.el.className.replace('cover-tag', 'lead'));
        f.lines.appendChild(ln);
      });
    }
    function refit() { F.forEach(function (x, i) { if (x) size(i); }); zoomState(); }

    function wire() {
      if (window.addEventListener) window.addEventListener('resize', function () { requestAnimationFrame(refit); });
      [['zoom-out', -1], ['zoom-fit', 0], ['zoom-in', 1]].forEach(function (z) {
        var b = $(z[0]);
        if (b && b.addEventListener) b.addEventListener('click', function () { if (b.getAttribute('aria-disabled') !== 'true') zoom(z[1]); });
      });
      var pages = $('pages');
      pages.addEventListener('click', onPress);
      pages.addEventListener('keydown', onKey);
      pages.addEventListener('pointerdown', function (e) { if (e.target.closest('.cover, .cover-tag')) e.stopPropagation(); }, true);
      $('editor').addEventListener('submit', onGo);
      $('editor-del').addEventListener('click', onDelete);
      $('editor-cancel').addEventListener('click', function () { close(); });
      document.addEventListener('pointerdown', function (e) {
        if (open && !e.target.closest('#editor') && !e.target.closest('.tok, .cover, .cover-tag, .fixval, .link')) close(false);
      });
    }
    function isOpen() { return !!open; }
    return { settle: settle, plain: plain, doubt: doubt, numberOf: numberOf, wire: wire, close: close, isOpen: isOpen, mark: mark, show: show, teaches: teaches, readings: readings, hideBtn: hideBtn, nextHide: nextHide,
      picCol: picCol, tags: tags, size: size, refit: refit, zoomKey: zoomKey, zoomState: zoomState };
  };
})();
