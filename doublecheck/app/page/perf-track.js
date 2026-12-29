(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var SLOTS = ['#338ced', '#e76624', '#00a888'];
  var OTHER = '#8a8f99';
  var data = null, only = 'all', measure = 'spp', range = 30, colours = {}, pair = [null, null];

  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function svg(tag, attrs) { var e = document.createElementNS('http://www.w3.org/2000/svg', tag); for (var k in attrs) e.setAttribute(k, attrs[k]); return e; }
  function num(n) { return Math.round(n || 0).toLocaleString('en-US'); }
  function one(n) { return (n || 0).toFixed(1); }
  function pct(x) { return Math.round((x || 0) * 100) + '%'; }
  function iso(d) { return d.getFullYear() + '-' + ('0' + (d.getMonth() + 1)).slice(-2) + '-' + ('0' + d.getDate()).slice(-2); }
  function dayWords(s) { var d = new Date(s + 'T12:00:00'); return isNaN(d) ? s : d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' }); }
  function ago(s) {
    var d = new Date(s); if (isNaN(d)) return '';
    var h = (Date.now() - d) / 36e5;
    return h < 1 ? 'within the hour' : h < 24 ? Math.round(h) + ' h ago' : Math.round(h / 24) + ' d ago';
  }
  function short(m) { return m.replace(/-Instruct/i, '').replace(/[-_]?Q\d[A-Z0-9_]*$/i, '').replace(/^Qwen3VL-/i, 'Qwen3-VL '); }
  function nice(v) { var p = Math.pow(10, Math.floor(Math.log10(v))), f = v / p; return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p; }

  function blank() { return { reads: 0, pages: 0, secs: 0, id_misses: 0, ids_masked: 0, names_masked: 0, scan_pages: 0, pages_to_person: 0, mask_changes: 0 }; }
  function add(t, p) {
    t.reads += p.reads || 0; t.pages += p.pages || 0; t.secs += (p.seconds_per_page || 0) * (p.pages || 0);
    ['id_misses', 'ids_masked', 'names_masked', 'scan_pages', 'pages_to_person', 'mask_changes'].forEach(function (k) { t[k] += p[k] || 0; });
    return t;
  }

  var MEASURES = {
    reads: { label: 'Files read', of: function (t) { return t.reads; }, fmt: num },
    spp: { label: 'Seconds a page', of: function (t) { return t.pages ? t.secs / t.pages : 0; }, fmt: one, lower: true, avg: true },
    id_misses: { label: 'ID misses', of: function (t) { return t.id_misses; }, fmt: num, lower: true, bad: true },
    ids_masked: { label: 'IDs masked', of: function (t) { return t.ids_masked; }, fmt: num },
    names_masked: { label: 'Names masked', of: function (t) { return t.names_masked; }, fmt: num },
    to_person: { label: 'Handed to you', of: function (t) { return t.pages_to_person; }, fmt: num, lower: true },
    changes: { label: 'Your changes', of: function (t) { return t.mask_changes; }, fmt: num, lower: true }
  };
  var CHART = ['spp', 'reads', 'id_misses', 'to_person', 'changes'];
  function today() { var d = new Date(); d.setHours(12, 0, 0, 0); return d; }
  function window_(back) {
    if (!range) return back ? null : null;
    var end = today(); end.setDate(end.getDate() - range * back);
    var start = new Date(end); start.setDate(start.getDate() - range + 1);
    return [iso(start), iso(end)];
  }
  function inRange(p, w) { return !w || (p.day >= w[0] && p.day <= w[1]); }
  function modelOk(p) { return only === 'all' || p.model === only; }
  function points(back) {
    var w = window_(back);
    if (back && !w) return [];
    return (data.days || []).filter(function (p) { return modelOk(p) && inRange(p, w); });
  }
  function total(ps) { return ps.reduce(add, blank()); }
  function byDay(ps) {
    var days = {}, w = window_(0);
    ps.forEach(function (p) { add(days[p.day] || (days[p.day] = blank()), p); });
    if (w) {
      var out = [], d = new Date(w[0] + 'T12:00:00'), end = new Date(w[1] + 'T12:00:00');
      for (; d <= end; d.setDate(d.getDate() + 1)) out.push({ day: iso(d), t: days[iso(d)] || null });
      return out;
    }
    return Object.keys(days).sort().map(function (k) { return { day: k, t: days[k] }; });
  }

  function paint(models) { colours = {}; models.forEach(function (m, i) { colours[m.model] = i < SLOTS.length ? SLOTS[i] : OTHER; }); }

  function pills(box, items, pressed, onPick) {
    box.textContent = '';
    items.forEach(function (it) {
      var b = el('button', 'p-pill', it.label);
      b.type = 'button'; b.setAttribute('aria-pressed', String(it.key === pressed));
      if (it.colour) { var sw = el('span', 'p-sw'); sw.style.background = it.colour; b.insertBefore(sw, b.firstChild); }
      b.addEventListener('click', function () { onPick(it.key); });
      box.appendChild(b);
    });
  }
  function drawControls() {
    pills($('p-models-pick'), [{ key: 'all', label: 'All models' }].concat(data.models.map(function (m) { return { key: m.model, label: short(m.model), colour: colours[m.model] }; })),
      only, function (k) { only = k; draw(); });
    var rb = $('p-range');
    rb.textContent = '';
    [[7, '7 days'], [30, '30 days'], [0, 'All']].forEach(function (r) {
      var b = el('button', 'tool', r[1]); b.type = 'button'; b.setAttribute('aria-pressed', String(range === r[0]));
      b.addEventListener('click', function () { range = r[0]; draw(); });
      rb.appendChild(b);
    });
    var mb = $('p-measure');
    mb.textContent = '';
    CHART.forEach(function (k) {
      var b = el('button', 'tool', MEASURES[k].label); b.type = 'button'; b.setAttribute('aria-pressed', String(measure === k));
      b.addEventListener('click', function () { measure = k; drawChart(); drawControls(); });
      mb.appendChild(b);
    });
  }

  function spark(values, colour) {
    var W = 120, H = 28, vs = values.filter(function (v) { return v != null; });
    var s = svg('svg', { viewBox: '0 0 ' + W + ' ' + H, class: 'p-spark', 'aria-hidden': 'true', preserveAspectRatio: 'none' });
    if (vs.length < 2) return s;
    var max = Math.max.apply(null, vs), min = Math.min.apply(null, vs), span = max - min || 1, n = values.length;
    var d = '', pen = false;
    values.forEach(function (v, i) {
      if (v == null) { pen = false; return; }
      var x = n === 1 ? W / 2 : i * W / (n - 1), y = H - 3 - (v - min) / span * (H - 6);
      d += (pen ? 'L' : 'M') + x.toFixed(1) + ' ' + y.toFixed(1); pen = true;
    });
    var line = svg('path', { d: d, 'stroke-width': 1.5, fill: 'none', 'vector-effect': 'non-scaling-stroke' }); line.style.stroke = colour; s.appendChild(line);
    return s;
  }
  function change(k, now, before) {
    var M = MEASURES[k];
    if (!range) return 'All your readings';
    if (before == null) return 'Nothing in the ' + range + ' days before';
    if (now === before) return 'Same as the ' + range + ' days before';
    var up = now > before, better = M.lower ? !up : up;
    var size = before ? Math.round(Math.abs(now - before) / before * 100) + '% ' : '';
    var words = k === 'spp' ? (up ? 'slower' : 'faster') : (up ? 'more' : 'fewer');
    return (up ? '▲ ' : '▼ ') + size + words + ' than the ' + range + ' days before' + (M.lower || M.bad ? (better ? ' · better' : ' · worse') : '');
  }
  function drawTiles() {
    var now = total(points(0)), prevPts = points(1), prev = prevPts.length ? total(prevPts) : null, days = byDay(points(0));
    var box = $('p-tiles');
    box.textContent = '';
    ['reads', 'spp', 'id_misses', 'ids_masked', 'names_masked', 'to_person', 'changes'].forEach(function (k) {
      var M = MEASURES[k], v = M.of(now), bad = k === 'id_misses' && v > 0;
      var d = el('div', 'p-tile' + (k === 'id_misses' ? (bad ? ' bad' : ' good') : ''));
      d.appendChild(el('span', 'p-tile-k', M.label));
      d.appendChild(el('span', 'p-tile-v', M.fmt(v)));
      d.appendChild(spark(days.map(function (x) { return x.t ? M.of(x.t) : null; }), bad ? '#ff4d6d' : 'rgba(243, 243, 240, .55)'));
      d.appendChild(el('span', 'p-tile-s', !now.reads ? 'No readings in this range yet.' : k === 'id_misses' && !v ? 'None. The bar is zero.' : change(k, v, prev ? M.of(prev) : null)));
      box.appendChild(d);
    });
  }

  function drawChart() {
    var host = $('p-chart'), M = MEASURES[measure], w = window_(0), keys = {}, lines = {};
    host.textContent = '';
    $('p-chart-h').textContent = M.label + (M.lower ? ', lower is better' : '') + ', by day';
    var ps = points(0);
    ps.forEach(function (p) { (lines[p.model] = lines[p.model] || {})[p.day] = add(blank(), p); keys[p.day] = 1; });
    var days = w ? byDay(ps).map(function (x) { return x.day; }) : Object.keys(keys).sort();
    var series = Object.keys(lines).map(function (m) {
      return { model: m, pts: days.map(function (dd, i) { return lines[m][dd] ? { i: i, v: M.of(lines[m][dd]) } : null; }).filter(Boolean) };
    }).filter(function (l) { return l.pts.length; });
    if (!series.length) { host.appendChild(el('p', 'p-empty', 'Nothing in this range yet. Each reading adds a point here.')); $('p-legend').textContent = ''; return; }
    var W = host.clientWidth || 720, H = 230, L = 44, R = 150, T = 12, B = 28, max = 0;
    series.forEach(function (l) { l.pts.forEach(function (p) { max = Math.max(max, p.v); }); });
    max = nice(max <= 0 ? 1 : max * 1.1);
    var x = function (i) { return L + (days.length === 1 ? (W - L - R) / 2 : i * (W - L - R) / (days.length - 1)); };
    var y = function (v) { return T + (H - T - B) * (1 - v / max); };
    var g = svg('svg', { viewBox: '0 0 ' + W + ' ' + H, width: W, height: H, role: 'img', 'aria-label': M.label + ' by day, one line a model. The table below has the numbers.' });
    for (var k = 0; k <= 4; k++) {
      var v = max * k / 4, yy = y(v);
      g.appendChild(svg('line', { x1: L, x2: W - R, y1: yy, y2: yy, class: 'p-grid' }));
      var t = svg('text', { x: L - 8, y: yy + 4, class: 'p-axis', 'text-anchor': 'end' }); t.textContent = v % 1 ? (M.avg ? v.toFixed(1) : '') : String(v); g.appendChild(t);
    }
    var step = Math.max(1, Math.ceil(days.length / 7));
    days.forEach(function (dd, i) {
      if (i % step && i !== days.length - 1) return;
      var t2 = svg('text', { x: x(i), y: H - 8, class: 'p-axis', 'text-anchor': 'middle' }); t2.textContent = dayWords(dd); g.appendChild(t2);
    });
    var ends = [];
    series.forEach(function (l) {
      var c = colours[l.model] || OTHER, d = '', prevI = -2;
      l.pts.forEach(function (p) { d += (p.i === prevI + 1 ? 'L' : 'M') + x(p.i).toFixed(1) + ' ' + y(p.v).toFixed(1); prevI = p.i; });
      g.appendChild(svg('path', { d: d, class: 'p-line', stroke: c }));
      l.pts.forEach(function (p) { g.appendChild(svg('circle', { cx: x(p.i), cy: y(p.v), r: 4, fill: c, class: 'p-dot' })); });
      var last = l.pts[l.pts.length - 1];
      ends.push({ y: y(last.v), x: x(last.i), text: short(l.model) });
    });
    ends.sort(function (a, b) { return a.y - b.y; });
    for (var e = 1; e < ends.length; e++) if (ends[e].y - ends[e - 1].y < 16) ends[e].y = ends[e - 1].y + 16;
    ends.forEach(function (e2) { var t3 = svg('text', { x: e2.x + 10, y: e2.y + 4, class: 'p-end' }); t3.textContent = e2.text; g.appendChild(t3); });
    var cross = svg('line', { y1: T, y2: H - B, class: 'p-cross', visibility: 'hidden' });
    g.appendChild(cross);
    var hit = svg('rect', { x: L, y: T, width: W - L - R, height: H - T - B, fill: 'transparent' });
    g.appendChild(hit);
    var tip = el('div', 'p-tip'); tip.hidden = true;
    host.appendChild(g); host.appendChild(tip);
    hit.addEventListener('pointermove', function (ev) {
      var r = g.getBoundingClientRect(), px = (ev.clientX - r.left) * W / r.width;
      var i = days.length === 1 ? 0 : Math.max(0, Math.min(days.length - 1, Math.round((px - L) / ((W - L - R) / (days.length - 1)))));
      cross.setAttribute('x1', x(i)); cross.setAttribute('x2', x(i)); cross.setAttribute('visibility', 'visible');
      tip.textContent = '';
      tip.appendChild(el('b', null, dayWords(days[i])));
      series.forEach(function (l) {
        var p = l.pts.filter(function (q) { return q.i === i; })[0];
        var row = el('span', 'p-tip-row'), sw = el('i'); sw.style.background = colours[l.model] || OTHER;
        row.appendChild(sw); row.appendChild(document.createTextNode(short(l.model) + ': ' + (p ? M.fmt(p.v) : 'no reading')));
        tip.appendChild(row);
      });
      tip.hidden = false;
      tip.style.left = Math.min(r.width - 220, Math.max(0, x(i) * r.width / W + 14)) + 'px'; tip.style.top = '8px';
    });
    hit.addEventListener('pointerleave', function () { cross.setAttribute('visibility', 'hidden'); tip.hidden = true; });
    var leg = $('p-legend');
    leg.textContent = '';
    if (series.length > 1) series.forEach(function (l) { var it = el('span', 'p-leg'), sw = el('i'); sw.style.background = colours[l.model] || OTHER; it.appendChild(sw); it.appendChild(document.createTextNode(short(l.model))); leg.appendChild(it); });
  }

  var RATES = [
    ['Seconds a page', function (t) { return t.pages ? t.secs / t.pages : 0; }, one, true],
    ['ID misses per 100 pages', function (t) { return t.pages ? t.id_misses / t.pages * 100 : 0; }, one, true],
    ['Scanned pages handed to you', function (t) { return t.scan_pages ? t.pages_to_person / t.scan_pages : 0; }, pct, true],
    ['Your changes per 100 pages', function (t) { return t.pages ? t.mask_changes / t.pages * 100 : 0; }, one, true],
    ['Names masked a page', function (t) { return t.pages ? t.names_masked / t.pages : 0; }, one, false]
  ];
  function modelTotal(m) { var w = window_(0); return total((data.days || []).filter(function (p) { return p.model === m && inRange(p, w); })); }
  function drawVersus() {
    var box = $('p-versus'), ms = data.models.map(function (m) { return m.model; });
    box.textContent = '';
    if (ms.length < 2) { box.appendChild(el('p', 'p-empty', 'Read with a second model (or with none) and the two are compared here, side by side.')); return; }
    if (ms.indexOf(pair[0]) < 0) pair[0] = ms[0];
    if (ms.indexOf(pair[1]) < 0 || pair[1] === pair[0]) pair[1] = ms.filter(function (m) { return m !== pair[0]; })[0];
    var head = el('div', 'p-vs-head');
    [0, 1].forEach(function (side) {
      var lab = el('label', 'p-vs-pick'), sw = el('span', 'p-sw'); sw.style.background = colours[pair[side]];
      var sel = el('select'); sel.setAttribute('aria-label', side ? 'Second model' : 'First model');
      ms.forEach(function (m) { var o = el('option', null, short(m)); o.value = m; o.selected = m === pair[side]; sel.appendChild(o); });
      sel.addEventListener('change', function () { pair[side] = sel.value; if (pair[0] === pair[1]) pair[1 - side] = ms.filter(function (m) { return m !== sel.value; })[0]; drawVersus(); });
      lab.appendChild(sw); lab.appendChild(sel); head.appendChild(lab);
      if (!side) head.appendChild(el('span', 'p-vs-word', 'against'));
    });
    box.appendChild(head);
    var a = modelTotal(pair[0]), b = modelTotal(pair[1]);
    var list = el('div', 'p-vs-rows');
    RATES.forEach(function (r) {
      var va = r[1](a), vb = r[1](b), top = Math.max(va, vb) || 1;
      var row = el('div', 'p-vs-row');
      row.appendChild(el('span', 'p-vs-k', r[0]));
      [[va, pair[0]], [vb, pair[1]]].forEach(function (x, i) {
        var other = i ? va : vb, best = x[0] !== other && (r[3] ? x[0] < other : x[0] > other) && (a.pages && b.pages);
        var bar = el('span', 'p-vs-bar'), fill = el('span', 'p-vs-fill');
        fill.style.width = Math.max(2, x[0] / top * 100) + '%'; fill.style.background = colours[x[1]];
        bar.appendChild(fill);
        var cell = el('span', 'p-vs-cell'); cell.appendChild(bar);
        var val = el('span', 'p-vs-v', r[2](x[0])); if (best) val.appendChild(el('span', 'p-vs-best', 'better')); cell.appendChild(val);
        row.appendChild(cell);
      });
      list.appendChild(row);
    });
    box.appendChild(list);
    if (!a.pages || !b.pages) box.appendChild(el('p', 'p-empty', 'One of these has no reading in this range yet.'));
  }

  function drawTable() {
    var body = $('p-rows');
    body.textContent = '';
    var ms = data.models.filter(function (m) { return only === 'all' || m.model === only; });
    var shown = ms.map(function (m) { return { m: m, t: modelTotal(m.model) }; }).filter(function (x) { return x.t.reads; });
    if (!shown.length) { var tr0 = el('tr'), td0 = el('td', 'p-empty', 'No readings in this range yet. Drop a document on the Home screen and its numbers show here.'); td0.colSpan = 10; tr0.appendChild(td0); body.appendChild(tr0); return; }
    shown.forEach(function (x) {
      var m = x.m, t = x.t, tr = el('tr'), name = el('th', 'p-model'); name.scope = 'row';
      var sw = el('span', 'p-sw'); sw.style.background = colours[m.model] || OTHER; name.appendChild(sw); name.appendChild(document.createTextNode(short(m.model)));
      name.title = m.model;
      tr.appendChild(name);
      [num(t.reads), num(t.pages), one(t.pages ? t.secs / t.pages : 0), num(t.ids_masked), num(t.names_masked),
        t.scan_pages ? pct(t.pages_to_person / t.scan_pages) : '–', one(t.pages ? t.mask_changes / t.pages * 100 : 0)].forEach(function (v) { tr.appendChild(el('td', 'p-n', v)); });
      tr.appendChild(el('td', 'p-n' + (t.id_misses ? ' bad' : ''), num(t.id_misses)));
      tr.appendChild(el('td', 'p-when', ago(m.last_used)));
      body.appendChild(tr);
    });
  }

  function draw() { drawControls(); drawTiles(); drawChart(); drawVersus(); drawTable(); }
  function load() {
    if (!$('p-tiles')) return;
    DC.get('performance').then(function (d) {
      data = d || {}; data.models = data.models || []; data.days = data.days || [];
      paint(data.models);
      if (only !== 'all' && !data.models.some(function (m) { return m.model === only; })) only = 'all';
      draw();
    }, function (err) {
      $('p-tiles').textContent = '';
      $('p-tiles').appendChild(el('p', 'p-empty', 'The numbers could not be read: ' + err.message));
    });
  }
  var redraw;
  window.addEventListener('resize', function () { clearTimeout(redraw); redraw = setTimeout(function () { if (data) drawChart(); }, 120); });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', load); else load();
  setInterval(function () { if (!document.hidden && !document.querySelector('.p-vs-pick select:focus')) load(); }, 15000);
})();
