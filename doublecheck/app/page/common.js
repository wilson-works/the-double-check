(function () {
  'use strict';

  var params = new URLSearchParams(location.search);
  var FIXTURE = params.has('fixture');
  var TOKEN = params.get('t') || '';

  try {
    var KEPT = 'dc-start-token:' + location.host;
    if (TOKEN) localStorage.setItem(KEPT, TOKEN); else TOKEN = localStorage.getItem(KEPT) || '';
  } catch (e) {  }
  var BASE = FIXTURE ? 'fixture/api/' : 'api/';

  var DOOR = window.DCDoor || { at: function (path) { return BASE + path; }, post: function (url, o) { return fetch(url, o); } };

  var WORDS = { SSN: 'SSN', ITIN: 'ITIN', EIN: 'EIN', ACCOUNT: 'Account', CARD: 'Card', ROUTING: 'Routing',
    NAME: 'Name', ADDRESS: 'Address', PHONE: 'Phone', EMAIL: 'Email', WEB: 'Web address', AMOUNT: 'Amount', 'NOT SURE': 'Not sure' };
  var FAMILY = { SSN: 'id', ITIN: 'id', EIN: 'id', ACCOUNT: 'num', CARD: 'num', ROUTING: 'num',
    NAME: 'person', ADDRESS: 'person', PHONE: 'person', EMAIL: 'person', WEB: 'person', AMOUNT: 'amount', 'NOT SURE': 'unsure' };
  var FAMILY_WORDS = { id: 'ID', num: 'Number', person: 'Person', amount: 'Amount', unsure: 'Not sure' };

  function unsure(m) { return m.kind === 'NOT SURE'; }

  var REFUSED = { R1: 'no text it could read (a scanned page needs picture reading)', R2: 'a scan too unclear to read safely',
    R3: 'an image whose numbers would go unread', R4: 'it holds what looks like a bank-number line from a check',
    R5: 'the privacy check held it back', R6: 'a number the mask could not hide',
    R7: 'locked, or holding attachments, form fields or scripts',
    R8: 'a file it could not read safely (empty, too big, the wrong type, a link, or an error)',
    R9: 'a name, address, phone or email the name swap did not cover: a person reads it',
    scan_not_read: 'a scanned page that was not read' };

  function headers(extra) {
    var h = extra || {};
    if (TOKEN) h['X-Review-Token'] = TOKEN;
    return h;
  }
  function answer(r) {
    return r.json().catch(function () { return {}; }).then(function (body) {
      var said = body.error || ('The server said ' + r.status + '.');
      if (r.status === 403 && /start token/.test(said)) said = 'Double Check was started again since this page opened. Close this tab and open Double Check from its Start shortcut.';
      if (!r.ok) { var e = new Error(said); e.status = r.status; throw e; }
      return body;
    });
  }
  function get(path) {
    if (FIXTURE && DC.fake.get) { var f = DC.fake.get(path); if (f) return Promise.resolve(f); }
    return fetch(DOOR.at(path) + (FIXTURE ? '.json' : ''), { headers: headers(), cache: 'no-store' }).then(answer);
  }
  function post(path, body) {
    if (FIXTURE) return new Promise(function (ok) { ok(DC.fake.post ? DC.fake.post(path, body) : {}); });
    return DOOR.post(DOOR.at(path), { method: 'POST', headers: headers({ 'Content-Type': 'application/json' }),
      body: JSON.stringify(body || {}) }).then(answer);
  }
  function drop(file, code) {
    if (FIXTURE) return Promise.resolve(DC.fake.drop ? DC.fake.drop(file) : {});

    var h = { 'X-File-Name': encodeURIComponent(file.name) };
    if (code) h['X-Client-Code'] = code;
    return DOOR.post(DOOR.at('drop'), { method: 'POST', headers: headers(h), body: file }).then(answer);
  }
  function text(path) {
    if (FIXTURE) return Promise.resolve(DC.fake.text ? DC.fake.text(path) : '');
    return fetch(DOOR.at(path), { headers: headers(), cache: 'no-store' }).then(function (r) {
      if (!r.ok) throw new Error('The server said ' + r.status + '.');
      return r.text();
    });
  }

  function el(tag, cls, txt) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (txt != null) e.textContent = txt;
    return e;
  }
  function $(id) { return document.getElementById(id); }
  function word(kind) { return WORDS[kind] || kind; }
  function fam(kind) { return FAMILY[kind] || 'person'; }

  function link(page, extra) {
    var q = new URLSearchParams();
    if (FIXTURE) q.set('fixture', '');
    if (TOKEN) q.set('t', TOKEN);
    Object.keys(extra || {}).forEach(function (k) { q.set(k, extra[k]); });
    var s = q.toString().replace('fixture=&', 'fixture&').replace(/fixture=$/, 'fixture');
    return page + (s ? '?' + s : '');
  }
  function short(sha) { return String(sha || '').slice(0, 12); }

  function refusedWords(codes, words) {
    return (codes || []).map(function (c) { return c + ': ' + ((words && words[c]) || REFUSED[c] || 'refused'); }).join('; ');
  }

  var COUNT_WORDS = { typed_pages: 'typed pages', empty_pages: 'blank pages', pages_drawn_for_the_scan_reader: 'pages drawn to read',
    picture_pages_queued: 'picture pages', pictures_on_typed_pages_queued: 'pictures on typed pages', lines: 'lines',
    pages_held_as_several_pictures: 'pages in strips', pages_drawn_by_the_catch_all: 'pages drawn by the catch-all',
    low_res_pages_redrawn: 'low-resolution pages redrawn', numbers_broken_over_a_line_flagged: 'numbers broken over a line',
    scan_pages: 'scan pages', scan_pages_read: 'scan pages read', scan_pages_to_person: 'scan pages left to a person',
    model_pages_checked: 'pages the model checked for names', model_pages_unread: 'pages where the model\'s answer on names could not be read', model_names_masked: 'names the model masked' };
  function countWords(counts) {
    var parts = Object.keys(counts || {}).filter(function (k) { return COUNT_WORDS[k] && typeof counts[k] === 'number'; })
      .map(function (k) { return COUNT_WORDS[k] + ' ' + counts[k]; });
    return parts.length ? ' (' + parts.join(', ') + ')' : '';
  }

  function effective(history) {
    var active = {}, order = [], undone = [];
    history.forEach(function (r) {
      if (r.op === 'undo') { delete active[r.of]; undone.push(r.of); }
      else if (r.op === 'take_back') delete active[r.of];
      else if (r.op === 'redo') { active[r.of] = history.filter(function (h) { return h.n === r.of; })[0]; undone.splice(undone.indexOf(r.of), 1); }
      else { active[r.n] = r; undone = []; }
    });
    Object.keys(active).forEach(function (n) { order.push(active[n]); });
    order.sort(function (a, b) { return a.n - b.n; });
    return { live: order, undone: undone };
  }

  var SCREENS = [['drop', 'Home', 'home.html'], ['watch', 'Watch', 'watch.html'], ['review', 'Review', 'index.html'],
    ['performance', 'Performance', 'performance.html']];

  function nav(current) {
    if (FIXTURE) {
      var bar = document.querySelector('.bar .mark');
      if (bar && !document.getElementById('fixture-flag')) {
        var f = el('span', 'fixture-flag', 'Practice copy: made-up documents');
        f.id = 'fixture-flag';
        bar.insertAdjacentElement('afterend', f);
      }
    }
    var links = document.querySelector('.screens');
    if (!links) return;
    links.textContent = '';
    SCREENS.forEach(function (s) {
      var a = el('a', null, s[1]);
      a.setAttribute('data-screen', s[0]);
      a.href = link(s[2]);
      if (s[0] === current) a.setAttribute('aria-current', 'page');
      links.appendChild(a);
    });
  }
  if (!document.getElementById('mk') && document.getElementById('m3d')) {
    var flatMark = document.createElement('span');
    flatMark.id = 'mk'; flatMark.hidden = true; flatMark.className = 't-none'; flatMark.setAttribute('data-app', '1');
    document.body.appendChild(flatMark);
  }

  function setAppTint(t) {
    var mk = document.getElementById('mk');
    if (mk) mk.setAttribute('class', 't-' + (t || 'pass'));
  }
  function readout() {
    var t = $('model-text'), figs = $('model-figs');
    if (!t) return;
    get('progress').then(function (p) {
      var docs = p.documents || [];
      var running = docs.filter(function (d) { return d.state === 'running'; });
      var done = docs.filter(function (d) { return d.state === 'done'; });
      var refused = docs.filter(function (d) { return d.state === 'refused'; }).length;
      var stopped = docs.filter(function (d) { return d.state === 'error'; }).length;
      var waiting = docs.filter(function (d) { return d.state === 'queued'; }).length;
      var tally = done.length + ' read' + (waiting ? ', ' + waiting + ' waiting their turn' : '') + (refused ? ', ' + refused + ' refused' : '') + (stopped ? ', ' + stopped + ' stopped' : '');
      var now = running[0] && running[0].live;
      t.textContent = running.length
        ? (now ? liveWords(now, running[0].pages).now + ' Local model: ' + MODEL_WORDS[liveWords(now).model] + '. ' + clock(now.seconds) + ' so far.'
          : 'Reading ' + running.length + (running.length === 1 ? ' document' : ' documents') + ' on this computer now.') + ' So far ' + tally + '.'
        : docs.length ? 'Idle. ' + tally.charAt(0).toUpperCase() + tally.slice(1) + '.' : 'Idle. Nothing has been started yet.';
      var rates = done.map(function (d) { return d.seconds_per_page; }).filter(function (s) { return s > 0; });
      var avg = rates.length ? rates.reduce(function (a, b) { return a + b; }, 0) / rates.length : 0;
      figs.textContent = done.length + ' read' + (avg ? ' · ' + avg.toFixed(1) + ' s a page' : '');

      var look = $('second-look'), said = [];
      docs.forEach(function (d) { if (d.second_look && said.indexOf(d.second_look) < 0) said.push(d.second_look); });
      if (look) { look.textContent = said.some(function (s) { return /did not run/.test(s); }) ? 'The model did not check names' : said.join('. '); look.title = said.join('. '); look.hidden = !said.length; }

      DC.inboxWaiting = p.inbox_waiting || 0;
      var mk = $('mk');
      if (mk && mk.getAttribute('data-app') === '1' && !document.body.hasAttribute('data-tint-own')) {
        var held = done.filter(function (d) { return namesHeld(d) || d.names_unread > 0 || (d.counts && d.counts.scan_pages_to_person > 0) || d.flagged > 0; }).length;
        setAppTint(refused || stopped ? 'red' : held ? 'yellow' : DC.inboxWaiting && !running.length ? 'inbox' : 'pass');
      }
      var meter = $('meter');
      if (meter) {
        meter.setAttribute('aria-valuemax', String(docs.length || 1));
        meter.setAttribute('aria-valuenow', String(docs.length - running.length));
        $('meter-fill').style.width = (docs.length ? 100 * (docs.length - running.length) / docs.length : 0) + '%';
      }
    }, function () { t.textContent = 'Can\'t reach the review program on this computer.'; figs.textContent = ''; });
  }

  function mmdd(iso) { var d = new Date(iso); return isNaN(d) ? '' : ('0' + (d.getMonth() + 1)).slice(-2) + '-' + ('0' + d.getDate()).slice(-2); }

  function namesHeld(st) {
    return st && st.state === 'done' && typeof st.names_held === 'string' ? st.names_held : '';
  }
  var NAMES_WORD = 'NAMES NOT CHECKED';
  function docStatus(d) {
    var s = (d.run && d.run.state) || 'waiting', sent = d.sent || [];
    if (s === 'running') return { group: 3, words: 'Reading now', dot: 'd-busy' };
    if (s === 'waiting' || s === 'queued') return { group: 3, words: 'Waiting to be read', dot: 'd-off' };
    if (s !== 'done') return { group: 3, words: s === 'refused' ? 'Could not be read' : 'Stopped', dot: 'd-open' };
    if (namesHeld(d.run)) return { group: 0, words: NAMES_WORD, dot: 'd-open', held: true };
    if (sent.length && d.confirmed_at) {
      var last = {};
      sent.forEach(function (x) { last[x.purpose] = x.at; });
      return { group: 2, dot: 'd-fixed', words: ['copy', 'books', 'tax-prep', 'cost-seg'].filter(function (k) { return last[k]; })
        .map(function (k) { return ({ copy: 'Sent ', books: 'Sent for books ', 'tax-prep': 'Sent for tax prep ', 'cost-seg': 'Sent for cost seg ' })[k] + mmdd(last[k]); }).join(', ') };
    }
    if (d.confirmed_at) return { group: 1, words: 'Confirmed', dot: 'd-confirmed' };
    return { group: 0, words: sent.length ? 'To review (sent before)' : 'To review', dot: 'd-open' };
  }

  function byDrop(a, b) { return String(a.dropped_at).localeCompare(String(b.dropped_at)); }
  function fileOrder(docs) {
    return (docs || []).filter(function (d) { return d.run && d.run.state === 'done'; })
      .sort(function (a, b) { return docStatus(a).group - docStatus(b).group || byDrop(a, b); });
  }

  function nextToReview(docs, sha) {
    var read = (docs || []).filter(function (d) { return d.run && d.run.state === 'done'; }).sort(byDrop);
    var at = read.map(function (d) { return d.sha256; }).indexOf(sha);
    var open = read.filter(function (d) { return d.sha256 !== sha && docStatus(d).group === 0; });
    var ready = open.filter(function (d) { return !namesHeld(d.run); }), held = open.filter(function (d) { return namesHeld(d.run); });
    function after(list) { return list.filter(function (d) { return read.indexOf(d) > at; })[0] || list[0] || null; }
    return after(ready) || after(held);
  }
  function statusNode(st) {
    var w = el('span', 'status-word doc-status' + (st.held ? ' names-held' : ''));
    w.appendChild(el('span', 'dot ' + st.dot));
    w.appendChild(document.createTextNode(st.words));
    return w;
  }

  var MODEL_WORDS = { off: 'off', starting: 'starting', on: 'on, reading page pictures', names: 'checking names' };
  function clock(s) { s = s || 0; return s < 60 ? s + ' s' : Math.floor(s / 60) + ' min ' + (s % 60) + ' s'; }
  function liveWords(live, pages) {
    var n = live.scan_pages || pages || 0, of = n ? ' of ' + n : '', at = live.page_now ? 'page ' + live.page_now + of : 'the next page';
    var now = {
      typed: 'Reading the typed text' + (pages ? ' of ' + pages + (pages === 1 ? ' page.' : ' pages.') : '.'),
      reader: 'The text reader is reading ' + at + ' from its picture.',
      model_start: 'The local model is starting, to read the page pictures.',
      model: 'The local model is reading ' + at + ' from its picture.',
      check: 'Checking the lines read from each page picture.',
      names: 'Checking names on the pages read.'
    }[live.step] || 'Reading.';
    var model = live.mode === 'off' ? 'off' : live.step === 'names' ? 'names' : live.model || 'off';
    return { now: now, model: model };
  }

  function keepFocus(redraw, near, last) {
    var a = document.activeElement, key = a && a.dataset ? a.dataset.focus : null;
    var after = [];
    if (key) {
      var all = Array.prototype.map.call(document.querySelectorAll('[data-focus]'), function (e) { return e.dataset.focus; });
      after = all.slice(all.indexOf(key) + 1);
    }
    redraw();
    if (!key || (document.activeElement && document.activeElement !== document.body && document.activeElement.isConnected)) return;
    var find = function (k) { return k && document.querySelector('[data-focus="' + k.replace(/"/g, '') + '"]'); };
    var to = find(key) || (near && near(key));
    for (var i = 0; !to && i < after.length; i++) to = find(after[i]);
    if (!to && last) to = last();
    if (to) to.focus();
  }

  function asked(S) {
    var sha = S.doc.meta.sha256, name = S.doc.meta.name, no = S.readNo;
    function here() { return !!S.doc && S.doc.meta.sha256 === sha; }
    return { sha: sha, name: name, here: here, same: function () { return here() && S.readNo === no; } };
  }
  function reading(st) { return !!st && (st.state === 'queued' || st.state === 'running'); }

  function direct(path) { return DOOR.at(path) + (TOKEN ? '?t=' + encodeURIComponent(TOKEN) : ''); }
  function masked(sha, n) { return direct('docs/' + sha + '/masked/' + n); }
  function picture(sha, n) { if (FIXTURE) return 'fixture/pages/w2-' + n + '.svg'; return direct('docs/' + sha + '/pictures/' + n); }

  var words = null, COLUMNS = /(?:CR|DR)?@[a-z]+(?:CR|DR)?,?|"?,*\s*f\d+(?:\s+[ps]\d+)?\s+r\d+\s*$/g;
  function speak(doc) { words = doc && doc.said || null; }
  function said(t) { return words && words[t] || t; }
  function alone() { return !!words; }
  function who(t) { return words ? t.replace(/the client('s name)?(?![a-z])/g, 'a name you gave') : t; }
  function zone() { return words ? '' : ' CDT'; }
  function saidIn(t) { return words ? String(t).replace(/\[[^\[\]\n]{1,40}\]/g, said) : t; }
  function quiet(t, last) {
    if (!words) return [[t, false]];
    var out = [], at = 0;
    t.replace(COLUMNS, function (m, i) {
      if (/r\d+\s*$/.test(m) && !last) return m;
      if (i > at) out.push([t.slice(at, i), false]);
      out.push([m, true]); at = i + m.length;
      return m;
    });
    if (at < t.length) out.push([t.slice(at), false]);
    return out;
  }
  var DC = window.DC = { speak: speak, said: said, alone: alone, unsure: unsure, saidIn: saidIn, who: who, zone: zone, quiet: quiet, FIXTURE: FIXTURE, params: params, picture: picture, masked: masked, direct: direct, get: get, post: post, drop: drop, text: text, el: el, $: $,
    word: word, fam: fam, WORDS: WORDS, FAMILY_WORDS: FAMILY_WORDS, link: link, short: short,
    refusedWords: refusedWords, setAppTint: setAppTint, REFUSED_WORDS: REFUSED, countWords: countWords, effective: effective, nav: nav, readout: readout, keepFocus: keepFocus,
    liveWords: liveWords, clock: clock, MODEL_WORDS: MODEL_WORDS, docStatus: docStatus, statusNode: statusNode,
    namesHeld: namesHeld, NAMES_WORD: NAMES_WORD, fileOrder: fileOrder, nextToReview: nextToReview, asked: asked, reading: reading, fake: {} };
})();
