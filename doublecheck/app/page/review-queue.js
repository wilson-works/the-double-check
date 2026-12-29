(function () {
  'use strict';
  window.DCReviewQueue = function (api) {
    var el = DC.el, $ = DC.$, S = api.S;
    var SENT = 'dc-last-sent', NEXT_ON = 'dc-next-on', ASKED = 'dc-asked', leaving = false;
    function kept(k, v) {
      try {
        if (v === undefined) return sessionStorage.getItem(k);
        if (v === null) sessionStorage.removeItem(k); else sessionStorage.setItem(k, v);
      } catch (e) {  }
      return null;
    }
    function order() { return [].slice.call($('doc-pick').querySelectorAll('option')).map(function (o) { return o.value; }); }
    function here() { return S.doc && S.doc.meta ? S.doc.meta.sha256 : ''; }
    function go(sha) { location.href = DC.link('index.html', { doc: sha }); }
    function step(d) {
      var o = order(), i = o.indexOf(here()) + d;
      if (i >= 0 && i < o.length) go(o[i]);
      else api.say(d > 0 ? 'This is the last file read so far.' : 'This is the first file.');
    }
    function sentNote(sent, next) {
      var box = $('sent-note');
      box.textContent = '';
      box.className = 'sent-note';
      if (!sent) return;
      box.appendChild(document.createTextNode(DCWords.afterSend(sent, next) + ' '));
      backTo(box, sent);
    }
    function backTo(box, file) {
      if (file.sha !== here()) {
        var a = el('a', 'link', 'Back to it');
        a.href = DC.link('index.html', { doc: file.sha });
        a.setAttribute('aria-label', 'Back to ' + file.name);
        box.appendChild(a);
      }
    }

    function late(file, words, ok) {
      var box = $('sent-note');
      box.textContent = '';
      box.className = 'sent-note' + (ok ? '' : ' held-note');
      box.appendChild(document.createTextNode((file.sha === here() ? words : DCWords.about(file.name, words)) + ' '));
      backTo(box, file);
    }

    function asking(file, what) {
      kept(ASKED, JSON.stringify({ sha: file.sha, name: file.name, what: what, sent: (S.doc.meta.sent || []).length }));
    }
    function answered(file, words, ok, cut) {
      var k = JSON.parse(kept(ASKED) || 'null');
      if (!k || k.sha !== file.sha) return;
      if (!leaving) kept(ASKED, null);
      else if (!cut) kept(ASKED, JSON.stringify(Object.assign(k, { said: words, ok: !!ok })));
    }
    function lookBack() {
      var raw = kept(ASKED), k = null, tries = 0;
      if (!raw) return;
      kept(ASKED, null);
      try { k = JSON.parse(raw); } catch (e) { return; }
      if (k.said) { late(k, k.said, k.ok); return; }
      (function look() {
        tries += 1;
        DC.get('docs/' + k.sha).then(function (d) {
          var got = DCWords.leftAsking(k, d.meta, tries >= 5);
          if (got) late(k, got.words, got.ok); else setTimeout(look, 2000);
        }, function () { late(k, DCWords.leftAsking(k, {}, true).words); });
      })();
    }
    function draw() {
      var o = order(), at = o.indexOf(here()) + 1;
      var left = S.docs.filter(function (d) { return d.run && d.run.state === 'done' && DC.docStatus(d).group === 0; }).length;
      $('queue-pos').textContent = DCWords.queueWords(at, o.length, left);
      api.dis($('file-prev'), at <= 1);
      api.dis($('file-next'), !at || at >= o.length);
      var on = kept(NEXT_ON) !== '0';
      $('next-on').checked = on;
      var raw = kept(SENT);
      if (raw) {
        kept(SENT, null);
        try { var s = JSON.parse(raw); sentNote(s, s.next); } catch (e) {  }
      }
      lookBack();
    }

    function afterSend(purpose) {
      if (!$('next-on').checked) return;
      var sent = { sha: here(), name: S.doc.meta.name, purpose: purpose };
      DC.get('docs').then(function (r) {
        var next = DC.nextToReview(r.documents || [], sent.sha);
        sent.next = !!next;
        if (here() !== sent.sha) { sentNote(sent, true); return; }
        if (!next) { sentNote(sent, false); return; }
        kept(SENT, JSON.stringify(sent));
        go(next.sha256);
      }, function () {  });
    }

    function nextFile() {
      var next = DC.nextToReview(S.docs, here());
      if (next) go(next.sha256); else api.say('That was the last page of the last file to review.');
    }
    function wire() {
      if (window.addEventListener) window.addEventListener('beforeunload', function () { leaving = true; });
      $('file-prev').addEventListener('click', function () { if (!api.off($('file-prev'))) step(-1); });
      $('file-next').addEventListener('click', function () { if (!api.off($('file-next'))) step(1); });
      $('next-on').addEventListener('change', function () {
        kept(NEXT_ON, $('next-on').checked ? '1' : '0');
        api.say($('next-on').checked ? 'The next file to review will open by itself.' : 'This file will stay open.');
      });
      $('next-on-words').textContent = DCWords.NEXT_ON;
    }
    return { draw: draw, late: late, asking: asking, answered: answered, afterSend: afterSend, step: step, nextFile: nextFile, wire: wire };
  };
})();
