(function () {
  'use strict';
  var el = DC.el, $ = DC.$;
  var shown = null, started = {}, pinned = DC.params.get('doc');

  var HOLD = 5000, hold = null, lastRunning = null, holdTimer = null;
  document.body.setAttribute('data-tint-own', '1');
  function ring(frac, busy) {
    var f = $('w-ring-fill');
    if (!f) return;
    f.style.strokeDashoffset = String(100 - Math.max(0, Math.min(1, frac)) * 100);
    $('w-tile').classList.toggle('busy', !!busy);
  }
  function hero(d, kick, tint) {
    $('w-kick').textContent = kick;
    $('w-name').textContent = d ? d.name : 'Waiting for a document';
    if (tint) DC.setAppTint(tint);
    var rev = $('w-review'), done = d && d.run.state === 'done';
    rev.hidden = !done;
    if (done) { rev.href = DC.link('index.html', { doc: d.sha256 }); rev.setAttribute('aria-label', 'Review ' + d.name); }
  }
  function countdown() {
    var c = $('w-count'), stay = $('w-stay');
    clearInterval(holdTimer);
    if (!hold) { c.textContent = ''; stay.hidden = true; return; }
    stay.hidden = false;
    var say = function () {
      var left = Math.ceil((hold.until - Date.now()) / 1000);
      if (left <= 0) { clearInterval(holdTimer); c.textContent = ''; stay.hidden = true; hold = null; shown = null; tick(); return; }
      c.textContent = 'Next file in ' + left + ' s';
    };
    say();
    holdTimer = setInterval(say, 250);
  }

  function lineNode(text, i, masks, heldWords) {
    var row = el('div', 'ln' + (heldWords != null ? DC.alone() ? ' held own' : ' held' : ''));
    row.appendChild(el('span', 'no', String(i + 1)));
    var tx = el('span', 'tx'), at = 0;
    masks.filter(function (m) { return m.line === i; }).sort(function (a, b) { return a.start - b.start; }).forEach(function (m) {
      if (m.start > at) quiet(text.slice(at, m.start), false);
      var t = el('span', 'tok mask f-' + DC.fam(m.kind), DC.said(text.slice(m.start, m.end)));
      t.title = DCWords.whyMasked(m.rule, m.kind);
      tx.appendChild(t);
      at = m.end;
    });
    if (at < text.length) quiet(text.slice(at), true);
    function quiet(t, last) { DC.quiet(t, last).forEach(function (q) { tx.appendChild(el('span', q[1] ? 'quiet' : null, q[0])); }); }
    settle(tx, text.charAt(0) === '"');
    row.appendChild(tx);
    if (heldWords != null) row.appendChild(el('span', 'why', heldWords));
    return row;
  }

  function settle(tx, quoted) {
    var marks = [].slice.call(tx.querySelectorAll('.quiet')).filter(function (q) { return /@/.test(q.textContent); });
    var tail = [].slice.call(tx.children).filter(function (k) { return !k.classList.contains('quiet'); }).pop();
    var m = marks.length && tail && /^([^]*?)"?((?:,-?\d+(?:\.\d+)?)+)"?,*$/.exec((/,$/.test(marks[marks.length - 1].textContent) ? ',' : '') + tail.textContent), figures = m ? m[2].slice(1).split(',') : [];
    var first = tx.firstChild, end = tx.lastChild;
    if (!marks.length && end && end.className === 'quiet' && end.textContent.charAt(0) === '"' && !first.classList.contains('tok')) first.textContent = first.textContent.replace(/^"/, '');
    if (!marks.length || figures.length !== marks.length) return;
    marks.forEach(function (q, i) { q.textContent = (quoted ? q.textContent : q.textContent.replace(/,$/, '')).replace(/@[a-z]+/, figures[i]); q.className = ''; });
    tail.textContent = m[1];
    if (!first.classList.contains('tok')) first.textContent = first.textContent.replace(/^"/, '');
  }

  function drawLive(d) {
    var live = d.run.live || { step: 'typed', seconds: elapsed(d) }, w = DC.liveWords(live, d.run.pages), sheet = $('sheet');
    $('now-h').textContent = 'Reading ' + d.name + ' now.';
    sheet.textContent = '';
    var box = el('section', 'live');
    box.setAttribute('aria-label', 'What Double Check is doing now');
    box.appendChild(el('h2', null, w.now));
    var dl = el('dl');
    function row(k, v, dot) {
      dl.appendChild(el('dt', null, k));
      var dd = el('dd');
      if (dot) dd.appendChild(el('span', 'dot ' + dot));
      dd.appendChild(document.createTextNode(v));
      dl.appendChild(dd);
    }
    var m = w.model;
    row('Local model', live.mode === 'off' ? 'Off: picture reading is switched off for this run' : 'The local model is ' + DC.MODEL_WORDS[m],
      { off: 'd-off', starting: 'd-open', on: 'd-busy', names: 'd-busy' }[m]);
    row('Reading with', { typed: 'The typed text on each page', reader: 'The text reader, from each page picture',
      model_start: 'The local model, from each page picture', model: 'The local model, from each page picture',
      check: 'Both readings, line by line', names: 'The local model, looking for names in the text read' }[live.step] || 'Double Check');
    row('Pages', (live.scan_pages ? live.scan_pages + ' scanned' : '') + (d.run.pages ? (live.scan_pages ? ' of ' : '') + d.run.pages + ' in the file' : 'counting'));
    row('Time so far', DC.clock(live.seconds));
    box.appendChild(dl);
    var n = d.run.pages || live.scan_pages || 0;
    if (n) {
      var strip = el('ol', 'strip');
      strip.setAttribute('aria-label', 'Pages: read by the text reader, read by the local model, or waiting');
      for (var k = 1; k <= n; k++) {
        var byModel = (live.model_done || []).indexOf(k) >= 0, byReader = (live.reader_done || []).indexOf(k) >= 0;
        var li = el('li', (byModel ? 's-model' : byReader ? 's-reader' : '') + (live.page_now === k ? ' s-now' : ''), String(k));
        li.title = 'Page ' + k + ': ' + (byModel ? 'read by the local model' : byReader ? 'read by the text reader' : live.page_now === k ? 'being read now' : 'waiting');
        strip.appendChild(li);
      }
      box.appendChild(strip);
      box.appendChild(el('p', 'after', 'Black: read by the local model. Solid outline: read by the text reader. Dashed: waiting. Blue ring: being read now.'));
    }
    sheet.appendChild(box);
  }
  function unread(run) { return run.pages.filter(function (p) { return p.names_unread; }); }

  function afterWords(run) {
    var model = [], held = [], scans = false;
    run.pages.forEach(function (p) {
      var at = p.flagged ? p.picture : p.pic;
      if (p.flagged) held.push(at || p.n);
      else if (/^model/.test(p.read_by || '')) { if (at) model.push(at); else scans = true; }
    });
    var s = model.length ? 'The local model read page' + (model.length > 1 ? 's ' : ' ') + model.join(', ') + ' from their pictures.'
      : scans ? 'The local model read the scanned pages from their pictures.' : 'It had typed text, so no page picture was needed.';
    if (held.length) s += ' Nothing could read page' + (held.length > 1 ? 's ' : ' ') + held.join(', ') + ': held for you.';
    var names = unread(run).map(function (p) { return p.pic || p.n; });
    if (names.length) s += ' No model checked the names on page' + (names.length > 1 ? 's ' : ' ') + names.join(', ') + ': look over every word there.';
    return s;
  }
  function showDoc(d) {
    if (d.run.state === 'running') {
      started[d.sha256] = started[d.sha256] || Date.now();
      shown = d.sha256 + ':running';
      drawLive(d);
      var live = d.run.live || {}, n = d.run.pages || live.scan_pages || 0;
      var got = {}; (live.model_done || []).concat(live.reader_done || []).forEach(function (k) { got[k] = 1; });
      var k = Object.keys(got).length;
      ring(n ? k / n : 0, !k);
      hero(d, 'Reading now · ' + DC.clock(elapsed(d)), 'none');
      return;
    }
    if (shown === d.sha256 + ':' + d.run.state) return;
    shown = d.sha256 + ':' + d.run.state;
    var sheet = $('sheet');
    DC.get('docs/' + d.sha256).then(function (doc) {
      var run = doc.run;
      DC.speak(doc);
      sheet.textContent = '';
      if (!run || !run.pages.length) {
        $('now-h').textContent = d.name + ': refused.';
        ring(1, false);
        hero(d, 'Could not be read', 'red');
        var why = DC.refusedWords(run && run.refused, run && run.words) || 'no text it could read';
        sheet.appendChild(el('p', 'bench-msg', 'Double Check could not read it: ' + why + DC.countWords(run && run.counts) + '. Read it again from the Home screen, or drop a clearer copy.'));
        return;
      }
      var masks = 0, held = 0, places = 0;
      run.pages.forEach(function (p) {
        var un = p.masks.filter(DC.unsure).length;
        masks += p.masks.length - un; places += un; held += (p.held || []).length;
        var h = el('h2', 'sec-h', 'Page ' + p.n + (p.read_by === 'model' ? ' · read by the local model from its picture' : p.read_by === 'model-low-res' ? ' · read by the local model from its picture · ' + p.hint : ''));
        sheet.appendChild(h);
        var heldAt = {};
        (p.held || []).forEach(function (x) { heldAt[x.line] = DCWords.heldWords(x, DC.alone()); });
        p.lines.forEach(function (t, i) { sheet.appendChild(lineNode(t, i, p.masks, heldAt[i])); });
      });
      var namesHeld = DC.namesHeld(doc.state), flaggedPages = run.pages.filter(function (p) { return p.flagged; }).length;
      var result = namesHeld ? 'red' : held || flaggedPages || unread(run).length ? 'yellow' : 'pass';
      ring(1, false);
      hero(d, result === 'red' ? 'Read · its names were not checked' : result === 'yellow' ? 'Read · waits for you' : DCWords.namesUnchecked(doc.state) ? 'Read' : 'Read clean', result);
      var sp = doc.state && doc.state.seconds_per_page, secs = doc.state && doc.state.seconds;
      $('now-h').textContent = d.name + ': read ' + (run.pictures || run.pages.length) + ((run.pictures || run.pages.length) === 1 ? ' page' : ' pages') +
        (secs ? ' in ' + DC.clock(secs) : sp ? ' at ' + sp.toFixed(1) + ' s a page' : '') + '. ' + masks + (masks === 1 ? ' mask' : ' masks') + ', ' + (places ? places + ' not sure, ' : '') + held + ' held for a person. ' + afterWords(run);
    }, function (err) { sheet.textContent = ''; sheet.appendChild(el('p', 'bench-msg', 'Could not read it: ' + err.message)); });
  }
  var drawn = null;
  function elapsed(d) { return d.run.live ? d.run.live.seconds : Math.round((Date.now() - (started[d.sha256] || Date.now())) / 1000); }

  function drawList(docs, running) {
    var sig = JSON.stringify(docs.map(function (d) { return [d.sha256, d.run.state, d.run.pages, d.run.seconds_per_page, d.run.state === 'running' ? elapsed(d) : 0]; }));
    if (sig === drawn) return;
    drawn = sig;
    DC.keepFocus(function () {
      var q = $('queue');
      q.textContent = '';
      $('counts').textContent = docs.length + ' in all · ' + running.length + ' reading now';
      docs.slice().reverse().forEach(function (d) {
        var li = el('li', 'row'), s = d.run.state;
        li.appendChild(el('span', 'code ' + ({ done: 'st-done', running: 'st-running', refused: 'st-refused', error: 'st-error' }[s] || ''), s === 'done' ? 'READ' : s === 'running' ? 'NOW' : s === 'queued' ? 'WAITING' : s === 'error' ? 'STOPPED' : s.toUpperCase()));
        var b = el('button', 'where-btn', d.name);
        b.type = 'button';
        b.dataset.focus = 'doc:' + d.sha256;
        b.addEventListener('click', function () { pinned = d.sha256; shown = null; tick(); });
        var w = el('span', 'where'); w.appendChild(b); li.appendChild(w);
        if (s === 'done') { var a = el('a', 'link', 'Review'); a.href = DC.link('index.html', { doc: d.sha256 }); a.dataset.focus = 'rev:' + d.sha256; a.setAttribute('aria-label', 'Review ' + d.name); li.appendChild(a); }
        else if (s === 'running') li.appendChild(el('span', 'status', elapsed(d) + ' s'));
        else li.appendChild(el('span', 'status', s === 'queued' && d.run.place ? d.run.place + ' of ' + d.run.of : ''));
        if (s === 'queued' && d.run.place) li.appendChild(el('span', 'rule', 'Waiting its turn (' + d.run.place + ' of ' + d.run.of + ')'));
        if (s === 'error' && d.run.why) li.appendChild(el('span', 'rule', 'Stopped: ' + d.run.why));
        if (d.run.seconds_per_page) li.appendChild(el('span', 'rule', d.run.pages + (d.run.pages === 1 ? ' page' : ' pages') + ' · ' + d.run.seconds_per_page.toFixed(1) + ' s a page'));
        q.appendChild(li);
      });
      if (!docs.length) q.appendChild(el('li', 'row empty-row', 'No documents yet.'));
    }, null, function () { return $('bench'); });
  }
  function tick() {
    DC.get('docs').then(function (r) {
      var docs = r.documents || [];
      var running = docs.filter(function (d) { return d.run.state === 'running'; });
      drawList(docs, running);
      var next = DC.nextToReview(docs, null);
      $('review-next').hidden = !next;
      if (next) $('review-next').href = DC.link('index.html', { doc: next.sha256 });
      var pick = pinned && docs.filter(function (d) { return d.sha256 === pinned; })[0];
      var latest = running[0] || docs.filter(function (d) { return d.run.state === 'done' || d.run.state === 'refused'; })
        .sort(function (a, b) { return String(b.dropped_at).localeCompare(String(a.dropped_at)); })[0];
      var nowRunning = running[0] ? running[0].sha256 : null;
      if (lastRunning && lastRunning !== nowRunning && !pinned) {
        hold = { sha: lastRunning, until: Date.now() + HOLD };
        countdown();
      }
      lastRunning = nowRunning;
      var held = hold && Date.now() < hold.until && docs.filter(function (d) { return d.sha256 === hold.sha; })[0];
      if (held) pick = held;
      else if (running[0] && !pinned) pick = running[0];
      if (pick || latest) showDoc(pick || latest);
      else hero(null, 'Watching', DC.inboxWaiting ? 'inbox' : 'none');
    }, function (err) { $('counts').textContent = 'Can\'t reach the review program: ' + err.message; });
  }
  function start() {
    DC.nav('watch');
    $('w-stay').addEventListener('click', function () { if (hold) pinned = hold.sha; hold = null; countdown(); });
    tick();
    DC.readout();
    setInterval(function () { DC.readout(); tick(); }, 1000);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
