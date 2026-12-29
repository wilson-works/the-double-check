(function () {
  'use strict';
  var el = DC.el, $ = DC.$;
  var S = { site: null, docs: [], doc: null, views: [], cur: 0, history: [], view: 'review', sel: null,
    pending: null, lastKind: 'NAME', returnFocus: null, corrected: null, notes: [], noteKinds: {}, peek: false,
    draw: null, draft: null, nameLeft: null, rereading: null, readNo: 0 };
  var KIND_WORDS = DCWords.KIND_WORDS;

  function picOf(pg) { return pg.flagged ? (pg.picture || 0) : (pg.pic || (pg.scanned ? 0 : pg.n)); }
  function splitHint(h, into) {
    var re = /Page (\d+): /g, m, marks = [], rest = h || '';
    while ((m = re.exec(rest))) marks.push({ k: +m[1], at: m.index, from: re.lastIndex });
    marks.forEach(function (x, i) {
      var t = rest.slice(x.from, i + 1 < marks.length ? marks[i + 1].at : rest.length).trim();
      into[x.k] = (into[x.k] ? into[x.k] + ' ' : '') + t;
    });
    return marks.length ? rest.slice(0, marks[0].at).trim() : rest;
  }
  function buildViews() {
    var run = S.doc.run, pics = run.pictures || 0, views = [];
    if (pics) {
      for (var k = 1; k <= pics; k++) views.push({ pic: k, pages: run.pages.filter(function (p) { return picOf(p) === k; }), split: '' });
      var loose = run.pages.filter(function (p) { var q = picOf(p); return !q || q > pics; });
      if (loose.length) {
        var notes = {};
        loose.forEach(function (p) { p.ownHint = splitHint(p.hint, notes); });
        views.forEach(function (v) { v.split = notes[v.pic] || ''; v.inLoose = !v.pages.length; });
        views.push({ pic: 0, pages: loose, loose: true });
      }
    } else run.pages.forEach(function (p) { views.push({ pic: 0, pages: [p] }); });
    S.views = views;
  }
  function viewOfPage(n) { for (var i = 0; i < S.views.length; i++) if (S.views[i].pages.some(function (p) { return p.n === n; })) return i; return 0; }
  function pageByN(n) { return S.doc.run.pages.filter(function (p) { return p.n === n; })[0]; }
  function label(v) { return v.loose ? 'Scanned pages read as one piece' : 'Page ' + (v.pic || v.pages[0].n); }
  function byWords(pg) {
    if (!pg) return '';
    if (pg.flagged) return 'Nothing could read this page';
    if (pg.read_by === 'model' || pg.read_by === 'model-low-res') return 'Read by the local model, from the page picture';
    return pg.scanned ? 'Read from the page picture' : 'Read from the typed text';
  }

  function model(pg) {
    var e = DC.effective(S.history), mine = e.live.filter(function (r) { return r.page === pg.n; });
    var removed = {}, adds = [], boxes = [], fixes = [], unreadable = false;
    mine.forEach(function (r) {
      if (r.op === 'remove_mask') removed[r.line + ':' + r.start] = true;
      else if (r.op === 'add_mask') (r.box && r.line == null ? boxes : adds).push(r);
      else if (r.op === 'fix_amount') fixes.push(r);
      else if (r.op === 'unreadable_page') unreadable = true;
    });

    var no = 0, masks = pg.masks.map(function (m) {
      var un = DC.unsure(m);
      return Object.assign({ key: m.line + ':' + m.start, removed: !!removed[m.line + ':' + m.start], unsure: un, no: un ? '?' : no += 1,
        answered: un && fixes.some(function (r) { return r.line === m.line && r.start < m.end && m.start < r.end; }) }, m);
    });

    var doubts = (S.nameLeft || []).filter(function (d) { return d.page === pg.n; });
    var held = (pg.held || []).filter(function (h) { return !h.identity || !S.nameLeft || doubts.some(function (d) { return d.line === h.line; }); });

    var settled = ['text_checked_pages', 'text_left_out_pages'].some(function (k) { return (S.doc.meta[k] || []).indexOf(picOf(pg) || pg.n) >= 0; });
    var boxed = ((S.doc.hand_words || {})[pg.n] || []).reduce(function (a, h) { return a.concat(h.words); }, []), asks = [];
    held.forEach(function (h) {
      if (!settled) (h.words || []).forEach(function (w) {
        var t = pg.lines[h.line].slice(w.start, w.end);
        if (boxed.indexOf(t) < 0 && !adds.some(function (r) { return r.line === h.line && r.start < w.end && w.start < r.end; })) asks.push({ line: h.line, start: w.start, end: w.end, text: t });
      });
    });
    held = held.filter(function (h) {
      if (h.words) return asks.some(function (a) { return a.line === h.line; });
      var mine = DC.alone() && h.read ? masks.filter(function (k) { return k.unsure && k.line === h.line; }) : [];
      return !mine.length || mine.some(function (k) { return !k.answered; });
    });
    return { pg: pg, masks: masks, adds: adds, boxes: boxes, fixes: fixes, unreadable: unreadable, held: held, doubts: doubts, asks: asks, e: e };
  }
  function boxesOn(v) {
    var ns = v.pages.map(function (p) { return p.n; });
    return DC.effective(S.history).live.filter(function (r) {
      return r.op === 'add_mask' && r.box && r.line == null && (v.pic ? (r.picture === v.pic || (r.picture == null && ns.indexOf(r.page) >= 0)) : ns.indexOf(r.page) >= 0);
    });
  }
  function notesOn(v) {
    var ns = v.pages.map(function (p) { return p.n; });
    return S.notes.filter(function (f) { return v.pic ? f.picture === v.pic : (f.picture == null && ns.indexOf(f.page) >= 0); });
  }

  function drawText(box, m) {
    var heldAt = {}, n = m.pg.n;
    m.doubts.forEach(function (d) { if (d.line != null) heldAt[d.line] = 'Held: ' + D.doubtWords(d); });
    m.held.forEach(function (h) { heldAt[h.line] = h.identity && heldAt[h.line] ? heldAt[h.line] : DCWords.heldWords(h, DC.alone()); });
    m.pg.lines.forEach(function (line, i) {
      var key = n + ':' + i, row = el('div', 'ln' + (heldAt[i] != null ? DC.alone() ? ' held own' : ' held' : '') + (S.sel === 'line:' + key ? ' sel' : ''));
      row.dataset.line = i;
      row.dataset.page = n;
      row.id = 'ln-' + n + '-' + i;
      row.appendChild(el('span', 'no', String(i + 1)));
      var tx = el('span', 'tx');
      decorate(line, i, m).forEach(function (seg) {
        var t = line.slice(seg.s, seg.e), d = seg.d, node;
        if (!d) { E.plain(line, seg.s, seg.e, n, i).forEach(function (x) { tx.appendChild(x); }); return; }
        if (d.t === 'doubt') { tx.appendChild(E.doubt(t, seg.s, n, i, d.k)); return; }
        if (d.t === 'maybe') {
          node = el('span', 'tok maybe', t); node.dataset.off = seg.s; node.title = 'May be a name. Not hidden.';
          tx.appendChild(node); return;
        }
        if (d.t === 'mask') {
          node = el('button', 'tok mask f-' + DC.fam(d.k.kind) + (d.k.removed ? ' removed' : '') + (S.sel === n + '/' + d.k.key ? ' sel' : ''));
          node.appendChild(E.numberOf(d.k));
          node.appendChild(document.createTextNode(DC.said(t)));
          node.dataset.end = seg.e;
          node.type = 'button';
          node.dataset.key = d.k.key;
          node.dataset.page = n;
          node.dataset.focus = 'tok:' + n + ':' + d.k.key;
          node.setAttribute('aria-haspopup', 'dialog');
          node.setAttribute('aria-label', d.k.unsure ? 'Not sure, line ' + (i + 1) + ': see what each reader read' : (d.k.removed ? 'Un-masked, mask ' : 'Mask ') + d.k.no + ', ' + DC.word(d.k.kind) + ', line ' + (i + 1));
        } else if (d.t === 'add') {
          node = el('span', 'tok yours f-' + DC.fam(d.k.kind), t);
          node.title = (d.k.box ? 'Masked by your box on the picture: ' : 'Masked by you: ') + DC.word(d.k.kind);
          if (d.k.n) { node.dataset.rec = d.k.n; node.setAttribute('role', 'button'); node.tabIndex = 0; node.dataset.focus = 'rec:' + d.k.n; node.setAttribute('aria-label', 'Your mask, ' + DC.word(d.k.kind) + ', line ' + (i + 1)); }
        } else {
          node = el('span', 'tok fixed', DC.saidIn(t));
          node.dataset.end = seg.e;
          node.title = 'Corrected by you to ' + d.k.value;
          node.dataset.rec = d.k.n;
        }
        node.dataset.off = seg.s;
        tx.appendChild(node);
        if (d.t === 'fix') {
          var v = el('span', 'fixval', d.k.value);
          v.dataset.rec = d.k.n; v.setAttribute('role', 'button'); v.tabIndex = 0; v.dataset.focus = 'rec:' + d.k.n;
          v.setAttribute('aria-label', 'Amount corrected to ' + d.k.value + ', line ' + (i + 1) + ': change it');
          tx.appendChild(v);
        }
        if (d && d.t === 'add') { var tg = el('span', 'tag f-' + DC.fam(d.k.kind), d.k.kind); tg.setAttribute('aria-hidden', 'true'); tx.appendChild(tg); }
      });
      E.settle(tx, line);
      row.appendChild(tx);
      if (heldAt[i] != null) {
        var why = el('span', 'why', heldAt[i]);
        m.asks.forEach(function (w) { if (w.line === i) why.appendChild(E.hideBtn(n, w, 'hide:')); });
        row.appendChild(why);
      }
      box.appendChild(row);
    });
  }

  var B = [];
  function buildBlocks() {
    var host = $('pages');
    host.textContent = '';
    B = S.views.map(function (v, i) {
      var sec = el('section', 'pg' + (v.pages.some(function (p) { return p.flagged; }) ? ' pg-held' : ''));
      sec.id = 'pg-' + i; sec.tabIndex = -1; sec.dataset.view = i;
      sec.setAttribute('aria-labelledby', 'pg-' + i + '-h');

      var h = el('h2', 'pg-title sr', label(v) + (v.pic ? ' of ' + (S.doc.run.pictures || S.views.length) : ''));
      h.id = 'pg-' + i + '-h';
      sec.appendChild(h);
      var note = el('div', 'pg-note');
      sec.appendChild(note);
      var row = el('div', 'pg-row' + (v.pic ? ' has-pic' : ''));
      var b = { sec: sec, note: note, row: row, ov: null, text: null, list: null, ticks: null };
      if (v.pic) {
        var pic = el('div', 'pic'), img = el('img'), ov = el('div', 'pic-ov');
        img.alt = 'Picture of page ' + v.pic; img.draggable = false; img.loading = i < 2 ? 'eager' : 'lazy';
        img.src = DC.picture(S.doc.meta.sha256, v.pic);
        ov.dataset.view = i;
        ov.setAttribute('aria-hidden', 'true');
        ov.addEventListener('pointerdown', picDown); ov.addEventListener('pointermove', picMove); ov.addEventListener('pointerup', picUp);
        pic.appendChild(img); pic.appendChild(ov);
        row.appendChild(E.picCol(i, pic, img));
        b.ov = ov;
      }
      if (v.pages.length) {
        var textCol = el('div', 'pg-col');
        b.text = el('div', 'sheet text'); textCol.appendChild(b.text); row.appendChild(textCol);
      }
      else { var only = el('p', 'pg-only', v.inLoose ? 'Its text is in the scanned pages read as one piece, after the last page.' : 'The reading has no text for this page. Draw a box on the picture over anything private.'); row.appendChild(only); }
      sec.appendChild(row);
      var textPage = v.pages.filter(function (p) { return !p.flagged; })[0];
      if (textPage) {
        var pnum = v.pic || textPage.n, ticks = el('div', 'pg-ticks');
        [['checked', 'This page\'s text has nothing private'], ['left_out', 'Leave this page\'s text out']].forEach(function (t) {
          var lab = el('label', 'tick'), box = el('input');
          box.type = 'checkbox'; box.dataset.focus = t[0] + ':' + i; box.dataset.what = t[0];
          box.addEventListener('change', function () { pageText(pnum, t[0], box.checked); });
          lab.appendChild(box); lab.appendChild(document.createTextNode(' ' + t[1]));
          ticks.appendChild(lab);
        });
        sec.appendChild(ticks);
        b.ticks = ticks; b.pnum = pnum;
      }
      b.list = el('ul', 'notes');
      sec.appendChild(b.list);
      host.appendChild(sec);
      return b;
    });
  }
  function drawBlock(i) {
    var v = S.views[i], b = B[i], pg = v.pages[0];
    b.note.textContent = '';
    var said = [];
    v.pages.forEach(function (p) {
      var m = model(p);
      if (p.flagged) said.push(['held', 'Held for you: ' + p.lines.join('. ') + (m.unreadable ? ' (marked: can\'t be read)' : '')]);
      var hint = p.ownHint != null ? p.ownHint : p.hint;
      if (hint) said.push(['check', hint]);
      if (p.covers && v.pic && !p.flagged) {
        if (p.scanned) said.push(['plain', 'Masks are shown in the text for scanned pages']);
        else if (p.unplaced) said.push(['check', p.unplaced + (p.unplaced === 1 ? ' mask' : ' masks') + ' could not be placed on the picture: check this page by hand']);
      }
      var own = DC.alone(), places = m.masks.filter(function (k) { return k.unsure && !k.answered; }).length;
      var other = m.held.filter(function (h) { return !(own && (h.read || h.words)) && !m.doubts.some(function (d) { return d.line === h.line; }); }).length;
      if (places) said.push(['held', 'The two readers did not agree in ' + places + (places === 1 ? ' place. Press it to see what each one read.' : ' places. Press one to see what each one read.')]);
      if (m.asks.length) said.push(['held', m.asks.length === 1 ? '1 word may be a name. It is not hidden.' : m.asks.length + ' words may be names. They are not hidden.']);
      if (m.doubts.length) said.push(['held', D.doubtNote(m.doubts)]);
      if (other) said.push(['held', other + (other === 1 ? ' line is' : ' lines are') + ' held for you on this page.']);
    });
    if (v.split) said.push(['check', v.split]);
    var need = (S.needText || []).indexOf(v.pic || (pg && pg.n)) >= 0;
    var names = v.pages.some(function (p) { return p.names_unread; });
    if (need && !names) said.unshift(['held', DC.who('You boxed the picture. Now mask the same words in the text: the text is what is sent.')]);
    else if (v.inLoose && boxesOn(v).length && S.views.some(function (w) { return w.loose && w.pages.some(function (p) { return !p.names_unread && (S.needText || []).indexOf(p.n) >= 0; }); }))
      said.unshift(['held', DC.who('You boxed the picture. Now mask the same words in the text of the scanned pages read as one piece, after the last page: the text is what is sent.')]);
    var leftOut = b.pnum && (S.doc.meta.text_left_out_pages || []).indexOf(b.pnum) >= 0;
    if (leftOut) said.unshift(['check', DC.who('This page\'s text is left out of the copy that is sent.')]);
    if (b.ticks) b.ticks.querySelectorAll('input').forEach(function (x) {
      x.checked = (S.doc.meta[x.dataset.what === 'checked' ? 'text_checked_pages' : 'text_left_out_pages'] || []).indexOf(b.pnum) >= 0;
    });
    said.forEach(function (s) { if (s[1]) b.note.appendChild(el('p', 'say say-' + s[0], s[1])); });
    if (b.ov) drawOverlay(i);
    if (b.text) {
      b.text.textContent = '';
      b.text.classList.toggle('need', need);
      b.text.classList.toggle('left-out', !!leftOut);
      v.pages.forEach(function (p) {
        if (p.flagged) b.text.appendChild(el('p', 'bench-msg', 'Nothing was read on this page. Draw a box on the picture over anything private, or mark the page can\'t be read.'));
        else drawText(b.text, model(p));
      });
    }
    drawNotes(i);
  }
  function placeBox(node, bx) {
    node.style.left = (bx[0] * 100) + '%'; node.style.top = (bx[1] * 100) + '%';
    node.style.width = ((bx[2] - bx[0]) * 100) + '%'; node.style.height = ((bx[3] - bx[1]) * 100) + '%';
  }
  function drawOverlay(i) {
    var v = S.views[i], ov = B[i].ov, nums = [];
    ov.textContent = '';
    v.pages.forEach(function (p) {
      var removed = {};
      model(p).masks.forEach(function (k) { if (k.removed) removed[k.key] = true; });
      var no = {};
      model(p).masks.forEach(function (k) { no[k.key] = k.no; });
      (p.covers || []).forEach(function (c) {
        if (c.pic !== v.pic) return;
        var cv = el('div', 'cover f-' + DC.fam(c.kind) + (removed[c.key] ? ' removed' : '') + (S.sel === p.n + '/' + c.key ? ' sel' : ''));
        placeBox(cv, c.box);
        cv.dataset.key = c.key; cv.dataset.page = p.n;
        cv.title = (removed[c.key] ? 'Un-masked by you: ' : 'Mask ' + no[c.key] + ': ') + DCWords.whyMasked(c.rule, c.kind);
        var num = el('span', 'cover-tag f-' + DC.fam(c.kind) + (removed[c.key] ? ' removed' : '') + (S.sel === p.n + '/' + c.key ? ' sel' : ''), String(no[c.key] || ''));
        num.dataset.key = c.key; num.dataset.page = p.n; num.title = cv.title;
        nums.push({ el: num, box: c.box });
        ov.appendChild(cv);
      });
      model(p).masks.forEach(function (k) {
        var at = k.unsure && S.sel === p.n + '/' + k.key && ((p.scan_places || [])[k.line] || {}).box;
        if (!at) return;
        var sp = el('div', 'spot'); placeBox(sp, at); ov.appendChild(sp);
      });
    });
    boxesOn(v).forEach(function (r) {
      var bx = el('div', 'hand f-' + DC.fam(r.kind));
      placeBox(bx, r.box);
      bx.appendChild(el('span', 'hand-tag', 'Masked by you: ' + DC.word(r.kind)));
      ov.appendChild(bx);
    });
    notesOn(v).forEach(function (f, j) {
      if (!f.box) return;
      var nb = el('div', 'nbox' + (f.status === 'fixed' ? ' fixed' : ''));
      placeBox(nb, f.box);
      nb.appendChild(el('span', 'nbox-tag', 'Note ' + (j + 1)));
      ov.appendChild(nb);
    });
    if (P.view === i && P.draft) { var d = el('div', 'draft'); placeBox(d, P.draft); ov.appendChild(d); }
    if (P.view === i && P.anchor) { var a = el('div', 'anchor'); a.style.left = (P.anchor[0] * 100) + '%'; a.style.top = (P.anchor[1] * 100) + '%'; ov.appendChild(a); }
    E.tags(i, nums);
  }

  var P = { view: -1, drag: null, anchor: null, draft: null };
  function picAt(e, ov) {
    var r = ov.getBoundingClientRect();
    return [Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (e.clientY - r.top) / r.height))];
  }
  function boxOf(a, b) { return [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])]; }
  function bigEnough(b, ov) { var r = ov.getBoundingClientRect(); return (b[2] - b[0]) * r.width > 6 && (b[3] - b[1]) * r.height > 6; }
  function picDown(e) {
    var i = +e.currentTarget.dataset.view;
    if (S.view !== 'review' || e.button !== 0 || (S.draw && S.draw.view !== i)) return;
    if (!$('picker').hidden) { closeAll(); render(); return; }
    e.preventDefault();
    try { e.currentTarget.setPointerCapture(e.pointerId); } catch (x) {  }
    if (P.view !== i) { P.anchor = null; P.draft = null; }
    P.view = i; setCur(i);
    P.drag = { start: picAt(e, e.currentTarget), moved: false };
  }
  function picMove(e) {
    if (!P.drag) return;
    var ov = e.currentTarget, b = boxOf(P.drag.start, picAt(e, ov));
    if (bigEnough(b, ov)) { P.drag.moved = true; P.anchor = null; P.draft = b; drawOverlay(P.view); }
  }
  function picUp(e) {
    if (!P.drag) return;
    var ov = e.currentTarget, start = P.drag.start, moved = P.drag.moved;
    P.drag = null;
    if (!moved) {
      if (!P.anchor) { P.anchor = start; drawOverlay(P.view); return; }
      var b = boxOf(P.anchor, start);
      P.anchor = null;
      if (!bigEnough(b, ov)) { drawOverlay(P.view); return; }
      P.draft = b;
    }
    drawOverlay(P.view);
    var box = P.draft.map(function (x) { return Math.round(x * 1e5) / 1e5; });
    if (S.draw) { S.draft.box = box; S.draw = null; P.draft = null; reopenNoter(); return; }
    var r = ov.getBoundingClientRect(), d = P.draft;
    S.pending = { box: box, view: P.view };
    openPicker(S.pending, { left: r.left + d[0] * r.width, top: r.top + d[1] * r.height, right: r.left + d[2] * r.width, bottom: r.top + d[3] * r.height });
  }

  function drawPanel() {
    var wait = !!S.rereading;
    if (wait) { $('ledger').textContent = ''; $('counts').textContent = ''; dis($('unreadable'), true); } else Pn.drawPanel();
    dis($('checked'), wait);
  }

  var D = DCReviewDoc({ S: S, B: function () { return B; }, model: model, boxesOn: boxesOn, notesOn: notesOn, viewOfPage: viewOfPage,
    label: label, picOf: picOf, KIND_WORDS: KIND_WORDS, closeAll: function () { closeAll(); }, setCur: function (i) { setCur(i); },
    placePop: function (f, r) { placePop(f, r); }, closePop: function (id) { closePop(id); }, render: function () { render(); },
    say: function (t) { say(t); }, dis: function (b, o) { dis(b, o); }, off: function (b) { return off(b); },
    sendFor: DCWords.sendFor, teaches: function () { return E.teaches(); }, afterSend: function (purpose) { Q.afterSend(purpose); },
    late: function (file, words, ok) { Q.late(file, words, ok); }, asking: function (file, what) { Q.asking(file, what); },
    answered: function (file, words, ok, cut) { Q.answered(file, words, ok, cut); },
    asks: function () { return S.doc.run.pages.reduce(function (a, p) { return a.concat(p.flagged ? [] : model(p).asks.map(function (w) { return { page: p.n, line: w.line }; })); }, []); },
    hold: function () { hold(); }, fresh: function (turn) { return reload(turn); } });
  var Q = DCReviewQueue({ S: S, say: function (t) { say(t); }, dis: function (b, o) { dis(b, o); }, off: function (b) { return off(b); } });
  var drawNotes = D.drawNotes, drawDoc = D.drawDoc, saveRecord = D.saveRecord, confirmIt = D.confirmIt, send = D.send,
    openNoter = D.openNoter, reopenNoter = D.reopenNoter, keepDraft = D.keepDraft, warn = D.warn, onNote = D.onNote,
    decorate = D.decorate, reloadDoc = D.reloadDoc, afterBox = D.afterBox, pageText = D.pageText, loadCopy = D.loadCopy, drawCopy = D.drawCopy;
  var E = DCReviewEdit({ S: S, model: model, pageByN: pageByN, viewOfPage: viewOfPage, setCur: function (i) { setCur(i); },
    render: function () { render(); }, edit: function (b, w) { return edit(b, w); }, reload: function () { return reload(); },
    placePop: function (f, r) { placePop(f, r); }, closeAll: function () { closeAll(); }, say: function (t) { say(t); },
    maskWords: function (p, from) { maskWords(p, from); }, hideWord: function (n, w) { hideWord(n, w); },
    goPage: function (i) { goPage(i); }, label: label, late: function (file, words, ok) { Q.late(file, words, ok); } });
  var Pn = DCReviewPanel({ S: S, model: model, boxesOn: boxesOn, label: label, render: function () { render(); },
    removeMask: function (pg, k, from) { E.show({ what: 'mask', pg: pg, k: k, focusKey: from.dataset.focus }, from); },
    openNoter: function (i, box, from) { openNoter(i, box, from); }, maskWords: function (p, from) { maskWords(p, from); },
    readings: function (pg, k, from) { E.readings(pg, k, from); }, hideBtn: function (n, w, key) { return E.hideBtn(n, w, key); },
    boxRule: function (v, r) { return D.boxRule(v, r); }, dis: function (b, o) { dis(b, o); } });
  var F = DCFigures({ S: S, label: label, showLine: function (n, line) {
    var i = viewOfPage(n); S.view = 'review'; S.sel = 'line:' + n + ':' + line; S.cur = i < 0 ? S.cur : i; render();
    var row = document.getElementById('ln-' + n + '-' + line);
    if (row) { row.scrollIntoView({ block: 'center' }); row.tabIndex = -1; row.focus({ preventScroll: true }); }
  }, masks: function (pic) {
    var i = -1;
    S.views.forEach(function (v, k) { if (v.pic === pic && B[k] && B[k].ov) i = k; });
    if (i < 0) return [];
    drawOverlay(i);
    return [].slice.call(B[i].ov.querySelectorAll('.cover, .hand')).map(function (n) { return n.cloneNode(true); });
  } });

  function dis(b, isOff) { if (isOff) b.setAttribute('aria-disabled', 'true'); else b.removeAttribute('aria-disabled'); }
  function off(b) { return b.getAttribute('aria-disabled') === 'true'; }
  function drawChrome() {
    var d = S.doc, n = S.views.length, m = DC.effective(S.history);
    $('doc-kind').textContent = d.meta.doc_kind_label || (d.meta.kind || '').toUpperCase();
    $('doc-set').textContent = d.meta.held_back ? 'Held back to score' : 'Training';
    $('doc-set').className = 'set' + (d.meta.held_back ? ' heldback' : '');
    var ds = $('doc-status');
    ds.textContent = '';
    var st = DC.docStatus(Object.assign({ run: S.rereading ? d.state : { state: 'done', names_held: DC.namesHeld(d.state) } }, d.meta));
    ds.appendChild(DC.statusNode(st));

    document.body.setAttribute('data-tint-own', '1');
    DC.setAppTint(st.group === 0 ? (st.held ? 'red' : 'yellow') : S.rereading ? 'yellow' : 'pass');
    var opt = $('doc-pick').querySelector('option[value="' + d.meta.sha256 + '"]');
    if (opt) opt.textContent = d.meta.name + ' · ' + st.words;
    var v = S.views[S.cur];
    $('pageno').textContent = v.loose ? 'Scans read as one piece' : 'Page ' + (v.pic || v.pages[0].n) + ' of ' + (d.run.pictures || n);
    $('page-by').textContent = v.inLoose ? 'Read with the other scanned pages' : v.pages[0] ? byWords(v.pages[0]) : '';
    $('note-page').setAttribute('aria-label', 'Note a problem on ' + label(v).toLowerCase());
    var wait = !!S.rereading;
    dis($('note-page'), wait || S.view !== 'review');
    E.zoomState();
    dis($('prev'), wait || S.cur === 0);
    dis($('next'), wait || S.cur >= n - 1);
    dis($('undo'), wait || !m.live.length);
    dis($('redo'), wait || !m.undone.length);
    var peek = $('peek');
    peek.setAttribute('aria-checked', String(S.peek));
    dis(peek, S.view === 'masked');
    $('pages').classList.toggle('peek', S.peek);
    $('figures').classList.toggle('peek', S.peek);
    document.querySelectorAll('button[data-view]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.dataset.view === S.view)); });
    $('hint').textContent = wait ? '' : S.draw ? 'Draw a box around the place on ' + label(S.views[S.draw.view]).toLowerCase() + ', or press Esc to go back to the note.'
      : S.view === 'masked' ? DC.who('The copy that is sent, with your changes in it.')
      : S.view === 'figures' ? 'Each line with a date and an amount, as read.'
      : DC.who('The text is what is sent. Press a mask or a figure to change it.');
    $('pages').hidden = wait || S.view !== 'review'; $('copy').hidden = wait || S.view !== 'masked'; $('figures').hidden = wait || S.view !== 'figures';
    if ($('rereading').textContent !== (wait ? S.rereading.words : '')) $('rereading').textContent = wait ? S.rereading.words : '';
    if (wait) return;
    if (S.view === 'masked') drawCopy(); else if (S.view === 'figures') F.draw($('figures'));
  }
  function render() {
    if (!S.doc || !S.doc.run || !S.doc.run.pages.length) return;
    DC.keepFocus(function () {
      drawChrome();
      if (!S.rereading) S.views.forEach(function (v, i) { drawBlock(i); });
      if (S.view === 'review') E.refit();
      drawPanel();
      drawDoc();
    }, function (key) {
      if (/^p?hide:/.test(key)) return E.nextHide(key);
      if (key.indexOf('rm:') === 0) return document.querySelector('[data-focus="mline:' + key.slice(3) + '"]');
      var a = /^(?:amt|tok):(\d+):(\d+):/.exec(key);
      if (a) return document.querySelector('#ln-' + a[1] + '-' + a[2] + ' .fixval');
      var r = /^rec:(\d+)$/.exec(key), rec = r && S.history.filter(function (h) { return h.n === +r[1]; })[0];
      if (rec && rec.op === 'fix_amount') return document.querySelector('[data-focus="amt:' + rec.page + ':' + rec.line + ':' + rec.start + '"]');
      return null;
    }, function () { return $('bench'); });
  }
  function setCur(i) {
    if (i === S.cur || i < 0 || i >= S.views.length) return;
    S.cur = i;
    drawChrome(); drawPanel();
  }
  function goPage(i, focus) {
    if (!S.doc || S.rereading || i < 0 || i >= S.views.length) return;
    S.cur = i; S.sel = null;
    drawChrome(); drawPanel();
    B[i].sec.scrollIntoView({ block: 'start' });
    if (focus) B[i].sec.focus({ preventScroll: true });
  }
  function onScroll() {
    if (S.rereading) return;
    var top = $('bench').getBoundingClientRect().top + 80, at = 0;
    B.forEach(function (b, i) { if (b.sec.getBoundingClientRect().top <= top) at = i; });
    setCur(at);
  }

  function say(t) { $('saved').textContent = t; }
  function edit(body, words) {
    if (body.page == null && body.picture == null) body.page = (S.views[S.cur].pages[0] || {}).n;
    var file = DC.asked(S);
    return DC.post('docs/' + file.sha + '/edits', body).then(function (r) {
      if (!file.here()) { Q.late(file, words + ' Saved on this computer.', true); return; }
      if (!file.same()) return reload().then(function () { say(words + ' Saved on this computer.'); });
      S.history.push(r.record);
      if (r.meta) S.doc.meta = r.meta; else S.doc.meta.confirmed_at = null;
      if (r.hand_words) S.doc.hand_words = r.hand_words; S.doc.books_rows = r.books_rows;
      var before = (S.needText || []).slice();
      S.needText = r.need_text || []; S.nameLeft = r.name_left || null;
      if (body.box && r.record.line == null) return reloadDoc().then(function () { if (file.here()) afterBox(before, words, r); });
      if (S.view === 'masked') loadCopy();
      render();
      var n = DC.effective(S.history).live.length, taught = r.taught_words || (S.doc.meta.held_back && body.line != null && S.site.edition !== 'standalone' ? HELD_WORDS : '');
      say(words + ' ' + n + (n === 1 ? ' change' : ' changes') + ' saved on this computer.' + (taught ? ' ' + taught : ''));
    }, function (err) { if (file.here()) say('Not saved: ' + err.message); else Q.late(file, 'Not saved: ' + err.message); });
  }

  var HELD_WORDS = 'Not taught: this file is held back to score Double Check, so it never teaches.';
  function teachOn() { return E.teaches(); }
  function hold() {
    var a = document.activeElement, lost = a && a.closest && a.closest('#pages, #copy, #figures, #ledger, .pop');
    S.readNo += 1; S.sel = null; S.draft = null;
    closeAll();
    if (lost) $('bench').focus();
    render();
  }

  function reload(turn) {
    var file = DC.asked(S), sha = file.sha;
    return Promise.all([DC.get('docs/' + sha + '/edits'), DC.get('docs/' + sha), DC.get('docs/' + sha + '/findings')]).then(function (r) {
      if (!file.same() || (turn && S.rereading !== turn)) return null;
      if (turn) {
        S.doc.state = r[1].state;
        if (DC.reading(r[1].state)) return r[1].state;
        if (!r[1].run || !r[1].run.pages.length) { turn.words = couldNot(r[1].run || {}); render(); return null; }
        S.rereading = null; S.readNo += 1; S.figMap = S.figSel = null;
      }
      S.history = r[0].history || [];
      S.notes = r[2].items || S.notes;
      S.doc.run = r[1].run; S.doc.meta = r[1].meta; S.needText = r[1].need_text || []; S.doc.hand_words = r[1].hand_words || {};
      S.doc.books_rows = r[1].books_rows; S.nameLeft = r[1].name_left || null;
      if (turn) { buildViews(); buildBlocks(); S.cur = Math.min(S.cur, S.views.length - 1); }
      if (S.view === 'masked') loadCopy();
      render();
      if (turn && S.cur && S.view === 'review') B[S.cur].sec.scrollIntoView({ block: 'start' });
      return null;
    });
  }
  function undo() { if (!off($('undo'))) edit({ op: 'undo' }, 'Undone.'); }
  function redo() { if (!off($('redo'))) edit({ op: 'redo' }, 'Redone.'); }

  function place(node, offset) {
    var e = node.nodeType === 3 ? node.parentNode : node;
    if (e.dataset && e.dataset.off != null) return Math.min(+e.dataset.off + (node.nodeType === 3 ? offset : (offset ? e.textContent.length : 0)), e.dataset.end != null ? +e.dataset.end : Infinity);
    if (e.classList && e.classList.contains('tx')) {
      var kids = e.childNodes;
      for (var k = offset; k < kids.length; k++) if (kids[k].dataset && kids[k].dataset.off != null) return +kids[k].dataset.off;
      return null;
    }
    var up = e.closest && e.closest('[data-off]');
    return up ? +up.dataset.off : null;
  }
  function picked() {
    var sel = window.getSelection();
    if (!sel || sel.isCollapsed || !sel.rangeCount) return null;
    var a = sel.anchorNode, f = sel.focusNode;
    var la = (a.nodeType === 3 ? a.parentNode : a).closest('.ln'), lf = (f.nodeType === 3 ? f.parentNode : f).closest('.ln');
    if (!la || la !== lf) return la || lf ? { error: 'Select words on one line at a time.' } : null;
    var n = +la.dataset.page, i = +la.dataset.line, p1 = place(a, sel.anchorOffset), p2 = place(f, sel.focusOffset);
    if (p1 == null || p2 == null) return null;
    var s = Math.min(p1, p2), e = Math.max(p1, p2), line = pageByN(n).lines[i];
    while (s < e && line[s] === ' ') s++;
    while (e > s && line[e - 1] === ' ') e--;
    if (s >= e) return null;
    return { page: n, line: i, start: s, end: e, text: line.slice(s, e), rect: sel.getRangeAt(0).getBoundingClientRect() };
  }
  function onUp(e) {
    if (S.view !== 'review' || !e.target.closest('.sheet')) return;
    var p = picked();
    if (!p) return;
    if (p.error) { say(p.error); return; }
    setCur(viewOfPage(p.page));
    S.pending = p;
    openPicker(p);
  }

  function placePop(pop, rect) {
    pop.hidden = false;
    var pw = pop.offsetWidth, ph = pop.offsetHeight, x = rect.left, y = rect.bottom + 8;
    if (x + pw > innerWidth - 8) x = innerWidth - pw - 8;
    if (y + ph > innerHeight - 8) y = Math.max(8, rect.top - ph - 8);
    pop.style.left = Math.max(8, x) + 'px';
    pop.style.top = Math.max(8, y) + 'px';
  }
  function closeAll() {
    E.close(false);
    ['picker', 'noter'].forEach(function (id) { $(id).hidden = true; });
    S.pending = null; S.draw = null;
    P.draft = null; P.anchor = null;
  }
  function closePop(id) {
    $(id).hidden = true;
    S.pending = null;
    if (P.draft || P.anchor) { var v = P.view; P.draft = null; P.anchor = null; if (S.doc && B[v] && B[v].ov) drawOverlay(v); }
    if (S.returnFocus && document.contains(S.returnFocus)) S.returnFocus.focus();
    S.returnFocus = null;
  }
  function buildKinds() {
    var box = $('kinds'), groups = {};
    box.textContent = '';
    S.site.kinds.forEach(function (k) {
      var f = DC.fam(k);
      if (!groups[f]) {
        var fs = el('fieldset', 'fam');
        fs.appendChild(el('legend', 'c-' + f, DC.FAMILY_WORDS[f] || f));
        fs.appendChild(el('div', 'opts'));
        groups[f] = fs;
        box.appendChild(fs);
      }
      var lab = el('label', 'opt'), inp = el('input');
      inp.type = 'radio'; inp.name = 'kind'; inp.value = k;
      lab.appendChild(inp);
      lab.appendChild(el('span', null, DC.word(k)));
      groups[f].querySelector('.opts').appendChild(lab);
    });
  }
  function maskWords(p, from) {
    closeAll();
    setCur(viewOfPage(p.page));
    S.pending = Object.assign({ text: pageByN(p.page).lines[p.line].slice(p.start, p.end) }, p);
    if (S.site.kinds.indexOf(p.kind) >= 0) S.lastKind = p.kind;
    openPicker(S.pending, from.getBoundingClientRect(), from);
  }
  function hideWord(n, w) {
    closeAll();
    edit({ op: 'add', page: n, line: w.line, start: w.start, end: w.end, kind: 'NAME', teach: teachOn() }, '\u201c' + w.text + '\u201d is hidden.');
  }
  function openPicker(p, rect, from) {
    S.returnFocus = from || $('bench');
    $('picker-go').textContent = p.box ? 'Mask this box' : 'Mask it';
    $('picker-h').textContent = p.box ? 'What is in this box?' : 'What did Double Check miss?';
    $('picker-note').textContent = p.box ? D.boxNote(S.views[p.view].pages[0] || {}) : 'Line ' + (p.line + 1) + ': "' + p.text + '"';
    $('picker-amount-row').hidden = !!p.box;
    var r = $('picker').querySelector('input[value="' + S.lastKind + '"]') || $('picker').querySelector('input[name="kind"]');
    r.checked = true;
    placePop($('picker'), rect || p.rect);
    r.focus();
  }
  function onPick(e) {
    e.preventDefault();
    var k = ($('picker').querySelector('input[name="kind"]:checked') || {}).value, p = S.pending;
    if (!k || !p) return;
    S.lastKind = k;
    var teach = teachOn();
    closePop('picker');
    if (p.box) {
      var v = S.views[p.view], body = { op: 'add', kind: k, box: p.box };
      if (v.pages.length) body.page = v.pages[0].n; else body.picture = v.pic;
      if (v.pages.length && v.pic) body.picture = v.pic;
      edit(body, DC.word(k) + ' box masked.');
      return;
    }
    window.getSelection().removeAllRanges();
    edit({ op: 'add', page: p.page, line: p.line, start: p.start, end: p.end, kind: k, teach: teach }, DC.word(k) + ' masked.');
  }
  function pickAmount() {
    var p = S.pending;
    if (!p || p.box) return;
    closePop('picker');
    window.getSelection().removeAllRanges();
    var pg = pageByN(p.page), fix = DC.effective(S.history).live.filter(function (r) {
      return r.op === 'fix_amount' && r.page === p.page && r.line === p.line && r.start < p.end && p.start < r.end;
    })[0];
    if (fix) E.show({ what: 'fixed', pg: pg, rec: fix, focusKey: 'rec:' + fix.n }, p.rect);
    else E.show({ what: 'amount', pg: pg, amt: { line: p.line, start: p.start, end: p.end, text: p.text }, focusKey: null }, p.rect);
  }

  function wire() {
    document.querySelectorAll('button[data-view]').forEach(function (b) {
      b.addEventListener('click', function () { S.view = b.dataset.view; closeAll(); if (S.view === 'masked') loadCopy(); render(); });
    });
    $('undo').addEventListener('click', undo);
    $('redo').addEventListener('click', redo);
    $('peek').addEventListener('click', function () {
      if (off($('peek'))) return;
      S.peek = !S.peek; drawChrome();
      say(S.peek ? 'Masks outlined: what is under them shows.' : 'Masks blacked out again.');
    });
    E.wire();
    $('note-page').addEventListener('click', function () { if (!off($('note-page'))) openNoter(S.cur, null, $('note-page')); });
    $('prev').addEventListener('click', function () { if (!off($('prev'))) goPage(S.cur - 1, true); });
    $('next').addEventListener('click', function () { if (!off($('next'))) goPage(S.cur + 1, true); });
    $('unreadable').addEventListener('click', function () {
      var pg = S.views[S.cur].pages[0];
      if (!off($('unreadable')) && pg && !model(pg).unreadable) edit({ op: 'unreadable', page: pg.n }, 'Page marked as unreadable.');
    });
    $('checked').addEventListener('click', function () {
      if (off($('checked'))) return;
      if (S.cur < S.views.length - 1) { goPage(S.cur + 1, true); return; }
      Q.nextFile();
    });
    var openDoc = function () { var v = $('doc-pick').value; if (S.doc && v !== S.doc.meta.sha256) location.href = DC.link('index.html', { doc: v }); };
    $('doc-go').addEventListener('click', openDoc);
    $('doc-pick').addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); openDoc(); } });
    var pages = $('pages');
    pages.addEventListener('mouseup', onUp);
    $('bench').addEventListener('scroll', function () { requestAnimationFrame(onScroll); }, { passive: true });
    $('picker').addEventListener('submit', onPick);
    $('picker-cancel').addEventListener('click', function () { closePop('picker'); });
    $('picker-amount').addEventListener('click', pickAmount);
    $('noter').addEventListener('submit', onNote);
    $('note-cancel').addEventListener('click', function () { S.draft = null; closePop('noter'); });
    $('note-text').addEventListener('input', warn);
    $('note-draw').addEventListener('click', function () {
      if (off($('note-draw'))) return;
      keepDraft();
      S.draw = { view: S.draft.view };
      $('noter').hidden = true;
      render();
      B[S.draft.view].sec.scrollIntoView({ block: 'start' });
      say('Draw a box on the page, or press Esc to go back to the note.');
    });
    $('note-clear').addEventListener('click', function () { keepDraft(); S.draft.box = null; reopenNoter(); });

    DCWords.fillKinds($('kind'), document);
    var kindWait = 0;
    $('kind').addEventListener('change', function () {
      $('kind-other-row').hidden = $('kind').value !== 'other';
      clearTimeout(kindWait);
      if ($('kind').value === 'other') $('kind-other').focus(); else kindWait = setTimeout(function () { saveRecord('kind'); }, 400);
    });
    $('kind-other').addEventListener('change', function () { saveRecord('kind'); });
    $('client').addEventListener('change', function () { saveRecord('client'); });
    $('papers-of').addEventListener('change', function () { $('client').value = $('papers-of').value; saveRecord('client'); });
    $('record').addEventListener('submit', function (e) { e.preventDefault(); saveRecord(document.activeElement === $('kind-other') ? 'kind' : 'client'); });
    Q.wire();
    $('confirm').addEventListener('click', confirmIt);
    $('show-left').addEventListener('click', function () {
      var d = (S.nameLeft || [])[0] || D.firstAsk();
      if (!d) return;
      S.view = 'review'; closeAll(); S.cur = viewOfPage(d.page); S.sel = null; render();
      var row = $('ln-' + d.page + '-' + d.line), to = (row && row.querySelector('.tok.doubt, .hide-word')) || B[S.cur].sec;
      (row || to).scrollIntoView({ block: 'center' });
      to.focus({ preventScroll: true });
    });
    $('send-books').addEventListener('click', function () { send('books', $('send-books')); });
    $('send-tax').addEventListener('click', function () { send('tax-prep', $('send-tax')); });
    $('send-copy').addEventListener('click', function () { send('copy', $('send-copy')); });
    document.addEventListener('keydown', function (e) {
      var typing = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) && e.target.type !== 'radio' && e.target.type !== 'checkbox';
      if (e.key === 'Escape') {
        if (E.isOpen()) { E.close(); return; }
        if (S.draw) { S.draw = null; P.draft = null; P.anchor = null; render(); reopenNoter(); return; }
        if (!$('noter').hidden) { S.draft = null; closePop('noter'); } else if (!$('picker').hidden) closePop('picker');
        return;
      }
      if (e.key === 'Enter' && e.target.type === 'radio' && !$('picker').hidden) { e.preventDefault(); $('picker').requestSubmit(); return; }
      if (e.ctrlKey || e.metaKey) {
        if (typing) return;
        var k = e.key.toLowerCase();
        if (k === 'z' && !e.shiftKey) { e.preventDefault(); undo(); }
        else if (k === 'y' || (k === 'z' && e.shiftKey)) { e.preventDefault(); redo(); }
        return;
      }
      if (typing || e.altKey || !$('picker').hidden || E.isOpen() || !$('noter').hidden) return;
      if (e.key === '[' || e.key === ']') { e.preventDefault(); $(e.key === ']' ? 'file-next' : 'file-prev').click(); return; }
      E.zoomKey(e);
    });
  }
  function fail(t) { $('pages').textContent = ''; $('pages').appendChild(el('p', 'bench-msg', t)); $('doc-name').textContent = 'No document'; $('docbox').hidden = true; }
  function couldNot(run) { return 'Double Check could not open this document: ' + DC.refusedWords(run.refused, run.words) + DC.countWords(run.counts) + '.'; }
  function start() {
    DC.nav('review');
    wire();
    DC.readout();
    setInterval(DC.readout, 1000);
    Promise.all([DC.get('site'), DC.get('docs')]).then(function (r) {
      S.site = r[0];
      if (S.site.edition === 'standalone') DCWords.onItsOwn();
      DCWords.fillKinds($('kind'), document, S.site.use);
      buildKinds();
      S.docs = r[1].documents || [];
      var read = DC.fileOrder(S.docs);
      var pick = $('doc-pick');

      var heads = DCWords.groups();
      heads.forEach(function (h, g) {
        var mine = read.filter(function (d) { return DC.docStatus(d).group === g; });
        if (!mine.length) return;
        var og = el('optgroup');
        og.label = h + ' (' + mine.length + ')';
        mine.forEach(function (d) { var o = el('option', null, d.name + ' · ' + DC.docStatus(d).words); o.value = d.sha256; og.appendChild(o); });
        pick.appendChild(og);
      });
      read = [].slice.call(pick.querySelectorAll('option')).map(function (o) { return S.docs.filter(function (d) { return d.sha256 === o.value; })[0]; });
      var want = DC.params.get('doc') || (read[0] && read[0].sha256);
      if (!want) { fail('Nothing has been read yet. Drop documents on the Drop screen, and they show here once Double Check has read them.'); return null; }
      pick.value = want;
      return Promise.all([DC.get('docs/' + want), DC.get('docs/' + want + '/edits'), DC.get('docs/' + want + '/findings')]);
    }).then(function (r) {
      if (!r) return;
      S.doc = r[0]; DC.speak(S.doc);
      S.history = r[1].history || [];
      S.notes = r[2].items || [];
      S.needText = S.doc.need_text || [];
      S.nameLeft = S.doc.name_left || null;
      S.noteKinds = r[2].kinds || {};
      $('doc-name').textContent = S.doc.meta.name + (window.DCWords && DCWords.fromFirm(S.doc.meta) ? ' · ' + DCWords.fromFirm(S.doc.meta) : '') + (S.doc.meta.case_marks_text ? ' · ' + S.doc.meta.case_marks_text : '');
      if (!S.doc.run) { fail('This document has not been read yet. Start it on the Drop screen.'); return; }
      if (!S.doc.run.pages.length) { fail(couldNot(S.doc.run)); return; }
      buildViews();
      buildBlocks();
      render();
      Q.draw();
      var want = +DC.params.get('page');
      if (want) { for (var i = 0; i < S.views.length; i++) if (S.views[i].pic === want) { goPage(i, true); break; } }
      var n = DC.effective(S.history).live.length;
      say(n ? n + (n === 1 ? ' change' : ' changes') + ' saved on this computer.' : 'No changes yet.');
      if (DC.reading(S.doc.state)) D.readAgain();
    }).catch(function (err) { fail('Can\'t reach Double Check on this computer (' + err.message + '). Start it again, then reload this page.'); });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
