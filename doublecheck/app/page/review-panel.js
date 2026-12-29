(function () {
  'use strict';
  window.DCReviewPanel = function (api) {
    var el = DC.el, $ = DC.$, S = api.S, model = api.model, boxesOn = api.boxesOn, label = api.label;

    function section(text, n) {
      var h = el('h3', 'sec-h');
      h.appendChild(el('span', null, text));
      h.appendChild(el('span', null, String(n)));
      return h;
    }
    function lineBtn(n, i, focusKey, maskKey) {
      var b = el('button', 'where-btn', 'Line ' + (i + 1));
      b.type = 'button';
      b.dataset.focus = focusKey;
      b.addEventListener('click', function () {
        S.sel = maskKey ? n + '/' + maskKey : 'line:' + n + ':' + i; api.render();
        var r = $('ln-' + n + '-' + i); if (r) r.scrollIntoView({ block: 'center' });
        var box = maskKey && document.querySelector('.cover[data-page="' + n + '"][data-key="' + maskKey + '"]');
        if (box) box.scrollIntoView({ block: 'nearest', inline: 'nearest' });
      });
      return b;
    }

    function takenBack(n) {
      var eff = DC.effective(S.history), live = eff.live, redo = eff.undone, undone = {}, by = {};
      S.history.forEach(function (r) { if (r.op === 'undo' || r.op === 'take_back') undone[r.of] = true; if (r.op === 'take_back') by[r.of] = r; });
      var same = function (a, b) { return a.op === b.op && a.page === b.page && a.line === b.line && a.start === b.start && a.end === b.end && (a.op === 'fix_amount' || (a.kind === b.kind && a.value === b.value)); };
      var seen = {};
      return S.history.slice().reverse().filter(function (r) {
        if (!undone[r.n] || r.page !== n || r.line == null || ['fix_amount', 'add_mask', 'remove_mask'].indexOf(r.op) < 0) return false;
        if (live.some(function (l) { return l.n === r.n || same(l, r); })) return false;
        var k = r.op + ':' + r.line + ':' + r.start;
        if (seen[k]) return false;
        seen[k] = true;
        return true;
      }).reverse().map(function (r) { return Object.assign({ by: by[r.n] || null, redo: redo.indexOf(r.n) >= 0 }, r); });
    }
    function at(iso) { var d = new Date(iso); return isNaN(d) ? '' : ('0' + d.getHours()).slice(-2) + ':' + ('0' + d.getMinutes()).slice(-2) + DC.zone(); }
    function drawPanel() {
      var v = S.views[S.cur], L = $('ledger'), counts = $('counts'), tally = {}, all = [];
      $('panel-h').textContent = label(v) + (v.pic ? ' of ' + (S.doc.run.pictures || S.views.length) : '');
      L.textContent = ''; counts.textContent = '';
      v.pages.forEach(function (p) { all.push(model(p)); });
      all.forEach(function (m) {
        m.masks.forEach(function (k) { if (!k.removed && !k.unsure) tally[k.kind] = (tally[k.kind] || 0) + 1; });
        m.adds.forEach(function (r) { tally[r.kind] = (tally[r.kind] || 0) + 1; });
      });
      Object.keys(tally).forEach(function (k) { var s = el('span', 'c-' + DC.fam(k), DC.word(k) + ' '); s.appendChild(el('b', null, String(tally[k]))); counts.appendChild(s); });
      if (!Object.keys(tally).length) counts.appendChild(el('span', null, 'No masks on this page'));
      all.forEach(function (m) {
        var n = m.pg.n;
        var doubts = m.doubts || [], other = m.held.filter(function (h) { return !(DC.alone() && (h.read || h.words)) && !doubts.some(function (d) { return d.line === h.line; }); });
        var hidden = m.masks.filter(function (k) { return !k.unsure; }), places = m.masks.filter(function (k) { return k.unsure && !k.answered; });
        if (doubts.length) {
          L.appendChild(section(DC.who('May still show the client'), doubts.length));
          var ul0 = el('ul', 'rows');
          doubts.forEach(function (d) {
            (d.words.length ? d.words : [null]).forEach(function (w) {
              var li = el('li', 'row held'), t = w ? m.pg.lines[d.line].slice(w.start, w.end) : '';
              li.appendChild(el('span', 'code c-held', w ? w.kind : 'LINE'));
              var at = el('span', 'where'), key = n + ':' + d.line + (w ? ':' + w.start : '');
              if (d.line != null) at.appendChild(lineBtn(n, d.line, 'dline:' + key));
              li.appendChild(at);
              if (w) {
                var b = el('button', 'link', 'Mask it');
                b.type = 'button'; b.dataset.focus = 'dmask:' + key;
                b.setAttribute('aria-haspopup', 'dialog');
                b.setAttribute('aria-label', 'Mask ' + t + ', line ' + (d.line + 1));
                b.addEventListener('click', function () { api.maskWords({ page: n, line: d.line, start: w.start, end: w.end, kind: w.kind }, b); });
                li.appendChild(b);
              }
              var said = el('span', 'note');
              if (w) { said.appendChild(el('span', 'doubt-word', t)); said.appendChild(document.createTextNode(' ' + w.why)); }
              else said.textContent = 'Looks like: ' + d.why + '. The exact words could not be placed: read the whole line.';
              li.appendChild(said);
              ul0.appendChild(li);
            });
          });
          L.appendChild(ul0);
        }
        if (places.length) {
          L.appendChild(section('Not sure', places.length));
          var ulu = el('ul', 'rows');
          places.forEach(function (k) {
            var li = el('li', 'row' + (S.sel === n + '/' + k.key ? ' sel' : ''));
            li.id = 'mrow-' + n + '-' + k.key.replace(':', '-');
            var code = el('span', 'code c-unsure'), q = el('span', 'mno', '?'); q.setAttribute('aria-hidden', 'true');
            code.appendChild(q); code.appendChild(document.createTextNode('Not sure')); li.appendChild(code);
            var w = el('span', 'where'); w.appendChild(lineBtn(n, k.line, 'mline:' + n + ':' + k.key, k.key)); li.appendChild(w);
            var r = el('button', 'link', 'See both');
            r.type = 'button'; r.dataset.focus = 'both:' + n + ':' + k.key;
            r.setAttribute('aria-haspopup', 'dialog');
            r.setAttribute('aria-label', 'See what each reader read, line ' + (k.line + 1));
            r.addEventListener('click', function () { api.readings(m.pg, k, r); });
            li.appendChild(r);
            li.appendChild(el('span', 'rule why', DCWords.whyMasked(k.rule, k.kind)));
            ulu.appendChild(li);
          });
          L.appendChild(ulu);
        }
        if (m.asks.length) {
          L.appendChild(section('May be names, not hidden', m.asks.length));
          var ula = el('ul', 'rows');
          m.asks.forEach(function (w) {
            var li = el('li', 'row'), at = el('span', 'where');
            li.appendChild(el('span', 'ask-word', w.text));
            at.appendChild(lineBtn(n, w.line, 'aline:' + n + ':' + w.line + ':' + w.start)); li.appendChild(at);
            li.appendChild(api.hideBtn(n, w, 'phide:'));
            ula.appendChild(li);
          });
          L.appendChild(ula);
        }
        if (other.length) {
          L.appendChild(section('Held for you', other.length));
          var ul = el('ul', 'rows');
          other.forEach(function (h) {
            var li = el('li', 'row held');
            li.appendChild(el('span', 'code c-held', 'LINE'));
            var w = el('span', 'where'); w.appendChild(lineBtn(n, h.line, 'held:' + n + ':' + h.line)); li.appendChild(w);
            li.appendChild(el('span', 'status', 'Held'));
            li.appendChild(el('span', 'note', h.reason + '. Read it, then mask or fix anything it missed.'));
            ul.appendChild(li);
          });
          L.appendChild(ul);
        }
        L.appendChild(section('Masked', hidden.filter(function (k) { return !k.removed; }).length));
        var ul2 = el('ul', 'rows');
        hidden.forEach(function (k) {
          var li = el('li', 'row' + (S.sel === n + '/' + k.key ? ' sel' : '') + (k.removed ? ' gone' : ''));
          li.id = 'mrow-' + n + '-' + k.key.replace(':', '-');
          var code = el('span', 'code c-' + DC.fam(k.kind));
          var no = el('span', 'mno', String(k.no)); no.setAttribute('aria-label', 'Mask ' + k.no + ',');
          code.appendChild(no); code.appendChild(document.createTextNode(k.kind));
          li.appendChild(code);
          var w = el('span', 'where'); w.appendChild(lineBtn(n, k.line, 'mline:' + n + ':' + k.key, k.key)); li.appendChild(w);
          var r = el('button', 'link', k.removed ? 'Mask again' : 'Un-mask');
          r.type = 'button';
          r.dataset.focus = 'rm:' + n + ':' + k.key;
          r.setAttribute('aria-haspopup', 'dialog');
          r.setAttribute('aria-label', (k.removed ? 'Mask again: mask ' : 'Un-mask mask ') + k.no + ', the ' + DC.word(k.kind) + ' on line ' + (k.line + 1));
          r.addEventListener('click', function () { api.removeMask(m.pg, k, r); });
          li.appendChild(r);
          li.appendChild(el('span', 'rule why', k.removed ? 'Un-masked by you' : DCWords.whyMasked(k.rule, k.kind)));
          ul2.appendChild(li);
        });
        if (!hidden.length) ul2.appendChild(el('li', 'row empty-row', 'Double Check masked nothing here.'));
        L.appendChild(ul2);
        var unmasked = m.masks.filter(function (k) { return k.removed; }), back = takenBack(n);
        var mine = m.adds.length + m.fixes.length + unmasked.length + (m.unreadable ? 1 : 0);
        if (mine) {
          L.appendChild(section('Your changes', mine));
          var ul3 = el('ul', 'rows');
          unmasked.forEach(function (k) {
            var li = el('li', 'row');
            li.appendChild(el('span', 'code c-' + DC.fam(k.kind), k.kind));
            var w = el('span', 'where'); w.appendChild(lineBtn(n, k.line, 'unm:' + n + ':' + k.key)); li.appendChild(w);
            li.appendChild(el('span', 'status', 'Un-masked'));
            li.appendChild(el('span', 'rule', 'Mask ' + k.no + ', un-masked by you'));
            ul3.appendChild(li);
          });
          m.adds.forEach(function (r) {
            var li = el('li', 'row');
            li.appendChild(el('span', 'code c-' + DC.fam(r.kind), r.kind));
            var w = el('span', 'where'); w.appendChild(lineBtn(n, r.line, 'add:' + r.n)); li.appendChild(w);
            li.appendChild(el('span', 'status', 'Masked'));
            ul3.appendChild(li);
          });
          m.fixes.forEach(function (r) {
            var li = el('li', 'row');
            li.appendChild(el('span', 'code c-amount', 'AMOUNT'));
            var w = el('span', 'where'); w.appendChild(lineBtn(n, r.line, 'fix:' + r.n)); li.appendChild(w);
            li.appendChild(el('span', 'status', 'Corrected to ' + r.value));
            li.appendChild(el('span', 'rule', 'Read as ' + DC.saidIn(m.pg.lines[r.line].slice(r.start, r.end))));
            ul3.appendChild(li);
          });
          if (m.unreadable) { var li0 = el('li', 'row'); li0.appendChild(el('span', 'code', 'PAGE')); li0.appendChild(el('span', 'where', 'Marked: can\'t be read')); ul3.appendChild(li0); }
          L.appendChild(ul3);
        }
        if (back.length) {
          L.appendChild(section('Taken back', back.length));
          var ul5 = el('ul', 'rows');
          back.forEach(function (r) {
            var li = el('li', 'row gone'), was = m.masks.filter(function (k) { return k.line === r.line && k.start === r.start; })[0];
            var code = r.op === 'fix_amount' ? 'AMOUNT' : r.op === 'remove_mask' ? (was ? was.kind : 'MASK') : r.kind || 'MASK';
            li.appendChild(el('span', 'code' + (r.op === 'fix_amount' ? ' c-amount' : ''), code));
            var w = el('span', 'where'); w.appendChild(lineBtn(n, r.line, 'back:' + r.n)); li.appendChild(w);
            li.appendChild(el('span', 'status', r.by ? 'Taken back' : 'Undone'));
            var what = r.op === 'fix_amount' ? 'Your correction to ' + r.value + ' is gone: back to ' + DC.saidIn(m.pg.lines[r.line].slice(r.start, r.end))
              : r.op === 'remove_mask' ? 'Your un-mask of mask ' + (was ? was.no : '') + ' is gone: masked again' : 'Your mask is gone';
            li.appendChild(el('span', 'rule', what + (r.by ? '. By ' + r.by.who + (at(r.by.at) ? ' at ' + at(r.by.at) : '') + '.' : (r.redo ? '. Redo can put it back.' : '.'))));
            ul5.appendChild(li);
          });
          L.appendChild(ul5);
        }
      });
      var hand = boxesOn(v);
      if (hand.length) {
        L.appendChild(section('Boxes you drew', hand.length));
        var ul4 = el('ul', 'rows');
        hand.forEach(function (r, j) {
          var li = el('li', 'row');
          li.appendChild(el('span', 'code c-' + DC.fam(r.kind), r.kind));
          li.appendChild(el('span', 'where', 'Box ' + (j + 1) + ' on the picture'));
          var a = el('button', 'link', 'Add a note');
          a.type = 'button'; a.dataset.focus = 'boxnote:' + r.n;
          a.setAttribute('aria-label', 'Add a note to box ' + (j + 1));
          a.addEventListener('click', function () { api.openNoter(S.cur, r.box, a); });
          li.appendChild(a);
          li.appendChild(el('span', 'rule', api.boxRule(v, r)));
          ul4.appendChild(li);
        });
        L.appendChild(ul4);
      }
      var un = $('unreadable'), first = v.pages[0];
      api.dis(un, !first);
      un.textContent = first && model(first).unreadable ? 'Marked: can\'t be read' : 'Page can\'t be read';
    }
    return { drawPanel: drawPanel };
  };
})();
