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
  var LABEL_HEX = '#3b4652';

  var AXES = ['PC1', 'PC2', 'PC3'];
  var box = dataBox(points);
  var yaw = DEF_YAW, pitch = DEF_PITCH, dist = DEF_DIST;
  var mode = '2d';
  var dirty = true;
  var pixelRatio = 1;
  var selRadius = 7;

  /* ────────────────────────────────────────────────────────────────
     Geometry helpers — pure, so they can be driven headless.
     ──────────────────────────────────────────────────────────────── */

  function dataBox(list) {
    var lo = [Infinity, Infinity, Infinity];
    var hi = [-Infinity, -Infinity, -Infinity];
    for (var i = 0; i < list.length; i++) {
      for (var a = 0; a < 3; a++) {
        var v = Number(list[i][AXES[a]]);
        if (!isFinite(v)) continue;
        if (v < lo[a]) lo[a] = v;
        if (v > hi[a]) hi[a] = v;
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

  /* The data cube maps onto a cube of side 2 centred on the origin, so camera
     distance is a pure zoom and never depends on the units of the PCs. */
  function worldOf(p, b, out) {
    var k = 2 / b.span;
    out[0] = (Number(p.PC1) - b.mid[0]) * k;
    out[1] = (Number(p.PC2) - b.mid[1]) * k;
    out[2] = (Number(p.PC3) - b.mid[2]) * k;
    return out;
  }

  /* Point alpha is baked into the colour rather than set as material opacity:
     the page is white, so mixing toward white composites exactly like the 2D
     figure, and the points can then stay in the opaque queue with depth writes
     on — which is what makes a near point cover a far one as the cloud turns. */
  function mixToWhite(hex, alpha) {
    if (typeof hex !== 'string' || hex.charAt(0) !== '#' || hex.length < 7) {
      return '#999999';
    }
    var a = Math.max(0, Math.min(1, alpha));
    var out = '#';
    for (var i = 1; i < 7; i += 2) {
      var c = parseInt(hex.substr(i, 2), 16);
      if (!isFinite(c)) return hex;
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
  function pickPoint(hits, viewMatrix, projMatrix, x, y, width, height) {
    var view = new THREE.Vector3();
    var clip = new THREE.Vector3();
    var best = -1, bestErr = Infinity, bestDepth = Infinity;
    for (var i = 0; i < hits.length; i++) {
      var h = hits[i];
      view.set(h.x, h.y, h.z).applyMatrix4(viewMatrix);
      if (view.z >= -0.001) continue;                 // behind the camera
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

  function isBackgroundPoint(p) {
    return plot.state.modernBackground && p.is_modern_background && !p.is_target;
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
    '#plot3d{grid-area:1/1;width:100%;height:100%;display:none;background:#fff;'
    + 'touch-action:none;outline:none;cursor:grab}'
    + '#plot3d.dragging{cursor:grabbing}'
    + '#plot3d:focus-visible{outline:2px solid #145aa0;outline-offset:-2px}'
    + '.plot3d-note{position:absolute;left:50%;top:6px;transform:translateX(-50%);'
    + 'max-width:76%;padding:3px 10px;border:1px solid #d0d7de;border-radius:8px;'
    + 'background:rgba(255,255,255,.92);font-size:11px;line-height:1.35;'
    + 'color:#5c6a77;text-align:center;pointer-events:none;display:none}';
  document.head.appendChild(style);

  var canvas = document.createElement('canvas');
  canvas.id = 'plot3d';
  canvas.tabIndex = 0;
  canvas.setAttribute('aria-label', 'PC1 / PC2 / PC3 three-dimensional scatter');
  plot.svg.insertAdjacentElement('afterend', canvas);

  var note = document.createElement('div');
  note.className = 'plot3d-note';
  note.textContent = '3D view — PC1, PC2 and PC3 share one scale. Drag to rotate, '
    + 'scroll to zoom, double-click or 0 to reset, click a point to select it. '
    + 'Density, envelope and ellipse layers are defined in a plane and stay with '
    + 'the 2D figure.';
  plot.svg.parentNode.appendChild(note);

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

  /* ────────────────────────────────────────────────────────────────
     Renderer, scene, cage and axis labels
     ──────────────────────────────────────────────────────────────── */

  var renderer = null;
  try {
    renderer = new THREE.WebGLRenderer({
      canvas: canvas, antialias: true, preserveDrawingBuffer: true
    });
  } catch (e) {
    renderer = null;                     // no WebGL: the page stays 2D, see setMode
  }

  var scene = new THREE.Scene();
  scene.background = new THREE.Color(0xffffff);
  var camera = new THREE.PerspectiveCamera(50, 1, 0.02, 50);
  var UNIT = [new THREE.Vector3(1, 0, 0), new THREE.Vector3(0, 1, 0),
    new THREE.Vector3(0, 0, 1)];

  scene.add(new THREE.LineSegments(
    new THREE.EdgesGeometry(new THREE.BoxGeometry(2, 2, 2)),
    new THREE.LineBasicMaterial({ color: 0xd0d7de })
  ));

  // Each axis is drawn across the whole cube, through the origin, so the reader
  // can tell which way a cluster is tilted without a second reference frame.
  for (var ai = 0; ai < 3; ai++) {
    scene.add(new THREE.Line(
      new THREE.BufferGeometry().setFromPoints([
        UNIT[ai].clone().multiplyScalar(-1), UNIT[ai].clone()
      ]),
      new THREE.LineBasicMaterial({ color: 0x9aa6b2 })
    ));
  }

  function textSprite(text, weight, px, scale) {
    var c = document.createElement('canvas');
    var probe = c.getContext('2d');
    var font = weight + ' ' + px + 'px system-ui, -apple-system, "Segoe UI", sans-serif';
    probe.font = font;
    var w = Math.max(8, Math.ceil(probe.measureText(text).width) + 8);
    c.width = w;
    c.height = px + 8;
    var ctx = c.getContext('2d');
    ctx.font = font;
    ctx.fillStyle = LABEL_HEX;
    ctx.textBaseline = 'middle';
    ctx.fillText(text, 4, c.height / 2);
    var tex = new THREE.CanvasTexture(c);
    tex.minFilter = THREE.LinearFilter;
    tex.magFilter = THREE.LinearFilter;
    tex.generateMipmaps = false;
    var sprite = new THREE.Sprite(new THREE.SpriteMaterial({
      map: tex, depthTest: false, transparent: true
    }));
    sprite.scale.set(scale * (w / (px + 8)), scale, 1);
    sprite.renderOrder = 2;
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
      ctx.arc(32, 32, 29, 0, Math.PI * 2);
      ctx.fill();
    } else {
      ctx.lineWidth = 7;
      ctx.strokeStyle = '#ffffff';
      ctx.arc(32, 32, 26, 0, Math.PI * 2);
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

  // Four classes, mirroring how the 2D figure layers background, standard,
  // target and selection — one material each, because a Points material has a
  // single size.
  var clouds = {};
  ['bg', 'fg', 'tg', 'sel'].forEach(function (key) {
    var geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(0), 3));
    geo.setAttribute('color', new THREE.BufferAttribute(new Float32Array(0), 3));
    var mesh = new THREE.Points(geo, dotMaterial(key === 'sel' ? ringTex : dotTex));
    mesh.frustumCulled = false;
    scene.add(mesh);
    clouds[key] = { mesh: mesh, hits: [] };
  });

  var hitsAll = [];
  var scratch = [0, 0, 0];
  var tmpColor = new THREE.Color();
  var counts = { bg: 0, fg: 0, tg: 0, sel: 0 };

  function rebuild() {
    var buckets = { bg: [], fg: [], tg: [], sel: [] };
    var widest = 0;
    for (var i = 0; i < points.length; i++) {
      var p = points[i];
      if (!plot._visible(p)) continue;
      worldOf(p, box, scratch);
      var rgb = mixToWhite(plot._color(p), alphaOf(p));
      var r = radiusOf(p);
      var hit = { x: scratch[0], y: scratch[1], z: scratch[2], r: r, c: rgb, idx: p.idx };
      var key = p.is_target ? 'tg' : (isBackgroundPoint(p) ? 'bg' : 'fg');
      buckets[key].push(hit);
      if (plot.state.selected.has(p.idx)) {
        var ring = { x: hit.x, y: hit.y, z: hit.z, r: r + 2.5, idx: p.idx };
        widest = Math.max(widest, ring.r);
        buckets.sel.push(ring);
      }
    }
    // One ring size for the whole selection object; a selected target has to stay
    // inside its ring, so the widest selected point wins.
    selRadius = widest || (plot._pointRadius({ is_target: false }) + 2.5);
    Object.keys(buckets).forEach(function (key) {
      var list = buckets[key];
      var pos = new Float32Array(list.length * 3);
      var col = new Float32Array(list.length * 3);
      for (var j = 0; j < list.length; j++) {
        pos[j * 3] = list[j].x;
        pos[j * 3 + 1] = list[j].y;
        pos[j * 3 + 2] = list[j].z;
        tmpColor.set(key === 'sel' ? RING_COLOR : list[j].c);
        col[j * 3] = tmpColor.r;
        col[j * 3 + 1] = tmpColor.g;
        col[j * 3 + 2] = tmpColor.b;
      }
      clouds[key].mesh.geometry.setAttribute('position', new THREE.BufferAttribute(pos, 3));
      clouds[key].mesh.geometry.setAttribute('color', new THREE.BufferAttribute(col, 3));
      clouds[key].hits = list;
    });
    hitsAll = buckets.bg.concat(buckets.fg, buckets.tg);
    counts = { bg: buckets.bg.length, fg: buckets.fg.length,
      tg: buckets.tg.length, sel: buckets.sel.length };
  }

  function updateSizes() {
    // gl_PointSize is in device pixels: a CSS radius becomes a diameter times the
    // pixel ratio. Sizes track the 2D sliders because they read the same helpers.
    var k = 2 * pixelRatio;
    clouds.bg.mesh.material.size
      = plot._pointRadius({ is_modern_background: true }) * k;
    clouds.fg.mesh.material.size
      = plot._pointRadius({ is_modern_background: false }) * k;
    clouds.tg.mesh.material.size = plot._targetRadius() * k;
    clouds.sel.mesh.material.size = selRadius * k;
  }

  /* ────────────────────────────────────────────────────────────────
     Camera, sizing, the frame
     ──────────────────────────────────────────────────────────────── */

  function placeCamera() {
    var cp = Math.cos(pitch);
    camera.position.set(
      dist * cp * Math.sin(yaw),
      dist * Math.sin(pitch),
      dist * cp * Math.cos(yaw)
    );
    camera.up.set(0, 1, 0);
    camera.lookAt(0, 0, 0);
    camera.updateMatrixWorld();
    camera.matrixWorldInverse.copy(camera.matrixWorld).invert();
  }

  var lastSize = { w: 0, h: 0 };

  function resize() {
    var w = canvas.clientWidth || plot.svg.clientWidth || 900;
    var h = canvas.clientHeight || plot.svg.clientHeight || 650;
    if (w === lastSize.w && h === lastSize.h) return;
    lastSize.w = w;
    lastSize.h = h;
    if (renderer) {
      pixelRatio = renderer.getPixelRatio() || 1;
      renderer.setSize(w, h, false);
    }
    camera.aspect = w / Math.max(1, h);
    camera.updateProjectionMatrix();
  }

  function render() {
    if (mode !== '3d') return;
    resize();
    placeCamera();
    if (dirty) { rebuild(); dirty = false; }
    updateSizes();
    if (renderer) renderer.render(scene, camera);
  }

  /* ────────────────────────────────────────────────────────────────
     Address bar.  app.js owns the fragment, so the 3D view rides along as one
     extra key that only appears while the scene is showing:
     #d3=yaw,pitch,dist — its presence is what asks for the 3D view.
     ──────────────────────────────────────────────────────────────── */

  function round6(v) { return String(Math.round(v * 1e6) / 1e6); }

  var baseEncode = plot._encodeState.bind(plot);
  plot._encodeState = function () {
    var s = baseEncode();
    if (mode !== '3d') return s;
    return s + '&d3=' + [round6(yaw), round6(pitch), round6(dist)].join(',');
  };

  function readD3(raw) {
    var parts = String(raw || '').replace(/^#/, '').split('&');
    for (var i = 0; i < parts.length; i++) {
      if (parts[i].indexOf('d3=') !== 0) continue;
      var n = parts[i].slice(3).split(',').map(parseFloat);
      if (n.length !== 3 || !n.every(isFinite)) return;
      yaw = clamp(n[0], -Math.PI * 2, Math.PI * 2);
      pitch = clamp(n[1], -PITCH_LIMIT, PITCH_LIMIT);
      dist = clamp(n[2], MIN_DIST, MAX_DIST);
      setMode('3d', true);
      return;
    }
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
    plot.tip.insertAdjacentHTML('beforeend',
      '<div class="tipRow"><span>PC3</span><em>' + (+p.PC3).toFixed(5) + '</em></div>');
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
              .map(function (v) {
                return '"' + String(v).replaceAll('"', '""') + '"';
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
    exportBtn.disabled = !on;
    toggle.classList[on ? 'add' : 'remove']('on');
    toggle.setAttribute('aria-pressed', on ? 'true' : 'false');
    toggle.textContent = on ? '2D view' : '3D view';
    // The SVG keeps its box — visibility, not display — so plot._plotFrame() goes
    // on measuring the figure the 2D view would have drawn.
    plot.svg.style.visibility = on ? 'hidden' : 'visible';
    if (on) {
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

  /* ────────────────────────────────────────────────────────────────
     Interaction
     ──────────────────────────────────────────────────────────────── */

  var drag = null;

  canvas.addEventListener('pointerdown', function (ev) {
    if (ev.button !== 0 || mode !== '3d') return;
    drag = { id: ev.pointerId, x: ev.clientX, y: ev.clientY, moved: 0 };
    try { canvas.setPointerCapture(ev.pointerId); } catch (e) { /* older engines */ }
    canvas.classList.add('dragging');
  });

  canvas.addEventListener('pointermove', function (ev) {
    if (mode !== '3d') return;
    if (drag && ev.pointerId === drag.id) {
      var dx = ev.clientX - drag.x, dy = ev.clientY - drag.y;
      drag.x = ev.clientX; drag.y = ev.clientY;
      drag.moved += Math.abs(dx) + Math.abs(dy);
      yaw += dx * ROTATE_PER_PX;
      pitch = clamp(pitch + dy * ROTATE_PER_PX, -PITCH_LIMIT, PITCH_LIMIT);
      render();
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
  canvas.addEventListener('pointercancel', function () {
    drag = null;
    canvas.classList.remove('dragging');
  });
  canvas.addEventListener('pointerleave', function () {
    if (!drag) plot.tip.style.display = 'none';
  });

  canvas.addEventListener('wheel', function (ev) {
    if (mode !== '3d') return;
    ev.preventDefault();
    dist = clamp(dist * Math.exp(ev.deltaY * 0.0012), MIN_DIST, MAX_DIST);
    render();
    plot._scheduleHashWrite();
  }, { passive: false });

  canvas.addEventListener('dblclick', function () { resetView(); });

  function resetView() {
    yaw = DEF_YAW; pitch = DEF_PITCH; dist = DEF_DIST;
    render();
    plot._scheduleHashWrite();
  }

  canvas.addEventListener('keydown', function (ev) {
    if (mode !== '3d') return;
    var step = 0.12;
    var used = true;
    if (ev.key === 'ArrowLeft') yaw -= step;
    else if (ev.key === 'ArrowRight') yaw += step;
    else if (ev.key === 'ArrowUp') pitch = clamp(pitch + step, -PITCH_LIMIT, PITCH_LIMIT);
    else if (ev.key === 'ArrowDown') pitch = clamp(pitch - step, -PITCH_LIMIT, PITCH_LIMIT);
    else if (ev.key === '+' || ev.key === '=') dist = clamp(dist * 0.85, MIN_DIST, MAX_DIST);
    else if (ev.key === '-' || ev.key === '_') dist = clamp(dist * 1.18, MIN_DIST, MAX_DIST);
    else if (ev.key === '0') resetView();
    else if (ev.key === 'Escape') {
      plot.state.selected.clear();
      plot._updateSelected();
      plot.draw();
    } else used = false;
    if (used) {
      ev.preventDefault();
      render();
      plot._scheduleHashWrite();
    }
  });

  function hitUnder(ev) {
    var rect = canvas.getBoundingClientRect();
    var i = pickPoint(hitsAll, camera.matrixWorldInverse, camera.projectionMatrix,
      ev.clientX - rect.left, ev.clientY - rect.top, rect.width, rect.height);
    return i < 0 ? null : hitsAll[i];
  }

  /* Screen position of one drawn point, in client coordinates. */
  function screenOf(idx) {
    for (var i = 0; i < hitsAll.length; i++) {
      if (hitsAll[i].idx !== idx) continue;
      var view = new THREE.Vector3(hitsAll[i].x, hitsAll[i].y, hitsAll[i].z)
        .applyMatrix4(camera.matrixWorldInverse);
      var clip = view.applyMatrix4(camera.projectionMatrix);
      var rect = canvas.getBoundingClientRect();
      return {
        x: rect.left + (clip.x * 0.5 + 0.5) * rect.width,
        y: rect.top + (0.5 - clip.y * 0.5) * rect.height
      };
    }
    return null;
  }

  function hover(ev) {
    var h = hitUnder(ev);
    if (!h) { plot.tip.style.display = 'none'; return; }
    var p = points[h.idx];
    // Its own chip and rows: the 2D chip has no PC3 line, and the third
    // coordinate is the whole reason the cursor is here.
    plot.tip.innerHTML = '<div class="tipHead">'
      + '<span class="tipChip" style="background:' + esc(plot._color(p)) + '"></span>'
      + '<b>' + esc(p.sample_id) + '</b>'
      + (p.is_target ? '<span class="tipTag">target</span>' : '')
      + '</div>'
      + '<div class="tipRow"><span>group</span><em>' + esc(p.group) + '</em></div>'
      + '<div class="tipRow"><span>population</span><em>' + esc(p.population) + '</em></div>'
      + '<div class="tipRow"><span>PC1</span><em>' + (+p.PC1).toFixed(5) + '</em></div>'
      + '<div class="tipRow"><span>PC2</span><em>' + (+p.PC2).toFixed(5) + '</em></div>'
      + '<div class="tipRow"><span>PC3</span><em>' + (+p.PC3).toFixed(5) + '</em></div>';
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
    plot.draw();                 // the 2D view keeps the same selection set
  }

  function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
    });
  }

  /* ────────────────────────────────────────────────────────────────
     Export and resize
     ──────────────────────────────────────────────────────────────── */

  exportBtn.onclick = function () {
    if (mode !== '3d' || !renderer) return;
    render();
    try {
      var a = document.createElement('a');
      a.href = canvas.toDataURL('image/png');
      a.download = (PAYLOAD.project || 'pca') + '_3d_view.png';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
    } catch (e) {
      window.alert('3D PNG export failed: ' + e.message);
    }
  };

  window.addEventListener('resize', function () { render(); });

  /* ────────────────────────────────────────────────────────────────
     Boot
     ──────────────────────────────────────────────────────────────── */

  if (renderer) renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  resize();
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
    view: function () { return { yaw: yaw, pitch: pitch, dist: dist, mode: mode }; },
    setView: function (y, p, d) {
      yaw = y;
      pitch = clamp(p, -PITCH_LIMIT, PITCH_LIMIT);
      if (d) dist = clamp(d, MIN_DIST, MAX_DIST);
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
      DIM_ALPHA: DIM_ALPHA, RING_COLOR: RING_COLOR
    },
    mixToWhite: mixToWhite,
    worldOf: function (p) { return worldOf(p, box, [0, 0, 0]); },
    pickPoint: pickPoint
  };
})();
