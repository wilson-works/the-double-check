(function () {
  'use strict';
  var el = DC.el, $ = DC.$;
  var known = [], batch = null, last = '', busy = false, use = DCWords.useOf('');

  function nameOf(code) { var c = known.filter(function (k) { return k.code === code; })[0]; return c ? c.name : code; }
  function folderOf(code) { var c = known.filter(function (k) { return k.code === code; })[0]; return c ? c.folder : ''; }

  function setUse(id) {
    use = DCWords.useOf(id);
    $('whose-people-hint').textContent = use.more;
    document.querySelector('input[name="whose-is"][value="' + use.is + '"]').checked = true;
    nameLabel();
    if (batch) $('whose-h').textContent = use.ask[batch.length === 1 ? 0 : 1];
  }
  function isPerson() { return document.querySelector('input[name="whose-is"]:checked').value === 'person'; }
  function nameLabel() { $('whose-name-l').textContent = isPerson() ? 'Their full name' : 'Its name'; }
  function load() { return DC.get('clients').then(function (r) { known = r.clients || []; }, function () { known = []; }); }

  function picked() { var r = document.querySelector('input[name="whose"]:checked'); return r ? r.value : 'new'; }
  function chip(value, words, folder) {
    var l = el('label', 'who'), i = document.createElement('input');
    i.type = 'radio'; i.name = 'whose'; i.value = value;
    l.appendChild(i);
    l.appendChild(el('span', 'who-name', words));
    if (folder) l.appendChild(el('span', 'who-folder', 'Folder: ' + folder));
    return l;
  }
  function paint() {
    var isNew = picked() === 'new';
    $('whose-new').hidden = !isNew;
    $('whose-go').textContent = isNew ? 'Use this name' : 'These are theirs';
    $('whose-err').textContent = '';
  }
  function show(files) {
    batch = files;
    var n = files.length, list = $('whose-list');
    $('whose-h').textContent = use.ask[n === 1 ? 0 : 1];
    list.textContent = '';
    known.forEach(function (k) { list.appendChild(chip(k.code, k.name, k.folder)); });
    list.appendChild(chip('new', 'Someone new'));
    list.hidden = !known.length;
    var want = known.some(function (k) { return k.code === last; }) ? last : known.length ? known[0].code : 'new';
    list.querySelector('input[value="' + want + '"]').checked = true;
    paint();
    $('whose').hidden = false;
    $('home').classList.add('asking');
    $('whose').scrollIntoView({ block: 'center' });
    (want === 'new' ? $('whose-name') : list.querySelector('input:checked')).focus({ preventScroll: true });
  }
  function ask(files) {
    if (files.length) load().then(function () { show(batch ? batch.concat(files) : files); });
  }
  function close() {
    batch = null;
    $('whose').hidden = true; $('whose').reset(); setUse(use.id); $('whose-more').open = false; $('whose-filled').textContent = '';
    $('home').classList.remove('asking');
    document.querySelector('.home-mid').scrollTop = 0;
  }
  function fill(w) {
    document.querySelector('input[name="whose-is"][value="' + (w.is || 'business') + '"]').checked = true; nameLabel();
    ['name', 'people', 'street', 'city', 'state', 'zip', 'phone', 'email'].forEach(function (k) { $('whose-' + k).value = w[k] || ''; });
    $('whose-filled').textContent = '(filled in)';
  }
  function submit(e) {
    e.preventDefault();
    if (busy || !batch) return;
    var who = picked(), files = batch;
    if (who === 'new' && !$('whose-name').value.trim()) {
      $('whose-err').textContent = 'Type the name of the business or the person first.';
      $('whose-name').focus();
      return;
    }
    busy = true;
    var body = {};
    ['name', 'people', 'street', 'city', 'state', 'zip', 'phone', 'email'].forEach(function (k) { body[k] = $('whose-' + k).value; });
    body.is = isPerson() ? 'person' : 'business';
    (who === 'new' ? DC.post('clients', body) : Promise.resolve({ code: who })).then(function (c) {
      last = c.code;
      return load().then(function () { return DC.home.give(files, c.code); }).then(function (words) {
        close();
        DC.home.say((files.length === 1 ? 'This paper is ' : 'These papers are ') + nameOf(c.code) + '\u2019s. The clean copies hide that name.' + (words ? ' ' + words : ''));
        $('choose').focus({ preventScroll: true });
      });
    }).catch(function (er) { $('whose-err').textContent = er.message; }).then(function () { busy = false; });
  }
  function skip() {
    close();
    DC.home.say('Read without a name. Double Check hides the numbers and the names it can tell are names, so look closer in Review.');
    $('choose').focus({ preventScroll: true });
  }

  var drawn = '';
  function safe(docs) {
    var read = docs.filter(function (d) { return d.run && d.run.state === 'done'; });
    var ready = read.filter(function (d) { return DC.docStatus(d).group === 2; }).length;
    var sig = read.length + ' ' + ready;
    if (sig === drawn) return;
    drawn = sig;
    $('safe').hidden = !read.length;
    $('safe').classList.toggle('has', ready > 0);
    $('safe-acts').hidden = !ready;
    $('safe-h').textContent = !ready ? 'No clean copies yet' : ready === 1 ? '1 clean copy is ready' : ready + ' clean copies are ready';
    $('safe-words').textContent = !ready ? 'Open each paper in Review and look it over. Its clean copy then waits here.'
      : ready < read.length ? (read.length - ready) + ' still to look over.' : 'Every paper is looked over.';
    if (!ready) return;
    DC.get('safe').then(function (s) { $('safe-open').title = s.folder || ''; }, function () {});
  }
  function practice() {
    DC.post('practice', {}).then(function (r) {
      DC.home.join(r.files);
      var bare = r.files.filter(function (d) { return !d.client_code; });
      if (!bare.length) return;
      return load().then(function () {
        if (!known.some(function (k) { return k.name === r.whose.name; })) fill(r.whose);
        show(bare.map(function (d) { return { sha: d.sha256, name: d.name }; }));
      });
    }).catch(function (er) { DC.home.say('Could not open the made-up papers: ' + er.message); });
  }

  function start() {
    load();
    $('whose').addEventListener('submit', submit);
    $('whose-list').addEventListener('change', paint);
    $('whose-skip').addEventListener('click', skip);
    document.querySelector('.whose-is').addEventListener('change', nameLabel);
    $('safe-open').addEventListener('click', function () {
      DC.post('safe/open', {}).then(function () { $('safe-said').textContent = 'The folder is open on this computer.'; }, function (er) { $('safe-said').textContent = er.message; });
    });
    $('safe-zip').href = DC.direct('safe.zip');
    $('practice').addEventListener('click', practice);
  }
  DC.whose = { ask: ask, nameOf: nameOf, folderOf: folderOf, use: setUse, safe: safe };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
