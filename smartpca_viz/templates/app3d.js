/* smartpca_viz — the 3D (PC1/PC2/PC3) view of the interactive page.
 *
 * render_html appends this after app.js and three.min.js, and only to a page
 * whose points actually carry PC3, so a run without --view-3d never ships it.
 * Colour, size, visibility and dimming are read off the live PCAPlot instance
 * rather than recomputed here, so the cloud cannot disagree with the 2D figure
 * about what a point looks like.
 */

;(function () {
  'use strict';

  var points = (typeof PAYLOAD !== 'undefined' && PAYLOAD.points) || [];
  var plot = window.plot;

  // Gate on the delivered data, not on config.view_3d: a page that asked for 3D
  // and was degraded to 2D carries the request but no third axis.
  if (!points.length || !plot || !('PC3' in points[0])) return;
  if (typeof THREE === 'undefined') return;

  /* The default tilt shows all three axes at once: straight down PC3 the first
     frame is indistinguishable from the flat figure it replaces, and reads as a
     broken page rather than as a top view. */
  var DEF_YAW = 0.62;
  var DEF_PITCH = 0.30;
  var DEF_DIST = 3.4;
  var MIN_DIST = 1.5;
  var MAX_DIST = 9;
  var PITCH_LIMIT = 1.53;            // ~88 deg; past it the up vector flips over
  var ROTATE_PER_PX = 0.0075;
  var DIM_ALPHA = 0.12;              // the 2D figure's "isolated away" opacity
  var RING_COLOR = '#0f1d2b';        // the 2D selection ring colour
  var HL_RING_COLOR = '#1b252e';     // the 2D isolate ring colour
  var HL_RING_WIDTH = 2;             // the 2D isolate ring stroke, in page px
  var LABEL_HEX = '#3b4652';
  /* Every marker texture puts its outermost ink this many texels from the centre
     of a 64-px canvas, so one factor turns a texture's reach into the point size
     that draws it at the flat figure's size. */
  var REACH = 27;
  /* The flat figure's 95% ellipse is one of three coordinate-plane rings here,
     so a class reads as an envelope in space rather than as a shape pasted on
     the front of the cloud.  96 segments keeps the largest ring smooth at the
     closest allowed zoom. */
  var RING_SEGMENTS = 96;
  /* Nameplates keep a constant size on screen, like the markers do.  The canvas
     is drawn at NAME_CANVAS_PX so the letterforms stay crisp, and the sprite is
     then scaled so the glyphs land at NAME_GLYPH_PX — the flat figure's label
     size — whatever the zoom. */
  var NAME_GLYPH_PX = 10;
  var NAME_CANVAS_PX = 26;
  var NAME_PLATE_PX = NAME_GLYPH_PX * (NAME_CANVAS_PX + 8) / NAME_CANVAS_PX;
  var NAME_LEAD_PX = 9;          // the leader's screen run, past the marker radius
  var NAME_GAP_PX = 3;           // between the leader's end and the plate's left edge
  /* A cluster of targets has one patch of sky over it, so a fixed leader length
     would fit three names and hide forty.  Each candidate throws the plate one
     plate-height farther out, in the four quadrants, until it finds free pixels:
     short leaders first, and the fan only as wide as the crowding forces it. */
  var NAME_STEP_PX = NAME_PLATE_PX;
  var NAME_RINGS = 6;

  var DEFAULT_NOTE_TEXT = '3D view — PC1, PC2 and PC3 share one scale. Drag to rotate, '
    + 'scroll to zoom, double-click or 0 to reset, click a point to select it. '
    + 'The 95% ellipses become rings in the three coordinate planes; density and '
    + 'convex hull stay with the flat figure.';

  var AXES = ['PC1', 'PC2', 'PC3'];
  var box = dataBox(points);
  var yaw = DEF_YAW, pitch = DEF_PITCH, dist = DEF_DIST;
  var mode = '2d';
  var dirty = true;
  var selRadius = 7;

  /* ────────────────────────────────────────────────────────────────
     Geometry helpers — pure, so they can be driven headless.
     ──────────────────────────────────────────────────────────────── */

  function dataBox(list) {
    var lo = [Infinity, Infinity, Infinity];
    var hi = [-Infinity, -Infinity, -Infinity];
    for (var i = 0; i < list.length; i++) {
      for (var a = 0; a < 3; a++) {
        var v = finiteNum(list[i][AXES[a]]);
        if (!isFinite(v)) continue;
        if (v < lo[a]) lo[a] = v;
        if (v > hi[a]) hi[a] = v;
      }
    }
    for (var ax = 0; ax < 3; ax++) {
      if (!isFinite(lo[ax]) || !isFinite(hi[ax])) {
        lo[ax] = 0;
        hi[ax] = 0;
      }
    }
    // One scale for all three axes, taken from the widest span: a unit of PC3 is
    // drawn the same length as a unit of PC1, which is the 1:1 rule the flat
    // figure already follows extended into the third axis. Anything narrower than
    // that occupies less than the full cube, exactly as it does on the page.
    var span = Math.max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]);
    if (!isFinite(span) || span <= 0) span = 1;
    return {
      lo: lo,
      hi: hi,
      mid: [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2],
      span: span
    };
  }

  function finiteNum(v) {
    if (v === null || v === undefined || typeof v === 'boolean') return NaN;
    if (typeof v === 'string' && v.trim() === '') return NaN;
    var n = Number(v);
    return isFinite(n) ? n : NaN;
  }

  function hasValidPC3(p) {
    return !!p && isFinite(finiteNum(p.PC1))
      && isFinite(finiteNum(p.PC2)) && isFinite(finiteNum(p.PC3));
  }

  /* The data cube maps onto a cube of side 2 centred on the origin, so camera
     distance is a pure zoom and never depends on the units of the PCs.  Written
     as three data coordinates rather than a payload row because the envelope
     rings are not payload rows: they are points of a plane the class defines. */
  var pcScratch = [0, 0, 0];

  function dataToWorld(pc, b, out) {
    var k = 2 / b.span;
    out[0] = (pc[0] - b.mid[0]) * k;
    out[1] = (pc[1] - b.mid[1]) * k;
    out[2] = (pc[2] - b.mid[2]) * k;
    return out;
  }

  function worldOf(p, b, out) {
    pcScratch[0] = Number(p.PC1);
    pcScratch[1] = Number(p.PC2);
    pcScratch[2] = Number(p.PC3);
    return dataToWorld(pcScratch, b, out);
  }

  /* One point of an ellipse outline, in the two coordinates the outline lives
     in.  theta is the angle _pairEllipse reports — degrees from +x, the way
     matplotlib's Ellipse(angle=) and the page's own rotate() take it — and the
     rotation is applied in the same order as there, so the ring drawn in space
     is the outline the flat figure drew rather than a second opinion on it. */
  function ellipseAt(e, t, out) {
    var rad = e.theta * (Math.PI / 180.0);
    var ca = Math.cos(rad), sa = Math.sin(rad);
    var gx = e.a * Math.cos(t), gy = e.b * Math.sin(t);
    out[0] = e.meanX + gx * ca - gy * sa;
    out[1] = e.meanY + gx * sa + gy * ca;
    return out;
  }

  /* Point alpha is baked into the colour rather than set as material opacity:
     the page is white, so mixing toward white composites exactly like the 2D
     figure, and the points can then stay in the opaque queue with depth writes
     on — which is what makes a near point cover a far one as the cloud turns. */
  function mixToWhite(hex, alpha) {
    if (typeof hex !== 'string') return '#999999';
    var raw = hex.trim();
    if (raw.charAt(0) === '#') raw = raw.slice(1);
    if (/^[0-9a-fA-F]{3}$/.test(raw)) {
      raw = raw.charAt(0) + raw.charAt(0)
        + raw.charAt(1) + raw.charAt(1)
        + raw.charAt(2) + raw.charAt(2);
    }
    if (!/^[0-9a-fA-F]{6}$/.test(raw)) return '#999999';
    var a = Math.max(0, Math.min(1, alpha));
    var out = '#';
    for (var i = 0; i < 6; i += 2) {
      var c = parseInt(raw.substr(i, 2), 16);
      if (!isFinite(c)) return '#999999';
      var m = Math.round(c * a + 255 * (1 - a));
      out += (m < 16 ? '0' : '') + m.toString(16);
    }
    return out;
  }

  function fmtTick(v) {
    if (!isFinite(v)) return '';
    var mag = Math.abs(v);
    var digits = mag >= 1000 ? 0 : mag >= 100 ? 1 : mag >= 1 ? 2 : 3;
    return v.toFixed(digits);
  }

  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

  /* Nearest visible point under the cursor, closest to the camera on a tie.
     Done by projecting the points that were actually drawn rather than by
     raycasting: no threshold to tune against the marker size, and hidden groups
     are already out of the list. */
  function pickPoint(hits, viewMatrix, projMatrix, x, y, width, height, near) {
    var view = new THREE.Vector3();
    var clip = new THREE.Vector3();
    var minDepth = (typeof near === 'number' && isFinite(near) && near > 0)
      ? near : 0.02;
    var best = -1, bestErr = Infinity, bestDepth = Infinity;
    for (var i = 0; i < hits.length; i++) {
      var h = hits[i];
      view.set(h.x, h.y, h.z).applyMatrix4(viewMatrix);
      if (view.z >= -minDepth) continue;              // behind the near plane
      // applyMatrix4 already does the perspective divide, so the result is NDC:
      // there is no homogeneous w left to divide by a second time.
      clip.copy(view).applyMatrix4(projMatrix);
      var sx = (clip.x * 0.5 + 0.5) * width;
      var sy = (0.5 - clip.y * 0.5) * height;
      var dx = sx - x, dy = sy - y;
      var err = Math.sqrt(dx * dx + dy * dy);
      if (err > h.r + 3) continue;
      var depth = -view.z;
      if (err < bestErr - 1 || (Math.abs(err - bestErr) <= 1 && depth < bestDepth)) {
        best = i; bestErr = err; bestDepth = depth;
      }
    }
    return best;
  }

  function hasOwn(obj, key) {
    return Object.prototype.hasOwnProperty.call(obj, key);
  }

  function isBackgroundPoint(p) {
    return plot.state.modernBackground && p.is_modern_background && !p.is_target;
  }

  function wrapYaw(y) {
    if (!isFinite(y)) return DEF_YAW;
    var twoPi = Math.PI * 2;
    var w = ((y + Math.PI) % twoPi + twoPi) % twoPi - Math.PI;
    if (w === -Math.PI && y > 0) return Math.PI;
    return w;
  }

  function alphaOf(p) {
    return plot._dim(p) ? DIM_ALPHA : plot._alpha(p);
  }

  function radiusOf(p) {
    return p.is_target ? plot._targetRadius() : plot._pointRadius(p);
  }

  /* ────────────────────────────────────────────────────────────────
     DOM.  None of this lives in base.html on purpose: the 2D page must ship
     byte-identical to the run before this feature existed, and any markup added
     there would be added to every page.
     ──────────────────────────────────────────────────────────────── */

  var style = document.createElement('style');
  style.textContent =
    '#plot3d{grid-area:1/1;position:relative;z-index:1;width:100%;height:100%;display:none;background:#fff;'
    + 'touch-action:none;outline:none;cursor:grab}'
    + '#plot3d.dragging{cursor:grabbing}'
    + '#plot3d:focus-visible{outline:2px solid #145aa0;outline-offset:-2px}'
    + '.plot3d-note{position:absolute;left:50%;top:6px;transform:translateX(-50%);'
    + 'max-width:min(56%,560px);padding:3px 9px;border:1px solid #d0d7de;'
    + 'border-radius:8px;background:rgba(255,255,255,.92);font-size:10.5px;'
    + 'line-height:1.3;color:#5c6a77;text-align:center;pointer-events:none;'
    + 'z-index:3;display:none}'
    + '.plot3d-bar{position:absolute;bottom:36px;left:50%;transform:translateX(-50%);'
    + 'z-index:5;display:none;align-items:center;gap:4px;flex-wrap:wrap;'
    + 'max-width:calc(100% - 24px);padding:4px 6px;border-radius:10px;'
    + 'border:1px solid var(--border,#d0d7de);'
    + 'background:var(--chrome,rgba(255,255,255,.78));'
    + 'backdrop-filter:blur(14px) saturate(160%);'
    + '-webkit-backdrop-filter:blur(14px) saturate(160%);'
    + 'box-shadow:var(--lift-md,0 4px 14px rgba(16,24,40,.12))}'
    + '.plot3d-bar button{margin:0;padding:3px 8px;font-size:11px;line-height:1.25;'
    + 'border-radius:6px;white-space:nowrap}'
    + '.plot3d-bar .plot3d-sep{width:1px;height:16px;'
    + 'background:var(--border,#d0d7de);margin:0 2px}'
    + '[data-theme="dark"] #plot3d{background:#141820}'
    + '[data-theme="dark"] .plot3d-note{background:rgba(20,24,32,.9);'
    + 'border-color:var(--border,#2d3644);color:var(--muted,#9aa7b4)}'
    + '@media (max-width:900px){.plot3d-note{top:46px;max-width:calc(100% - 20px)}'
    + '.plot3d-bar{bottom:34px}}'
    + '@media (prefers-reduced-transparency:reduce){.plot3d-bar{'
    + 'backdrop-filter:none;-webkit-backdrop-filter:none;'
    + 'background:var(--surface,#fff)}}'
    + '@media print{.plot3d-bar,.plot3d-note{display:none!important}}';
  document.head.appendChild(style);

  var canvas = document.createElement('canvas');
  canvas.id = 'plot3d';
  canvas.tabIndex = 0;
  canvas.setAttribute('aria-label', 'PC1 / PC2 / PC3 three-dimensional scatter');
  plot.svg.insertAdjacentElement('afterend', canvas);

  var note = document.createElement('div');
  note.className = 'plot3d-note';
  note.textContent = DEFAULT_NOTE_TEXT;
  plot.svg.parentNode.appendChild(note);

  var bar = document.createElement('div');
  bar.className = 'plot3d-bar';
  bar.setAttribute('role', 'toolbar');
  bar.setAttribute('aria-label', '3D camera controls');

  function makeBarBtn(id, text, cls, title) {
    var b = document.createElement('button');
    b.id = id;
    b.type = 'button';
    if (cls) b.className = cls;
    b.textContent = text;
    if (title) b.title = title;
    bar.appendChild(b);
    return b;
  }

  var orthoBtn = makeBarBtn('toggleOrtho3d', 'Persp', 'toggle',
    'Toggle perspective / orthographic projection');
  orthoBtn.setAttribute('aria-pressed', 'false');

  var barSep1 = document.createElement('span');
  barSep1.className = 'plot3d-sep';
  bar.appendChild(barSep1);

  var xyBtn = makeBarBtn('view3dXY', 'XY', '', 'Snap camera to PC1 / PC2 plane');
  var xzBtn = makeBarBtn('view3dXZ', 'XZ', '', 'Snap camera to PC1 / PC3 plane');
  var yzBtn = makeBarBtn('view3dYZ', 'YZ', '', 'Snap camera to PC2 / PC3 plane');
  var isoBtn = makeBarBtn('view3dIso', 'Iso', '', 'Reset to default isometric view');

  var barSep2 = document.createElement('span');
  barSep2.className = 'plot3d-sep';
  bar.appendChild(barSep2);

  var centroidBtn = makeBarBtn('toggleCentroids3d', 'Centroid links', 'toggle',
    'Show lines from each target to its nearest reference centroid');
  centroidBtn.setAttribute('aria-pressed', 'false');

  plot.svg.parentNode.appendChild(bar);

  var toggle = document.createElement('button');
  toggle.id = 'toggle3d';
  toggle.className = 'toggle';
  toggle.textContent = '3D view';
  toggle.setAttribute('aria-pressed', 'false');
  document.getElementById('toggleZoom').parentNode.appendChild(toggle);

  var exportBtn = document.createElement('button');
  exportBtn.id = 'export3dPng';
  exportBtn.textContent = '3D PNG';
  exportBtn.disabled = true;
  document.getElementById('exportPng').parentNode.appendChild(exportBtn);

  // In the control row next to the view switch, not in base.html: like the rest
  // of the 3D UI this option only exists on a page that carries a third axis.
  var labelBtn = document.createElement('button');
  labelBtn.id = 'toggleNames3d';
  labelBtn.className = 'toggle on';
  labelBtn.textContent = 'Target names';
  labelBtn.setAttribute('aria-pressed', 'true');
  labelBtn.disabled = true;
  toggle.parentNode.appendChild(labelBtn);

  /* ────────────────────────────────────────────────────────────────
     Renderer, scene, cage and axis labels
     ──────────────────────────────────────────────────────────────── */

  var renderer = null;
  var rendererAttempted = false;
  var contextLost = false;

  function ensureRenderer() {
    if (renderer || rendererAttempted) return renderer;
    rendererAttempted = true;
    try {
      renderer = new THREE.WebGLRenderer({
        canvas: canvas, antialias: true, preserveDrawingBuffer: true
      });
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
      canvas.addEventListener('webglcontextlost', function (ev) {
        ev.preventDefault();
        contextLost = true;
        exportBtn.disabled = true;
        note.style.display = 'block';
        note.textContent = 'WebGL context was lost. Waiting for the browser to '
          + 'restore the 3D view; the flat figure is untouched.';
      });
      canvas.addEventListener('webglcontextrestored', function () {
        contextLost = false;
        note.textContent = DEFAULT_NOTE_TEXT;
        if (mode === '3d') {
          exportBtn.disabled = false;
          dirty = true;
          lastSize.w = 0;
          lastSize.h = 0;
          lastSize.dpr = 0;
          render();
        }
      });
    } catch (e) {
      renderer = null;                   // no WebGL: the page stays 2D, see setMode
    }
    if (window.pca3d) window.pca3d.renderer = renderer;
    return renderer;
  }

  var scene = new THREE.Scene();
  scene.background = new THREE.Color(0xffffff);
  var projMode = 'persp';
  var orbitTarget = [0, 0, 0];
  var perspCamera = new THREE.PerspectiveCamera(50, 1, 0.02, 50);
  var orthoCamera = null;
  var camera = perspCamera;
  var UNIT = [new THREE.Vector3(1, 0, 0), new THREE.Vector3(0, 1, 0),
    new THREE.Vector3(0, 0, 1)];
  var cageMat = new THREE.LineBasicMaterial({ color: 0xd0d7de });
  var axisMats = [];
  var textMats = [];
  var centroidsOn = false;
  var centroidObj = null;

  function isDarkTheme() {
    return !!(document.documentElement
      && document.documentElement.getAttribute('data-theme') === 'dark');
  }

  function centroidColorHex(forceLight) {
    return (!forceLight && isDarkTheme()) ? '#7ab8ff' : '#4477aa';
  }

  function syncOrthoFrustum(w, h) {
    if (!orthoCamera) return;
    var vw = Math.max(1, w || canvas.clientWidth || plot.svg.clientWidth || 900);
    var vh = Math.max(1, h || canvas.clientHeight || plot.svg.clientHeight || 650);
    var aspect = vw / vh;
    var halfH = dist * Math.tan(perspCamera.fov * (Math.PI / 360));
    var halfW = halfH * aspect;
    orthoCamera.left = -halfW;
    orthoCamera.right = halfW;
    orthoCamera.top = halfH;
    orthoCamera.bottom = -halfH;
    orthoCamera.near = 0.02;
    orthoCamera.far = 60;
    orthoCamera.updateProjectionMatrix();
  }

  function ensureOrthoCamera() {
    if (!orthoCamera) {
      orthoCamera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.02, 60);
      syncOrthoFrustum(
        canvas.clientWidth || plot.svg.clientWidth || 900,
        canvas.clientHeight || plot.svg.clientHeight || 650
      );
    }
    return orthoCamera;
  }

  function setProjection(next) {
    projMode = next === 'ortho' ? 'ortho' : 'persp';
    var ortho = projMode === 'ortho';
    camera = ortho ? ensureOrthoCamera() : perspCamera;
    if (ortho) syncOrthoFrustum();
    orthoBtn.textContent = ortho ? 'Ortho' : 'Persp';
    orthoBtn.classList[ortho ? 'add' : 'remove']('on');
    orthoBtn.setAttribute('aria-pressed', ortho ? 'true' : 'false');
    if (window.pca3d) window.pca3d.camera = camera;
    if (mode === '3d') render();
  }

  scene.add(new THREE.LineSegments(
    new THREE.EdgesGeometry(new THREE.BoxGeometry(2, 2, 2)),
    cageMat
  ));

  // Each axis is drawn across the whole cube, through the origin, so the reader
  // can tell which way a cluster is tilted without a second reference frame.
  for (var ai = 0; ai < 3; ai++) {
    var axisMat = new THREE.LineBasicMaterial({ color: 0x9aa6b2 });
    axisMats.push(axisMat);
    scene.add(new THREE.Line(
      new THREE.BufferGeometry().setFromPoints([
        UNIT[ai].clone().multiplyScalar(-1), UNIT[ai].clone()
      ]),
      axisMat
    ));
  }

  /* `screenFixed` marks the text that has to stay the same size on screen however
     far the cloud is zoomed — the target nameplates.  The axis and tick labels
     are part of the cube and scale with it, so they keep the default behaviour
     and their `scale` stays a world length.  For a screen-fixed sprite, `scale`
     is only a starting value: layoutNames() rewrites it every frame. */
  function textSprite(text, weight, px, scale, screenFixed) {
    var c = document.createElement('canvas');
    var probe = c.getContext('2d');
    var font = weight + ' ' + px + 'px system-ui, -apple-system, "Segoe UI", sans-serif';
    probe.font = font;
    var w = Math.max(8, Math.ceil(probe.measureText(text).width) + 8);
    c.width = w;
    c.height = px + 8;
    var ctx = c.getContext('2d');
    ctx.font = font;
    ctx.fillStyle = '#ffffff';
    ctx.textBaseline = 'middle';
    ctx.fillText(text, 4, c.height / 2);
    var tex = new THREE.CanvasTexture(c);
    tex.minFilter = THREE.LinearFilter;
    tex.magFilter = THREE.LinearFilter;
    tex.generateMipmaps = false;
    var mat = new THREE.SpriteMaterial({
      map: tex, color: isDarkTheme() ? '#c9d1d9' : LABEL_HEX,
      depthTest: false, transparent: true,
      sizeAttenuation: !screenFixed
    });
    textMats.push(mat);
    var sprite = new THREE.Sprite(mat);
    sprite.scale.set(scale * (w / (px + 8)), scale, 1);
    sprite.renderOrder = 2;
    // The canvas's own proportions: what a screen-fixed plate has to keep so a
    // name does not squarish up at one zoom and stretch out at another.
    sprite.userData.aspect = w / (px + 8);
    return sprite;
  }

  var axisLabels = [PAYLOAD.xLabel || 'PC1', PAYLOAD.yLabel || 'PC2',
    PAYLOAD.zLabel || 'PC3'];
  for (var li = 0; li < 3; li++) {
    var name = textSprite(axisLabels[li], '600', 30, 0.13);
    name.position.copy(UNIT[li]).multiplyScalar(1.44);
    scene.add(name);
    var lo = textSprite(fmtTick(box.lo[li]), '400', 24, 0.10);
    lo.position.copy(UNIT[li]).multiplyScalar(-1.2);
    scene.add(lo);
    var hi = textSprite(fmtTick(box.hi[li]), '400', 24, 0.10);
    hi.position.copy(UNIT[li]).multiplyScalar(1.2);
    scene.add(hi);
  }

  /* A white disc and a white ring, tinted per vertex. alphaTest keeps them in the
     opaque queue, so the GPU sorts depth and the transparent corners are
     discarded instead of blended. */
  function dotTexture(kind) {
    var c = document.createElement('canvas');
    c.width = 64;
    c.height = 64;
    var ctx = c.getContext('2d');
    ctx.beginPath();
    if (kind === 'dot') {
      ctx.fillStyle = '#ffffff';
      ctx.arc(32, 32, REACH, 0, Math.PI * 2);
      ctx.fill();
    } else {
      ctx.lineWidth = 7;
      ctx.strokeStyle = '#ffffff';
      ctx.arc(32, 32, REACH - 3.5, 0, Math.PI * 2);
      ctx.stroke();
    }
    var tex = new THREE.CanvasTexture(c);
    tex.minFilter = THREE.LinearFilter;
    tex.magFilter = THREE.LinearFilter;
    tex.generateMipmaps = false;
    return tex;
  }

  var dotTex = dotTexture('dot');
  var ringTex = dotTexture('ring');

  /* The 2D figure draws each population with a symbol — square, triangle, cross,
     star — and the legend shows the same one, so a 3D view that drew every point
     as a disc was throwing away a whole channel the reader already uses.

     The shapes are not re-derived here.  `plot._shapeForPoint()` decides which
     symbol a point gets (targets, modern background, per-population), and
     `plot._marker()` builds that symbol's geometry, so the texture is the very
     node the flat figure draws, rasterised white on transparent.  A symbol's
     stroke width is absolute in the 2D page, so the marker is drawn at its real
     radius and scaled up with the canvas transform, which thickens strokes and
     polygons together and keeps the proportions the page already has. */
  var EXTENT = {          // how far each symbol reaches, in multiples of its radius
    square: 1, triangle: 1, diamond: 1, circle: 1, cross: 1,
    pentagon: 1.15, hexagon: 1.15, x: 1.42, star: 1.35
  };

  var symbolTex = Object.create(null);
  var symbolTexScale = Object.create(null);
  var paintScale = 1;

  function texQuant(r) {
    return Math.round(r * 4) / 4;
  }

  function extentOf(sym) {
    return hasOwn(EXTENT, sym) ? EXTENT[sym] : 1.42;
  }

  function samplePointFor(symbol) {
    for (var i = 0; i < points.length; i++) {
      if (plot._shapeForPoint(points[i]) === symbol) return points[i];
    }
    return null;
  }

  function paintMarker(ctx, g) {
    var kids = g.children;
    for (var j = 0; j < kids.length; j++) {
      var el = kids[j];
      var tag = el.tagName;
      if (tag === 'polygon') {
        var pts = el.getAttribute('points').trim().split(/\s+/);
        ctx.beginPath();
        for (var k = 0; k < pts.length; k++) {
          var xy = pts[k].split(',');
          if (k === 0) ctx.moveTo(+xy[0], +xy[1]); else ctx.lineTo(+xy[0], +xy[1]);
        }
        ctx.closePath();
        ctx.fill();
      } else if (tag === 'rect') {
        ctx.fillRect(+el.getAttribute('x'), +el.getAttribute('y'),
          +el.getAttribute('width'), +el.getAttribute('height'));
      } else if (tag === 'circle') {
        ctx.beginPath();
        ctx.arc(+el.getAttribute('cx'), +el.getAttribute('cy'),
          +el.getAttribute('r'), 0, Math.PI * 2);
        ctx.fill();
      } else if (tag === 'path') {
        // app.js's cross and x are plain M/L paths; Path2D reads that string, so
        // the stroke stays app.js's geometry rather than a copy of it.  Floor
        // at ~2.5 texels so strokes stay above alphaTest: 0.5 at large radii.
        var lw = parseFloat(el.getAttribute('stroke-width')) || 0.7;
        ctx.lineWidth = Math.max(lw, 2.5 / (paintScale || 1));
        ctx.stroke(new Path2D(el.getAttribute('d')));
      }
    }
  }

  function symbolTexture(symbol) {
    var p = samplePointFor(symbol);
    if (!p || typeof plot._marker !== 'function') {
      if (symbolTex[symbol] && symbolTex[symbol] !== dotTex) {
        symbolTex[symbol].dispose();
      }
      symbolTex[symbol] = dotTex;
      delete symbolTexScale[symbol];
      return dotTex;
    }
    var r = radiusOf(p) || 4;
    var q = texQuant(r);
    if (symbolTex[symbol] && symbolTexScale[symbol] === q) return symbolTex[symbol];
    if (symbolTex[symbol] && symbolTex[symbol] !== dotTex) {
      symbolTex[symbol].dispose();
    }
    var c = document.createElement('canvas');
    c.width = 64;
    c.height = 64;
    var ctx = c.getContext('2d');
    var s = REACH / (r * (EXTENT[symbol] || 1.42));
    paintScale = s;
    ctx.save();
    ctx.translate(32, 32);
    ctx.scale(s, s);
    ctx.fillStyle = '#ffffff';
    ctx.strokeStyle = '#ffffff';
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    paintMarker(ctx, plot._marker(p, 0, 0, r));
    ctx.restore();
    paintScale = 1;
    var tex = new THREE.CanvasTexture(c);
    tex.minFilter = THREE.LinearFilter;
    tex.magFilter = THREE.LinearFilter;
    tex.generateMipmaps = false;
    symbolTex[symbol] = tex;
    symbolTexScale[symbol] = q;
    return tex;
  }

  /* The isolate ring, rasterised the same way as the marker: the very shape the
     flat figure outlines, stroked white at the page's 2 px and tinted per vertex.
     Line symbols have no fill to outline, so they get the same circle of r + 2
     the flat figure gives them.  Keyed by origin class and symbol because the
     stroke is absolute in page pixels while the radius differs per class. */
  var hlTex = Object.create(null);
  var hlTexScale = Object.create(null);

  function hlRingTexture(rkey) {
    var parts = rkey.split(':');
    var cls = parts[0], sym = parts[1];
    var p = samplePointFor(sym);
    var r = cls === 'tg' ? plot._targetRadius()
      : plot._pointRadius({ is_modern_background: cls === 'bg' });
    if (!p || typeof plot._marker !== 'function' || !(r > 0)) {
      if (hlTex[rkey] && hlTex[rkey] !== ringTex) {
        hlTex[rkey].dispose();
      }
      hlTex[rkey] = ringTex;
      delete hlTexScale[rkey];
      return ringTex;
    }
    var q = texQuant(r);
    if (hlTex[rkey] && hlTexScale[rkey] === q) return hlTex[rkey];
    if (hlTex[rkey] && hlTex[rkey] !== ringTex) {
      hlTex[rkey].dispose();
    }
    var line = (sym === 'cross' || sym === 'x');
    var outer = line ? r + 2 + HL_RING_WIDTH / 2
      : r * (EXTENT[sym] || 1.42) + HL_RING_WIDTH / 2;
    var c = document.createElement('canvas');
    c.width = 64;
    c.height = 64;
    var ctx = c.getContext('2d');
    var s = REACH / outer;
    ctx.save();
    ctx.translate(32, 32);
    ctx.scale(s, s);
    ctx.strokeStyle = '#ffffff';
    ctx.lineWidth = HL_RING_WIDTH;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    if (line) {
      ctx.beginPath();
      ctx.arc(0, 0, r + 2, 0, Math.PI * 2);
      ctx.stroke();
    } else {
      strokeMarker(ctx, plot._marker(p, 0, 0, r).children[0]);
    }
    ctx.restore();
    var tex = new THREE.CanvasTexture(c);
    tex.minFilter = THREE.LinearFilter;
    tex.magFilter = THREE.LinearFilter;
    tex.generateMipmaps = false;
    hlTex[rkey] = tex;
    hlTexScale[rkey] = q;
    return tex;
  }

  function strokeMarker(ctx, el) {
    var tag = el.tagName;
    if (tag === 'polygon') {
      var pts = el.getAttribute('points').trim().split(/\s+/);
      ctx.beginPath();
      for (var k = 0; k < pts.length; k++) {
        var xy = pts[k].split(',');
        if (k === 0) ctx.moveTo(+xy[0], +xy[1]); else ctx.lineTo(+xy[0], +xy[1]);
      }
      ctx.closePath();
      ctx.stroke();
    } else if (tag === 'rect') {
      ctx.strokeRect(+el.getAttribute('x'), +el.getAttribute('y'),
        +el.getAttribute('width'), +el.getAttribute('height'));
    } else if (tag === 'circle') {
      ctx.beginPath();
      ctx.arc(+el.getAttribute('cx'), +el.getAttribute('cy'),
        +el.getAttribute('r'), 0, Math.PI * 2);
      ctx.stroke();
    }
  }

  function dotMaterial(map) {
    return new THREE.PointsMaterial({
      size: 12,
      map: map,
      vertexColors: true,
      transparent: false,
      alphaTest: 0.5,
      depthWrite: true,
      sizeAttenuation: false
    });
  }

  /* Four classes, mirroring how the 2D figure layers background, standard,
     target and selection — and one Points object per (class, symbol) inside each,
     because a Points material has a single map and a single size.  A class with
     eight symbols costs eight draw calls, not eight times the points.  The fifth
     class carries the isolate rings: keyed by origin class and symbol because
     the ring's radius follows the point it outlines, and bg / fg / tg points
     have three different radii. */
  var HL_ORDER = 1;                      // above every point (0), below plates (2)
  var clouds = {};
  ['bg', 'fg', 'tg', 'sel', 'hl'].forEach(function (key) {
    clouds[key] = { meshes: {}, hits: [] };
  });

  function cloudFor(key, symbol) {
    var mesh = hasOwn(clouds[key].meshes, symbol) ? clouds[key].meshes[symbol] : null;
    if (mesh) return mesh;
    var geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(0), 3));
    geo.setAttribute('color', new THREE.BufferAttribute(new Float32Array(0), 3));
    mesh = new THREE.Points(geo,
      dotMaterial(key === 'sel' ? ringTex
        : key === 'hl' ? hlRingTexture(symbol) : symbolTexture(symbol)));
    if (key === 'hl') {
      // The flat figure lifts the isolated class above every point; here the
      // ring does the same via paint order, not depth (the P60 mechanism).
      mesh.renderOrder = HL_ORDER;
      mesh.material.depthTest = false;
      mesh.material.depthWrite = false;
    } else if (key === 'sel') {
      mesh.renderOrder = HL_ORDER;
      mesh.material.depthTest = false;
      mesh.material.depthWrite = false;
    }
    mesh.frustumCulled = false;
    mesh.visible = false;
    scene.add(mesh);
    Object.defineProperty(clouds[key].meshes, symbol, {
      value: mesh, writable: true, enumerable: true, configurable: true
    });
    return mesh;
  }

  var hitsAll = [];
  var scratch = [0, 0, 0];
  var tmpColor = new THREE.Color();
  var counts = { bg: 0, fg: 0, tg: 0, sel: 0, hl: 0 };
  var symbolCounts = Object.create(null);

  function rebuild() {
    var buckets = {
      bg: Object.create(null),
      fg: Object.create(null),
      tg: Object.create(null),
      sel: Object.create(null),
      hl: Object.create(null)
    };
    var totals = { bg: 0, fg: 0, tg: 0, sel: 0, hl: 0 };
    var order = { bg: [], fg: [], tg: [], sel: [], hl: [] };
    var bySymbol = Object.create(null);
    var widest = 0;
    for (var i = 0; i < points.length; i++) {
      var p = points[i];
      if (!plot._visible(p) || !hasValidPC3(p)) continue;
      worldOf(p, box, scratch);
      var rgb = mixToWhite(plot._color(p), alphaOf(p));
      var r = radiusOf(p);
      var hit = { x: scratch[0], y: scratch[1], z: scratch[2], r: r, c: rgb, idx: p.idx };
      var key = p.is_target ? 'tg' : (isBackgroundPoint(p) ? 'bg' : 'fg');
      var sym = plot._shapeForPoint(p);
      if (!buckets[key][sym]) { buckets[key][sym] = []; order[key].push(sym); }
      buckets[key][sym].push(hit);
      totals[key]++;
      bySymbol[sym] = (bySymbol[sym] || 0) + 1;
      if (plot.state.selected.has(p.idx)) {
        var ring = { x: hit.x, y: hit.y, z: hit.z, r: r + 2.5, idx: p.idx };
        widest = Math.max(widest, ring.r);
        if (!buckets.sel.ring) { buckets.sel.ring = []; order.sel.push('ring'); }
        buckets.sel.ring.push(ring);
        totals.sel++;
      }
      // The isolate ring rides the same predicate the flat figure rings on;
      // the point itself stays in its own cloud, at its own alpha.
      if (plot._highlighted(p)) {
        var rkey = key + ':' + sym;
        if (!buckets.hl[rkey]) { buckets.hl[rkey] = []; order.hl.push(rkey); }
        buckets.hl[rkey].push({ x: hit.x, y: hit.y, z: hit.z, r: r, idx: p.idx });
        totals.hl++;
      }
    }
    // One ring size for the whole selection object; a selected target has to stay
    // inside its ring, so the widest selected point wins.
    selRadius = widest || (plot._pointRadius({ is_target: false }) + 2.5);
    var drawn = [];
    Object.keys(buckets).forEach(function (key) {
      order[key].forEach(function (sym) {
        var list = buckets[key][sym];
        var mesh = cloudFor(key, sym);
        var need = list.length * 3;
        var posAttr = mesh.geometry.getAttribute('position');
        var colAttr = mesh.geometry.getAttribute('color');
        var reuse = !!(posAttr && colAttr
          && posAttr.array.length >= need && colAttr.array.length >= need);
        var pos = reuse ? posAttr.array : new Float32Array(need);
        var col = reuse ? colAttr.array : new Float32Array(need);
        for (var j = 0; j < list.length; j++) {
          pos[j * 3] = list[j].x;
          pos[j * 3 + 1] = list[j].y;
          pos[j * 3 + 2] = list[j].z;
          tmpColor.set(key === 'sel' ? RING_COLOR
            : key === 'hl' ? HL_RING_COLOR : list[j].c);
          col[j * 3] = tmpColor.r;
          col[j * 3 + 1] = tmpColor.g;
          col[j * 3 + 2] = tmpColor.b;
        }
        if (reuse) {
          posAttr.needsUpdate = true;
          colAttr.needsUpdate = true;
          mesh.geometry.setDrawRange(0, list.length);
        } else {
          mesh.geometry.dispose();
          var nextGeo = new THREE.BufferGeometry();
          nextGeo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
          nextGeo.setAttribute('color', new THREE.BufferAttribute(col, 3));
          nextGeo.setDrawRange(0, list.length);
          mesh.geometry = nextGeo;
        }
        mesh.visible = list.length > 0;
        if (key !== 'sel' && key !== 'hl') drawn.push.apply(drawn, list);
      });
      // A symbol can empty out when its population is filtered away; the object
      // stays allocated so toggling the filter back does not rebuild the scene.
      Object.keys(clouds[key].meshes).forEach(function (sym) {
        if (!buckets[key][sym]) clouds[key].meshes[sym].visible = false;
      });
      clouds[key].hits = [].concat.apply([], order[key].map(function (sym) {
        return buckets[key][sym];
      }));
    });
    hitsAll = clouds.bg.hits.concat(clouds.fg.hits, clouds.tg.hits);
    counts = totals;
    symbolCounts = bySymbol;
    // The two layers that ride along with the points rather than being points:
    // both read state that this function has just walked over.
    drawEnvelope();
    buildNames();
    buildCentroidLinks();
  }

  function rebuildSelection() {
    var rings = [];
    var widest = 0;
    for (var i = 0; i < hitsAll.length; i++) {
      var hit = hitsAll[i];
      if (!plot.state.selected.has(hit.idx)) continue;
      var ring = { x: hit.x, y: hit.y, z: hit.z, r: hit.r + 2.5, idx: hit.idx };
      widest = Math.max(widest, ring.r);
      rings.push(ring);
    }
    selRadius = widest || (plot._pointRadius({ is_target: false }) + 2.5);
    clouds.sel.hits = rings;
    counts.sel = rings.length;
    if (!rings.length) {
      if (hasOwn(clouds.sel.meshes, 'ring')) {
        clouds.sel.meshes.ring.visible = false;
        clouds.sel.meshes.ring.geometry.setDrawRange(0, 0);
      }
      return;
    }
    var mesh = cloudFor('sel', 'ring');
    var need = rings.length * 3;
    var posAttr = mesh.geometry.getAttribute('position');
    var colAttr = mesh.geometry.getAttribute('color');
    var reuse = !!(posAttr && colAttr
      && posAttr.array.length >= need && colAttr.array.length >= need);
    var pos = reuse ? posAttr.array : new Float32Array(need);
    var col = reuse ? colAttr.array : new Float32Array(need);
    tmpColor.set(RING_COLOR);
    for (var j = 0; j < rings.length; j++) {
      pos[j * 3] = rings[j].x;
      pos[j * 3 + 1] = rings[j].y;
      pos[j * 3 + 2] = rings[j].z;
      col[j * 3] = tmpColor.r;
      col[j * 3 + 1] = tmpColor.g;
      col[j * 3 + 2] = tmpColor.b;
    }
    if (reuse) {
      posAttr.needsUpdate = true;
      colAttr.needsUpdate = true;
      mesh.geometry.setDrawRange(0, rings.length);
    } else {
      mesh.geometry.dispose();
      var nextGeo = new THREE.BufferGeometry();
      nextGeo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
      nextGeo.setAttribute('color', new THREE.BufferAttribute(col, 3));
      nextGeo.setDrawRange(0, rings.length);
      mesh.geometry = nextGeo;
    }
    mesh.visible = true;
  }

  function eachCloud(fn) {
    ['bg', 'fg', 'tg', 'sel', 'hl'].forEach(function (key) {
      Object.keys(clouds[key].meshes).forEach(function (sym) {
        fn(clouds[key].meshes[sym], key, sym);
      });
    });
  }

  function updateSizes() {
    /* Sizes track the 2D sliders because they read the same helpers, and the
       marker ends up the same physical size as in the flat figure. `size` is in
       CSS pixels: WebGLMaterials.refreshMaterialUniforms sets the shader uniform
       to material.size * renderer.getPixelRatio(), so multiplying by the pixel
       ratio here as well drew every point twice as large. A texture only fills
       REACH/32 of its quad, so the quad carries the matching 32/REACH headroom,
       and a symbol that reaches past its radius (star 1.35 r, x 1.42 r) needs a
       quad that wide. */
    var diameter = {
      bg: plot._pointRadius({ is_modern_background: true }) * 2,
      fg: plot._pointRadius({ is_modern_background: false }) * 2,
      tg: plot._targetRadius() * 2,
      sel: selRadius * 2
    };
    var pad = 32 / REACH;
    eachCloud(function (mesh, key, sym) {
      if (key === 'hl') {
        var nextHl = hlRingTexture(sym);
        if (mesh.material.map !== nextHl) {
          mesh.material.map = nextHl;
          mesh.material.needsUpdate = true;
        }
        // The ring's quad is sized off its own class's radius, with the same
        // outer reach the texture was drawn at (stroke half-width included).
        var cls = sym.split(':')[0], rsym = sym.split(':')[1];
        var rr = cls === 'tg' ? plot._targetRadius()
          : plot._pointRadius({ is_modern_background: cls === 'bg' });
        var outer = (rsym === 'cross' || rsym === 'x') ? rr + 2 + HL_RING_WIDTH / 2
          : rr * extentOf(rsym) + HL_RING_WIDTH / 2;
        mesh.material.size = 2 * outer * pad;
        return;
      }
      if (key !== 'sel') {
        var nextSym = symbolTexture(sym);
        if (mesh.material.map !== nextSym) {
          mesh.material.map = nextSym;
          mesh.material.needsUpdate = true;
        }
      }
      var reach = key === 'sel' ? 1 : (EXTENT[sym] || 1.42);
      mesh.material.size = diameter[key] * reach * pad;
    });
  }

  /* ────────────────────────────────────────────────────────────────
     The 95% envelope: three coordinate-plane rings per class
     ──────────────────────────────────────────────────────────────── */

  /* Which two data columns a ring spans, and which column its plane is pinned
     to: the first entry is the flat figure's own ellipse, the other two carry the
     same statistic into the depth a 2D page cannot show. */
  var PLANES = [{ pair: [0, 1], third: 2 },
    { pair: [0, 2], third: 1 },
    { pair: [1, 2], third: 0 }];

  /* The point clouds draw at three.js's default order, so anything negative here
     is painted before them and covered by them. */
  var RING_ORDER = -1;
  var LEADER_ORDER = -2;

  var ringMeshes = Object.create(null);         // class name -> LineSegments, once
  var ringShapes = { src: null, byName: Object.create(null) };  // vertices, per ellipse cache
  var envClasses = 0;
  var envVertices = 0;

  function meanOf(list) {
    if (!list.length) return 0;
    var s = 0;
    for (var i = 0; i < list.length; i++) s += list[i];
    return s / list.length;
  }

  /* One class's three outlines, in world coordinates.  Built once per class and
     kept until app.js hands back a different ellipse cache — which is exactly
     when the colouring dimension changed and the classes are someone else's. */
  function ringShape(name, cache) {
    if (ringShapes.byName[name]) return ringShapes.byName[name];
    var members = cache.members[name];
    var xs = [], ys = [], zs = [];
    for (var r = 0; r < members.rows.length; r++) {
      var zv = finiteNum(members.rows[r].PC3);
      var xv = finiteNum(members.xs[r]);
      var yv = finiteNum(members.ys[r]);
      if (!isFinite(xv) || !isFinite(yv) || !isFinite(zv)) continue;
      xs.push(xv);
      ys.push(yv);
      zs.push(zv);
    }
    if (!zs.length) {
      ringShapes.byName[name] = { pos: new Float32Array(0), planes: [],
        color: cache.byName[name].color };
      return ringShapes.byName[name];
    }
    var cols = [xs, ys, zs];
    var means = [meanOf(xs), meanOf(ys), meanOf(zs)];
    var pos = new Float32Array(PLANES.length * RING_SEGMENTS * 6);
    var pt = [0, 0];
    var pc = [0, 0, 0];
    var w = [0, 0, 0];
    var planes = [];
    var used = 0;
    for (var pl = 0; pl < PLANES.length; pl++) {
      var pair = PLANES[pl].pair, fixed = PLANES[pl].third;
      // The PC1/PC2 ring is drawn out of the very object the 2D layer drew from,
      // so the two views cannot disagree about the one ellipse they share.
      var e = pl === 0 ? cache.byName[name]
        : plot._pairEllipse(cols[pair[0]], cols[pair[1]]);
      if (!e) continue;                     // degenerate in this plane: draw nothing
      for (var s = 0; s < RING_SEGMENTS; s++) {
        // Closed as segments rather than as a loop: one LineSegments per class is
        // one draw call for all three rings of that class.
        for (var step = 0; step < 2; step++) {
          var t = ((s + step) % RING_SEGMENTS) / RING_SEGMENTS * Math.PI * 2;
          ellipseAt(e, t, pt);
          pc[pair[0]] = pt[0];
          pc[pair[1]] = pt[1];
          pc[fixed] = means[fixed];
          dataToWorld(pc, box, w);
          pos[used++] = w[0]; pos[used++] = w[1]; pos[used++] = w[2];
        }
      }
      planes.push({ plane: AXES[pair[0]] + '/' + AXES[pair[1]], n: e.n,
        meanX: e.meanX, meanY: e.meanY, a: e.a, b: e.b, theta: e.theta });
    }
    ringShapes.byName[name] = { pos: pos.slice(0, used), planes: planes,
      color: cache.byName[name].color };
    return ringShapes.byName[name];
  }

  function ringMesh(name) {
    var mesh = ringMeshes[name];
    if (mesh) return mesh;
    var geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(0), 3));
    mesh = new THREE.LineSegments(geo, new THREE.LineBasicMaterial({
      transparent: false, depthTest: false, depthWrite: false
    }));
    /* Under every sample, which is where the flat figure puts its envelopes: an
       outline that replaces the cloud it describes is wrong in either view.
       That needs the opacity baked into the colour, because a transparent
       material would be queued after the opaque points and would paint over them
       whatever its depth. */
    mesh.renderOrder = RING_ORDER;
    mesh.frustumCulled = false;
    mesh.visible = false;
    scene.add(mesh);
    ringMeshes[name] = mesh;
    return mesh;
  }

  function drawEnvelope() {
    var cache = plot.state.showEllipses ? plot._classEllipses() : null;
    if (cache && ringShapes.src !== cache) {
      Object.keys(ringMeshes).forEach(function (name) {
        var old = ringMeshes[name];
        scene.remove(old);
        old.geometry.dispose();
        old.material.dispose();
        delete ringMeshes[name];
      });
      ringShapes.src = cache;
      ringShapes.byName = Object.create(null);
    }
    var seen = Object.create(null);
    var ink = cache ? plot._ellipseInk() : null;
    envClasses = 0;
    envVertices = 0;
    if (cache) {
      cache.order.forEach(function (name) {
        // Which classes are drawn, and how faintly: the same question the 2D page
        // asks, so the per-row boxes, the hidden rows and the isolated name carry
        // over to the rings without a second copy of any of those rules.
        var style = plot._ellipseStyle(name);
        if (!style || !cache.byName[name]) return;
        var shape = ringShape(name, cache);
        if (!shape.pos.length) return;
        var mesh = ringMesh(name);
        if (mesh.userData.shape !== shape) {
          mesh.geometry.dispose();
          var nextGeo = new THREE.BufferGeometry();
          nextGeo.setAttribute('position',
            new THREE.BufferAttribute(shape.pos, 3));
          mesh.geometry = nextGeo;
          mesh.userData.shape = shape;
        }
        mesh.material.color.set(mixToWhite(shape.color, ink.stroke * style.opacity));
        mesh.visible = true;
        seen[name] = true;
        envClasses++;
        envVertices += shape.pos.length / 3;
      });
    }
    Object.keys(ringMeshes).forEach(function (name) {
      if (!seen[name]) ringMeshes[name].visible = false;
    });
  }

  /* ────────────────────────────────────────────────────────────────
     Target nameplates, and the leader that joins each to its sample
     ──────────────────────────────────────────────────────────────── */

  var labelsOn = true;
  var nameTags = Object.create(null);  // point idx -> { sprite, aspect, wx, wy, wz, r }
  var nameOrder = [];       // idx of every plate this frame has to place
  var nameView = new THREE.Vector3();
  var nameElbow = new THREE.Vector3();
  var namePlate = new THREE.Vector3();
  var leaderPos = null;

  var leaderObj = new THREE.LineSegments(new THREE.BufferGeometry(),
    new THREE.LineBasicMaterial({
      color: LABEL_HEX, transparent: false, depthTest: false, depthWrite: false
    }));
  // Below the rings, and below every point: a leader that blacks out a sample is
  // the mistake the paper figure just made, in a new place.
  leaderObj.renderOrder = LEADER_ORDER;
  leaderObj.frustumCulled = false;
  leaderObj.visible = false;
  leaderObj.geometry.setAttribute('position',
    new THREE.BufferAttribute(new Float32Array(0), 3));
  scene.add(leaderObj);

  function nameTagFor(p) {
    var tag = nameTags[p.idx];
    if (tag) return tag;
    // One canvas per target, kept for the life of the page: a name does not
    // change when the view turns, and re-rasterising 47 of them per frame is how
    // a label layer starts to stutter.
    var text = String(p.target_label || p.sample_id);
    var sprite = textSprite(text, '600', NAME_CANVAS_PX, NAME_PLATE_PX, true);
    scene.add(sprite);
    tag = nameTags[p.idx] = { sprite: sprite, aspect: sprite.userData.aspect,
      text: text };
    return tag;
  }

  function buildNames() {
    nameOrder.length = 0;
    var seen = Object.create(null);
    if (labelsOn) {
      for (var i = 0; i < points.length; i++) {
        var p = points[i];
        if (!p.is_target || !plot._visible(p)) continue;
        if (!hasValidPC3(p)) continue;
        worldOf(p, box, scratch);
        var tag = nameTagFor(p);
        tag.wx = scratch[0]; tag.wy = scratch[1]; tag.wz = scratch[2];
        tag.r = radiusOf(p);
        tag.sprite.visible = true;
        seen[p.idx] = true;
        nameOrder.push(p.idx);
      }
    }
    Object.keys(nameTags).forEach(function (idx) {
      if (!seen[idx]) nameTags[idx].sprite.visible = false;
    });
    var need = nameOrder.length * 6;
    if (!leaderPos || leaderPos.length !== need) {
      leaderPos = new Float32Array(need);
      leaderObj.geometry.dispose();
      var nextLeaderGeo = new THREE.BufferGeometry();
      nextLeaderGeo.setAttribute('position',
        new THREE.BufferAttribute(leaderPos, 3));
      leaderObj.geometry = nextLeaderGeo;
    }
    leaderObj.visible = nameOrder.length > 0;
  }

  /* Where each plate sits and how wide it is both depend on the camera, so this
     runs every frame while buildNames() only runs when the data changes.  A
     screen-fixed sprite keeps its pixel size at any depth: three multiplies the
     sprite scale by the view depth for exactly this case, so the world length
     that buys H pixels is H times the field-of-view factor over the viewport. */
  var nameClip = new THREE.Vector3();

  /* A point in view space to CSS pixels inside the canvas — the same mapping
     screenOf() reaches, kept so the plate and its leader can be measured in the
     units they are specified in. */
  function viewPx(x, y, z, vw, vh) {
    nameClip.set(x, y, z).applyMatrix4(camera.projectionMatrix);
    return { x: (nameClip.x * 0.5 + 0.5) * vw, y: (0.5 - nameClip.y * 0.5) * vh };
  }

  /* Which quadrant a plate is thrown into, tried in this order.  Four candidates
     buy far more readable names than one fixed direction does: in a cluster of
     forty targets a single elbow stacks every plate on the same pixels. */
  var LEAD_DX = [1, 1, -1, -1];
  var LEAD_DY = [-1, 1, 1, -1];      // view space, where +y is up the screen
  var layoutOrder = [];
  var declutter = Object.create(null); // cell key -> 1, rebuilt every frame
  var nameShown = 0, nameHidden = 0;

  /* Occupancy in a grid one plate tall: a name is a handful of cells wide, so
     placing it costs the same whether forty or four hundred are on screen. */
  function rectBusy(x0, y0, x1, y1, cell) {
    var r0 = Math.floor(y0 / cell), r1 = Math.floor(y1 / cell);
    var c0 = Math.floor(x0 / cell), c1 = Math.floor(x1 / cell);
    for (var r = r0; r <= r1; r++) {
      for (var c = c0; c <= c1; c++) if (declutter[c + ':' + r]) return true;
    }
    return false;
  }

  function rectMark(x0, y0, x1, y1, cell) {
    var r0 = Math.floor(y0 / cell), r1 = Math.floor(y1 / cell);
    var c0 = Math.floor(x0 / cell), c1 = Math.floor(x1 / cell);
    for (var r = r0; r <= r1; r++) {
      for (var c = c0; c <= c1; c++) declutter[c + ':' + r] = 1;
    }
  }

  function collapseLeader(tag) {
    var s = tag.slot * 6;
    leaderPos[s] = tag.wx; leaderPos[s + 1] = tag.wy; leaderPos[s + 2] = tag.wz;
    leaderPos[s + 3] = tag.wx; leaderPos[s + 4] = tag.wy; leaderPos[s + 5] = tag.wz;
    tag.sprite.visible = false;
    tag.elbowPx = tag.samplePx;
    tag.platePx = tag.samplePx;
    tag.placed = false;
    nameHidden++;
  }

  function applySceneTheme(forceLight) {
    var dark = !forceLight && isDarkTheme();
    scene.background.set(dark ? 0x141820 : 0xffffff);
    canvas.style.background = dark ? '#141820' : '#fff';
    cageMat.color.set(dark ? 0x3b4658 : 0xd0d7de);
    for (var i = 0; i < axisMats.length; i++) {
      axisMats[i].color.set(dark ? 0x627286 : 0x9aa6b2);
    }
    var txtColor = dark ? '#c9d1d9' : LABEL_HEX;
    for (var j = 0; j < textMats.length; j++) {
      textMats[j].color.set(txtColor);
    }
    if (leaderObj && leaderObj.material) {
      leaderObj.material.color.set(txtColor);
    }
    if (centroidObj && centroidObj.material) {
      centroidObj.material.color.set(centroidColorHex(forceLight));
    }
  }

  function disposeCentroidLines() {
    if (!centroidObj) return;
    scene.remove(centroidObj);
    centroidObj.geometry.dispose();
    centroidObj.material.dispose();
    centroidObj = null;
  }

  function buildCentroidLinks() {
    disposeCentroidLines();
    if (!centroidsOn) return;
    var popAcc = Object.create(null);
    var grpAcc = Object.create(null);
    var targets = [];
    var w = [0, 0, 0];
    for (var i = 0; i < points.length; i++) {
      var p = points[i];
      if (!plot._visible(p) || !hasValidPC3(p)) continue;
      worldOf(p, box, w);
      if (p.is_target) {
        targets.push({ x: w[0], y: w[1], z: w[2] });
      } else {
        var popKey = p.population === null || p.population === undefined ? '' : String(p.population);
        if (popKey !== '') {
          if (!popAcc[popKey]) popAcc[popKey] = { sx: 0, sy: 0, sz: 0, n: 0 };
          popAcc[popKey].sx += w[0];
          popAcc[popKey].sy += w[1];
          popAcc[popKey].sz += w[2];
          popAcc[popKey].n++;
        }
        var grpKey = p.group === null || p.group === undefined ? '' : String(p.group);
        if (grpKey !== '') {
          if (!grpAcc[grpKey]) grpAcc[grpKey] = { sx: 0, sy: 0, sz: 0, n: 0 };
          grpAcc[grpKey].sx += w[0];
          grpAcc[grpKey].sy += w[1];
          grpAcc[grpKey].sz += w[2];
          grpAcc[grpKey].n++;
        }
      }
    }
    var refList = [];
    var popKeys = Object.keys(popAcc);
    for (var pk = 0; pk < popKeys.length; pk++) {
      var pa = popAcc[popKeys[pk]];
      if (pa.n >= 1) refList.push([pa.sx / pa.n, pa.sy / pa.n, pa.sz / pa.n]);
    }
    if (!refList.length) {
      var grpKeys = Object.keys(grpAcc);
      for (var gk = 0; gk < grpKeys.length; gk++) {
        var ga = grpAcc[grpKeys[gk]];
        if (ga.n >= 1) refList.push([ga.sx / ga.n, ga.sy / ga.n, ga.sz / ga.n]);
      }
    }
    if (!targets.length || !refList.length) return;
    var segPos = new Float32Array(targets.length * 6);
    var used = 0;
    for (var ti = 0; ti < targets.length; ti++) {
      var tp = targets[ti];
      var best = null, bestD2 = Infinity;
      for (var ri = 0; ri < refList.length; ri++) {
        var rc = refList[ri];
        var dx = tp.x - rc[0], dy = tp.y - rc[1], dz = tp.z - rc[2];
        var d2 = dx * dx + dy * dy + dz * dz;
        if (d2 < bestD2) { bestD2 = d2; best = rc; }
      }
      if (!best) continue;
      segPos[used++] = tp.x; segPos[used++] = tp.y; segPos[used++] = tp.z;
      segPos[used++] = best[0]; segPos[used++] = best[1]; segPos[used++] = best[2];
    }
    if (!used) return;
    var geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(segPos.slice(0, used), 3));
    var mat = new THREE.LineBasicMaterial({
      color: centroidColorHex(false),
      transparent: false,
      depthTest: false,
      depthWrite: false
    });
    centroidObj = new THREE.LineSegments(geo, mat);
    centroidObj.renderOrder = LEADER_ORDER;
    centroidObj.frustumCulled = false;
    scene.add(centroidObj);
  }

  function layoutNames() {
    nameShown = 0; nameHidden = 0;
    if (!nameOrder.length) { leaderObj.visible = false; return; }
    var vh = canvas.clientHeight || plot.svg.clientHeight || 650;
    var vw = canvas.clientWidth || plot.svg.clientWidth || 900;
    var perPx = 2 * Math.tan(camera.fov * (Math.PI / 360)) / vh;
    var ortho = projMode === 'ortho';
    if (ortho) perPx = (camera.top - camera.bottom) / vh;
    var plate = NAME_PLATE_PX * perPx;
    declutter = Object.create(null);
    layoutOrder.length = 0;
    for (var i = 0; i < nameOrder.length; i++) {
      var tag = nameTags[nameOrder[i]];
      tag.slot = i;
      nameView.set(tag.wx, tag.wy, tag.wz).applyMatrix4(camera.matrixWorldInverse);
      tag.depth = -nameView.z;
      tag.vx = nameView.x; tag.vy = nameView.y; tag.vz = nameView.z;
      // three multiplies an off-attenuation sprite's scale by the view depth, so
      // the depth cancels: this is the pixel size the plate will paint at.
      tag.wPx = plate * tag.aspect / perPx;
      tag.hPx = NAME_PLATE_PX;
      tag.sprite.scale.set(plate * tag.aspect, plate, 1);
      tag.samplePx = viewPx(tag.vx, tag.vy, tag.vz, vw, vh);
      // At the closest allowed zoom a cube corner is behind the camera; a plate
      // for it would mirror across the eye, so it and its leader are dropped.
      if (tag.depth > camera.near) layoutOrder.push(nameOrder[i]);
      else collapseLeader(tag);
    }
    // The front of the cloud owns the pixels it covers, so nearer names win a
    // collision and turning the view hands the floor to whoever came forward.
    layoutOrder.sort(function (a, b) {
      return nameTags[a].depth - nameTags[b].depth;
    });
    for (var k = 0; k < layoutOrder.length; k++) {
      var t = nameTags[layoutOrder[k]];
      var up = ortho ? perPx : perPx * t.depth;  // world units per CSS px, here
      var wide = plate * t.aspect;
      var placed = false;
      for (var q = 0; q < NAME_RINGS && !placed; q++) {
        var run = (t.r + NAME_LEAD_PX + q * NAME_STEP_PX) * up;
        for (var d = 0; d < 4 && !placed; d++) {
          var ex = t.vx + LEAD_DX[d] * run;
          var ey = t.vy + LEAD_DY[d] * run;
          var cx = ex + LEAD_DX[d] * (NAME_GAP_PX * up + wide / 2);
          var pc = viewPx(cx, ey, t.vz, vw, vh);
          var x0 = pc.x - t.wPx / 2, x1 = pc.x + t.wPx / 2;
          var y0 = pc.y - t.hPx / 2, y1 = pc.y + t.hPx / 2;
          // A plate hanging off the edge paints nothing, so it must not be
          // allowed to spend the cell it would have claimed.
          if (x0 < 0 || y0 < 0 || x1 > vw || y1 > vh) continue;
          if (rectBusy(x0, y0, x1, y1, NAME_PLATE_PX)) continue;
          rectMark(x0, y0, x1, y1, NAME_PLATE_PX);
          nameElbow.set(ex, ey, t.vz).applyMatrix4(camera.matrixWorld);
          var s = t.slot * 6;
          leaderPos[s] = t.wx; leaderPos[s + 1] = t.wy; leaderPos[s + 2] = t.wz;
          leaderPos[s + 3] = nameElbow.x; leaderPos[s + 4] = nameElbow.y;
          leaderPos[s + 5] = nameElbow.z;
          namePlate.set(cx, ey, t.vz).applyMatrix4(camera.matrixWorld);
          t.sprite.position.copy(namePlate);
          t.sprite.visible = true;
          t.elbowPx = viewPx(ex, ey, t.vz, vw, vh);
          t.platePx = pc;
          t.dir = d;
          t.ring = q;
          t.placed = true;
          placed = true;
          nameShown++;
        }
      }
      if (!placed) collapseLeader(t);
    }
    leaderObj.geometry.attributes.position.needsUpdate = true;
    leaderObj.visible = nameShown > 0;
  }

  /* ────────────────────────────────────────────────────────────────
     Camera, sizing, the frame
     ──────────────────────────────────────────────────────────────── */

  function placeCamera() {
    var cp = Math.cos(pitch);
    var camDist = projMode === 'ortho' ? Math.max(dist, 6) : dist;
    if (projMode === 'ortho') syncOrthoFrustum();
    camera.position.set(
      orbitTarget[0] + camDist * cp * Math.sin(yaw),
      orbitTarget[1] + camDist * Math.sin(pitch),
      orbitTarget[2] + camDist * cp * Math.cos(yaw)
    );
    camera.up.set(0, 1, 0);
    camera.lookAt(orbitTarget[0], orbitTarget[1], orbitTarget[2]);
    camera.updateMatrixWorld();
    camera.matrixWorldInverse.copy(camera.matrixWorld).invert();
  }

  var lastSize = { w: 0, h: 0, dpr: 0 };

  function updateNoteOffset() {
    if (mode !== '3d') return;
    var host = plot.svg.parentNode;
    var hostRect = host.getBoundingClientRect();
    var topBottom = 0;
    var panels = document.querySelectorAll('#legend > .legendPanel');
    for (var i = 0; i < panels.length; i++) {
      var pr = panels[i].getBoundingClientRect();
      if (!pr.width || !pr.height) continue;
      if (pr.top - hostRect.top < Math.max(80, hostRect.height * 0.25)) {
        topBottom = Math.max(topBottom, pr.bottom - hostRect.top);
      }
    }
    var targetTop = topBottom > 0 ? topBottom + 6 : 6;
    if (hostRect.height > 120) {
      targetTop = Math.min(targetTop, hostRect.height - 100);
    }
    note.style.top = Math.max(6, Math.round(targetTop)) + 'px';
  }

  function resize() {
    var w = canvas.clientWidth || plot.svg.clientWidth || 900;
    var h = canvas.clientHeight || plot.svg.clientHeight || 650;
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (w !== lastSize.w || h !== lastSize.h || dpr !== lastSize.dpr) {
      lastSize.w = w;
      lastSize.h = h;
      lastSize.dpr = dpr;
      if (renderer) {
        renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
        renderer.setSize(w, h, false);
      }
      perspCamera.aspect = w / Math.max(1, h);
      perspCamera.updateProjectionMatrix();
      syncOrthoFrustum(w, h);
    }
    updateNoteOffset();
  }

  var pendingFrame = 0;
  var draws = 0;

  function render() {
    if (mode !== '3d' || contextLost) return;
    resize();
    placeCamera();
    if (dirty) { rebuild(); dirty = false; }
    updateSizes();
    layoutNames();
    if (renderer) { renderer.render(scene, camera); draws++; }
  }

  /* Input arrives far faster than the screen repaints — a 1000 Hz mouse fires
     about sixteen pointermove events per frame — so the draws are coalesced into
     one per animation frame, the same way app.js coalesces the 2D redraw. The
     camera still turns immediately: hover and click read its matrices, and a chip
     one frame behind the cursor is worse than a picture one frame behind. */
  function scheduleRender() {
    placeCamera();
    if (document.hidden) { render(); return; }   // rAF does not run in a hidden tab
    if (pendingFrame) return;
    pendingFrame = requestAnimationFrame(function () {
      pendingFrame = 0;
      render();
    });
  }

  /* Drop a queued frame and draw now — what the PNG export needs, because
     toDataURL reads whatever is in the buffer at that instant. */
  function flushRender() {
    if (pendingFrame) {
      cancelAnimationFrame(pendingFrame);
      pendingFrame = 0;
    }
    render();
  }

  /* ────────────────────────────────────────────────────────────────
     Address bar.  app.js owns the fragment, so the 3D view rides along as one
     extra key that only appears while the scene is showing:
     #d3=yaw,pitch,dist,names — its presence is what asks for the 3D view, and
     the last field is the nameplate switch (1 on, 0 off).
     ──────────────────────────────────────────────────────────────── */

  function round6(v) { return String(Math.round(v * 1e6) / 1e6); }

  var baseEncode = plot._encodeState.bind(plot);
  plot._encodeState = function () {
    var s = baseEncode();
    if (mode !== '3d') return s;
    return s + '&d3=' + [round6(yaw), round6(pitch), round6(dist),
      labelsOn ? 1 : 0].join(',');
  };

  function readD3(raw) {
    var parts = String(raw || '').replace(/^#/, '').split('&');
    for (var i = 0; i < parts.length; i++) {
      if (parts[i].indexOf('d3=') !== 0) continue;
      var n = parts[i].slice(3).split(',').map(parseFloat);
      // Three numbers are the whole of the older form; a fourth is accepted only
      // when it is a number at all, so a damaged address keeps the view.
      if (n.length < 3 || n.length > 4 || !n.slice(0, 3).every(isFinite)) return;
      yaw = wrapYaw(n[0]);
      pitch = clamp(n[1], -PITCH_LIMIT, PITCH_LIMIT);
      dist = clamp(n[2], MIN_DIST, MAX_DIST);
      if (isFinite(n[3])) labelsOn = n[3] !== 0;
      paintLabelButton();
      setMode('3d', true);
      return;
    }
  }

  // Suppress 2D spring travel while the 3D scene is active.
  plot._suppressViewTravel = function () { return mode === '3d'; };

  function updateStatusBar3d() {
    var el = document.getElementById('statusBar');
    if (!el) return;
    var hl = plot.state.highlightGroup || plot.state.highlightPop
      || (plot.state.highlightTarget ? 'Target' : null);
    el.innerHTML = '<span><b>' + points.length + '</b> points</span>'
      + '<span><b>' + plot.state.selected.size + '</b> selected</span>'
      + (hl ? '<span class="hl-note">isolated: <b>' + esc(String(hl))
          + '</b> — click the name again, or Esc</span>' : '')
      + '<span>3D view — 1:1:1 shared scale</span>'
      + '<span>PC1 [' + box.lo[0].toFixed(3) + ', ' + box.hi[0].toFixed(3) + ']'
      + ' &middot; PC2 [' + box.lo[1].toFixed(3) + ', ' + box.hi[1].toFixed(3) + ']'
      + ' &middot; PC3 [' + box.lo[2].toFixed(3) + ', ' + box.hi[2].toFixed(3) + ']</span>';
  }

  var baseUpdateStatus = plot._updateStatus ? plot._updateStatus.bind(plot) : null;
  if (baseUpdateStatus) {
    plot._updateStatus = function () {
      if (mode === '3d') { updateStatusBar3d(); return; }
      baseUpdateStatus();
    };
  }

  // draw() is the one function every control change passes through, and app.js
  // never calls it from inside itself, so shadowing it on the instance is the
  // cheapest honest signal that colours, sizes or visibility moved.
  var baseDraw = plot.draw.bind(plot);
  plot.draw = function () {
    baseDraw();
    dirty = true;
    render();
  };

  /* Three outlets of the flat page were written before a third axis existed, so
     they stop at PC2. All three are patched here rather than in app.js because
     this file is only inlined when PC3 actually travels — a 2D-only page keeps
     its current bytes either way. */

  var baseTooltip = plot._showTooltip.bind(plot);
  plot._showTooltip = function (p, clientX, clientY) {
    baseTooltip(p, clientX, clientY);
    if (p.PC3 === undefined) return;
    var pc3 = finiteNum(p.PC3);
    if (!isFinite(pc3)) return;
    plot.tip.insertAdjacentHTML('beforeend',
      '<div class="tipRow"><span>PC3</span><em>' + pc3.toFixed(5) + '</em></div>');
    // app.js placed the chip for its own height; the extra row can push it past
    // the bottom edge, so clamp vertically and leave the horizontal choice alone.
    var host = plot.tip.parentNode.getBoundingClientRect();
    var top = parseFloat(plot.tip.style.top);
    var h = plot.tip.offsetHeight;
    if (top + h > host.height - 4) {
      plot.tip.style.top = Math.max(2, host.height - 4 - h) + 'px';
    }
  };

  var baseUpdateSelected = plot._updateSelected.bind(plot);
  plot._updateSelected = function () {
    baseUpdateSelected();
    if (!plot.p.points.length || plot.p.points[0].PC3 === undefined) return;
    // The sidebar list is the same selection the export writes, in the same
    // column order, so a reader can paste it next to the CSV.
    var lines = [];
    plot.state.selected.forEach(function (i) {
      var p = plot.p.points[i];
      lines.push(p.sample_id + '\t' + p.population + '\t' + p.group
        + '\t' + p.PC1 + '\t' + p.PC2 + '\t' + p.PC3);
    });
    document.getElementById('selected').textContent = lines.join('\n');
  };

  // The analysis context quotes the third axis with the same string the scene
  // puts on its own axis, so the two cannot drift apart.
  var baseAxisLabels = plot._contextAxisLabels.bind(plot);
  plot._contextAxisLabels = function () {
    var labels = baseAxisLabels();
    if (plot.p.points.length && plot.p.points[0].PC3 !== undefined) {
      labels.push(plot.p.zLabel);
    }
    return labels;
  };

  var csvBtn = document.getElementById('exportSelected');
  if (csvBtn && plot.p.points.length && plot.p.points[0].PC3 !== undefined) {
    // app.js hardcodes the five-column header and its download() is private to
    // that module, so the whole handler is replaced.  `csvBtn`, not `exportBtn`:
    // that name already belongs to the 3D PNG button above.
    csvBtn.onclick = plot._safe(function () {
      var rows = [];
      plot.state.selected.forEach(function (i) {
        rows.push(plot.p.points[i]);
      });
      var csv = 'sample_id,population,group,PC1,PC2,PC3\n'
        + rows.map(function (p) {
            return [p.sample_id, p.population, p.group, p.PC1, p.PC2, p.PC3]
              .map(function (v, idx) {
                var s = String(v === null || v === undefined ? '' : v);
                var isNumeric = (typeof v === 'number' && isFinite(v))
                  || (idx >= 3 && s !== '' && isFinite(Number(s)));
                if (!isNumeric && /^[=+\-@\t\r]/.test(s)) s = "'" + s;
                return '"' + s.replaceAll('"', '""') + '"';
              }).join(',');
          }).join('\n');
      var a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv' }));
      a.download = plot.p.project + '_selected.csv';
      document.body.appendChild(a);
      a.click();
      setTimeout(function () {
        URL.revokeObjectURL(a.href);
        a.remove();
      }, 400);
    });
  }

  /* ────────────────────────────────────────────────────────────────
     Mode switch
     ──────────────────────────────────────────────────────────────── */

  function setMode(next, quiet) {
    if (next === '3d') ensureRenderer();
    if (next === '3d' && !renderer) {
      note.style.display = 'block';
      note.textContent = 'This browser could not create a WebGL context, so the 3D '
        + 'view is unavailable here. The PC3 column and the report PDF\'s three-view '
        + 'page do not need WebGL; the flat figure is untouched.';
      toggle.disabled = true;
      return;
    }
    mode = next;
    var on = mode === '3d';
    canvas.style.display = on ? 'block' : 'none';
    note.style.display = on ? 'block' : 'none';
    bar.style.display = on ? 'flex' : 'none';
    if (on && !contextLost) note.textContent = DEFAULT_NOTE_TEXT;
    exportBtn.disabled = !on || contextLost;
    labelBtn.disabled = !on;
    toggle.classList[on ? 'add' : 'remove']('on');
    toggle.setAttribute('aria-pressed', on ? 'true' : 'false');
    toggle.textContent = on ? '2D view' : '3D view';
    // The SVG keeps its box — visibility, not display — so plot._plotFrame() goes
    // on measuring the figure the 2D view would have drawn.
    plot.svg.style.visibility = on ? 'hidden' : 'visible';
    if (on) {
      // The 2D travel loop keeps its own frame clock: visibility:hidden does
      // not pause requestAnimationFrame, so without this the hidden SVG would
      // be cleared and rebuilt on every frame until the spring settled.  Adopt
      // the frame the reader last saw, so switching back to 2D resumes there
      // instead of jumping to a destination nobody watched it reach.
      if (plot._stopViewTravel) plot._stopViewTravel();
      applySceneTheme(false);
      updateNoteOffset();
      updateStatusBar3d();
      dirty = true;
      render();
      if (!quiet) canvas.focus();
    } else {
      plot.tip.style.display = 'none';
      plot.draw();
    }
    plot._scheduleHashWrite();
  }

  toggle.onclick = function () { setMode(mode === '3d' ? '2d' : '3d'); };

  function paintLabelButton() {
    labelBtn.classList[labelsOn ? 'add' : 'remove']('on');
    labelBtn.setAttribute('aria-pressed', labelsOn ? 'true' : 'false');
  }

  labelBtn.onclick = function () {
    labelsOn = !labelsOn;
    paintLabelButton();
    // The plates are chosen with the clouds, so this has to go through a rebuild
    // rather than just a redraw — and a rebuild is what empties the scene when
    // the switch turns them off.
    dirty = true;
    render();
    plot._scheduleHashWrite();
  };

  orthoBtn.onclick = function () {
    setProjection(projMode === 'ortho' ? 'persp' : 'ortho');
  };

  function snapAxisView(nextYaw, nextPitch) {
    yaw = wrapYaw(nextYaw);
    pitch = clamp(nextPitch, -PITCH_LIMIT, PITCH_LIMIT);
    if (mode === '3d') render();
    plot._scheduleHashWrite();
  }

  xyBtn.onclick = function () { snapAxisView(0, 0); };
  xzBtn.onclick = function () { snapAxisView(0, -PITCH_LIMIT); };
  yzBtn.onclick = function () { snapAxisView(Math.PI / 2, 0); };
  isoBtn.onclick = function () { resetView(); };

  centroidBtn.onclick = function () {
    centroidsOn = !centroidsOn;
    centroidBtn.classList[centroidsOn ? 'add' : 'remove']('on');
    centroidBtn.setAttribute('aria-pressed', centroidsOn ? 'true' : 'false');
    buildCentroidLinks();
    if (mode === '3d') render();
  };

  /* ────────────────────────────────────────────────────────────────
     Interaction
     ──────────────────────────────────────────────────────────────── */

  var drag = null;

  canvas.addEventListener('pointerdown', function (ev) {
    if (ev.button !== 0 || mode !== '3d' || drag) return;
    drag = { id: ev.pointerId, x: ev.clientX, y: ev.clientY, moved: 0 };
    try { canvas.setPointerCapture(ev.pointerId); } catch (e) { /* older engines */ }
    canvas.classList.add('dragging');
  });

  canvas.addEventListener('pointermove', function (ev) {
    if (mode !== '3d') return;
    if (drag) {
      if (ev.pointerId !== drag.id) return;
      var dx = ev.clientX - drag.x, dy = ev.clientY - drag.y;
      drag.x = ev.clientX; drag.y = ev.clientY;
      drag.moved += Math.abs(dx) + Math.abs(dy);
      yaw = wrapYaw(yaw + dx * ROTATE_PER_PX);
      pitch = clamp(pitch + dy * ROTATE_PER_PX, -PITCH_LIMIT, PITCH_LIMIT);
      scheduleRender();
      plot._scheduleHashWrite();
      return;
    }
    hover(ev);
  });

  function endDrag(ev) {
    if (!drag || ev.pointerId !== drag.id) return;
    canvas.classList.remove('dragging');
    // A press that never moved was a click on a point, not a rotation.
    if (drag.moved < 4 && ev.type === 'pointerup') selectUnder(ev);
    drag = null;
  }

  canvas.addEventListener('pointerup', endDrag);
  canvas.addEventListener('pointercancel', endDrag);
  canvas.addEventListener('pointerleave', function () {
    if (!drag) plot.tip.style.display = 'none';
  });

  canvas.addEventListener('wheel', function (ev) {
    if (mode !== '3d') return;
    ev.preventDefault();
    dist = clamp(dist * Math.exp(ev.deltaY * 0.0012), MIN_DIST, MAX_DIST);
    scheduleRender();
    plot._scheduleHashWrite();
  }, { passive: false });

  canvas.addEventListener('dblclick', function (ev) {
    if (mode !== '3d') return;
    var h = hitUnder(ev);
    if (!h) { resetView(); return; }
    if (ev.shiftKey) {
      var clicked = points[h.idx];
      var byPop = plot.state.colorBy === 'population';
      var cls = byPop ? clicked.population : clicked.group;
      var sx = 0, sy = 0, sz = 0, n = 0;
      var wc = [0, 0, 0];
      for (var i = 0; i < points.length; i++) {
        var p = points[i];
        if (!plot._visible(p) || !hasValidPC3(p)) continue;
        if ((byPop ? p.population : p.group) !== cls) continue;
        worldOf(p, box, wc);
        sx += wc[0]; sy += wc[1]; sz += wc[2]; n++;
      }
      if (n > 0) orbitTarget = [sx / n, sy / n, sz / n];
      else orbitTarget = [h.x, h.y, h.z];
    } else {
      orbitTarget = [h.x, h.y, h.z];
    }
    scheduleRender();
    plot._scheduleHashWrite();
  });

  function resetView() {
    yaw = DEF_YAW; pitch = DEF_PITCH; dist = DEF_DIST;
    orbitTarget = [0, 0, 0];
    render();
    plot._scheduleHashWrite();
  }

  canvas.addEventListener('keydown', function (ev) {
    if (mode !== '3d') return;
    var step = 0.12;
    var used = true;
    if (ev.key === 'ArrowLeft') yaw = wrapYaw(yaw - step);
    else if (ev.key === 'ArrowRight') yaw = wrapYaw(yaw + step);
    else if (ev.key === 'ArrowUp') pitch = clamp(pitch + step, -PITCH_LIMIT, PITCH_LIMIT);
    else if (ev.key === 'ArrowDown') pitch = clamp(pitch - step, -PITCH_LIMIT, PITCH_LIMIT);
    else if (ev.key === '+' || ev.key === '=') dist = clamp(dist * 0.85, MIN_DIST, MAX_DIST);
    else if (ev.key === '-' || ev.key === '_') dist = clamp(dist * 1.18, MIN_DIST, MAX_DIST);
    else if (ev.key === '0') resetView();
    else if (ev.key === 'Escape') {
      var isolated = !!(plot.state.highlightGroup || plot.state.highlightPop
        || plot.state.highlightTarget);
      if (isolated) return;
      if (plot.state.selected.size > 0) {
        ev.stopPropagation();
        plot.state.selected.clear();
        plot._updateSelected();
        rebuildSelection();
        updateStatusBar3d();
      } else {
        used = false;
      }
    } else used = false;
    if (used) {
      ev.preventDefault();
      scheduleRender();
      plot._scheduleHashWrite();
    }
  });

  function hitUnder(ev) {
    var rect = canvas.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return null;
    var i = pickPoint(hitsAll, camera.matrixWorldInverse, camera.projectionMatrix,
      ev.clientX - rect.left, ev.clientY - rect.top, rect.width, rect.height,
      camera.near);
    return i < 0 ? null : hitsAll[i];
  }

  /* Screen position of one drawn point, in client coordinates. */
  function screenOf(idx) {
    for (var i = 0; i < hitsAll.length; i++) {
      if (hitsAll[i].idx !== idx) continue;
      var view = new THREE.Vector3(hitsAll[i].x, hitsAll[i].y, hitsAll[i].z)
        .applyMatrix4(camera.matrixWorldInverse);
      if (view.z >= -camera.near) return null;
      var clip = view.applyMatrix4(camera.projectionMatrix);
      var rect = canvas.getBoundingClientRect();
      return {
        x: rect.left + (clip.x * 0.5 + 0.5) * rect.width,
        y: rect.top + (0.5 - clip.y * 0.5) * rect.height
      };
    }
    return null;
  }

  function safeCssColor(c) {
    var s = String(c || '').trim();
    if (/^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$/.test(s)) return s;
    if (/^rgba?\(\s*\d{1,3}(?:\.\d+)?\s*,\s*\d{1,3}(?:\.\d+)?\s*,\s*\d{1,3}(?:\.\d+)?(?:\s*,\s*(?:0|1|0?\.\d+))?\s*\)$/i.test(s)) return s;
    if (/^[a-zA-Z]{1,32}$/.test(s)) return s;
    return '#999999';
  }

  function fmtCoord(v) {
    var n = finiteNum(v);
    return isFinite(n) ? n.toFixed(5) : 'n/a';
  }

  function hover(ev) {
    var h = hitUnder(ev);
    if (!h) { plot.tip.style.display = 'none'; return; }
    var p = points[h.idx];
    // Its own chip and rows: the 2D chip has no PC3 line, and the third
    // coordinate is the whole reason the cursor is here.
    plot.tip.innerHTML = '<div class="tipHead">'
      + '<span class="tipChip" style="background:' + safeCssColor(plot._color(p)) + '"></span>'
      + '<b>' + esc(p.sample_id) + '</b>'
      + (p.is_target ? '<span class="tipTag">target</span>' : '')
      + '</div>'
      + '<div class="tipRow"><span>group</span><em>' + esc(p.group) + '</em></div>'
      + '<div class="tipRow"><span>population</span><em>' + esc(p.population) + '</em></div>'
      + '<div class="tipRow"><span>PC1</span><em>' + fmtCoord(p.PC1) + '</em></div>'
      + '<div class="tipRow"><span>PC2</span><em>' + fmtCoord(p.PC2) + '</em></div>'
      + '<div class="tipRow"><span>PC3</span><em>' + fmtCoord(p.PC3) + '</em></div>';
    plot.tip.style.display = 'block';
    var host = plot.tip.parentNode.getBoundingClientRect();
    var x = ev.clientX - host.left + 12, y = ev.clientY - host.top + 12;
    if (x + plot.tip.offsetWidth > host.width - 4) {
      x = ev.clientX - host.left - plot.tip.offsetWidth - 12;
    }
    if (y + plot.tip.offsetHeight > host.height - 4) {
      y = ev.clientY - host.top - plot.tip.offsetHeight - 12;
    }
    plot.tip.style.left = Math.max(2, x) + 'px';
    plot.tip.style.top = Math.max(2, y) + 'px';
  }

  function selectUnder(ev) {
    var h = hitUnder(ev);
    if (!h) return;
    if (plot.state.selected.has(h.idx)) plot.state.selected.delete(h.idx);
    else plot.state.selected.add(h.idx);
    plot._updateSelected();
    if (mode === '3d') {
      rebuildSelection();
      updateStatusBar3d();
      scheduleRender();
    } else {
      plot.draw();               // the 2D view keeps the same selection set
    }
  }

  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  /* ────────────────────────────────────────────────────────────────
     Export and resize
     ──────────────────────────────────────────────────────────────── */

  exportBtn.onclick = function () {
    if (mode !== '3d' || !renderer || contextLost) return;
    var wasDark = isDarkTheme();
    if (wasDark) applySceneTheme(true);
    flushRender();
    if (renderer.getContext && renderer.getContext().isContextLost()) {
      if (wasDark) { applySceneTheme(false); flushRender(); }
      window.alert('3D PNG export failed: WebGL context is lost.');
      return;
    }
    try {
      var a = document.createElement('a');
      a.href = canvas.toDataURL('image/png');
      a.download = (PAYLOAD.project || 'pca') + '_3d_view.png';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
    } catch (e) {
      window.alert('3D PNG export failed: ' + e.message);
    } finally {
      if (wasDark) { applySceneTheme(false); flushRender(); }
    }
  };

  // Dragging a window edge fires this continuously; one draw per frame is enough.
  window.addEventListener('resize', scheduleRender);

  var themeObs = null;
  if (typeof MutationObserver !== 'undefined' && document.documentElement) {
    themeObs = new MutationObserver(function () {
      applySceneTheme(false);
      if (mode === '3d') {
        dirty = true;
        scheduleRender();
      }
    });
    themeObs.observe(document.documentElement, {
      attributes: true, attributeFilter: ['data-theme']
    });
  }

  /* ────────────────────────────────────────────────────────────────
     Boot
     ──────────────────────────────────────────────────────────────── */

  applySceneTheme(false);
  readD3(location.hash);
  dirty = true;
  if (mode === '3d') render();

  // Published for verification and for anything that wants to drive the scene
  // from outside — the same reason app.js publishes window.plot.
  window.pca3d = {
    scene: scene,
    camera: camera,
    canvas: canvas,
    renderer: renderer,
    box: box,
    counts: function () { return counts; },
    // Which symbol drew how many points, and which objects the scene holds — the
    // readout that proves the 3D shapes come from the 2D figure rather than a
    // copy of it.
    symbols: function () { return symbolCounts; },
    clouds: function () {
      var out = {};
      eachCloud(function (mesh, key, sym) {
        var img = mesh.material.map && mesh.material.map.image;
        var ink = -1;
        if (img && img.getContext) {
          // Non-transparent pixels of this symbol's texture: the readout that
          // distinguishes a disc from a cross without anyone eyeballing a
          // screenshot.
          var d = img.getContext('2d').getImageData(0, 0, img.width, img.height).data;
          ink = 0;
          for (var i = 3; i < d.length; i += 4) if (d[i] > 127) ink++;
        }
        var posAttr = mesh.geometry.getAttribute('position');
        out[key + '/' + sym] = { visible: mesh.visible, size: mesh.material.size,
          points: Math.min(posAttr.count, mesh.geometry.drawRange.count), ink: ink };
      });
      return out;
    },
    stats: function () { return { draws: draws, queued: pendingFrame > 0 }; },
    // Which classes the envelope layer is inked for, and the data-space numbers
    // every ring was built from.  Each class's first plane is the very object the
    // 2D page drew, so these figures can be laid next to its <ellipse> attributes.
    envelopes: function () {
      var ec = plot._classEllipses();
      var out = { requested: !!plot.state.showEllipses, classes: envClasses,
        vertices: envVertices, dim: ec ? ec.dim : null, byName: {} };
      Object.keys(ringMeshes).forEach(function (name) {
        var mesh = ringMeshes[name];
        if (!mesh.visible) return;
        var shape = ringShapes.byName[name];
        out.byName[name] = { planes: shape.planes, vertices: shape.pos.length / 3,
          color: shape.color, ink: '#' + mesh.material.color.getHexString(),
          order: mesh.renderOrder, depthTest: mesh.material.depthTest,
          transparent: mesh.material.transparent,
          drawn: mesh.geometry.getAttribute('position').count };
      });
      return out;
    },
    names: function () {
      var out = { on: labelsOn, count: nameOrder.length, shown: nameShown,
        hidden: nameHidden, leaderVisible: leaderObj.visible,
        // Every target has a leader slot, placed or not: an unplaced one is
        // collapsed to a point, which is what draws nothing.
        leaderVertices: leaderPos ? leaderPos.length / 3 : 0, tags: [] };
      for (var i = 0; i < nameOrder.length; i++) {
        var t = nameTags[nameOrder[i]];
        out.tags.push({ idx: nameOrder[i], text: t.text, visible: t.sprite.visible,
          placed: !!t.placed, dir: t.dir, ring: t.ring,
          samplePx: t.samplePx, elbowPx: t.elbowPx, platePx: t.platePx,
          wPx: t.wPx, hPx: t.hPx, world: [t.wx, t.wy, t.wz],
          order: t.sprite.renderOrder,
          screenFixed: t.sprite.material.sizeAttenuation === false });
      }
      return out;
    },
    // Who paints under whom.  The point clouds sit at the default order, so a
    // negative number here is a layer the samples are drawn over — which is how
    // the flat figure puts an envelope or a leader under what it describes.
    layers: function () {
      var pointOrder = null;
      eachCloud(function (mesh) {
        if (pointOrder === null) pointOrder = mesh.renderOrder;
      });
      var plateOrder = nameOrder.length
        ? nameTags[nameOrder[0]].sprite.renderOrder : null;
      return { points: pointOrder, rings: RING_ORDER, leaders: LEADER_ORDER,
        plates: plateOrder, hl: HL_ORDER, ink: plot._ellipseInk() };
    },
    labelsOn: function () { return labelsOn; },
    setLabelsOn: function (v) {
      labelsOn = !!v;
      paintLabelButton();
      dirty = true;
      render();
      plot._scheduleHashWrite();
      return labelsOn;
    },
    view: function () { return { yaw: yaw, pitch: pitch, dist: dist, mode: mode }; },
    setView: function (y, p, d) {
      if (isFinite(y)) yaw = wrapYaw(y);
      if (isFinite(p)) pitch = clamp(p, -PITCH_LIMIT, PITCH_LIMIT);
      if (isFinite(d) && d > 0) dist = clamp(d, MIN_DIST, MAX_DIST);
      render();
      // An external view change is as shareable as a dragged one.
      plot._scheduleHashWrite();
    },
    setMode: setMode,
    screenOf: screenOf,
    rebuild: rebuild,
    hits: function () { return hitsAll; },
    // The hover/click hit test, drivable without synthesising a PointerEvent.
    hitAt: function (clientX, clientY) {
      return hitUnder({ clientX: clientX, clientY: clientY });
    },
    constants: {
      DEF_YAW: DEF_YAW, DEF_PITCH: DEF_PITCH, DEF_DIST: DEF_DIST,
      MIN_DIST: MIN_DIST, MAX_DIST: MAX_DIST, PITCH_LIMIT: PITCH_LIMIT,
      DIM_ALPHA: DIM_ALPHA, RING_COLOR: RING_COLOR, REACH: REACH,
      HL_RING_COLOR: HL_RING_COLOR, HL_RING_WIDTH: HL_RING_WIDTH, HL_ORDER: HL_ORDER,
      RING_SEGMENTS: RING_SEGMENTS, RING_ORDER: RING_ORDER,
      LEADER_ORDER: LEADER_ORDER, NAME_GLYPH_PX: NAME_GLYPH_PX,
      NAME_CANVAS_PX: NAME_CANVAS_PX, NAME_PLATE_PX: NAME_PLATE_PX,
      NAME_LEAD_PX: NAME_LEAD_PX, NAME_GAP_PX: NAME_GAP_PX
    },
    mixToWhite: mixToWhite,
    worldOf: function (p) { return worldOf(p, box, [0, 0, 0]); },
    dataToWorld: function (pc) { return dataToWorld(pc, box, [0, 0, 0]); },
    ellipseAt: ellipseAt,
    pickPoint: pickPoint
  };
})();
