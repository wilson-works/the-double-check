(function () {
  'use strict';
  window.DCReviewDoc = function (api) {
    var el = DC.el, $ = DC.$, S = api.S, model = api.model, boxesOn = api.boxesOn, notesOn = api.notesOn, label = api.label;
    var picOf = api.picOf, viewOfPage = api.viewOfPage, KIND_WORDS = api.KIND_WORDS, say = api.say, dis = api.dis, off = api.off;
    var render = api.render, closeAll = api.closeAll, setCur = api.setCur, placePop = api.placePop, closePop = api.closePop;

    var teaches = api.teaches || function () { return !S.doc.meta.held_back && !!S.doc.meta.doc_kind; };
    var sendFor = api.sendFor || function () { return ''; };

    var late = api.late || function (file, words) { say(file.name + ': ' + words); };
    var asking = api.asking || function () {}, answered = api.answered || function () {};

    function drawNotes(i) {
      var list = B()[i].list, items = notesOn(S.views[i]);
      list.textContent = '';
      items.forEach(function (f, j) {
        var li = el('li', 'note-card'), head = el('div', 'note-head');
        var st = el('span', 'status-word'); st.appendChild(el('span', 'dot ' + (f.status === 'fixed' ? 'd-fixed' : 'd-open'))); st.appendChild(document.createTextNode(f.status === 'fixed' ? 'FIXED' : 'OPEN'));
        head.appendChild(st);
        head.appendChild(el('span', 'note-kind', (f.box ? 'Note ' + (j + 1) + ' · ' : '') + (S.noteKinds[f.kind] || f.kind)));
        li.appendChild(head);
        if (f.note) li.appendChild(el('p', 'note-text', f.note));
        if (f.status === 'fixed' && f.closed_why) li.appendChild(el('p', 'hint', f.closed_why));
        var acts = el('div', 'note-acts');
        var t = el('button', 'link', f.status === 'fixed' ? 'Open again' : 'Mark fixed');
        t.type = 'button'; t.dataset.focus = 'nfix:' + f.id;
        t.addEventListener('click', function () { noteOp({ op: f.status === 'fixed' ? 'open' : 'fixed', id: f.id }, f.status === 'fixed' ? 'Note opened again.' : 'Note marked fixed.'); });
        acts.appendChild(t);
        var del = el('button', 'link', 'Delete');
        del.type = 'button'; del.dataset.focus = 'ndel:' + f.id;
        del.addEventListener('click', function () {
          acts.textContent = '';
          var yes = el('button', 'link danger', 'Yes, delete it'), no = el('button', 'link', 'Keep it');
          yes.type = no.type = 'button'; yes.dataset.focus = 'nyes:' + f.id;
          yes.addEventListener('click', function () { noteOp({ op: 'remove', id: f.id }, 'Note deleted.'); });
          no.addEventListener('click', function () { drawNotes(i); var k = document.querySelector('[data-focus="ndel:' + f.id + '"]'); if (k) k.focus(); });
          acts.appendChild(yes); acts.appendChild(no); yes.focus();
        });
        acts.appendChild(del);
        li.appendChild(acts);
        list.appendChild(li);
      });
    }

    function hhmm(iso) {
      var d = new Date(iso);
      return isNaN(d) ? '' : ('0' + (d.getMonth() + 1)).slice(-2) + '-' + ('0' + d.getDate()).slice(-2) + ' ' + ('0' + d.getHours()).slice(-2) + ':' + ('0' + d.getMinutes()).slice(-2) + DC.zone();
    }
    function unmarked() {
      return S.doc.run.pages.filter(function (p) { var m = model(p); return p.flagged && !m.boxes.length && !m.unreadable && !boxesOn(S.views[viewOfPage(p.n)]).length; })
        .map(function (p) { return picOf(p) || p.n; });
    }

    function doubtWords(d) {
      return DC.who('May still show the client: ') + d.why + '. ' + (d.words.length ? 'Press the marked words to mask them.'
        : 'The exact words could not be placed, so read the whole line.');
    }
    function doubtNote(list) {
      var sure = list.filter(function (d) { return d.words.length; }).length, n = list.length;
      return (n === 1 ? '1 line' : n + ' lines') + DC.who(' of this page may still show the client\'s name') + (sure === n ? ', and the words are marked.' : sure ? '. The words are marked where they could be placed.' : '.');
    }
    function leftPages() {
      return (S.nameLeft || []).map(function (d) { return d.shown; }).filter(function (n, i, a) { return a.indexOf(n) === i; }).sort(function (a, b) { return a - b; });
    }

    var people = null;
    function drawWhose(meta) {
      var alone = !!(S.site && S.site.edition === 'standalone'), sel = $('papers-of');
      $('papers-of-row').hidden = $('papers-of-hint').hidden = !alone;
      $('client-row').hidden = $('client-hint').hidden = alone;
      if (!alone) return;
      if (!people) { people = []; DC.get('clients').then(function (r) { people = r.clients || []; drawWhose(S.doc.meta); }, function () { people = null; }); }
      sel.textContent = '';
      [{ code: '', name: 'Nobody named yet' }].concat(people).forEach(function (p) { var o = el('option', null, p.name); o.value = p.code; sel.appendChild(o); });
      sel.value = meta.client_code || '';
    }
    function firstAsk() { return api.asks()[0]; }
    function nameOf(code) { return ((people || []).filter(function (p) { return p.code === code; })[0] || {}).name; }
    function drawDoc() {
      var meta = S.doc.meta, kind = meta.doc_kind || '', sel = $('kind');
      sel.value = KIND_WORDS[kind] ? kind : (kind ? 'other' : '');
      $('kind-other-row').hidden = sel.value !== 'other';
      if (sel.value === 'other' && document.activeElement !== $('kind-other')) $('kind-other').value = meta.doc_kind_label || '';
      if (document.activeElement !== $('client')) $('client').value = meta.client_code || '';
      drawWhose(meta);
      var wait = S.rereading ? S.rereading.words : '';
      var ok = !!meta.confirmed_at && !wait, left = unmarked(), need = S.needText || [];
      var names = leftPages();
      var unread = need.filter(function (n) { return S.views.some(function (v) { return v.pages.some(function (p) { return p.names_unread && (v.pic || p.n) === n; }); }); });
      var held = wait ? '' : DC.namesHeld(S.doc.state);
      var st = $('confirm-state');
      st.textContent = '';
      st.className = 'confirm-state' + (held ? ' names-held' : '');
      st.appendChild(el('span', 'dot ' + (ok && !held ? 'd-fixed' : 'd-open')));
      st.appendChild(el('span', 'cs-words', held ? DC.NAMES_WORD : ok ? 'REDACTIONS CONFIRMED ' + hhmm(meta.confirmed_at) : 'NOT CONFIRMED YET'));
      var c = $('confirm');
      dis(c, !!wait || !!held || ok || left.length > 0 || need.length > 0 || names.length > 0);
      c.title = held || wait;
      c.textContent = ok && !held ? 'Confirmed' : 'Confirm redactions';
      $('confirm-why').textContent = held || wait ? held || wait : ok && !names.length ? 'Any change, un-mask or new reading clears this.' : unread.length
        ? 'The text is what is sent, and no model checked the names on page' + (unread.length > 1 ? 's ' : ' ') + unread.join(', ') + '. Look over every word there, mask any name, and tick that the page\'s text has nothing private, first.'
        : need.length
        ? DC.who('The text is what is sent. Mask the words you boxed in the text of page') + (need.length > 1 ? 's ' : ' ') + need.join(', ') + ', or tick that its text has nothing private, first.'
        : left.length
        ? 'First box anything private on page' + (left.length > 1 ? 's ' : ' ') + left.join(', ') + ', or mark ' + (left.length > 1 ? 'them' : 'it') + ' can\'t be read: Double Check could not read ' + (left.length > 1 ? 'them.' : 'it.')
        : names.length ? 'Page' + (names.length > 1 ? 's ' : ' ') + names.join(', ') + DC.who(' may still show the client\'s name. Mask ') + (S.nameLeft.every(function (d) { return d.words.length; }) ? 'the marked words' : 'those words') + ', or tick that page\'s text as checked, first.'
        : S.site && S.site.edition === 'standalone' ? (/did not run/.test((S.doc.state || {}).second_look || '')
          ? 'No model checked this one for names, so some may still show. Look over every page, mask what was missed, then confirm.'
          : 'Look over every page for a name or number it missed, then confirm.')
        : 'Look over every page, then confirm.';
      var asks = wait || held || ok ? [] : api.asks();
      $('confirm-names').textContent = DCWords.mayBeNames(asks.length);
      $('show-left').hidden = !!wait || !!held || !(names.length || asks.length);
      var general = S.site && S.site.edition === 'standalone';
      var why = held || wait ? held || wait : !ok ? 'Confirm the redactions first.' : !meta.client_code && !general ? 'Set the client code first.' : '';
      var usual = sendFor(kind);
      c.className = 'btn wide' + (ok && !held ? '' : ' primary');
      $('send-books').hidden = $('send-tax').hidden = general; $('send-copy').hidden = !general;
      (general ? [['send-copy', 'copy']] : [['send-books', 'books'], ['send-tax', 'tax-prep']]).forEach(function (k) {
        var b = $(k[0]);
        dis(b, !!why || !!S.sending); b.title = why || (S.sending ? 'Sending.' : '');
        b.className = 'btn' + (!why && (general || usual === k[1]) ? ' primary' : '');
      });
      $('send-why').textContent = held || wait ? '' : why || (general ? 'It goes with your other clean copies, on Home.' : 'Sends the masked copy to the shared folder for that work.');
      $('books-gets').hidden = general || !!wait;
      var nb = S.doc.books_rows || 0;
      $('books-gets').textContent = nb ? 'Books gets ' + nb + (nb === 1 ? ' line' : ' lines') + ' of date, description and amount.'
        : 'Books gets the text, because no lines with a date and an amount were found.';

      var ts = $('teach-state');
      ts.textContent = '';
      ts.appendChild(el('span', 'dot ' + (meta.held_back ? 'd-off' : kind ? 'd-fixed' : 'd-open')));
      ts.appendChild(document.createTextNode(meta.held_back
        ? 'Held back to score Double Check. Your marks here are kept, and never teach it.'
        : !kind ? 'Choose the kind of document, and your marks teach Double Check.'
        : 'Your marks and un-masks teach Double Check about ' + (meta.doc_kind_label || kind) + '.'));
    }

    function saveRecord(what) {
      var body = {}, meta = S.doc.meta, code = $('client');
      $('record-err').textContent = '';
      code.removeAttribute('aria-invalid');
      if (what === 'kind') {
        body.kind = $('kind').value;
        if (body.kind === 'other') { body.other = $('kind-other').value.trim(); if (!body.other) return; }
      } else {
        body.client = code.value.trim().toUpperCase();
        if (body.client === (meta.client_code || '')) { code.value = body.client; return; }
        if (body.client && !/^[A-Z0-9]{1,8}$/.test(body.client)) {
          code.setAttribute('aria-invalid', 'true');
          $('record-err').textContent = 'A client code is letters and digits only, at most 8, never a name.';
          return;
        }
      }
      $('record-saved').textContent = 'Saving.';
      var file = DC.asked(S);
      DC.post('docs/' + file.sha + '/record', body).then(function (r) {
        var words = what === 'kind' ? (r.meta.doc_kind_label ? 'Saved: ' + r.meta.doc_kind_label + '.' : 'Kind taken off.')
          : S.site && S.site.edition === 'standalone' ? (r.meta.client_code ? 'Saved: ' + (nameOf(r.meta.client_code) || 'their') + '\u2019s papers.' : 'Saved: nobody named.')
          : r.meta.client_code ? 'Saved: client ' + r.meta.client_code + '.' : 'Client code taken off.';
        if (!file.here()) { late(file, words, true); return; }
        S.doc.meta = r.meta;
        if (what !== 'kind') code.value = r.meta.client_code || '';
        render();
        $('record-saved').textContent = words;
        if (r.reading_again) readAgain();
      }, function (err) {
        var words = 'Not saved: ' + err.message;
        if (!file.here()) { late(file, words); return; }
        $('record-saved').textContent = ''; $('record-err').textContent = words;
      });
    }

    var AGAIN = ' Its new text and masks show here when that is done.';
    function readAgain() {
      var file = DC.asked(S), turn = S.rereading = { words: 'This file is being read again.' + AGAIN };
      function mine() { return file.here() && S.rereading === turn; }
      function tell(words, st) {
        var was = (S.doc.state || {}).state;
        if (st) S.doc.state = st;
        if (words === turn.words && (!st || st.state === was)) return;
        turn.words = words; render();
      }
      function look() {
        DC.get('progress').then(function (p) {
          var st = (p.documents || []).filter(function (d) { return d.sha256 === file.sha; })[0];
          return DC.reading(st) ? st : mine() ? api.fresh(turn) : null;
        }).then(function (st) {
          if (!mine()) {
            if (file.here() && !S.rereading && !st) done(S.doc.state);
            return;
          }
          if (!DC.reading(st)) return;
          tell(st.state === 'queued' ? 'This file is waiting its turn to be read again.' + AGAIN : 'This file is being read again.' + AGAIN, st);
          setTimeout(look, 1000);
        }, function (err) {
          if (!mine()) return;
          if (err.status) { tell('The new reading of this file can\'t be shown: ' + err.message + ' Open the file again.'); return; }
          tell('Can\'t reach Double Check on this computer. This page tries again by itself.');
          setTimeout(look, 2000);
        });
      }
      function done(st) {
        if (st && st.state === 'error') {
          say('The file was not read again.');
          $('record-err').textContent = 'The file was not read again: ' + (st.why || 'the reading stopped') + '. The text shown is from the reading before.';
        } else say('Read again. The text and the masks are the new ones: look them over.');
      }
      say('');
      api.hold();
      look();
    }
    function confirmIt() {
      if (off($('confirm'))) { say($('confirm-why').textContent); return; }
      var file = DC.asked(S);
      asking(file, 'confirm');
      DC.post('docs/' + file.sha + '/confirm', {}).then(function (r) {
        var words = 'Redactions confirmed.';
        answered(file, words, true);
        if (!file.here()) { late(file, words, true); return; }
        S.doc.meta = r.meta; render(); say(words);
      }, function (err) {
        var words = 'Not confirmed: ' + err.message;
        answered(file, words, false, !err.status);
        if (!file.here()) { late(file, words); return; }
        say(words);
        return reloadDoc().catch(function () {});
      });
    }
    function send(purpose, b) {
      if (S.sending) return;
      if (off(b)) { say(b.title); return; }
      S.sending = true;
      drawDoc();
      $('send-result').textContent = 'Sending.';
      var file = DC.asked(S);
      asking(file, purpose);
      DC.post('docs/' + file.sha + '/send', { purpose: purpose }).then(function (r) {
        S.sending = false;
        var words = purpose === 'copy' ? 'Clean copy sent to ' + r.folder : 'Sent ' + r.files + (r.files === 1 ? ' file' : ' files') + ' to ' + r.folder;
        answered(file, words, true);
        if (!file.here()) { render(); late(file, words, true); return; }
        $('send-result').textContent = words;
        if (r.meta) S.doc.meta = r.meta;
        render();
        if (api.afterSend) api.afterSend(purpose);
      }, function (err) {
        S.sending = false;
        var words = (purpose === 'copy' ? 'Not saved: ' : 'Not sent: ') + err.message;
        answered(file, words, false, !err.status);
        render();
        if (!file.here()) { late(file, words); return; }
        $('send-result').textContent = words;

        return DC.get('docs/' + file.sha).then(function (d) {
          if (file.here()) { S.doc.meta = d.meta; S.nameLeft = d.name_left || null; render(); }
        }, function () {});
      });
    }

    function privacy(t) {
      var out = [];
      if (/\b\d{3}-\d{2}-\d{4}\b/.test(t)) out.push('a Social Security number');
      if (/\b\d{2}-\d{7}\b/.test(t)) out.push('an employer ID number');
      if (/\d{5,}/.test(t.replace(/[ ,.\-]/g, ''))) out.push('a long number or a figure');
      if (/[^\s@]+@[^\s@]+\.[a-z]{2,}/i.test(t)) out.push('an email address');
      return out;
    }
    function openNoter(i, box, from) {
      closeAll();
      setCur(i);
      S.draft = { view: i, box: box || null, kind: 'missed', note: '' };
      S.returnFocus = from || B()[i].sec;
      reopenNoter(true);
    }
    function reopenNoter(fresh) {
      var d = S.draft, v = S.views[d.view], f = $('noter');
      $('noter-h').textContent = 'Note a problem on ' + label(v).toLowerCase();
      f.querySelectorAll('input[name="nkind"]').forEach(function (r) { r.checked = r.value === d.kind; });
      $('note-text').value = d.note;
      $('note-place').textContent = d.box ? 'At the box you drew on the picture.' : 'On the whole page.';
      dis($('note-draw'), !v.pic);
      $('note-draw').textContent = d.box ? 'Draw it again' : 'Draw a box on the page';
      $('note-clear').hidden = !d.box;
      $('note-err').textContent = '';
      warn();
      var at = $('note-page').getBoundingClientRect();
      placePop(f, { left: Math.max(8, at.right - 380), top: at.top, right: at.right, bottom: at.bottom });
      (fresh ? f.querySelector('input[name="nkind"]:checked') : $('note-save')).focus();
    }
    function keepDraft() {
      var d = S.draft;
      d.kind = ($('noter').querySelector('input[name="nkind"]:checked') || {}).value || d.kind;
      d.note = $('note-text').value;
    }
    function warn() {
      var w = privacy($('note-text').value), slot = $('note-warn');
      slot.textContent = '';
      if (!w.length) return;
      var p = el('p', 'warn'), st = el('span', 'status-word');
      st.appendChild(el('span', 'dot d-open')); st.appendChild(document.createTextNode('CHECK'));
      p.appendChild(st);
      p.appendChild(document.createTextNode(' This looks like it may hold ' + w.join(' and ') + '. Notes are kept on this computer; the copy for the team masks names and figures, but leave them out where you can.'));
      slot.appendChild(p);
    }
    function onNote(e) {
      e.preventDefault();
      keepDraft();
      var d = S.draft, v = S.views[d.view];
      if (d.kind === 'other' && !d.note.trim()) { $('note-err').textContent = 'Write a few words about the problem.'; $('note-text').focus(); return; }
      var body = { op: 'add', kind: d.kind, note: d.note.trim(), box: d.box, teach: teaches() };
      if (v.pic) body.picture = v.pic; else body.page = v.pages[0].n;
      var file = DC.asked(S);
      DC.post('docs/' + file.sha + '/findings', body).then(function (r) {
        if (!file.here()) { late(file, 'Your note is kept with it.', true); return; }
        S.notes = r.items; S.draft = null;
        closePop('noter');
        render();
        say('Note kept with this document. See every note on the Performance screen.');
      }, function (err) { if (file.here()) $('note-err').textContent = err.message; else late(file, 'Your note was not kept: ' + err.message); });
    }
    function noteOp(body, words) {
      var file = DC.asked(S);
      DC.post('docs/' + file.sha + '/findings', body).then(function (r) {
        if (!file.here()) { late(file, words, true); return; }
        S.notes = r.items; render(); say(words);
      }, function (err) { if (file.here()) say('Not saved: ' + err.message); else late(file, 'Not saved: ' + err.message); });
    }

    function reloadDoc() {
      var file = DC.asked(S);
      return DC.get('docs/' + file.sha).then(function (d) {
        if (!file.same()) return;
        S.doc.run = d.run; S.doc.meta = d.meta; S.needText = d.need_text || []; S.doc.hand_words = d.hand_words || {};
        S.doc.books_rows = d.books_rows; S.nameLeft = d.name_left || null; render();
      });
    }
    function afterBox(before, words, r) {
      var fresh = S.needText.filter(function (n) { return before.indexOf(n) < 0; });
      var mine = ((S.doc.hand_words || {})[r.record.page] || []).filter(function (h) { return h.n === r.record.n; })[0];
      var then = fresh.length ? DC.who('You boxed the picture. Now mask the same words in the text: the text is what is sent.')
        : !mine ? 'The text of this page is left as it is.'
        : mine.words.length ? 'The typed words under it are masked in the text too.'
        : DC.who('No typed words are under this box. If the text shows what you boxed, mask it in the text too: the text is what is sent.');
      say(words + ' ' + then + (r.taught_words ? ' ' + r.taught_words : ''));
      if (fresh.length) {
        var i = S.views.map(function (v) { return v.pic; }).indexOf(fresh[0]);
        if (i >= 0 && B()[i].text) B()[i].text.scrollIntoView({ block: 'nearest' });
      }
    }
    function pageText(pnum, what, on) {
      var body = { page: pnum };
      body[what] = on;
      var file = DC.asked(S);
      DC.post('docs/' + file.sha + '/page-text', body).then(function (r) {
        var words = what === 'checked' ? (on ? 'Page ' + pnum + ': its text has nothing private.' : 'Page ' + pnum + ': tick taken off.')
          : (on ? 'Page ' + pnum + ': its text is left out of the copy.' : 'Page ' + pnum + ': its text is back in the copy.');
        if (!file.here()) { late(file, words, true); return; }
        S.doc.meta = r.meta; S.needText = r.need_text || []; S.doc.books_rows = r.books_rows;
        S.nameLeft = r.name_left || null;
        if (S.view === 'masked') loadCopy();
        render();
        say(words);
      }, function (err) {
        if (!file.here()) { late(file, 'Not saved: ' + err.message); return; }
        say('Not saved: ' + err.message); render();
      });
    }

    function loadCopy() {
      S.corrected = null;
      var purpose = S.site && S.site.edition === 'standalone' ? 'copy' : S.copyFor || 'books';
      var file = DC.asked(S);
      DC.get('docs/' + file.sha + '/sent-copy?purpose=' + purpose).then(function (c) { if (file.same()) { S.corrected = c; render(); } },
        function (err) { if (!file.same()) return; S.corrected = { text: 'The masked copy could not be read: ' + err.message, pictures: [] }; render(); });
    }
    function drawCopy() {
      var box = $('copy'), c = S.corrected;
      box.textContent = '';
      var bar = el('div', 'copy-bar');
      bar.appendChild(el('span', 'lbl', DC.who('This is exactly what is sent')));
      var grp = el('div', 'group');
      grp.setAttribute('role', 'group'); grp.setAttribute('aria-label', 'Which copy');
      [['books', 'For books'], ['tax-prep', 'For tax prep']].forEach(function (k) {
        var t = el('button', 'tool', k[1]);
        t.type = 'button'; t.setAttribute('aria-pressed', String((S.copyFor || 'books') === k[0])); t.dataset.focus = 'copy:' + k[0];
        t.addEventListener('click', function () { S.copyFor = k[0]; loadCopy(); });
        grp.appendChild(t);
      });
      if (!(S.site && S.site.edition === 'standalone')) bar.appendChild(grp);
      box.appendChild(bar);
      if (!c) { box.appendChild(el('p', 'bench-msg', 'Loading the masked copy')); return; }
      box.appendChild(el('pre', 'copy', c.text));
      (c.pictures || []).forEach(function (n) {
        var f = el('figure', 'copy-pic'), img = el('img');
        img.alt = 'Masked picture of page ' + n + ', sent with the text'; img.src = DC.masked(S.doc.meta.sha256, n);
        f.appendChild(el('figcaption', 'lbl', 'Page ' + n + DC.who(': its masked picture is sent with the text')));
        f.appendChild(img);
        box.appendChild(f);
      });
    }

    function decorate(line, i, m) {
      var marks = [];
      (m.doubts || []).forEach(function (d) { if (d.line === i) d.words.forEach(function (w) { marks.push({ s: w.start, e: w.end, t: 'doubt', k: w }); }); });
      (m.asks || []).forEach(function (w) { if (w.line === i) marks.push({ s: w.start, e: w.end, t: 'maybe', k: w }); });
      m.masks.forEach(function (k) { if (k.line === i) marks.push({ s: k.start, e: k.end, t: 'mask', k: k }); });
      m.adds.forEach(function (r) { if (r.line === i) marks.push({ s: r.start, e: r.end, t: 'add', k: r }); });
      m.fixes.forEach(function (r) { if (r.line === i) marks.push({ s: r.start, e: r.end, t: 'fix', k: r }); });
      var hand = [];
      ((S.doc.hand_words || {})[m.pg.n] || []).forEach(function (h) {
        h.words.forEach(function (w) {
          var at = 0, j;
          while ((j = line.indexOf(w, at)) >= 0) {
            at = j + w.length;
            if (/[A-Za-z0-9]/.test(line.charAt(j - 1) || ' ') || /[A-Za-z0-9]/.test(line.charAt(at) || ' ')) continue;
            hand.push({ s: j, e: at, t: 'add', k: { kind: h.kind, box: true } });
          }
        });
      });
      hand.sort(function (a, b) { return a.s - b.s; }).forEach(function (d) {
        var last = marks[marks.length - 1];
        if (last && last.k.box && last.k.kind === d.k.kind && /^\s*$/.test(line.slice(last.e, d.s))) last.e = Math.max(last.e, d.e);
        else marks.push(d);
      });
      var cuts = [0, line.length];
      marks.forEach(function (d) { cuts.push(d.s, d.e); });
      cuts = cuts.filter(function (v, j, a) { return v >= 0 && v <= line.length && a.indexOf(v) === j; }).sort(function (a, b) { return a - b; });
      var out = [];
      for (var j = 0; j < cuts.length - 1; j++) {
        var s = cuts[j], e = cuts[j + 1], top = null;
        marks.forEach(function (d) { if (d.s <= s && d.e >= e && (!top || rank(d) > rank(top))) top = d; });
        var last = out[out.length - 1];
        if (last && last.d === top && top) { last.e = e; continue; }
        out.push({ s: s, e: e, d: top });
      }
      return out;
    }
    function rank(d) { return { maybe: 0, doubt: 0, mask: 1, add: 2, fix: 3 }[d.t]; }

    function boxRule(v, r) {
      var hw = ((S.doc.hand_words || {})[r.page] || []).filter(function (h) { return h.n === r.n; })[0];
      return (v.pages[0] || {}).flagged ? DC.who('Painted black on the picture in the copy that is sent.')
        : hw ? (hw.words.length ? 'Its typed words are masked in the text.' : 'No typed words under it: check the text.')
        : DC.who('The text is what is sent: mask the same words there.');
    }
    function boxNote(first) {
      return first.flagged ? DC.who('A box on a page nobody could read. It is painted black on this page\'s picture in the copy that is sent.')
        : first.n != null && !first.scanned ? DC.who('The typed words under the box are masked in the text that is sent.')
        : DC.who('This page was read from a scan: after the box, mask the same words in the text. The text is what is sent.');
    }
    function B() { return api.B(); }
    return { drawNotes: drawNotes, drawDoc: drawDoc, saveRecord: saveRecord, readAgain: readAgain, confirmIt: confirmIt, send: send,
      openNoter: openNoter, reopenNoter: reopenNoter, keepDraft: keepDraft, warn: warn, onNote: onNote, noteOp: noteOp,
      decorate: decorate, reloadDoc: reloadDoc, afterBox: afterBox, pageText: pageText, loadCopy: loadCopy, drawCopy: drawCopy,
      boxRule: boxRule, boxNote: boxNote, firstAsk: firstAsk, doubtWords: doubtWords, doubtNote: doubtNote };
  };
})();
