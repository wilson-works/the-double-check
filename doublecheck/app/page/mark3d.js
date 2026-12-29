(function () {
  'use strict';
  var NS = 'http://www.w3.org/2000/svg';
  var BOX_LAYERS = 16, TICK_LAYERS = 6;
  var ONE = 'M5 17l5 5 9-11', TWO = 'M15 22l1 0 11-12';

  function layer(kind, withTicks) {
    var svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('viewBox', '0 0 32 32');
    svg.setAttribute('class', kind);
    svg.setAttribute('focusable', 'false');
    if (!withTicks) {
      var r = document.createElementNS(NS, 'rect');
      r.setAttribute('width', '32'); r.setAttribute('height', '32'); r.setAttribute('rx', '7');
      svg.appendChild(r);
    } else {
      [['one', ONE], ['two', TWO]].forEach(function (p) {
        var path = document.createElementNS(NS, 'path');
        path.setAttribute('d', p[1]); path.setAttribute('class', p[0]);
        svg.appendChild(path);
      });
    }
    return svg;
  }

  function build(host) {
    var wrap = document.createElement('div'); wrap.className = 'm3d-wrap';
    var floor = document.createElement('div'); floor.className = 'm3d-floor';
    var ring = document.createElement('div'); ring.className = 'm3d-ring';
    var m = document.createElement('div'); m.className = 'm3d';
    var layers = [];
    for (var i = 0; i < BOX_LAYERS; i++) layers.push(layer(i === BOX_LAYERS - 1 ? 'l-face l-box' : 'l-side l-box', false));
    for (var j = 0; j < TICK_LAYERS; j++) layers.push(layer(j === TICK_LAYERS - 1 ? 'l-top' : 'l-tick', true));
    layers.forEach(function (l) { m.appendChild(l); });
    wrap.appendChild(floor); wrap.appendChild(m); wrap.appendChild(ring);
    host.appendChild(wrap);
    return { wrap: wrap, m: m, ring: ring, layers: layers };
  }

  function place(mk) {
    var w = mk.m.offsetWidth || 160, step = w * 0.011;
    mk.layers.forEach(function (l, i) {
      var z = (i - (BOX_LAYERS + TICK_LAYERS) / 2) * step;
      l.style.transform = 'translateZ(' + z.toFixed(2) + 'px)';
    });
  }

  function start() {
    var hosts = [];
    var main = document.getElementById('m3d');
    if (main) hosts.push(main);
    Array.prototype.forEach.call(document.querySelectorAll('.m3d-host'), function (h) { if (h !== main) hosts.push(h); });
    hosts.forEach(animate);
  }

  function animate(host) {
    var flat = document.getElementById('mk');
    var mk = build(host);
    place(mk);
    window.addEventListener('resize', function () { place(mk); });

    var tint = '';

    var angle = 0, vel = 0, settleTo = null, dragging = false, lastX = 0, lastT = 0;
    function throwSpin(degPerSec) { vel += degPerSec; settleTo = null; }
    function pulse(turn) {
      mk.ring.classList.remove('go'); void mk.ring.offsetWidth; mk.ring.classList.add('go');
      if (turn) throwSpin(vel >= 0 ? 900 : -900);
    }
    function readTint() {
      var c = flat ? flat.getAttribute('class') || '' : '';
      var t = (c.match(/\bt-(none|pass|yellow|red|inbox)\b/) || [0, 'pass'])[1];
      if (t !== tint) {
        var tint0 = tint;
        document.body.classList.remove('tint-' + tint);
        tint = t;
        document.body.classList.add('tint-' + tint);
        pulse(t !== 'none' && t !== 'inbox' && tint0 !== '');
      }
    }
        if (flat && window.MutationObserver) new MutationObserver(readTint).observe(flat, { attributes: true, attributeFilter: ['class'] });
    readTint();

    var still = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches || host.classList.contains('still');
    if (still) { mk.m.style.transform = 'rotateX(12deg) rotateY(-22deg)'; return; }

    var px = 0, py = 0, tx = 0, ty = 0, lift = 0, liftTo = 0;
    document.addEventListener('pointermove', function (e) {
      tx = (e.clientX / window.innerWidth - 0.5) * 2;
      ty = (e.clientY / window.innerHeight - 0.5) * 2;
      if (!dragging) return;
      var now = performance.now(), dt = Math.max(1, now - lastT) / 1000, d = (e.clientX - lastX) * 0.6;
      angle += d;
      vel = vel * 0.5 + (d / dt) * 0.5;
      lastX = e.clientX; lastT = now;
    });
    mk.wrap.addEventListener('pointerdown', function (e) {
      dragging = true; settleTo = null; vel = 0; lastX = e.clientX; lastT = performance.now();
      mk.wrap.style.cursor = 'grabbing';
      if (mk.wrap.setPointerCapture) mk.wrap.setPointerCapture(e.pointerId);
    });
    function release() {
      if (!dragging) return;
      dragging = false; mk.wrap.style.cursor = '';
      if (performance.now() - lastT > 80) vel = 0;
      vel = Math.max(-2400, Math.min(2400, vel));
    }
    document.addEventListener('pointerup', release);
    document.addEventListener('pointercancel', release);
    ['dragenter', 'dragover'].forEach(function (t) { document.addEventListener(t, function () { liftTo = 1; }); });
    ['dragleave', 'drop'].forEach(function (t) {
      document.addEventListener(t, function (e) {
        if (t === 'drop' || !e.relatedTarget) liftTo = 0;
        if (t === 'drop') pulse(true);
      });
    });

    var t0 = performance.now(), prev = t0;
    function frame(now) {
      var t = (now - t0) / 1000, dt = Math.min(0.05, (now - prev) / 1000);
      prev = now;
      px += (tx - px) * 0.06; py += (ty - py) * 0.06; lift += (liftTo - lift) * 0.12;
      if (!dragging) {
        if (settleTo === null) {
          angle += vel * dt;
          vel *= Math.exp(-1.4 * dt);
          if (Math.abs(vel) < 90) settleTo = Math.round((angle + vel * 0.35) / 360) * 360;
        } else {
          vel += (70 * (settleTo - angle) - 12 * vel) * dt;
          angle += vel * dt;
          if (Math.abs(settleTo - angle) < 0.05 && Math.abs(vel) < 0.5) { angle = 0; vel = 0; settleTo = 0; }
        }
      }
      var calm = Math.max(0, 1 - Math.abs(vel) / 600);
      var ry = angle + calm * (-18 + 16 * Math.sin(t * 0.5) + px * 16) + lift * 20;
      var rx = 14 + calm * (5 * Math.sin(t * 0.37) - py * 10) - lift * 8;
      var bob = Math.sin(t * 1.1) * 4 - lift * 18;
      mk.m.style.transform = 'translateY(' + bob.toFixed(2) + 'px) translateZ(' + (lift * 60).toFixed(1) + 'px) rotateX(' +
        rx.toFixed(2) + 'deg) rotateY(' + ry.toFixed(2) + 'deg)';
      requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
