(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var WHAT = {
    qwen: { name: 'Qwen3-VL 4B', words: 'You download it from its maker, the Qwen team, on Hugging Face. It is 3.0 GB and stays on this computer. It needs 6 GB of free memory, and works with any graphics card or none. Every file is checked against its fingerprint. If the download stops, what came is kept, and it goes on from there.',
      license: 'I have read the <a href="https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct/blob/main/LICENSE" target="_blank" rel="noopener noreferrer">Apache-2.0 license</a> (and llama.cpp\'s MIT license) and accept them.' },
    ocria: { name: 'OCRia-nano', words: 'You download it from LlamaIndex, its maker, and the part that runs it from Microsoft. It is about 143 MB, stays on this computer, and needs no graphics card. Every file is checked against its fingerprint. If the download stops, what came is kept, and it goes on from there.',
      license: 'I have read the <a href="https://huggingface.co/llamaindex/OCRia-nano/blob/main/LICENSE" target="_blank" rel="noopener noreferrer">OCRia-nano model license</a> (and ONNX Runtime\'s MIT license) and accept them.' }
  };
  var site = null, which = null, timer = null, offered = false;

  function fill(s) {
    site = s || site || {};

    var m = site.model || {}, added = m.added || [], qwen = m.installed && added.indexOf('qwen') < 0, ocria = m.ocria && added.indexOf('ocria') < 0;
    var off = m.mode === 'off' || !qwen;
    Array.prototype.forEach.call(document.querySelectorAll('.model-row'), function (row) {
      var key = row.getAttribute('data-model'), st = row.querySelector('.model-state'), get = row.querySelector('[data-install]');
      var here, mine, wait = false;
      if (key === 'none') { here = true; mine = off && !ocria; }
      else if (key === 'ocria') { here = !!m.ocria; mine = here && !!ocria; wait = here && !ocria; }
      else { here = !!m.installed && m.file === key; mine = here && !off; wait = here && !qwen; }
      st.textContent = mine ? 'In use' : key === 'none' ? 'Always there' : wait ? 'Close Double Check and start it again to use it' : here ? (site.edition === 'standalone' ? 'Installed, not in use' : 'Installed: restart to use') : 'Not installed';
      st.classList.toggle('wait', wait);
      row.classList.toggle('in-use', mine);
      row.classList.toggle('missing', !here);
      if (get) get.hidden = here || !offered;
    });
  }

  function progress() {
    clearTimeout(timer);
    DC.get('models/install').then(function (r) {
      offered = !!r.offered;
      var said = $('install-said'), go = $('install-go');
      if (r.running) {
        said.textContent = (r.lines || []).slice(-1)[0] || 'Downloading...';
        go.disabled = true; go.textContent = 'Installing...';
        timer = setTimeout(progress, 1500);
      } else if (r.ok === true) {
        said.textContent = 'Added and checked. Close Double Check and start it again to use it.';
        go.textContent = 'Installed'; go.disabled = true;
        DC.get('site').then(fill, function () {});
      } else if (r.ok === false) {
        said.textContent = (r.lines || []).slice(-1)[0] || 'The download stopped. Start it again: it goes on from where it stopped.';
        go.textContent = 'Start it again'; go.disabled = !$('install-accept').checked;
      }
      fill();
    }, function () {});
  }

  function open(w) {
    which = w;
    var W = WHAT[w], dlg = $('model-install');
    $('install-h').textContent = 'Install ' + W.name;
    $('install-what').textContent = W.words;
    $('install-license').innerHTML = W.license;
    $('install-accept').checked = false;
    $('install-go').disabled = true; $('install-go').textContent = 'Download and install';
    $('install-said').textContent = '';
    var fit = $('install-fit'); fit.hidden = true;
    if (w === 'qwen') DC.get('models/install?fit=1').then(function (r) { if (r.fit) { fit.textContent = r.fit; fit.hidden = false; } }, function () {});
    if (dlg.showModal) dlg.showModal(); else dlg.setAttribute('open', '');
  }

  function wire() {
    Array.prototype.forEach.call(document.querySelectorAll('[data-install]'), function (b) {
      b.addEventListener('click', function () { open(b.getAttribute('data-install')); });
    });
    var ok = $('install-accept'), go = $('install-go');
    if (!ok || !go) return;
    ok.addEventListener('change', function () { go.disabled = !ok.checked; });
    go.addEventListener('click', function () {
      if (!ok.checked || !which) return;
      go.disabled = true;
      $('install-said').textContent = 'Starting the download...';
      DC.post('models/install', { which: which, accept: true }).then(progress, function (err) {
        $('install-said').textContent = err.message; go.disabled = false;
      });
    });
  }

  function start() {
    wire();
    DC.get('site').then(function (s) {
      if (document.querySelector('.models')) fill(s);
      if (document.querySelector('[data-install]')) progress();
    }, function () {});
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
