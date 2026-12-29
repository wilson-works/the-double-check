(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };

  function sendFolder(s) {
    var now = $('send-now'), form = $('send-set');
    if (!now || !form) return;
    now.textContent = (s && s.send_folder) || 'not chosen yet: nothing can be saved until one is';

    var radios = document.querySelectorAll('input[name="send-layout"]');
    Array.prototype.forEach.call(radios, function (r) {
      r.checked = r.value === ((s && s.send_layout) || 'client-year');
      r.addEventListener('change', function () {
        if (!r.checked) return;
        $('send-said').textContent = 'Saving...';
        DC.post('send-folder', { layout: r.value }).then(function () { $('send-said').textContent = 'Done. New copies are filed that way.'; },
          function (err) { $('send-said').textContent = err.message; });
      });
    });
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var said = $('send-said'), box = $('send-folder-in');
      said.textContent = 'Checking that folder...';
      DC.post('send-folder', { folder: box.value }).then(function (r) {
        now.textContent = r.send_folder || box.value; box.value = '';
        said.textContent = 'Done. Clean copies now go there.';
      }, function (err) { said.textContent = err.message; });
    });
  }

  function uses(now) {
    Array.prototype.forEach.call(document.querySelectorAll('[data-uses]'), function (list) {
      var first = !!list.closest('.use');
      list.textContent = '';
      DCWords.USES.forEach(function (u) {
        var b = DC.el('button', 'use-one');
        b.type = 'button'; b.dataset.use = u.id;
        b.appendChild(DC.el('b', null, u.name)); b.appendChild(DC.el('span', null, u.what));
        if (!first) b.setAttribute('aria-pressed', String(u.id === now));
        b.addEventListener('click', function () { choose(u, first); });
        list.appendChild(b);
      });
    });
    $('use').hidden = !!now;
    DC.whose.use(now);
  }
  function choose(u, first) {
    DC.post('use', { use: u.id }).then(function (r) {
      uses(r.use);
      Array.prototype.forEach.call(document.querySelectorAll('input[name="send-layout"]'), function (x) { x.checked = x.value === r.send_layout; });
      if (first) { DC.home.say('Set up for: ' + u.name + '. You can change it in Settings.'); $('choose').focus({ preventScroll: true }); return; }
      $('send-said').textContent = 'Set up for: ' + u.name + '. New copies are filed the way that suits it.';
      document.querySelector('.on-white [data-use="' + u.id + '"]').focus();
    }, function (err) { if (first) DC.home.say(err.message); else $('send-said').textContent = err.message; });
  }

  function connect(c) {
    $('connect-at').value = c.address; $('connect-key').value = c.key;
    Array.prototype.forEach.call(document.querySelectorAll('[data-copy]'), function (b) {
      b.addEventListener('click', function () {
        var what = b.dataset.copy === 'connect-at' ? 'The address' : 'The key';
        navigator.clipboard.writeText($(b.dataset.copy).value).then(function () { $('connect-said').textContent = what + ' is copied.'; },
          function () { $('connect-said').textContent = what + ' could not be copied. Select it and copy it yourself.'; });
      });
    });
  }

  function start() {
    DC.get('site').then(function (s) { sendFolder(s); uses(s.use || ''); }, function () {});
    $('settings-open').addEventListener('click', function () { $('howto-send').showModal(); $('howto-send').addEventListener('close', function () { $('settings-open').focus(); }, { once: true }); });
    DC.readout();
    setInterval(DC.readout, 2000);
    if ($('connect')) DC.get('connect').then(connect, function () { $('connect').hidden = true; });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
