/* ───────────────────────────────────────────────────────────────
   Инвент «Новый год» — static/events/new_year/new_year.js (v2)
   Без внешних библиотек. Подключается, пока инвент включён.
   - вход (#login-overlay): падающий снег, шары на заголовке;
   - остальные страницы: падающие снежинки, сугроб вдоль низа окна
     (прирастает там, где упала снежинка; разгребается курсором),
     ёлка у блока «Онлайн», шары на K.I.T.E.Z.H;
   - через 1 минуту без действий страница «замерзает»: иней
     растапливается движением мыши («тёплой рукой») или кликом.
   Состояние сугроба хранится в localStorage от входа до выхода
   (страница входа его очищает).
   ─────────────────────────────────────────────────────────────── */
(function () {
  'use strict';
  if (window.__nyLoaded) return;
  window.__nyLoaded = true;

  var STORE = 'ny_snow_v1', STEP = 4, DH = 72, IDLE_MS = 60000;
  var reduceMotion = !!(window.matchMedia &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  var isLogin = !!document.getElementById('login-overlay');
  var ls = null;
  try { ls = window.localStorage; } catch (e) { ls = null; }

  function rnd(a, b) { return a + Math.random() * (b - a); }
  function clamp(v, a, b) { return v < a ? a : (v > b ? b : v); }
  function smooth(t) { t = clamp(t, 0, 1); return t * t * (3 - 2 * t); }
  function onReady(fn) {
    if (document.readyState !== 'loading') fn();
    else document.addEventListener('DOMContentLoaded', fn);
  }
  function mk(tag, cls) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    return e;
  }

  /* ───── Глянцевые шары на буквах ───── */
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
    var wrap = mk('span', 'ny-letters ' + sizeClass);
    wrap.setAttribute('aria-label', m[0]);
    var n = 0;
    m[0].split('').forEach(function (ch) {
      if (ch === '.') { wrap.appendChild(mk('span', 'ny-dot')); return; }
      var b = mk('span', 'ny-ball ny-c' + (n % 6));
      b.style.animationDelay = (-n * 0.5) + 's';
      var inner = mk('span', 'ny-in');
      var sh = mk('span', 'ny-sh');
      sh.style.animationDelay = (-n * 0.9) + 's';
      var tx = mk('span', 'ny-tx');
      tx.textContent = ch;
      inner.appendChild(sh);
      inner.appendChild(tx);
      b.appendChild(inner);
      for (var k = 0; k < 2; k++) {
        var sp = mk('span', 'ny-sp ny-sp' + k);
        sp.style.animationDelay = (-(n * 1.7 + k * 3.1)) + 's';
        b.appendChild(sp);
      }
      wrap.appendChild(b);
      n++;
    });
    var frag = document.createDocumentFragment();
    frag.appendChild(document.createTextNode(raw.slice(0, m.index)));
    frag.appendChild(wrap);
    frag.appendChild(document.createTextNode(raw.slice(m.index + m[0].length)));
    node.parentNode.replaceChild(frag, node);
    root.setAttribute('data-ny-balls', '1');
  }

  /* ───── Падающий снег на странице входа ───── */
  function startLoginSnow(host) {
    var canvas = mk('canvas', 'ny-fall');
    host.appendChild(canvas);
    var ctx = canvas.getContext('2d');
    var dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    var W = 0, H = 0, flakes = [], raf = 0, last = 0;

    function flake(top) {
      var r = rnd(1, 3.4);
      return {
        x: rnd(0, W), y: top ? rnd(-20, -2) : rnd(0, H), r: r,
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
        if (f.y > H + 6) { flakes[i] = flake(true); continue; }
        ctx.globalAlpha = f.a;
        ctx.fillStyle = '#fff';
        ctx.beginPath();
        ctx.arc(f.x + Math.sin(f.ph) * f.amp, f.y, f.r, 0, 6.2832);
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

  /* ───── Ёлка ───── */
  var TREE_SVG =
    '<svg viewBox="0 0 80 112" width="78" height="109" aria-hidden="true">' +
    '<defs>' +
    '<linearGradient id="nyg1" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#3fae5a"/><stop offset="1" stop-color="#1e6b34"/></linearGradient>' +
    '<radialGradient id="nyg2"><stop offset="0" stop-color="#fff6b0" stop-opacity=".95"/><stop offset="1" stop-color="#ffe066" stop-opacity="0"/></radialGradient>' +
    '</defs>' +
    '<circle cx="40" cy="8" r="12" fill="url(#nyg2)"/>' +
    '<polygon points="40,4 32,26 48,26" fill="url(#nyg1)"/>' +
    '<polygon points="40,18 27,48 53,48" fill="url(#nyg1)"/>' +
    '<polygon points="40,34 21,70 59,70" fill="url(#nyg1)"/>' +
    '<polygon points="40,52 13,96 67,96" fill="url(#nyg1)"/>' +
    '<path d="M32,26 Q40,30 48,26 L45,22 Q40,25 35,22Z" fill="#fff"/>' +
    '<path d="M27,48 Q40,54 53,48 L49,43 Q40,48 31,43Z" fill="#fff"/>' +
    '<path d="M21,70 Q40,78 59,70 L54,64 Q40,71 26,64Z" fill="#fff"/>' +
    '<path d="M13,96 Q40,106 67,96 L61,89 Q40,98 19,89Z" fill="#fff"/>' +
    '<path d="M33,24 Q40,32 47,22 M29,46 Q40,58 51,44 M23,67 Q40,82 57,66 M16,92 Q40,110 64,91" fill="none" stroke="#ffd54f" stroke-width="1.6" stroke-dasharray="3 2"/>' +
    '<rect x="35" y="96" width="10" height="12" fill="#6d4c41"/>' +
    '<polygon points="40,0 42.4,5.2 48,5.8 43.8,9.6 45,15 40,12.2 35,15 36.2,9.6 32,5.8 37.6,5.2" fill="#ffd54f" stroke="#f9a825" stroke-width=".6"/>' +
    '<circle cx="36" cy="30" r="2.6" fill="#e53935"/><circle cx="44" cy="42" r="2.6" fill="#1e88e5"/>' +
    '<circle cx="32" cy="55" r="3" fill="#fbc02d"/><circle cx="48" cy="60" r="3" fill="#e53935"/>' +
    '<circle cx="27" cy="80" r="3.2" fill="#8e24aa"/><circle cx="52" cy="84" r="3.2" fill="#1e88e5"/>' +
    '<circle cx="40" cy="76" r="3" fill="#fb8c00"/><circle cx="22" cy="93" r="3" fill="#43a047"/><circle cx="58" cy="94" r="3" fill="#e53935"/>' +
    '<circle class="ny-l" cx="40" cy="22" r="1.8" fill="#fff59d"/><circle class="ny-l" cx="34" cy="43" r="1.8" fill="#ff8a80"/>' +
    '<circle class="ny-l" cx="46" cy="50" r="1.8" fill="#80d8ff"/><circle class="ny-l" cx="38" cy="64" r="1.8" fill="#fff59d"/>' +
    '<circle class="ny-l" cx="30" cy="68" r="1.8" fill="#ff8a80"/><circle class="ny-l" cx="50" cy="72" r="1.8" fill="#80d8ff"/>' +
    '<circle class="ny-l" cx="33" cy="88" r="1.8" fill="#fff59d"/><circle class="ny-l" cx="46" cy="90" r="1.8" fill="#ff8a80"/>' +
    '<circle class="ny-l" cx="40" cy="92" r="1.8" fill="#80d8ff"/>' +
    '</svg>';

  /* ───── Сугроб + падающие снежинки (все страницы, кроме входа) ───── */
  function startSnow() {
    var sidebar = document.querySelector('.sidebar');
    var fall = mk('canvas', 'ny-fall ny-fall-fixed');
    var drift = mk('canvas', 'ny-drift');
    document.body.appendChild(fall);
    document.body.appendChild(drift);
    var tree = null;
    if (sidebar) {
      tree = mk('div', 'ny-tree');
      tree.innerHTML = TREE_SVG;
      document.body.appendChild(tree);
    }
    var fctx = fall.getContext('2d'), dctx = drift.getContext('2d');
    var dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    var VW = 0, VH = 0, cols = 0, sbW = 0, treeL = -1e4;
    var cap = [], cur = [], flo = [], flakes = [], sparks = [];
    var p1 = rnd(0, 6.28), p2 = rnd(0, 6.28), p3 = rnd(0, 6.28);
    var dirty = true, saveDirty = false, raf = 0, last = 0, frame = 0;
    var pointer = { x: -1e4, y: -1e4, moved: false };
    var COLORS = ['#7ab8ff', '#ffd27a', '#b69cff', '#7ad6c0'];

    function readSb() {
      if (!sidebar) return 0;
      return Math.max(0, Math.round(sidebar.getBoundingClientRect().right));
    }

    function resampleFrom(arr) {
      var out = [], n = arr.length;
      for (var i = 0; i < cols; i++) {
        out.push(n > 1 ? arr[Math.round(i * (n - 1) / Math.max(1, cols - 1))] : 0);
      }
      return out;
    }

    function restore() {
      if (!ls) return null;
      try {
        var d = JSON.parse(ls.getItem(STORE) || 'null');
        if (d && d.c && d.c.length > 10) return d.c;
      } catch (e) { /* ignore */ }
      return null;
    }

    function layout(first) {
      var old = cur.slice();
      VW = window.innerWidth; VH = window.innerHeight; sbW = readSb();
      fall.width = Math.round(VW * dpr); fall.height = Math.round(VH * dpr);
      fall.style.width = VW + 'px'; fall.style.height = VH + 'px';
      drift.width = Math.round(VW * dpr); drift.height = Math.round(DH * dpr);
      drift.style.width = VW + 'px'; drift.style.height = DH + 'px';
      cols = Math.ceil(VW / STEP) + 1;
      var showTree = !!tree && sbW >= 150;
      treeL = showTree ? sbW - 86 : -1e4;
      if (tree) {
        tree.style.display = showTree ? '' : 'none';
        tree.style.left = Math.max(0, treeL) + 'px';
      }
      cap = []; flo = [];
      for (var i = 0; i < cols; i++) {
        var x = i * STEP;
        var mid = 17 + 3 * Math.sin(x * 0.03 + p2) + 1.5 * Math.sin(x * 0.11 + p3);
        var val = mid;
        if (sbW > 40) {
          var left = 50 + 9 * Math.sin(x * 0.05 + p1) + 5 * Math.sin(x * 0.13 + p2);
          var w = smooth((sbW + 30 - x) / 60);
          val = mid * (1 - w) + left * w;
        }
        val += 12 * smooth((x - (VW - 300)) / 260);
        var f = 0;
        if (showTree && x > treeL - 14 && x < treeL + 92) {
          f = 15 * Math.min(smooth((x - (treeL - 14)) / 14), smooth((treeL + 92 - x) / 14));
        }
        flo.push(f);
        cap.push(Math.min(DH - 4, Math.max(val, f + 4)));
      }
      var src = first ? restore() : (old.length ? old : null);
      if (src) cur = resampleFrom(src);
      else { cur = []; for (var j = 0; j < cols; j++) cur.push(cap[j] * 0.5); }
      for (var k = 0; k < cols; k++) cur[k] = clamp(cur[k], flo[k], cap[k]);
      var count = VW < 700 ? 28 : 55;
      if (flakes.length !== count) {
        flakes = [];
        for (var q = 0; q < count; q++) flakes.push(newFlake(false));
      }
      if (!sparks.length) {
        for (var s = 0; s < 40; s++) {
          sparks.push({ x: rnd(0, 1), dy: rnd(3, 14), f: rnd(0.5, 1.5), p: rnd(0, 6.28),
                        c: COLORS[s % COLORS.length] });
        }
      }
      dirty = true;
    }

    function newFlake(top) {
      var r = rnd(0.9, 2.4);
      return { x: rnd(0, VW || 800), y: top ? rnd(-20, -2) : rnd(0, VH || 600), r: r,
               vy: 28 + r * 14, amp: rnd(6, 20), ph: rnd(0, 6.28), fq: rnd(0.4, 1.1),
               a: 0.4 + 0.4 * (r / 2.4) };
    }

    function land(col) {
      for (var d = -1; d <= 1; d++) {
        var c = col + d;
        if (c < 0 || c >= cols) continue;
        cur[c] = Math.min(cap[c], cur[c] + (d === 0 ? 1.6 : 0.9));
      }
      dirty = true; saveDirty = true;
    }

    function erode() {
      var R = 26, px = pointer.x, py = pointer.y;
      if (py < VH - DH - 12) return;
      var changed = false;
      var c0 = Math.max(0, Math.floor((px - R) / STEP)), c1 = Math.min(cols - 1, Math.ceil((px + R) / STEP));
      for (var i = c0; i <= c1; i++) {
        var d = Math.abs(i * STEP - px) / R;
        if (d >= 1 || cur[i] <= flo[i]) continue;
        if (py < VH - cur[i] - 10) continue;
        cur[i] = Math.max(flo[i], cur[i] - (1 - d) * 8);
        changed = true;
      }
      if (changed) { dirty = true; saveDirty = true; }
    }

    function drawDrift(t) {
      dctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      dctx.clearRect(0, 0, VW, DH);
      var g = dctx.createLinearGradient(0, 0, 0, DH);
      g.addColorStop(0, '#ffffff'); g.addColorStop(0.55, '#f2f8ff'); g.addColorStop(1, '#d6e8fd');
      dctx.beginPath();
      dctx.moveTo(0, DH);
      for (var i = 0; i < cols; i++) dctx.lineTo(i * STEP, DH - cur[i]);
      dctx.lineTo(VW, DH);
      dctx.closePath();
      dctx.fillStyle = g;
      dctx.fill();
      dctx.beginPath();
      for (var j = 0; j < cols; j++) {
        if (j === 0) dctx.moveTo(0, DH - cur[0]); else dctx.lineTo(j * STEP, DH - cur[j]);
      }
      dctx.strokeStyle = 'rgba(150,185,225,.75)';
      dctx.lineWidth = 1.2;
      dctx.stroke();
      for (var s = 0; s < sparks.length; s++) {
        var sp = sparks[s];
        var a = Math.max(0, Math.sin(t * sp.f + sp.p));
        a = a * a * a * a * a * a;
        if (a < 0.08) continue;
        var col = Math.min(cols - 1, Math.floor(sp.x * cols));
        var y = DH - cur[col] + sp.dy;
        if (y > DH - 2 || cur[col] < sp.dy + 3) continue;
        var x = col * STEP, r = 2 + 3 * a;
        dctx.globalAlpha = a;
        dctx.strokeStyle = sp.c;
        dctx.lineWidth = 1;
        dctx.beginPath();
        dctx.moveTo(x - r, y); dctx.lineTo(x + r, y);
        dctx.moveTo(x, y - r); dctx.lineTo(x, y + r);
        dctx.stroke();
      }
      dctx.globalAlpha = 1;
      dirty = false;
    }

    function tick(ts) {
      var dt = Math.min((ts - last) / 1000 || 0, 0.05);
      last = ts; frame++;
      if (pointer.moved) { pointer.moved = false; erode(); }
      fctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      fctx.clearRect(0, 0, VW, VH);
      fctx.fillStyle = '#fff';
      for (var i = 0; i < flakes.length; i++) {
        var f = flakes[i];
        f.y += f.vy * dt; f.ph += f.fq * dt;
        var x = f.x + Math.sin(f.ph) * f.amp;
        var col = Math.floor(x / STEP);
        if (col >= 0 && col < cols && f.y >= VH - cur[col] - 1) {
          land(col); flakes[i] = newFlake(true); continue;
        }
        if (f.y > VH + 4) { flakes[i] = newFlake(true); continue; }
        fctx.globalAlpha = f.a;
        fctx.beginPath();
        fctx.arc(x, f.y, f.r, 0, 6.2832);
        fctx.fill();
      }
      fctx.globalAlpha = 1;
      if (dirty || frame % 4 === 0) drawDrift(ts / 1000);
      raf = requestAnimationFrame(tick);
    }

    function start() { if (!raf) { last = performance.now(); raf = requestAnimationFrame(tick); } }
    function stop() { if (raf) { cancelAnimationFrame(raf); raf = 0; } }

    function save() {
      if (!ls || !saveDirty) return;
      try {
        ls.setItem(STORE, JSON.stringify({ w: VW, c: cur.map(function (v) { return Math.round(v * 10) / 10; }) }));
        saveDirty = false;
      } catch (e) { /* ignore */ }
    }

    layout(true);
    document.addEventListener('mousemove', function (e) {
      pointer.x = e.clientX; pointer.y = e.clientY; pointer.moved = true;
    }, { passive: true });
    window.addEventListener('resize', function () { layout(false); });
    if (window.ResizeObserver && sidebar) {
      new ResizeObserver(function () { layout(false); }).observe(sidebar);
    }
    document.addEventListener('visibilitychange', function () {
      if (document.hidden) { stop(); save(); } else { start(); }
    });
    window.addEventListener('pagehide', save);
    window.addEventListener('beforeunload', save);
    setInterval(save, 2500);
    start();
  }

  /* ───── Замерзание страницы при бездействии ───── */
  function startFrost() {
    var S = 3, timer = 0, active = false, p = 0, raf = 0, lastFrame = 0, needDraw = false;
    var W = 0, H = 0, canvas, fx, base, bx, crystals, wipe, wx, noise, edge;
    var wipeLen = 0, lx = -1, ly = -1, melting = false;

    function arm() { clearTimeout(timer); timer = setTimeout(freeze, IDLE_MS); }

    function build() {
      W = Math.ceil(window.innerWidth / S); H = Math.ceil(window.innerHeight / S);
      canvas = mk('canvas', 'ny-frost');
      canvas.width = W; canvas.height = H;
      document.body.appendChild(canvas);
      fx = canvas.getContext('2d');
      base = mk('canvas'); base.width = W; base.height = H; bx = base.getContext('2d');
      crystals = mk('canvas'); crystals.width = W; crystals.height = H;
      wipe = mk('canvas'); wipe.width = W; wipe.height = H; wx = wipe.getContext('2d');
      noise = new Float32Array(W * H); edge = new Float32Array(W * H);
      var raw = new Float32Array(W * H), i, x, y;
      for (i = 0; i < raw.length; i++) raw[i] = Math.random();
      for (var pass = 0; pass < 3; pass++) {
        for (y = 1; y < H - 1; y++) for (x = 1; x < W - 1; x++) {
          i = y * W + x;
          noise[i] = (raw[i] + raw[i - 1] + raw[i + 1] + raw[i - W] + raw[i + W]) / 5;
        }
        raw.set(noise);
      }
      var half = 0.5 * Math.min(W, H);
      for (y = 0; y < H; y++) for (x = 0; x < W; x++) {
        edge[y * W + x] = clamp(Math.min(x, W - 1 - x, y, H - 1 - y) / half, 0, 1);
      }
      var cx = crystals.getContext('2d');
      cx.strokeStyle = 'rgba(255,255,255,.85)'; cx.lineCap = 'round';
      function fern(x0, y0, ang, len, depth) {
        if (depth <= 0 || len < 3) return;
        var x1 = x0 + Math.cos(ang) * len, y1 = y0 + Math.sin(ang) * len;
        cx.lineWidth = Math.max(0.5, depth * 0.45);
        cx.beginPath(); cx.moveTo(x0, y0); cx.lineTo(x1, y1); cx.stroke();
        fern(x1, y1, ang + rnd(-0.25, 0.25), len * 0.8, depth - 1);
        var bx0 = x0 + (x1 - x0) * 0.55, by0 = y0 + (y1 - y0) * 0.55;
        fern(bx0, by0, ang + 1.0, len * 0.5, depth - 1);
        fern(bx0, by0, ang - 1.0, len * 0.5, depth - 1);
      }
      for (var k = 0; k < 70; k++) {
        var side = Math.floor(Math.random() * 4), sx, sy, a;
        if (side === 0) { sx = rnd(0, W); sy = 0; a = Math.PI / 2; }
        else if (side === 1) { sx = rnd(0, W); sy = H; a = -Math.PI / 2; }
        else if (side === 2) { sx = 0; sy = rnd(0, H); a = 0; }
        else { sx = W; sy = rnd(0, H); a = Math.PI; }
        fern(sx, sy, a + rnd(-0.5, 0.5), rnd(14, 42), 5);
      }
    }

    function renderBase() {
      var img = bx.createImageData(W, H), d = img.data;
      for (var i = 0, j = 0; i < noise.length; i++, j += 4) {
        var th = edge[i] * 0.9 + noise[i] * 0.35;
        var a = clamp((p * 1.5 - th) * 3, 0, 1) * (0.62 - 0.3 * edge[i]);
        d[j] = 226; d[j + 1] = 240; d[j + 2] = 255; d[j + 3] = Math.round(a * 255);
      }
      bx.putImageData(img, 0, 0);
    }

    function compose() {
      fx.globalCompositeOperation = 'source-over';
      fx.clearRect(0, 0, W, H);
      fx.drawImage(base, 0, 0);
      fx.globalAlpha = clamp(p, 0, 1);
      fx.drawImage(crystals, 0, 0);
      fx.globalAlpha = 1;
      fx.globalCompositeOperation = 'destination-out';
      fx.drawImage(wipe, 0, 0);
      fx.globalCompositeOperation = 'source-over';
    }

    function frame(ts) {
      raf = 0;
      if (!active) return;
      if (p < 1 && ts - lastFrame > 45) {
        lastFrame = ts;
        p = Math.min(1, p + 0.0075);
        renderBase(); needDraw = true;
      }
      if (needDraw) { compose(); needDraw = false; }
      if (p < 1) raf = requestAnimationFrame(frame);
    }

    function freeze() {
      if (active) return;
      active = true; melting = false; p = reduceMotion ? 1 : 0; wipeLen = 0; lx = -1; ly = -1;
      build(); renderBase(); needDraw = true;
      raf = requestAnimationFrame(frame);
    }

    function melt() {
      if (!active || melting) return;
      melting = true;
      canvas.style.opacity = '0';
      setTimeout(function () {
        if (canvas && canvas.parentNode) canvas.parentNode.removeChild(canvas);
        canvas = null; active = false; melting = false;
        if (raf) { cancelAnimationFrame(raf); raf = 0; }
        arm();
      }, 900);
    }

    function wipeAt(e) {
      var x = e.clientX / S, y = e.clientY / S, r = 70 / S;
      if (lx < 0) { lx = x; ly = y; }
      wx.lineCap = 'round'; wx.lineJoin = 'round';
      wx.lineWidth = 2 * r; wx.strokeStyle = '#fff';
      wx.shadowColor = '#fff'; wx.shadowBlur = 10;
      wx.beginPath(); wx.moveTo(lx, ly); wx.lineTo(x + 0.01, y); wx.stroke();
      wipeLen += Math.sqrt((x - lx) * (x - lx) + (y - ly) * (y - ly)) * S;
      lx = x; ly = y; needDraw = true;
      if (!raf) raf = requestAnimationFrame(frame);
      if (wipeLen > window.innerWidth * 5) melt();
    }

    function onMove(e) {
      if (active) { if (!melting) wipeAt(e); } else arm();
    }
    function onMouseDown() { if (active) melt(); else arm(); }
    function onOther() { if (!active) arm(); }

    document.addEventListener('mousemove', onMove, { passive: true });
    document.addEventListener('mousedown', onMouseDown);
    ['keydown', 'wheel', 'scroll', 'touchstart'].forEach(function (ev) {
      document.addEventListener(ev, onOther, { passive: true, capture: true });
    });
    arm();
  }

  onReady(function () {
    if (isLogin) {
      if (ls) { try { ls.removeItem(STORE); } catch (e) { /* ignore */ } }
      ballify(document.querySelector('.login-card h2'), 'ny-lg');
      if (!reduceMotion) startLoginSnow(document.getElementById('login-overlay'));
    } else {
      ballify(document.querySelector('.topbar-brand'), 'ny-sm');
      if (!reduceMotion) startSnow();
    }
    startFrost();
  });
})();
