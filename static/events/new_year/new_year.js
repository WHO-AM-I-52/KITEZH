/* ───────────────────────────────────────────────────────────────
   Инвент «Новый год» — static/events/new_year/new_year.js
   Без внешних библиотек. Подключается, пока инвент включён.
   - вход (#login-overlay): падающий снег;
   - остальные страницы: сугробы у левого и правого нижнего края
     (разгребаются курсором), ёлка у блока «Онлайн»;
   - буквы K.I.T.E.Z.H оформлены ёлочными шарами.
   ─────────────────────────────────────────────────────────────── */
(function () {
  'use strict';
  if (window.__nyLoaded) return;
  window.__nyLoaded = true;

  var reduceMotion = !!(window.matchMedia &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  var isLogin = !!document.getElementById('login-overlay');

  function onReady(fn) {
    if (document.readyState !== 'loading') fn();
    else document.addEventListener('DOMContentLoaded', fn);
  }

  /* ───── Шары на буквах ───── */
  var LOGO_RE = /K\.I\.T\.E\.Z\.H|KITEZH/;

  function findLogoText(root) {
    var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null);
    var node;
    while ((node = walker.nextNode())) {
      if (LOGO_RE.test(node.nodeValue)) return node;
    }
    return null;
  }

  function ballify(root, sizeClass) {
    if (!root || root.getAttribute('data-ny-balls')) return;
    var node = findLogoText(root);
    if (!node) return;
    var raw = node.nodeValue;
    var m = raw.match(LOGO_RE);
    var wrap = document.createElement('span');
    wrap.className = 'ny-letters ' + sizeClass;
    wrap.setAttribute('aria-label', m[0]);
    var n = 0;
    m[0].split('').forEach(function (ch) {
      var el = document.createElement('span');
      if (ch === '.') {
        el.className = 'ny-dot';
      } else {
        el.className = 'ny-ball ny-c' + (n % 6);
        el.style.animationDelay = (-n * 0.5) + 's';
        el.textContent = ch;
        n++;
      }
      wrap.appendChild(el);
    });
    var frag = document.createDocumentFragment();
    frag.appendChild(document.createTextNode(raw.slice(0, m.index)));
    frag.appendChild(wrap);
    frag.appendChild(document.createTextNode(raw.slice(m.index + m[0].length)));
    node.parentNode.replaceChild(frag, node);
    root.setAttribute('data-ny-balls', '1');
  }

  /* ───── Падающий снег (страница входа) ───── */
  function startFalling(host) {
    var canvas = document.createElement('canvas');
    canvas.className = 'ny-fall';
    host.appendChild(canvas);
    var ctx = canvas.getContext('2d');
    var dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    var W = 0, H = 0, flakes = [], raf = 0, last = 0;

    function rnd(a, b) { return a + Math.random() * (b - a); }
    function flake(spawnTop) {
      var r = rnd(1, 3.4);
      return {
        x: rnd(0, W), y: spawnTop ? rnd(-20, -2) : rnd(0, H), r: r,
        vy: 22 + r * 14, amp: rnd(8, 26), ph: rnd(0, 6.28), fq: rnd(0.4, 1.1),
        a: 0.45 + 0.45 * (r / 3.4)
      };
    }
    function resize() {
      W = window.innerWidth; H = window.innerHeight;
      canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
      canvas.style.width = W + 'px'; canvas.style.height = H + 'px';
      var count = W < 700 ? 45 : 95;
      flakes = [];
      for (var i = 0; i < count; i++) flakes.push(flake(false));
    }
    function tick(ts) {
      var dt = Math.min((ts - last) / 1000 || 0, 0.05);
      last = ts;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, W, H);
      for (var i = 0; i < flakes.length; i++) {
        var f = flakes[i];
        f.y += f.vy * dt;
        f.ph += f.fq * dt;
        var x = f.x + Math.sin(f.ph) * f.amp;
        if (f.y > H + 6) { flakes[i] = flake(true); continue; }
        ctx.globalAlpha = f.a;
        ctx.fillStyle = '#fff';
        ctx.beginPath();
        ctx.arc(x, f.y, f.r, 0, 6.2832);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
      raf = requestAnimationFrame(tick);
    }
    function start() { if (!raf) { last = performance.now(); raf = requestAnimationFrame(tick); } }
    function stop() { if (raf) { cancelAnimationFrame(raf); raf = 0; } }

    resize();
    window.addEventListener('resize', resize);
    document.addEventListener('visibilitychange', function () {
      if (document.hidden) stop(); else start();
    });
    start();
  }

  /* ───── Сугробы (остальные страницы) ───── */
  var drifts = [];
  var pointer = { x: -1e4, y: -1e4, moved: false };
  var pointerBound = false;

  function makeDrift(cfg) {
    var STEP = 4, RADIUS = 24;
    var canvas = document.createElement('canvas');
    canvas.className = 'ny-drift ny-drift-' + cfg.side;
    document.body.appendChild(canvas);
    var ctx = canvas.getContext('2d');
    var dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    var W = 0, H = cfg.height, base = [], cur = [], rect = null, dirty = true, grow = false;
    var p1 = Math.random() * 6.28, p2 = Math.random() * 6.28, p3 = Math.random() * 6.28;

    function smooth(t) { t = Math.max(0, Math.min(1, t)); return t * t * (3 - 2 * t); }

    function layout() {
      var w = cfg.width();
      if (w < 20) { canvas.style.display = 'none'; return; }
      canvas.style.display = '';
      W = w;
      canvas.style.width = W + 'px'; canvas.style.height = H + 'px';
      canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
      var cols = Math.ceil(W / STEP) + 1;
      base = []; cur = [];
      for (var i = 0; i < cols; i++) {
        var x = i * STEP;
        var prof = 0.55 + 0.22 * Math.sin(x * 0.045 + p1) +
                   0.14 * Math.sin(x * 0.13 + p2) + 0.07 * Math.sin(x * 0.37 + p3);
        var edge = cfg.side === 'right' ? smooth(x / (W * 0.55)) : 1;
        var hgt = (cfg.minH + (H - cfg.minH - 4) * prof) * edge;
        base.push(Math.max(0, hgt)); cur.push(Math.max(0, hgt));
      }
      rect = canvas.getBoundingClientRect();
      dirty = true;
    }

    function draw() {
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, W, H);
      var g = ctx.createLinearGradient(0, 0, 0, H);
      g.addColorStop(0, '#ffffff'); g.addColorStop(1, '#cfdcee');
      ctx.fillStyle = g;
      ctx.beginPath();
      ctx.moveTo(0, H);
      for (var i = 0; i < cur.length; i++) ctx.lineTo(i * STEP, H - cur[i]);
      ctx.lineTo(W, H);
      ctx.closePath();
      ctx.fill();
      dirty = false;
    }

    function erode() {
      if (!rect) return false;
      var x = pointer.x - rect.left, y = pointer.y - rect.top;
      if (x < -RADIUS || x > W + RADIUS || y < -RADIUS || y > H + 4) return false;
      var changed = false;
      for (var i = 0; i < cur.length; i++) {
        var d = Math.abs(i * STEP - x) / RADIUS;
        if (d >= 1 || cur[i] <= 0) continue;
        if (y < H - cur[i] - 8) continue;
        cur[i] = Math.max(0, cur[i] - (1 - d) * 7);
        changed = true;
      }
      if (changed) { dirty = true; grow = true; }
      return changed;
    }

    function regrow() {
      var any = false;
      for (var i = 0; i < cur.length; i++) {
        if (cur[i] < base[i]) { cur[i] = Math.min(base[i], cur[i] + 0.04); any = true; }
      }
      if (any) dirty = true;
      grow = any;
    }

    var api = {
      layout: layout,
      step: function (pointerMoved) {
        if (pointerMoved) erode();
        else if (grow) regrow();
        if (dirty) draw();
        return grow;
      },
      redraw: function () { if (dirty) draw(); }
    };
    drifts.push(api);
    layout();
    return api;
  }

  var loopRaf = 0;
  function loop() {
    var moved = pointer.moved; pointer.moved = false;
    var busy = false;
    for (var i = 0; i < drifts.length; i++) {
      if (drifts[i].step(moved)) busy = true;
    }
    loopRaf = (busy || pointer.moved) ? requestAnimationFrame(loop) : 0;
  }
  function wake() { if (!loopRaf) loopRaf = requestAnimationFrame(loop); }

  function bindPointer() {
    if (pointerBound) return;
    pointerBound = true;
    document.addEventListener('mousemove', function (e) {
      pointer.x = e.clientX; pointer.y = e.clientY; pointer.moved = true; wake();
    }, { passive: true });
    window.addEventListener('resize', function () {
      drifts.forEach(function (d) { d.layout(); d.redraw(); });
    });
  }

  var TREE_SVG =
    '<svg viewBox="0 0 40 54" width="36" height="48" aria-hidden="true">' +
    '<polygon points="20,5 9,23 31,23" fill="#2e7d32"/>' +
    '<polygon points="20,13 6,35 34,35" fill="#388e3c"/>' +
    '<polygon points="20,23 3,47 37,47" fill="#43a047"/>' +
    '<rect x="17" y="47" width="6" height="7" fill="#6d4c41"/>' +
    '<polygon points="20,0 21.8,3.6 25.6,4 22.8,6.6 23.6,10.4 20,8.4 16.4,10.4 17.2,6.6 14.4,4 18.2,3.6" fill="#ffd54f"/>' +
    '<circle class="ny-l" cx="17" cy="19" r="1.6" fill="#ff5252"/>' +
    '<circle class="ny-l" cx="23" cy="27" r="1.6" fill="#ffeb3b"/>' +
    '<circle class="ny-l" cx="14" cy="32" r="1.6" fill="#40c4ff"/>' +
    '<circle class="ny-l" cx="26" cy="38" r="1.6" fill="#ff5252"/>' +
    '<circle class="ny-l" cx="12" cy="43" r="1.6" fill="#ffeb3b"/>' +
    '<circle class="ny-l" cx="20" cy="40" r="1.6" fill="#40c4ff"/>' +
    '</svg>';

  function setupPage() {
    var sidebar = document.querySelector('.sidebar');
    if (sidebar) {
      makeDrift({
        side: 'left', height: 64, minH: 22,
        width: function () { return sidebar.offsetWidth; }
      });
      if (window.ResizeObserver) {
        new ResizeObserver(function () {
          drifts.forEach(function (d) { d.layout(); d.redraw(); });
        }).observe(sidebar);
      }
      var tree = document.createElement('div');
      tree.className = 'ny-tree';
      tree.innerHTML = TREE_SVG;
      document.body.appendChild(tree);
    }
    makeDrift({
      side: 'right', height: 44, minH: 10,
      width: function () { return 260; }
    });
    bindPointer();
    ballify(document.querySelector('.topbar-brand'), 'ny-sm');
  }

  onReady(function () {
    if (isLogin) {
      ballify(document.querySelector('.login-card h2'), 'ny-lg');
      if (!reduceMotion) startFalling(document.getElementById('login-overlay'));
    } else {
      setupPage();
    }
  });
})();
