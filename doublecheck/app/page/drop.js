(function () {
  'use strict';
  var el = DC.el, $ = DC.$;
  var docs = [], open = null, doneOpen = false;

  var STAGE = !!(document.body && document.body.classList && document.body.classList.contains('stage-body'));
  var CODE_WORD = 'client code ';
  function say(t) { $('status').textContent = t; }
  function stateWords(d) {
    var run = d.run, s = (run && run.state) || 'waiting';
    if (s === 'done') return [run.flagged ? 'Read, ' + run.flagged + (run.flagged === 1 ? ' page' : ' pages') + ' flagged: mark by hand' + DC.countWords(run.counts) : 'Read', 'st-done'];
    if (s === 'running') return ['Reading now', 'st-running'];
    if (s === 'queued') return ['Waiting its turn' + (run.place ? ' (' + run.place + ' of ' + run.of + ')' : ''), ''];
    if (s === 'refused') return ['Refused: ' + DC.refusedWords(run.refused, run.words) + DC.countWords(run.counts), 'st-refused'];
    if (s === 'error') return ['Stopped: ' + (run.why || 'the run stopped'), 'st-error'];
    return ['Not started', ''];
  }

  function waitsWords(run) {
    var c = run.counts || {}, held = c.identity_held || 0, scans = c.scan_pages_to_person || 0, out = [];
    if (run.flagged) out.push(run.flagged + (run.flagged === 1 ? ' page' : ' pages') + ' to mark by hand');
    if (held) out.push(held + (held === 1 ? ' line' : ' lines') + ' held for you');
    if (run.names_unread) out.push(run.names_unread + (run.names_unread === 1 ? ' page' : ' pages') + ' whose names no model checked');
    if (scans) out.push(scans + (scans === 1 ? ' scanned page' : ' scanned pages') + ' for you to mark');
    return out.join(', ');
  }

  function plainRefused(run) {
    var seen = {}, out = [];
    (run.refused || []).forEach(function (c) {
      var w = String((run.words && run.words[c]) || DC.REFUSED_WORDS[c] || 'it was refused').replace(/\s*\([^)]*\)\s*$/, '');
      if (!seen[w]) { seen[w] = 1; out.push(w); }
    });
    return (out.join('; ') || 'it was refused') + '. Read it again, or open it to mark it by hand.';
  }
  function outcome(d) {
    var run = d.run || {}, s = run.state;
    if (s === 'done') {
      if (DC.namesHeld(run)) return { tint: 'red', words: 'Names not checked: read it again before it can be sent' };
      var waits = waitsWords(run);
      if (waits) return { tint: 'yellow', words: 'Waits for you: ' + waits };
      return { tint: 'pass', words: 'Read, nothing flagged' };
    }
    if (s === 'refused') return { tint: 'red', words: 'Could not be read: ' + plainRefused(run), codes: DC.refusedWords(run.refused, run.words) };
    if (s === 'error') return { tint: 'red', words: 'Stopped: ' + (run.why || 'the run stopped') };
    return null;
  }

  var dropSeq = {}, dropN = 0;
  function lineRank(d) { var r = d.run || {}; return r.state === 'running' ? 1 : r.state === 'queued' ? 2 + (r.place || 0) : 0; }
  function byDrop(a, b) {
    return String(a.dropped_at).localeCompare(String(b.dropped_at)) ||
      ((a.sha256 in dropSeq && b.sha256 in dropSeq) ? dropSeq[a.sha256] - dropSeq[b.sha256] : lineRank(a) - lineRank(b));
  }
  var drawn = null;
  function draw() {

    var sig = JSON.stringify([docs, open]);
    if (sig === drawn) return;
    drawn = sig;
    DC.keepFocus(drawRows, null, function () { return $('files'); });
  }
  function linkBtn(text, focus, label, fn, cls) {
    var b = el('button', 'link' + (cls ? ' ' + cls : ''), text);
    b.type = 'button';
    b.dataset.focus = focus;
    if (label) b.setAttribute('aria-label', label);
    b.addEventListener('click', fn);
    return b;
  }
  function deleteAsk(d) {
    var box = el('div', 'del-ask');
    box.appendChild(el('span', null, 'Delete this file and everything Double Check kept for it?'));
    var line = el('span', 'delall-row');
    var yes = el('button', 'btn small', 'Delete');
    yes.type = 'button'; yes.dataset.focus = 'delyes:' + d.sha256;
    yes.addEventListener('click', function () {
      DC.post('docs/' + d.sha256 + '/delete', {}).then(function () { open = null; say('Deleted ' + d.name + ' and everything kept for it.'); refresh(); },
        function (er) { open = null; say('Not deleted: ' + er.message); refresh(); });
    });
    line.appendChild(yes);
    line.appendChild(linkBtn('Keep it', 'delno:' + d.sha256, null, function () { open = null; draw(); var b = document.querySelector('[data-focus="del:' + d.sha256 + '"]'); if (b) b.focus(); }));
    box.appendChild(line);
    return box;
  }

  function ledgerRow(d) {
    var out = outcome(d), st = DC.docStatus(d), run = d.run || {}, reading = run.state === 'running';
    if (out && out.tint === 'yellow' && d.confirmed_at) out = null;
    var tint = out ? out.tint : (run.state === 'running' || run.state === 'queued' ? 'none' : 'pass');
    var li = el('li', 'l-row t-' + tint);
    li.appendChild(el('span', 'l-dot'));
    var mid = el('div', 'l-mid');
    mid.appendChild(el('span', 'l-name', d.name));
    var said = out && out.tint !== 'pass' ? out.words :
      (reading ? 'Being read now' : run.state === 'queued' ? 'Waiting its turn' + (run.place ? ' (' + run.place + ' of ' + run.of + ')' : '') : st.words);
    var line = el('span', 'l-said', said);
    if (out && out.codes) line.title = out.codes;
    mid.appendChild(line);
    if (d.client_code) mid.appendChild(el('span', 'l-who', DC.whose.nameOf(d.client_code)));
    li.appendChild(mid);
    var label = DCWords.readAction(d.run);
    if (run.state === 'done') {
      var a = el('a', 'l-go', 'Review');
      a.href = DC.link('index.html', { doc: d.sha256 });
      a.dataset.focus = 'act:' + d.sha256;
      a.setAttribute('aria-label', 'Review ' + d.name);
      li.appendChild(a);
    } else if (label && !reading && run.state !== 'queued') {
      var go = linkBtn(label, 'act:' + d.sha256, label + ': ' + d.name, function () { enqueue(d.sha256); }, 'l-go');
      li.appendChild(go);
    } else {
      li.appendChild(el('span', 'l-go-none'));
    }
    var more = el('details', 'l-more');
    var sum = el('summary', null, '\u22EF');
    sum.setAttribute('aria-label', 'More for ' + d.name);
    sum.dataset.focus = 'more:' + d.sha256;
    more.appendChild(sum);
    var menu = el('div', 'l-menu');
    if (run.state === 'done' && label) menu.appendChild(linkBtn(label, 'again:' + d.sha256, label + ': ' + d.name, function () { enqueue(d.sha256); }));
    menu.appendChild(el('span', 'l-meta', d.client_code ? 'Its clean copy goes in ' + (DC.whose.folderOf(d.client_code) || 'your send folder') : 'Nobody named yet'));
    var del = linkBtn('Delete', 'del:' + d.sha256, 'Delete ' + d.name, function () {
      if (reading) { deleteWait = { sha: d.sha256, words: d.name + ' is being read now. Delete it when the reading ends.' }; say(deleteWait.words); return; }
      open = { sha: d.sha256, what: 'del' }; draw();
      var y = document.querySelector('[data-focus="delyes:' + d.sha256 + '"]'); if (y) y.focus();
    }, 'danger');
    menu.appendChild(del);
    more.appendChild(menu);
    li.appendChild(more);
    if (open && open.sha === d.sha256) li.appendChild(deleteAsk(d));
    return li;
  }
  function rosterRow(d) {
    if (STAGE) return ledgerRow(d);

    var out = outcome(d), st = DC.docStatus(d), tinted = out && (st.group === 0 || out.tint === 'red');
    var li = el('li', 'r-row' + (tinted ? ' t-' + out.tint : '')), reading = d.run && d.run.state === 'running', run = d.run || {};
    var head = el('div', 'r-head');
    head.appendChild(DC.statusNode(st));
    if (run.state === 'queued' && run.place) head.appendChild(el('span', 'r-place', run.place + ' of ' + run.of));
    li.appendChild(head);
    li.appendChild(el('span', 'r-name', d.name));
    li.appendChild(el('span', 'r-sub', [d.client_code ? 'Client ' + d.client_code : 'No client code', d.held_back ? 'Held back' : 'Training'].join(' · ')));
    if (out && out.tint !== 'pass') {
      var said = el('span', 'r-said t-' + out.tint);
      said.appendChild(el('span', 'chip'));
      said.appendChild(el('span', null, out.words));
      if (run.state === 'done' && run.flagged) said.title = stateWords(d)[0];
      li.appendChild(said);
    }
    var act = el('div', 'r-acts');
    if (run.state === 'done') {
      var a = el('a', 'link', 'Review');
      a.href = DC.link('index.html', { doc: d.sha256 });
      a.dataset.focus = 'act:' + d.sha256;
      a.setAttribute('aria-label', 'Review ' + d.name);
      act.appendChild(a);
    }

    var label = DCWords.readAction(d.run);
    if (label) {
      act.appendChild(linkBtn(label, (run.state === 'done' ? 'again:' : 'act:') + d.sha256, label + ': ' + d.name, function () { enqueue(d.sha256); }));
    }
    var del = linkBtn('Delete', 'del:' + d.sha256, 'Delete ' + d.name, function () {
      if (reading) { deleteWait = { sha: d.sha256, words: d.name + ' is being read now. Delete it when the reading ends.' }; say(deleteWait.words); return; }
      open = { sha: d.sha256, what: 'del' }; draw();
      var y = document.querySelector('[data-focus="delyes:' + d.sha256 + '"]'); if (y) y.focus();
    }, 'danger');
    if (reading) { del.setAttribute('aria-disabled', 'true'); del.title = 'It is being read now. Delete it when the reading ends.'; }
    act.appendChild(del);
    li.appendChild(act);
    if (open && open.sha === d.sha256) li.appendChild(deleteAsk(d));
    return li;
  }
  function drawRows() {
    var body = $('rows'), done = $('done-rows');
    body.textContent = '';
    done.textContent = '';
    var toReview = docs.filter(function (d) { return d.run && d.run.state === 'done' && DC.docStatus(d).group === 0; }).length;
    $('sum').textContent = docs.length ? docs.length + (docs.length === 1 ? ' file' : ' files') + ' · ' + toReview + ' to review' : '';
    $('delall-open').hidden = !docs.length;
    $('readall-open').hidden = !docs.length;
    if (!docs.length) $('readall').hidden = true;

    var home = $('home'), was = home.classList.contains('is-empty');
    if (docs.length) home.classList.remove('is-empty'); else home.classList.add('is-empty');
    if (STAGE && was === !!docs.length) window.dispatchEvent(new Event('resize'));
    $('empty-line').hidden = !!docs.length;
    $('files').hidden = !docs.length;
    $('run').hidden = !docs.length;

    var inDone = 0;
    docs.slice().sort(byDrop).forEach(function (d) {
      var g = DC.docStatus(d).group;
      if (g === 1 || g === 2) { done.appendChild(rosterRow(d)); inDone++; } else body.appendChild(rosterRow(d));
    });
    $('done-fold').hidden = !inDone;
    $('done-fold').open = doneOpen;
    $('done-sum').textContent = 'Done · ' + inDone + (inDone === 1 ? ' file' : ' files') + (STAGE ? ' looked over' : ' confirmed or sent');
  }

  var runSet = null, idleSince = 0, seen = false, lastSha = null, lastState = {}, pulse = 0;
  var FINISHED = { done: 1, refused: 1, error: 1 };
  var NEW_RUN_AFTER = 3000;
  function busyOf(d) { var s = d.run && d.run.state; return s === 'queued' || s === 'running'; }
  function fresh() { return !runSet || (idleSince && Date.now() - idleSince > NEW_RUN_AFTER); }
  function joinRun(shas) {
    if (fresh()) runSet = {};
    idleSince = 0;
    shas.forEach(function (s) { runSet[s] = 1; });
  }
  function runFiles() {
    var busy = docs.filter(busyOf);
    if (busy.length) {
      if (fresh()) runSet = {};
      idleSince = 0;
      if (!seen) {
        var all = docs.slice().sort(byDrop), first = all.indexOf(busy.slice().sort(byDrop)[0]), at = first;
        while (at > 0 && !all[at - 1].confirmed_at && Date.parse(all[at].dropped_at) - Date.parse(all[at - 1].dropped_at) <= 120000) at--;
        all.slice(at).forEach(function (d) { if (!d.confirmed_at || busyOf(d)) runSet[d.sha256] = 1; });
      }
      busy.forEach(function (d) { runSet[d.sha256] = 1; });
    } else if (!idleSince) idleSince = Date.now();
    seen = true;
    var inRun = runSet ? docs.filter(function (d) { return runSet[d.sha256]; }) : [];
    return inRun.length ? inRun : docs.slice();
  }

  function said(list, one, many) {
    var n = list.length, names = list.slice(0, 3).map(function (d) { return d.name; }).join(', ') + (n > 3 ? ' and ' + (n - 3) + ' more' : '');
    var why = n === 1 ? (outcome(list[0]).tint === 'yellow' ? waitsWords(list[0].run) : outcome(list[0]).words.replace(/\.$/, '')) : '';
    return n + (n === 1 ? ' file' + one : ' files' + (many || one)) + ': ' + names + (why ? ' (' + why + ')' : '') + '.';
  }
  function put(id, text) { var n = $(id); if (n.textContent !== text) n.textContent = text; }
  function setTint(node, tint) {
    ['t-none', 't-pass', 't-yellow', 't-red', 't-inbox'].forEach(function (c) { node.classList.remove(c); });
    node.classList.add('t-' + tint);
  }
  function drawRun() {
    var files = runFiles().sort(byDrop);
    var finished = files.filter(function (d) { return d.run && FINISHED[d.run.state]; });
    var reading = files.filter(function (d) { return d.run && d.run.state === 'running'; })[0];

    var justNow = null;
    docs.forEach(function (d) {
      var s = d.run && d.run.state, was = lastState[d.sha256];
      if (FINISHED[s] && was && !FINISHED[was]) justNow = d;
      lastState[d.sha256] = s;
    });
    if (justNow) lastSha = justNow.sha256;
    var last = finished.filter(function (d) { return d.sha256 === lastSha; })[0] || finished[finished.length - 1] || null;
    var out = last ? outcome(last) : null;
    var n = files.length, k = finished.length;
    put('run-count', !n ? '' : k === n ? (n === 1 ? 'The file is read.' : 'All ' + n + ' files are read.') : k + ' of ' + n + (n === 1 ? ' file' : ' files') + ' read');
    var waiting = files.filter(function (d) { return d.run && d.run.state === 'queued'; }).length;
    if (reading) {
      var live = reading.run.live;
      put('run-now', 'Reading ' + reading.name + (live ? ': ' + DC.liveWords(live, reading.run.pages).now : '.') + (waiting ? ' ' + waiting + ' waiting.' : ''));
    } else put('run-now', waiting ? waiting + ' waiting their turn.' : n ? (STAGE ? 'Drop more documents when you are ready.' : 'Idle. Drop the next client\'s files when you are ready.') : '');

    var tint = null, words = '';
    if (reading || waiting) {
      if (out) { tint = out.tint; words = 'Last read, ' + last.name + ': ' + out.words.replace(/\.$/, '') + '.'; }
    } else if (k) {
      var open = finished.filter(function (d) { return !d.confirmed_at; });
      var reds = open.filter(function (d) { return outcome(d).tint === 'red'; });
      var yellows = open.filter(function (d) { return outcome(d).tint === 'yellow'; });
      if (reds.length) { tint = 'red'; words = said(reds, ' must be looked at before it can go anywhere'); }
      else if (yellows.length) { tint = 'yellow'; words = said(yellows, ' waits for you', ' wait for you'); }
      else {
        var toReview = open.filter(function (d) { return DC.docStatus(d).group === 0; }).length;
        var clean = finished.every(function (d) { return outcome(d).tint === 'pass' && !DCWords.namesUnchecked(d.run); });
        tint = 'pass'; words = 'Every file in this run ' + (clean ? 'read clean: ' : 'is read: ') + (toReview ? toReview + ' to review.' : 'none left to review.');
      }
    }
    $('run-last').hidden = !tint;
    if (tint) put('run-last-words', words);
    setTint($('mk'), tint || (DC.inboxWaiting ? 'inbox' : 'none'));
    setTint($('run-chip'), tint || (DC.inboxWaiting ? 'inbox' : 'none'));
    setTint($('mk-ring'), tint || (DC.inboxWaiting ? 'inbox' : 'none'));
    var frac = n ? k / n : 0;
    var level = $('mk-level-rect'), fill = $('run-meter-fill');
    if (level.style) level.style.transform = 'translateY(' + (32 * (1 - frac)).toFixed(2) + 'px)';
    if (fill.style) fill.style.transform = 'scaleX(' + frac.toFixed(4) + ')';
    var meter = $('run-meter');
    meter.setAttribute('aria-valuemax', String(n || 1));
    meter.setAttribute('aria-valuenow', String(k));
    meter.setAttribute('aria-valuetext', k + ' of ' + n + ' read');
    if (justNow) {
      var ring = $('mk-ring');
      pulse = 1 - pulse;
      ring.classList.remove('pulse-' + (1 - pulse));
      ring.classList.add('pulse-' + pulse);
    }
  }

  var deleteWait = null;
  function deleteWaitEnds() {
    if (!deleteWait) return;
    var d = docs.filter(function (x) { return x.sha256 === deleteWait.sha; })[0];
    if (d && d.run && d.run.state === 'running') return;
    if ($('status').textContent === deleteWait.words) say('');
    deleteWait = null;
  }
  function refresh() {
    return DC.get('docs').then(function (r) {
      docs = r.documents || [];
      if (open && !docs.some(function (d) { return d.sha256 === open.sha; })) open = null;
      draw();
      drawRun();
      if (STAGE) DC.whose.safe(docs);
      codeWhenRead();
      deleteWaitEnds();
    }, function (err) { say('Can\'t reach Double Check: ' + err.message); });
  }

  function enqueue(sha) {
    DC.post('docs/' + sha + '/run', {}).then(function () { joinRun([sha]); refresh(); }, function (err) { say('Could not start reading: ' + err.message); refresh(); });
  }

  var READS = /\.(pdf|csv|xlsx|xls|txt|docx)$/i, READS_WORDS = 'Double Check reads PDF, CSV, Excel, text or Word';
  if (STAGE) { READS = /\.(pdf|csv|xlsx|xls|txt|docx|jpe?g|png)$/i; READS_WORDS += ', and photos and scans in JPG or PNG'; }
  function noPhotos() {
    READS = /\.(pdf|csv|xlsx|xls|txt|docx)$/i; READS_WORDS = 'Double Check reads PDF, CSV, Excel, text or Word';
    $('pick').accept = '.pdf,.csv,.xlsx,.xls,.txt,.docx';
    document.body.classList.add('no-photos');
    var s = document.createElement('script'); s.src = 'home-firm.js'; document.head.appendChild(s);
  }

  function dropped(dt) {
    var entries = Array.prototype.slice.call(dt.items || []).map(function (it) {
      return it.kind === 'file' && it.webkitGetAsEntry ? it.webkitGetAsEntry() : null;
    });
    if (!entries.length || entries.some(function (en) { return !en; }))
      return Promise.resolve(Array.prototype.slice.call(dt.files).map(function (f) { return { file: f, path: f.name }; }));
    var out = [], missed = [];
    function walk(en) {
      var path = en.fullPath.replace(/^\//, '');
      if (en.isFile) return new Promise(function (ok) {
        en.file(function (f) { out.push({ file: f, path: path }); ok(); }, function () { missed.push(path + ' (it could not be opened)'); ok(); });
      });
      var reader = en.createReader(), kids = [];
      return new Promise(function (ok) {
        (function more() {
          reader.readEntries(function (batch) {
            if (!batch.length) { Promise.all(kids.map(walk)).then(ok); return; }
            kids = kids.concat(Array.prototype.slice.call(batch)); more();
          }, function () { missed.push(path + '/ (the folder could not be opened)'); ok(); });
        })();
      });
    }
    return Promise.all(entries.map(walk)).then(function () { out.missed = missed; return out; });
  }

  var CODE_KEY = 'dc-batch-code';
  function kept(v) {
    try { if (v === undefined) return sessionStorage.getItem(CODE_KEY) || ''; sessionStorage.setItem(CODE_KEY, v); } catch (e) {  }
    return '';
  }
  function batchCode() {
    var box = $('batch-code'), code = String(box.value || '').trim().toUpperCase();
    if (code && !/^[A-Z0-9]{1,8}$/.test(code)) {
      box.setAttribute('aria-invalid', 'true');
      $('batch-err').textContent = 'A client code is letters and digits only, at most 8, never a name.';
      return null;
    }
    box.removeAttribute('aria-invalid');
    $('batch-err').textContent = '';
    return code;
  }

  var asking = null, HINT = STAGE ? 'Files you drop now get this client code, so you can find them later. Letters and digits, at most 8. Never a person\'s name.' : 'Every file you drop or take from the inbox now gets this code. Letters and digits, at most 8, never a name.';
  function ask(batch) {
    asking = batch;
    var inbox = batch === 'inbox', n = inbox ? 0 : batch.length;
    $('batch').classList.add('asking');
    $('batch-ask').hidden = false;
    $('batch-ask').textContent = inbox ? 'Which client are the files in the inbox folder for? Type the client code; nothing is taken until it is set.'
      : 'Which client ' + (n === 1 ? 'is this file' : 'are these ' + n + ' files') + ' for? Type the client code and it goes on ' + (n === 1 ? 'it' : n === 2 ? 'both' : 'all ' + n) + '.';
    $('batch-label').textContent = 'Client code for ' + (inbox ? 'the inbox folder\'s files' : n === 1 ? 'this file' : 'these ' + n + ' files');
    $('batch-hint').textContent = 'Letters and digits, at most 8, never a name. It stays the code for your next drops too.';
    $('batch-said').textContent = '';
    $('batch-later').hidden = false;
    $('batch-set').classList.add('primary');
    $('batch-code').focus();
  }
  function stopAsking() {
    asking = null;
    $('batch').classList.remove('asking');
    $('batch-ask').hidden = true;
    $('batch-label').textContent = 'Client code for this drop';
    $('batch-hint').textContent = HINT;
    $('batch-later').hidden = true;
    $('batch-set').classList.remove('primary');
  }

  function takeInbox(code) {
    DC.post('inbox', code ? { client: code } : {}).then(function (r) {
      var took = r.taken || 0;
      joinRun((r.files || []).map(function (d) { return d.sha256; }));
      if (STAGE) DC.whose.ask((r.files || []).filter(function (d) { return !d.client_code; }).map(function (d) { return { sha: d.sha256, name: d.name }; }));
      say('Took ' + took + ' from the inbox folder. ' + (took && code ? (took === 1 ? 'It has' : 'Each has') + ' client code ' + code + '. ' : '') + 'Each is read in turn, one at a time.');
      return refresh();
    }, function (err) { say('Could not read the inbox folder: ' + err.message); });
  }

  var codeAfter = {};
  function codeWhenRead() {
    docs.forEach(function (d) {
      var code = codeAfter[d.sha256];
      if (!code || (d.run && d.run.state === 'running')) return;
      delete codeAfter[d.sha256];
      DC.post('docs/' + d.sha256 + '/record', { client: code }).then(function () { refresh(); },
        function (er) { say('Not set on ' + d.name + ': ' + er.message); });
    });
  }
  function giveCode(batch, code) {
    var coded = coder(code), chain = Promise.resolve(), later = 0;
    batch.forEach(function (x) {
      var d = docs.filter(function (y) { return y.sha256 === x.sha; })[0];
      if (d && d.run && d.run.state === 'running') { codeAfter[x.sha] = code; later++; return; }
      chain = chain.then(function () { return coded.put(x.sha, x.name); });
    });
    return chain.then(function () { return { set: coded.n, later: later, missed: coded.missed }; });
  }
  function applyToBatch(code) {
    return giveCode(asking, code).then(function (coded) {
      stopAsking();
      var set = coded.set, later = coded.later;
      $('batch-said').textContent = (set ? (set === 1 ? 'The file has' : set + ' files have') + ' ' + CODE_WORD + code + '. ' : '') +
        (later ? (later === 1 ? 'The one being read gets it' : 'The ' + later + ' being read get it') + ' when the reading ends. ' : '') +
        (coded.missed.length ? 'Not set on ' + coded.missed.join('; ') + '. ' : '') +
        'A file already read is read again with the code only when the client\'s record is on this computer. ' +
        'Files you drop now get ' + CODE_WORD + code + '.';
      codeWhenRead();
      return refresh();
    });
  }
  function wireBatch() {
    var box = $('batch-code');
    box.value = kept();
    if (box.value) $('batch-said').textContent = 'Files you drop now get ' + CODE_WORD + box.value + '.';
    function set() {
      var code = batchCode();
      if (code === null) { $('batch-said').textContent = ''; return null; }
      box.value = code; kept(code);
      if (!asking) $('batch-said').textContent = code ? 'Files you drop now get ' + CODE_WORD + code + '.' : (STAGE ? 'No client code set. That is fine: you can add one in Review.' : 'No client code: set it on each file in Review.');
      return code;
    }
    box.addEventListener('change', set);
    $('batch').addEventListener('submit', function (e) {
      e.preventDefault();
      var code = set();
      if (code === null || !asking) return;
      if (!code) { $('batch-err').textContent = 'Type the client code first: letters and digits, at most 8.'; box.focus(); return; }
      if (asking === 'inbox') {
        stopAsking();
        $('batch-said').textContent = 'Files you drop now get ' + CODE_WORD + code + '.';
        takeInbox(code);
        return;
      }
      applyToBatch(code);
    });
    $('batch-later').addEventListener('click', function () {
      var inbox = asking === 'inbox', n = asking && !inbox ? asking.length : 0;
      stopAsking();
      $('batch-said').textContent = inbox ? 'Nothing taken from the inbox folder: it waits there until a client code is set.'
        : (n === 1 ? 'The file has' : n + ' files have') + ' no client code. Set it on each in Review, or type it here before the next drop.';
      box.focus();
    });
  }

  function coder(code) {
    var c = { n: 0, kept: [], missed: [] };
    c.seen = function (name, has) {
      if (!code) return;
      if (has === code) c.n++;
      else if (has) c.kept.push(name + ' (' + has + ')');
      else c.missed.push(name + ' (the server did not set it)');
    };
    c.put = function (sha, name) {
      return DC.post('docs/' + sha + '/record', { client: code }).then(function () { c.n++; }, function (er) { c.missed.push(name + ' (' + er.message + ')'); });
    };
    c.words = function (took) {
      if (!code || !took) return '';
      var said = [];
      if (c.n) said.push((c.n === took ? (took === 1 ? 'It has' : 'Each has') : c.n + ' of ' + took + ' have') + ' ' + CODE_WORD + code);
      if (c.kept.length) said.push((c.kept.length === 1 ? '1 already had a client code and keeps it: ' : c.kept.length + ' already had a client code and keep it: ') + c.kept.join('; '));
      return (said.length ? said.join('; ') + '. ' : '') + (c.missed.length ? 'Not set on ' + c.missed.join('; ') + '. ' : '');
    };
    return c;
  }
  function take(list) {
    var code = STAGE ? '' : batchCode();
    if (code === null) { say('Nothing taken: fix the client code first, or empty it.'); $('batch-code').focus(); return; }
    var coded = coder(code);
    var missed = (list.missed || []).slice(), files = [], bare = [];
    list.forEach(function (x) {
      if (READS.test(x.file.name)) files.push(x);
      else missed.push(x.path + ' (' + READS_WORDS + ')');
    });
    if (!files.length && !missed.length) { say('There were no files in what you dropped.'); return; }
    say('Taking ' + files.length + (files.length === 1 ? ' file' : ' files') + '.');
    var chain = Promise.resolve(), took = 0;
    files.forEach(function (x) {
      chain = chain.then(function () {
        return DC.drop(x.file, code).then(function (meta) {
          took++;
          if (!(meta.sha256 in dropSeq)) dropSeq[meta.sha256] = ++dropN;
          joinRun([meta.sha256]);
          if (!code && !meta.client_code) bare.push({ sha: meta.sha256, name: x.path });
          coded.seen(x.path, meta.client_code);
        }, function (err) { missed.push(x.path + ' (' + err.message + ')'); });
      });
    });
    chain.then(function () {
      say('Took ' + took + '. ' + coded.words(took) + 'Each is read in turn, one at a time, whatever page you open.' + (missed.length ? ' Not taken: ' + missed.join('; ') + '.' : ''));
      if (bare.length) { if (STAGE) DC.whose.ask(bare); else ask(asking && asking !== 'inbox' ? asking.concat(bare) : bare); }
      refresh();
    });
  }
  function given(files, rel) {
    return Array.prototype.slice.call(files).map(function (f) { return { file: f, path: (rel && f.webkitRelativePath) || f.name }; });
  }
  function wireDeleteAll() {
    var box = $('delall'), inp = $('delall-words'), go = $('delall-go');
    function ready() { var ok = inp.value.trim() === 'DELETE ALL'; if (ok) go.removeAttribute('aria-disabled'); else go.setAttribute('aria-disabled', 'true'); return ok; }
    $('delall-open').addEventListener('click', function () { box.hidden = false; inp.value = ''; ready(); inp.focus(); });
    $('delall-cancel').addEventListener('click', function () { box.hidden = true; $('delall-open').focus(); });
    inp.addEventListener('input', ready);
    box.addEventListener('submit', function (e) {
      e.preventDefault();
      if (!ready()) { say('Type DELETE ALL to delete every file.'); inp.focus(); return; }
      DC.post('delete-all', { confirm: 'DELETE ALL' }).then(function (r) {
        box.hidden = true; if (!STAGE) stopAsking();
        say('Deleted ' + r.deleted + (r.deleted === 1 ? ' file and everything kept for it.' : ' files and everything kept for them.'));
        $('choose').focus();
        refresh();
      }, function (er) { say('Not deleted: ' + er.message); });
    });
  }

  function files(n) { return n + (n === 1 ? ' file' : ' files'); }
  function wireReadAll() {
    var box = $('readall'), busy = false;
    function toLine() { return docs.filter(function (d) { return DCWords.readAction(d.run); }); }
    function close() { box.hidden = true; $('readall-open').focus(); }
    $('readall-open').addEventListener('click', function () {
      var go = toLine(), wait = docs.length - go.length;
      if (!go.length) { say('Every file is already waiting or being read.'); return; }
      $('readall-ask').textContent = 'Read ' + (go.length === 1 ? '1 file' : 'all ' + files(go.length)) + ' again? Each is read in turn. ' +
        'Your hand masks are kept; as its reading starts, each file goes back to To review (a sent one shows as sent before), so you confirm and send it again.' +
        (wait === 1 ? ' 1 is already waiting or being read and keeps its place.' : wait ? ' ' + wait + ' are already waiting or being read and keep their place.' : '');
      box.hidden = false; $('readall-go').focus();
    });
    $('readall-cancel').addEventListener('click', close);
    box.addEventListener('keydown', function (e) { if (e.key === 'Escape') close(); });
    $('readall-go').addEventListener('click', function () {
      if (busy) return;
      busy = true; close();
      var go = toLine(), wait = docs.length - go.length, put = 0, failed = [], chain = Promise.resolve();
      say('Putting ' + files(go.length) + ' back in the line.');
      go.forEach(function (d) {
        chain = chain.then(function () {
          return DC.post('docs/' + d.sha256 + '/run', {}).then(function () { put++; joinRun([d.sha256]); }, function (er) { failed.push(d.name + ' (' + er.message + ')'); });
        });
      });
      chain.then(function () {
        busy = false;
        say('Put ' + files(put) + ' back in the line. Each is read in turn, one at a time, whatever page you open.' +
          (wait ? ' ' + wait + (wait === 1 ? ' was' : ' were') + ' already waiting or reading.' : '') +
          (failed.length ? ' Could not start: ' + failed.join('; ') + '.' : ''));
        refresh();
      });
    });
  }

  function wireHowTo() {
    if (!document.querySelectorAll) return;
    Array.prototype.forEach.call(document.querySelectorAll('[data-howto]'), function (b) {
      var dlg = $(b.getAttribute('data-howto'));
      if (!dlg || !dlg.showModal) return;
      b.addEventListener('click', function () { dlg.showModal(); });
      dlg.addEventListener('close', function () { b.focus(); });
      dlg.addEventListener('click', function (e) { if (e.target === dlg) dlg.close(); });
    });
  }
  function start() {
    DC.nav('drop');
    var zone = $('zone');
    ['dragenter', 'dragover'].forEach(function (t) { zone.addEventListener(t, function (e) { e.preventDefault(); zone.classList.add('over'); }); });
    ['dragleave', 'drop'].forEach(function (t) { zone.addEventListener(t, function (e) { e.preventDefault(); zone.classList.remove('over'); }); });
    zone.addEventListener('drop', function (e) {
      say('Looking in what you dropped.');
      dropped(e.dataTransfer).then(take, function () { say('Double Check could not open what you dropped. Try Choose a folder.'); });
    });
    document.addEventListener('dragover', function (e) { e.preventDefault(); });
    document.addEventListener('drop', function (e) { e.preventDefault(); });
    $('choose').addEventListener('click', function () { $('pick').click(); });
    $('pick').addEventListener('change', function (e) { take(given(e.target.files)); e.target.value = ''; });
    $('choose-folder').addEventListener('click', function () { $('pick-folder').click(); });
    $('pick-folder').addEventListener('change', function (e) { take(given(e.target.files, true)); e.target.value = ''; });
    $('inbox').addEventListener('click', function () {
      var code = STAGE ? '' : batchCode();
      if (code === null) { say('Nothing taken: fix the client code first, or empty it.'); $('batch-code').focus(); return; }
      if (!code && !STAGE) { say(''); ask('inbox'); return; }
      takeInbox(code);
    });
    $('done-fold').addEventListener('toggle', function () { doneOpen = $('done-fold').open; });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && open) { var s = open.sha, w = open.what; open = null; draw(); var b = document.querySelector('[data-focus="' + w + ':' + s + '"]'); if (b) b.focus(); } });
    wireDeleteAll();
    wireReadAll();
    if (!STAGE) wireBatch();
    wireHowTo();
    if (STAGE) DC.get('site').then(function (s) { if (s.edition !== 'standalone') noPhotos(); }, function () {});
    refresh();
    setInterval(refresh, 1000);
  }

  DC.home = {
    say: say,
    join: function (metas) { metas.forEach(function (d) { if (!(d.sha256 in dropSeq)) dropSeq[d.sha256] = ++dropN; }); joinRun(metas.map(function (d) { return d.sha256; })); return refresh(); },
    give: function (batch, code) {
      return giveCode(batch, code).then(function (r) {
        joinRun(batch.map(function (x) { return x.sha; }));
        codeWhenRead();
        return refresh().then(function () { return r.missed.length ? 'Not set on ' + r.missed.join('; ') + '.' : ''; });
      });
    }
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
