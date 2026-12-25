/* smartpca_viz — interactive PCA plot (PCAPlot class) */
/* Inlined into final HTML via Jinja2 template. PAYLOAD injected externally. */

;(function () {
  'use strict';

  /* ================================================================
     Standalone helpers
     ================================================================ */

  /* Background tint. This mirrors palette.muted_color() in Python exactly —
     the same strength (0.42, the value render_matplotlib._nature_modern_color
     uses) and the same proportional desaturation. The old clamp (s <= 0.38,
     l >= 0.75) collapsed every hue onto one grey, so the browser showed a
     featureless cloud where the PDF showed distinguishable populations. */
  var MUTED_STRENGTH = 0.42;

  function mutedColor(hex, strength) {
    if (typeof hex !== 'string') return '#999999';
    var raw = hex.trim();
    if (raw.charAt(0) === '#') raw = raw.slice(1);
    if (/^[0-9a-fA-F]{3}$/.test(raw)) {
      raw = raw.charAt(0) + raw.charAt(0)
        + raw.charAt(1) + raw.charAt(1)
        + raw.charAt(2) + raw.charAt(2);
    }
    if (!/^[0-9a-fA-F]{6}$/.test(raw)) return '#999999';
    var k = (typeof strength === 'number' && isFinite(strength)) ? strength : MUTED_STRENGTH;
    var r = parseInt(raw.slice(0, 2), 16) / 255;
    var g = parseInt(raw.slice(2, 4), 16) / 255;
    var b = parseInt(raw.slice(4, 6), 16) / 255;
    var mx = Math.max(r, g, b), mn = Math.min(r, g, b);
    var h = 0, s = 0, l = (mx + mn) / 2;
    if (mx !== mn) {
      var d = mx - mn;
      s = l > 0.5 ? d / (2 - mx - mn) : d / (mx + mn);
      if (mx === r) h = ((g - b) / d + (g < b ? 6 : 0)) / 6;
      else if (mx === g) h = ((b - r) / d + 2) / 6;
      else h = ((r - g) / d + 4) / 6;
    }
    s = Math.min(s * (0.45 + 0.30 * k), 0.30 + 0.30 * k);
    l = Math.max(l, 0.80 - 0.06 * k);
    function hue2(p, q, t) {
      if (t < 0) t += 1;
      if (t > 1) t -= 1;
      if (t < 1/6) return p + (q - p) * 6 * t;
      if (t < 1/2) return q;
      if (t < 2/3) return p + (q - p) * (2/3 - t) * 6;
      return p;
    }
    var q = l < 0.5 ? l * (1 + s) : l + s - l * s;
    var p = 2 * l - q;
    var rr = hue2(p, q, h + 1/3);
    var gg = hue2(p, q, h);
    var bb = hue2(p, q, h - 1/3);
    return '#' + [rr, gg, bb].map(function (c) {
      return Math.round(Math.max(0, Math.min(1, c)) * 255)
        .toString(16).padStart(2, '0');
    }).join('');
  }

  function starPoints(cx, cy, r1, r2) {
    var pts = [];
    for (var i = 0; i < 10; i++) {
      var a = -Math.PI / 2 + i * Math.PI / 5;
      var r = i % 2 ? r2 : r1;
      pts.push(cx + Math.cos(a) * r + ',' + (cy + Math.sin(a) * r));
    }
    return pts.join(' ');
  }

  function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
    });
  }

  function sanitizeColor(c, fallback) {
    var fb = (typeof fallback === 'string' && fallback) ? fallback : '#999999';
    if (typeof c !== 'string') return fb;
    var s = c.trim();
    if (/^#[0-9a-fA-F]{3}$/.test(s) || /^#[0-9a-fA-F]{6}$/.test(s)
      || /^#[0-9a-fA-F]{8}$/.test(s)) {
      return s;
    }
    if (/^rgba?\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}(?:\s*,\s*(?:0|1|0?\.\d+|1\.0+))?\s*\)$/i.test(s)) {
      return s;
    }
    if (/^[a-zA-Z]+$/.test(s)) return s;
    return fb;
  }

  function sanitizeAlpha(v, fallback) {
    var fb = (typeof fallback === 'number' && isFinite(fallback)) ? fallback : 1;
    var n = (typeof v === 'number' && isFinite(v)) ? v : fb;
    return Math.max(0, Math.min(1, n));
  }

  var TARGET_LEGEND_KEY = '__target__';

  /* Toggle buttons announce their own state.
     Off used to be drawn with `style.opacity = 0.4`, which is how a *disabled*
     control looks, and on looked exactly like an untouched button. A class plus
     aria-pressed gives the two states distinct styling and tells a screen
     reader (and the browser's focus ring) what the button currently does. */
  function setToggleState(id, on) {
    var el = document.getElementById(id);
    if (!el) return;
    if (on) el.classList.add('on'); else el.classList.remove('on');
    el.setAttribute('aria-pressed', on ? 'true' : 'false');
  }

  function legendMarkerHtml(symbol, color, target) {
    target = target || false;
    var stroke = target
      ? (PAYLOAD.config.target_outline_color || '#FF0000')
      : color;
    var fill = target
      ? (PAYLOAD.config.target_color || '#FFD400')
      : color;
    var common = 'stroke="' + esc(stroke) + '" stroke-width="'
      + (target ? 2.1 : 1.8) + '" fill="' + esc(fill) + '"';
    var stroked = 'stroke="' + esc(stroke) + '" stroke-width="'
      + (target ? 2.1 : 1.8) + '" fill="none"';
    var shape;
    if (symbol === 'square') {
      shape = '<rect x="4" y="4" width="8" height="8" ' + common + '/>';
    } else if (symbol === 'triangle') {
      shape = '<polygon points="8,3 3,13 13,13" ' + common + '/>';
    } else if (symbol === 'diamond') {
      shape = '<polygon points="8,2.8 13.2,8 8,13.2 2.8,8" ' + common + '/>';
    } else if (symbol === 'cross') {
      shape = '<path d="M8 3v10M3 8h10" ' + stroked
        + ' stroke-linecap="round"/>';
    } else if (symbol === 'x') {
      shape = '<path d="M4 4l8 8M12 4l-8 8" ' + stroked
        + ' stroke-linecap="round"/>';
    } else if (symbol === 'pentagon') {
      shape = '<polygon points="8,2.8 13,6.5 11,13 5,13 3,6.5" '
        + common + '/>';
    } else if (symbol === 'hexagon') {
      shape = '<polygon points="5,3 11,3 14,8 11,13 5,13 2,8" '
        + common + '/>';
    } else if (symbol === 'star') {
      shape = '<polygon points="8,1.8 9.8,5.8 14,6.1 10.8,8.9 11.8,13 '
        + '8,10.8 4.2,13 5.2,8.9 2,6.1 6.2,5.8" ' + common + '/>';
    } else {
      shape = '<circle cx="8" cy="8" r="5" ' + common + '/>';
    }
    return '<svg class="legendMarker" viewBox="0 0 16 16" aria-hidden="true">'
      + shape + '</svg>';
  }

  function exportLegendMarker(symbol, color, target, cx, cy) {
    var stroke = target
      ? (PAYLOAD.config.target_outline_color || '#FF0000')
      : color;
    var fill = target
      ? (PAYLOAD.config.target_color || '#FFD400')
      : color;
    var sw = target ? 2 : 1.7;
    var common = 'stroke="' + esc(stroke) + '" stroke-width="' + sw
      + '" fill="' + esc(fill) + '"';
    /* A cross and an x are strokes with nothing inside, so they need fill=none —
       but not *after* common, because an element carrying the same attribute
       twice is not well-formed XML, and a .svg file is read as XML: the parser
       stops at that byte and the export arrives truncated.  Found by parsing a
       real export back, not by looking at one. */
    var stroked = 'stroke="' + esc(stroke) + '" stroke-width="' + sw
      + '" fill="none"';
    if (symbol === 'square') {
      return '<rect x="' + (cx - 5) + '" y="' + (cy - 5)
        + '" width="10" height="10" ' + common + '/>';
    }
    if (symbol === 'triangle') {
      return '<polygon points="' + cx + ',' + (cy - 6) + ' '
        + (cx - 6) + ',' + (cy + 6) + ' ' + (cx + 6) + ',' + (cy + 6)
        + '" ' + common + '/>';
    }
    if (symbol === 'diamond') {
      return '<polygon points="' + cx + ',' + (cy - 6) + ' '
        + (cx + 6) + ',' + cy + ' ' + cx + ',' + (cy + 6) + ' '
        + (cx - 6) + ',' + cy + '" ' + common + '/>';
    }
    if (symbol === 'cross') {
      return '<path d="M' + cx + ' ' + (cy - 6) + 'v12M' + (cx - 6)
        + ' ' + cy + 'h12" ' + stroked + ' stroke-linecap="round"/>';
    }
    if (symbol === 'x') {
      return '<path d="M' + (cx - 5) + ' ' + (cy - 5) + 'l10 10M'
        + (cx + 5) + ' ' + (cy - 5) + 'l-10 10" ' + stroked
        + ' stroke-linecap="round"/>';
    }
    if (symbol === 'pentagon') {
      return '<polygon points="' + cx + ',' + (cy - 6) + ' '
        + (cx + 6) + ',' + (cy - 2) + ' ' + (cx + 4) + ',' + (cy + 6)
        + ' ' + (cx - 4) + ',' + (cy + 6) + ' ' + (cx - 6) + ',' + (cy - 2)
        + '" ' + common + '/>';
    }
    if (symbol === 'hexagon') {
      return '<polygon points="' + (cx - 5) + ',' + (cy - 6) + ' '
        + (cx + 5) + ',' + (cy - 6) + ' ' + (cx + 7) + ',' + cy + ' '
        + (cx + 5) + ',' + (cy + 6) + ' ' + (cx - 5) + ',' + (cy + 6)
        + ' ' + (cx - 7) + ',' + cy + '" ' + common + '/>';
    }
    if (symbol === 'star') {
      return '<polygon points="' + cx + ',' + (cy - 7) + ' '
        + (cx + 2) + ',' + (cy - 2) + ' ' + (cx + 7) + ',' + (cy - 2)
        + ' ' + (cx + 3) + ',' + (cy + 1) + ' ' + (cx + 5) + ',' + (cy + 7)
        + ' ' + cx + ',' + (cy + 4) + ' ' + (cx - 5) + ',' + (cy + 7)
        + ' ' + (cx - 3) + ',' + (cy + 1) + ' ' + (cx - 7) + ',' + (cy - 2)
        + ' ' + (cx - 2) + ',' + (cy - 2) + '" ' + common + '/>';
    }
    return '<circle cx="' + cx + '" cy="' + cy + '" r="5.5" ' + common + '/>';
  }

  function drawCanvasMarker(ctx, symbol, x, y, r, fill, stroke, alpha, filled, lineWidth) {
    alpha = (typeof alpha === 'number' && isFinite(alpha)) ? alpha : 1;
    filled = filled || false;
    ctx.save();
    ctx.globalAlpha = alpha;
    ctx.fillStyle = fill;
    ctx.strokeStyle = stroke;
    ctx.lineWidth = filled ? 1.4 : 1.7;
    // Plot points are stroked with a hairline (they are drawn at ~4 px, where a
    // legend-weight 1.4 stroke would eat the marker); legend swatches keep the
    // default so they stay visible at their larger size.
    if (lineWidth) ctx.lineWidth = lineWidth;
    ctx.beginPath();
    if (symbol === 'square') {
      ctx.rect(x - r, y - r, 2 * r, 2 * r);
    } else if (symbol === 'triangle') {
      ctx.moveTo(x, y - r);
      ctx.lineTo(x - r, y + r);
      ctx.lineTo(x + r, y + r);
      ctx.closePath();
    } else if (symbol === 'diamond') {
      ctx.moveTo(x, y - r);
      ctx.lineTo(x - r, y);
      ctx.lineTo(x, y + r);
      ctx.lineTo(x + r, y);
      ctx.closePath();
    } else if (symbol === 'cross') {
      if (!lineWidth) ctx.lineWidth = 0.7;
      ctx.moveTo(x, y - r);
      ctx.lineTo(x, y + r);
      ctx.moveTo(x - r, y);
      ctx.lineTo(x + r, y);
    } else if (symbol === 'x') {
      if (!lineWidth) ctx.lineWidth = 0.7;
      ctx.moveTo(x - r, y - r);
      ctx.lineTo(x + r, y + r);
      ctx.moveTo(x + r, y - r);
      ctx.lineTo(x - r, y + r);
    } else if (symbol === 'pentagon' || symbol === 'hexagon' || symbol === 'star') {
      var n = symbol === 'pentagon' ? 5 : (symbol === 'hexagon' ? 6 : 10);
      for (var i = 0; i < n; i++) {
        var outerR = (symbol === 'star') ? r * 1.35 : r * 1.15;
        var innerR = (symbol === 'star' && (i % 2)) ? r * 0.55 : outerR;
        var ang = -Math.PI / 2 + i * 2 * Math.PI / n;
        var px = x + Math.cos(ang) * innerR;
        var py = y + Math.sin(ang) * innerR;
        if (i) ctx.lineTo(px, py);
        else ctx.moveTo(px, py);
      }
      ctx.closePath();
    } else {
      ctx.arc(x, y, r, 0, Math.PI * 2);
    }
    if (filled || symbol === 'star') ctx.fill();
    ctx.stroke();
    ctx.restore();
  }

  /* Build a single-page PDF holding one JPEG.
     pageWidthPt is the width the figure is meant to be printed at, in PostScript
     points.  It used to be hard-coded to 612 pt (US Letter): a raster exported
     for 120 mm landed on an 8.5 in page, so the dpi named in the export control
     was off by 2.9x the moment anyone opened the file.  The height always follows
     the image aspect, so only the width needs passing in. */
  function makePdfFromJpegDataUrl(jpegDataUrl, wPx, hPx, pageWidthPt) {
    if (typeof jpegDataUrl !== 'string'
      || jpegDataUrl.indexOf('data:image/jpeg;base64,') !== 0) {
      throw new Error('Canvas did not produce a valid JPEG data URL.');
    }
    var b64 = jpegDataUrl.slice('data:image/jpeg;base64,'.length);
    if (!b64) {
      throw new Error('Canvas produced an empty JPEG image.');
    }
    var img = atob(b64);
    var imgLen = img.length;
    if (!imgLen) {
      throw new Error('Decoded JPEG image is empty.');
    }
    var pageW = (typeof pageWidthPt === 'number' && pageWidthPt > 0)
      ? pageWidthPt : 612;
    // The image is drawn onto the whole page, so the page has to keep the image's
    // own aspect ratio or the figure is stretched.  The old hard floor of 360 pt
    // could do exactly that.
    var pageH = (wPx > 0 && hPx > 0) ? pageW * hPx / wPx : pageW;
    var objs = [];
    function obj(s) { objs.push(s); return objs.length; }
    obj('<< /Type /Catalog /Pages 2 0 R >>');
    obj('<< /Type /Pages /Kids [3 0 R] /Count 1 >>');
    obj('<< /Type /Page /Parent 2 0 R /MediaBox [0 0 '
      + pageW.toFixed(2) + ' ' + pageH.toFixed(2) + ']'
      + ' /Resources << /XObject << /Im0 4 0 R >> >>'
      + ' /Contents 5 0 R >>');
    obj('<< /Type /XObject /Subtype /Image /Width ' + wPx
      + ' /Height ' + hPx
      + ' /ColorSpace /DeviceRGB /BitsPerComponent 8'
      + ' /Filter /DCTDecode /Length ' + imgLen + ' >>\nstream\n'
      + img + '\nendstream');
    var content = 'q ' + pageW.toFixed(2) + ' 0 0 '
      + pageH.toFixed(2) + ' 0 0 cm /Im0 Do Q';
    obj('<< /Length ' + content.length + ' >>\nstream\n'
      + content + '\nendstream');
    var parts = ['%PDF-1.4\n'];
    var offsets = [0];
    for (var i = 0; i < objs.length; i++) {
      offsets.push(parts.join('').length);
      parts.push((i + 1) + ' 0 obj\n' + objs[i] + '\nendobj\n');
    }
    var xref = parts.join('').length;
    parts.push('xref\n0 ' + (objs.length + 1)
      + '\n0000000000 65535 f \n');
    for (var i = 1; i < offsets.length; i++) {
      parts.push(String(offsets[i]).padStart(10, '0') + ' 00000 n \n');
    }
    parts.push('trailer << /Size ' + (objs.length + 1)
      + ' /Root 1 0 R >>\nstartxref\n' + xref + '\n%%EOF');
    var bytes = new Uint8Array(parts.join('').length);
    var text = parts.join('');
    for (var i = 0; i < text.length; i++) bytes[i] = text.charCodeAt(i) & 255;
    return new Blob([bytes], { type: 'application/pdf' });
  }

  function downloadBlob(name, blob) {
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a);
    a.click();
    setTimeout(function () {
      URL.revokeObjectURL(a.href);
      a.remove();
    }, 400);
  }

  function download(name, text, type) {
    downloadBlob(name, new Blob([text], { type: type }));
  }

  /* ================================================================
     PCAPlot class
     ================================================================ */

  function PCAPlot(payload) {
    this.p = payload;                    // short alias throughout
    this.ns = 'http://www.w3.org/2000/svg';
    this.svg = document.getElementById('plot');
    this.tip = document.getElementById('tooltip');

    // The canvas is interactive — drag to select, wheel to zoom, Space to pan —
    // but it used to be a focus target for nobody: no tabindex meant Tab walked
    // straight past the plot, so the whole view was mouse-only.  role="application"
    // plus an aria-label says what it is, and the keys are bound in _bindEvents.
    this.svg.setAttribute('tabindex', '0');
    this.svg.setAttribute('role', 'application');
    this.svg.setAttribute('aria-label',
      payload.project + ' PC1 vs PC2 scatter. +/− zoom, 0 resets the view, '
      + 'Escape clears the isolated group, Space held down pans, '
      + 'drag draws a selection box.');

    // Pre-load KDE image for canvas exports
    this._kdeCanvasImg = null;
    // Un-padded PC1/PC2 extents, memoised by _dataBounds() (the KDE anchor)
    this._boundsCache = null;
    // Screen layout cache (see _frame) and the memoised global view (_ext)
    this._f = null;
    this._globalExtent = null;
    this._pendingDraw = false;
    if (this.p.kdeImage) {
      var img = new Image();
      img.src = 'data:image/png;base64,' + this.p.kdeImage;
      // A data: URL decodes asynchronously just like a remote one: img.complete
      // was false for the first moments after the page opened, and an export
      // clicked in that window came out with the density layer missing and no
      // error.  The promise resolves either way — a density layer that will
      // never appear must not hang the export.
      this._kdeCanvasReady = new Promise(function (resolve) {
        img.onload = function () { resolve(true); };
        img.onerror = function () { resolve(false); };
        if (img.complete) resolve(img.naturalWidth > 0);
      });
      this._kdeCanvasImg = img;
    } else {
      this._kdeCanvasReady = Promise.resolve(false);
    }

    // Deliberately not a field of `state`: everything in state is serialised into
    // the URL fragment by _encodeState, and an assistant conversation — let alone
    // the key — must not end up in a link that gets pasted into a chat window.
    // The key lives here, in the JS heap of this document, and a reload clears it.
    this.ai = {
      key: '',
      messages: [],
      sending: false,
      controller: null,
      usage: null,
      gen: 0
    };

    this.state = {
      colorBy: this.p.config.color_by || 'group',
      hiddenGroups: new Set(),
      hiddenPops: new Set(),
      highlightGroup: null,
      highlightPop: null,
      highlightTarget: false,
      selected: new Set(),
      modernBackground: !!this.p.config.modern_background,
      showDensity: false,
      zoomMode: false,
      view: null,
      legendScale: 1,
      pointScale: 1,
      labelMode: 'none',
      showTargetLabels: !!(PAYLOAD.config && PAYLOAD.config.label_targets),
      targetScale: 1,
      modernLabelByPop: false,
      showPopLabels: false,
      // 95% data ellipses, one per modern-background class of the dimension
      // currently coloured (see _classEllipses).  Off by default: it is an
      // interpretation layer, not a decoration, and the page must open as it
      // did before.
      showEllipses: false,
      ellipseOffGroups: new Set(),
      ellipseOffPops: new Set()
    };

    // Init UI
    document.getElementById('title').textContent = this.p.project + ' PC1 vs PC2';
    document.getElementById('colorBy').value = this.state.colorBy;

    // Reflect the config-derived layer state in the buttons, otherwise the page
    // opens with "Modern as background" looking untouched while the plot is
    // already drawing the background cloud.
    setToggleState('toggleModern', this.state.modernBackground);
    setToggleState('toggleModernPopLabels', this.state.showPopLabels);
    setToggleState('toggleDensity', this.state.showDensity);
    setToggleState('toggleTargetLabels', this.state.showTargetLabels);
    setToggleState('toggleEllipses', this.state.showEllipses);
    setToggleState('toggleZoom', this.state.zoomMode);

    // Show alpha slider if modern background is on by default
    if (this.state.modernBackground) {
      document.getElementById('modernAlphaRow').style.display = 'grid';
      var alphaVal = sanitizeAlpha(this.p.config.modern_background_alpha, 0.35);
      document.getElementById('modernAlpha').value = Math.round(alphaVal * 100);
      document.getElementById('modernAlphaValue').textContent = alphaVal.toFixed(2);
    }

    // Build initial view, then let the URL fragment override it: the page opens
    // on the arrangement the link carries, or on the data when it carries none.
    this.state.view = this._ext();
    this._readHash();

    // Bind events
    this._bindEvents();

    // Initial render
    this._controls();
    this.draw();
    // The fragment only starts being written once the page exists: opening a
    // file should not dirty the address bar before the user has done anything.
    this._hashArmed = true;
    window.addEventListener('resize', function () {
      this._relayoutLegend();
      this._requestDraw();
    }.bind(this));
  }

  /* ---------------------------------------------------------------
     Error boundary
     --------------------------------------------------------------- */

  PCAPlot.prototype._safeDraw = function () {
    try { this.draw(); } catch (e) {
      console.error('PCAPlot draw error:', e);
      this._showError(e.message);
    }
  };

  /* One redraw per animation frame, however many requests came in.
     A pan's mousemove fires every ~8 ms and a resize fires continuously, while
     a full render of the plot costs more than that; calling draw() straight from
     the handler made the browser queue renders faster than it could drain them,
     so the cloud slid a half-second behind the cursor.  The layout cache is
     dropped here because the window may have changed between the request and
     the frame that services it. */
  PCAPlot.prototype._requestDraw = function () {
    if (this._pendingDraw) return;
    this._pendingDraw = true;
    var self = this;
    var run = function () {
      self._pendingDraw = false;
      self._f = null;
      self._safeDraw();
    };
    if (typeof requestAnimationFrame === 'function') requestAnimationFrame(run);
    else setTimeout(run, 16);
  };

  PCAPlot.prototype._safe = function (fn) {
    var self = this;
    return function () {
      try { return fn.apply(self, arguments); } catch (e) {
        console.error('PCAPlot error:', e);
        self._showError(e.message);
      }
    };
  };

  PCAPlot.prototype._showError = function (msg) {
    var div = document.getElementById('pca-error');
    if (!div) {
      div = document.createElement('div');
      div.id = 'pca-error';
      div.style.cssText = 'position:fixed;bottom:16px;right:16px;'
        + 'background:#e74c3c;color:white;padding:8px 14px;'
        + 'border-radius:6px;font-size:13px;z-index:9999;'
        + 'display:none;max-width:400px';
      document.body.appendChild(div);
    }
    div.textContent = 'Error: ' + msg;
    div.style.display = 'block';
    setTimeout(function () { div.style.display = 'none'; }, 5000);
  };

  /* ---------------------------------------------------------------
     View math
     --------------------------------------------------------------- */

  /* The square view over a point set.  With no argument it means "the global
     view", which never changes once the payload is parsed, so it is computed
     once and returned as a copy — pan and zoom write through state.view in
     place, and handing out the cached object itself would quietly rewrite the
     reference the status bar compares against.
     The min/max runs as two loops rather than Math.min.apply(null, xs): apply
     spreads the array over the call stack, which throws RangeError somewhere
     between 50k and 150k points depending on the engine. */
  PCAPlot.prototype._ext = function (points) {
    if (points === undefined) {
      if (!this._globalExtent) this._globalExtent = this._ext(this.p.points);
      var g = this._globalExtent;
      return { minX: g.minX, maxX: g.maxX, minY: g.minY, maxY: g.maxY };
    }
    if (!points.length) {
      // An empty payload leaves maxX - minX === -Infinity, which is truthy and
      // so slips past the `|| 1e-9` guard below: every projection, tick and
      // status-bar number on the page becomes NaN.  Give the axes a finite
      // unit square to draw an honest empty figure into.
      return this._squareView({
        minX: -0.5, maxX: 0.5, minY: -0.5, maxY: 0.5
      });
    }
    var minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    var valid = 0;
    for (var i = 0; i < points.length; i++) {
      var x = +points[i].PC1, y = +points[i].PC2;
      if (!isFinite(x) || !isFinite(y)) continue;
      valid++;
      if (x < minX) minX = x;
      if (x > maxX) maxX = x;
      if (y < minY) minY = y;
      if (y > maxY) maxY = y;
    }
    if (!valid) {
      return this._squareView({
        minX: -0.5, maxX: 0.5, minY: -0.5, maxY: 0.5
      });
    }
    var dx = maxX - minX;
    var dy = maxY - minY;
    if (!isFinite(dx) || dx <= 0) dx = 1e-9;
    if (!isFinite(dy) || dy <= 0) dy = 1e-9;
    return this._squareView({
      minX: minX - dx * 0.06,
      maxX: maxX + dx * 0.06,
      minY: minY - dy * 0.06,
      maxY: maxY + dy * 0.06
    });
  };

  /* Widen the shorter axis so one unit of PC1 is exactly as long as one unit of
     PC2.  A PCA biplot is a distance diagram: stretch the axes independently and
     two clusters that look far apart may overlap, and the angle structure the
     reader is meant to eyeball stops meaning anything.  The plot box is square
     (see _plotFrame), so an equal-span view is what makes the scale isotropic;
     the cost is plain margin on the short axis, which is the honest picture. */
  PCAPlot.prototype._squareView = function (v) {
    var dx = v.maxX - v.minX, dy = v.maxY - v.minY;
    var cx = (v.minX + v.maxX) / 2, cy = (v.minY + v.maxY) / 2;
    var s = Math.max(dx, dy) || 1e-9;
    return {
      minX: cx - s / 2, maxX: cx + s / 2,
      minY: cy - s / 2, maxY: cy + s / 2
    };
  };

  /* ---------------------------------------------------------------
     View travel
     --------------------------------------------------------------- */

  /* The page's one spring constant, in the sense Apple means: ζ = 1, critically
     damped, so a view never slides past the cluster you framed and comes back —
     there is nothing in a distance diagram to overshoot *for*.  ω = 19 rad/s puts
     the 1 % settle near 0.35 s: long enough that the eye reads a travel instead
     of a jump, short enough that it never sits between you and the next gesture.
     styles.css states the same figure as --settle so the panel arrivals and this
     travel visibly share one rhythm rather than each inventing a duration. */
  var VIEW_OMEGA = 19;

  /* The two numbers the flick and the edge are made of.  0.998 is Apple's normal
     scroll deceleration; 0.55 is the rubber-band constant shipped in the same
     sample code.  A release is only a flick if the last FLICK_WINDOW_MS of it are
     still moving — a drag that was already slowing to a stop hands over nothing. */
  var FLICK_DECELERATION = 0.998;
  var FLICK_WINDOW_MS = 90;
  var RUBBER_RESIST = 0.55;

  /* One exact step of that spring: e(t) = (e0 + (v0 + ω·e0)·t)·e^(−ω·t), solved
     rather than approximated, so the motion does not depend on the frame rate and
     a dropped frame cannot make it run away.  The velocity is the derivative of
     the same expression, B·e^(−ωt) − ω·e(t) — not the position's rule with a
     decay bolted onto the whole thing, which is a slip that only shows up when
     two half-steps are compared with one whole one.  The legend settle uses it
     too, on pixels instead of PC units. */
  function springStep(pos, vel, target, dt, omega) {
    var decay = Math.exp(-omega * dt);
    var b = vel + omega * (pos - target);
    var err = (pos - target + b * dt) * decay;
    return { value: target + err, vel: b * decay - omega * err, error: err };
  }

  /* The one place that decides whether anything travels at all.  CSS has no
     integrator, so the stylesheet's degradation block and this have to read the
     same key — or a reader who asked for less motion would still find the figure
     sliding about under a button that obeyed. */
  function prefersReducedMotion() {
    return typeof matchMedia === 'function'
      && matchMedia('(prefers-reduced-motion: reduce)').matches === true;
  }

  /* Where a flicked thing would come to rest if its velocity decayed the way a
     scroll view's does — Apple's own exponential form, not the textbook v²/2a.
     With rate 0.998 a 1,000 unit/s flick travels 499 units; the same flick at
     0.99 travels 99, so a snappier constant is a shorter flight and the number
     is the whole feel. */
  function projectTravel(velocity, rate) {
    return (velocity / 1000) * rate / (1 - rate);
  }

  /* The velocity a short history of positions says a gesture ended with, or zero
     when there is nothing to hand over: one sample cannot be a rate, and a window
     that has gone stale is the record of a drag that already stopped of its own
     accord.  Both a panned view and a dragged panel are measured in their own
     units, so this works in whatever unit the samples are in. */
  function dragVelocity(samples) {
    if (!samples || samples.length < 2) return { x: 0, y: 0 };
    var a = samples[0], b = samples[samples.length - 1];
    var ms = b.t - a.t;
    if (ms <= 0 || ms > FLICK_WINDOW_MS) return { x: 0, y: 0 };
    return { x: (b.x - a.x) * 1000 / ms, y: (b.y - a.y) * 1000 / ms };
  }

  /* How far past an edge a dragged thing may be pulled: it follows, but less and
     less the further it goes, and it can never be taken past the bound.  A hard
     stop reads as "the page has frozen"; this reads as "there is nothing more
     here" — and it is the only boundary feedback a legend panel can give, since
     the layer clips what goes past it. */
  function rubberBand(overshoot, dimension) {
    return overshoot * dimension * RUBBER_RESIST
      / (dimension + RUBBER_RESIST * Math.abs(overshoot));
  }

  /* The rubber-banded position for one axis: untouched inside the range, and
     resisting outside it.  dimension 0 means the thing has no room to move at
     all, and then it does not — the formula answers 0 rather than dividing by
     nothing. */
  function dragBand(pos, min, max) {
    if (pos < min) return min - rubberBand(min - pos, max - min);
    if (pos > max) return max + rubberBand(pos - max, max - min);
    return pos;
  }

  /* The same key the stylesheet's first degradation block reads, asked through
     the one helper the page has for it — the legend's own settle is not a PCAPlot
     method and has to answer the same question. */
  PCAPlot.prototype._reduceMotion = function () {
    return prefersReducedMotion();
  };

  /* What the screen is showing, which during a travel is not what was asked for.
     Every writer still commits state.view synchronously — the URL fragment, the
     analysis context and the contract tests all read the value a gesture asked
     for, exactly as before — and only the projections, the tick positions, the
     ellipse scale and the status bar read this.  That split is what makes a
     travel interruptible rather than a script that has to finish: the second
     scroll of a wheel starts from the box you can see, not from the one the
     first scroll was heading for. */
  PCAPlot.prototype._viewNow = function () {
    return (this._anim && this._animView) ? this._animView : this.state.view;
  };

  /* Adopt the on-screen view as the real one and stop travelling — the way a
     gesture *grabs* a moving figure instead of snapping it.  A drag measures
     from state.view, so if a travel were still running while a pointer went
     down, the first move would teleport the cloud from the pixels the reader saw
     to the destination the previous gesture had asked for.  It reads _presented
     rather than _viewNow() because a step that has run but not yet drawn is a
     position nobody has seen: grabbing it would jump the figure by exactly one
     frame of travel, which at a fast flick is sixty-odd pixels.  Returns a copy. */
  PCAPlot.prototype._grabView = function () {
    var on = this._presented || this._viewNow();
    this._anim = null;
    this._animView = null;
    this._animVel = null;
    this.state.view = {
      minX: on.minX, maxX: on.maxX, minY: on.minY, maxY: on.maxY
    };
    return this.state.view;
  };

  /* Stop a travel without a new gesture: used when the 3D scene takes the
     canvas over.  A hidden SVG must not keep being repainted every frame, and
     the flat view that comes back has to start from the frame the reader last
     saw, not from a destination he never watched the figure reach.  Grabbing
     does exactly that, so this is deliberately the same operation. */
  PCAPlot.prototype._stopViewTravel = function () {
    if (!this._anim) return false;
    this._grabView();
    return true;
  };

  /* Begin travelling towards state.view.  Called *after* a gesture has committed
     its target, and it deliberately draws nothing: the caller already knows how
     to render, so a method that both started the animation and forced a frame
     would double the first one — and would hand the node harnesses a DOM to
     stub.  A travel that is already running is retargeted rather than replaced:
     the loop re-reads state.view every frame and _animVel carries over, so
     reversing mid-flight blends through the velocity instead of meeting a wall.
     Retargeting must NOT register a second frame loop: each loop integrates the
     same spring once per frame, so N loops would step the spring N times per
     frame against a dt measured once, and the figure would arrive early and
     repaint N times for every frame the browser draws. */
  PCAPlot.prototype._startViewTravel = function () {
    if (this._suppressViewTravel && this._suppressViewTravel()) return;
    var to = this.state.view;
    // Not _viewNow(): the caller has already committed state.view, so that would
    // answer with the destination.  _presented is the view the last frame showed.
    var from = this._presented || this.state.view;
    if (typeof requestAnimationFrame !== 'function' || this._reduceMotion()) {
      // No frame clock to animate against (a node harness, an old engine), or a
      // reader who asked for less motion: then the target simply *is* the view.
      this._anim = null;
      this._animView = null;
      this._animVel = null;
      return;
    }
    if (from.minX === to.minX && from.maxX === to.maxX
      && from.minY === to.minY && from.maxY === to.maxY) {
      this._anim = null;
      this._animView = null;
      // Dropping the velocity here matters as much as the flag: a travel that
      // turned out to be a no-op must not leave a rate behind for the next
      // gesture to inherit out of nowhere.
      this._animVel = null;
      return;
    }
    if (this._anim && this._animView) {
      // One loop owns the frame clock.  Leave _animView, _animVel and the loop's
      // own timestamp alone: restarting from _presented here would rewind the
      // spring by one frame on every wheel click, and resetting `last` would
      // make every frame answer dt = 1/60 regardless of the real frame time.
      return;
    }
    this._animView = {
      minX: from.minX, maxX: from.maxX, minY: from.minY, maxY: from.maxY
    };
    if (!this._animVel) {
      this._animVel = { minX: 0, maxX: 0, minY: 0, maxY: 0 };
    }
    this._anim = { last: 0 };
    var self = this;
    var edges = ['minX', 'maxX', 'minY', 'maxY'];
    requestAnimationFrame(function step(now) {
      if (self._suppressViewTravel && self._suppressViewTravel()) {
        self._stopViewTravel();
        return;
      }
      var a = self._anim, v = self._animView;
      if (!a || !v) return;
      // The destination is re-read every frame, not captured: a gesture that
      // commits again while this runs just changes where the same loop heads.
      var t = self.state.view;
      var dt = a.last ? (now - a.last) / 1000 : 1 / 60;
      a.last = now;
      if (dt >= 0.2) {
        // A hidden tab, or a machine that could not give a frame for a fifth of a
        // second.  Do not replay a travel nobody saw begin: land.
        self._anim = null;
        self._animView = null;
        self._animVel = null;
        self._requestDraw();
        return;
      }
      var worst = 0;
      for (var i = 0; i < 4; i++) {
        var k = edges[i];
        var s = springStep(v[k], self._animVel[k], t[k], dt, VIEW_OMEGA);
        v[k] = s.value;
        self._animVel[k] = s.vel;
        if (Math.abs(s.error) > worst) worst = Math.abs(s.error);
      }
      // A quarter of a pixel at any sane box, measured against the span rather
      // than in absolute PC units so a zoomed-in view does not crawl forever.
      if (worst <= Math.abs(t.maxX - t.minX) / 4000) {
        self._anim = null;
        self._animView = null;
        self._animVel = null;
      }
      self._requestDraw();
      if (self._anim) requestAnimationFrame(step);
    });
  };

  /* The seam between letting go and the cloud carrying on.  While the pointer is
     down the view tracks it 1:1; at release the last FLICK_WINDOW_MS of view
     positions give the hand-off velocity, and the destination is where Apple's
     decaying-velocity projection says it would come to rest — not wherever the
     finger happened to stop.  Every edge is shifted by the same amount, so the
     span is carried over untouched: a pan glides, it never zooms, and the 1:1
     property is a property of the view rather than of the frame rate.
     A drag that was already at rest hands over nothing (the window is stale), and
     so does a reader who asked for less motion — that one lands where the finger
     left it, exactly as before. */
  PCAPlot.prototype._panGlide = function (samples) {
    if (this._reduceMotion()) return false;
    var vel = dragVelocity(samples);
    var shiftX = projectTravel(vel.x, FLICK_DECELERATION);
    var shiftY = projectTravel(vel.y, FLICK_DECELERATION);
    var v = this._viewNow();
    // Half a pixel of travel is not worth a frame of it: below that the reader
    // has stopped, whatever the last two samples say.
    if (Math.abs(shiftX) + Math.abs(shiftY) < Math.abs(v.maxX - v.minX) / 2000) {
      return false;
    }
    this.state.view = {
      minX: v.minX + shiftX, maxX: v.maxX + shiftX,
      minY: v.minY + shiftY, maxY: v.maxY + shiftY
    };
    this._startViewTravel();
    return true;
  };

  /* The rectangle the KDE PNG actually covers: compute_kde_base64() grids over
     the un-padded bounds of every sample, so the overlay has to be placed by
     those numbers.  Using the (padded, and now square) view instead would smear
     the density beyond the samples it was estimated from. */
  PCAPlot.prototype._dataBounds = function () {
    if (this._boundsCache) return this._boundsCache;
    var pts = this.p.points;
    var minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    var valid = 0;
    for (var i = 0; i < pts.length; i++) {
      var x = +pts[i].PC1, y = +pts[i].PC2;
      if (!isFinite(x) || !isFinite(y)) continue;
      valid++;
      if (x < minX) minX = x;
      if (x > maxX) maxX = x;
      if (y < minY) minY = y;
      if (y > maxY) maxY = y;
    }
    this._boundsCache = valid
      ? { minX: minX, maxX: maxX, minY: minY, maxY: maxY }
      : { minX: -0.5, maxX: 0.5, minY: -0.5, maxY: 0.5 };
    return this._boundsCache;
  };

  /* The frame is a pure function of the drawing area's size.  The legend layout
     needs to ask "what would the bands be if the area were 120 px taller?"
     before it commits to that height, and the only honest way to answer is to
     run the same arithmetic the drawing uses — not a copy of it. */
  function plotFrameFromSize(w, h) {
    var side = w >= 1050 ? 270 : Math.max(92, Math.min(170, w * 0.16));
    var top = h >= 720 ? 118 : 86;
    var bottom = h >= 720 ? 170 : 128;
    var left = side, right = w - side;
    var ytop = top, ybot = h - bottom;
    if (right - left < 360) { left = 78; right = w - 52; }
    if (ybot - ytop < 280) { ytop = 48; ybot = h - 64; }
    var cx = (left + right) / 2, cy = (ytop + ybot) / 2;
    // A square box, so the isotropic view above really is isotropic: the axes
    // stay 1:1 whatever the window shape, and the leftover space is used by the
    // legend bands instead of by stretching the data.
    var box = Math.min(right - left, ybot - ytop);
    left = cx - box / 2;
    right = cx + box / 2;
    ytop = cy - box / 2;
    ybot = cy + box / 2;
    return { w: w, h: h, left: left, right: right, top: ytop, bottom: ybot };
  }

  /* Because the box is width-limited at ordinary window sizes, extra height is
     not extra data area — it lands entirely in the bands above and below the
     square.  That is what makes a taller page free for the plot: the scatter
     keeps the same side, and the legend gets somewhere to lie down. */
  PCAPlot.prototype._plotFrame = function () {
    return plotFrameFromSize(
      this.svg.clientWidth || 900, this.svg.clientHeight || 650);
  };

  /* The layout cache.  _plotFrame() starts by reading svg.clientWidth, and
     clientWidth is a forced layout: the browser has to recompute the whole page
     before it can answer.  Every point asks for its screen x and its screen y,
     so one frame of an 825-point plot used to cost ~1650 forced layouts and a
     20k-point plot ~40k — the figure would drop to a few frames per second long
     before the DOM itself got big.  draw() fills this cache once per render and
     the four projections below read it; anything that knows the window changed
     (the resize handler, _clear) drops it so the next read re-measures.
     _plotFrame() itself stays public: the tests and the export paths call it. */
  PCAPlot.prototype._frame = function () {
    if (!this._f) this._f = this._plotFrame();
    return this._f;
  };

  /* The four projections all read the view that is *on screen*, not the one a
     gesture asked for: while a travel is in flight they are what makes the frame
     move, and a hit test or a selection box has to answer against the same pixels
     the reader is looking at. */
  PCAPlot.prototype._sx = function (x) {
    var f = this._frame();
    var v = this._viewNow();
    return f.left + (x - v.minX)
      / (v.maxX - v.minX)
      * (f.right - f.left);
  };

  PCAPlot.prototype._sy = function (y) {
    var f = this._frame();
    var v = this._viewNow();
    return f.bottom - (y - v.minY)
      / (v.maxY - v.minY)
      * (f.bottom - f.top);
  };

  PCAPlot.prototype._invSx = function (x) {
    var f = this._frame();
    var v = this._viewNow();
    return v.minX + (x - f.left) / (f.right - f.left)
      * (v.maxX - v.minX);
  };

  PCAPlot.prototype._invSy = function (y) {
    var f = this._frame();
    var v = this._viewNow();
    return v.maxY - (y - f.top) / (f.bottom - f.top)
      * (v.maxY - v.minY);
  };

  /* ---------------------------------------------------------------
     Rendering helpers
     --------------------------------------------------------------- */

  PCAPlot.prototype._color = function (p) {
    if (p.is_target) return this.p.config.target_color || '#FFD400';
    if (this.state.modernBackground && p.is_modern_background) {
      var src = this.state.colorBy === 'population'
        ? p.population_color : p.group_color;
      return mutedColor(src);
    }
    return this.state.colorBy === 'population'
      ? p.population_color : p.group_color;
  };

  PCAPlot.prototype._alpha = function (p) {
    if (this.state.modernBackground && p.is_modern_background && !p.is_target) {
      var a = this.p.config.modern_background_alpha;
      return (typeof a === 'number' && isFinite(a)) ? Math.max(0, Math.min(1, a)) : 0.35;
    }
    return p.is_target ? 1 : 0.92;
  };

  PCAPlot.prototype._visible = function (p) {
    return !this.state.hiddenGroups.has(p.group)
      && !this.state.hiddenPops.has(p.population);
  };

  PCAPlot.prototype._dim = function (p) {
    if (this.state.highlightTarget) return !p.is_target;
    if (this.state.highlightGroup && p.group !== this.state.highlightGroup) return true;
    if (this.state.highlightPop && p.population !== this.state.highlightPop) return true;
    return false;
  };

  /* The other half of isolate: the class the reader clicked.  _dim says who
     fades; this says who gets the ring and the topmost layer. */
  PCAPlot.prototype._highlighted = function (p) {
    if (this.state.highlightTarget) return !!p.is_target;
    if (this.state.highlightGroup) return p.group === this.state.highlightGroup;
    if (this.state.highlightPop) return p.population === this.state.highlightPop;
    return false;
  };

  PCAPlot.prototype._clear = function () {
    while (this.svg.firstChild) this.svg.removeChild(this.svg.firstChild);
  };

  PCAPlot.prototype._el = function (name, attrs) {
    var e = document.createElementNS(this.ns, name);
    if (attrs) {
      for (var k in attrs) {
        if (attrs.hasOwnProperty(k)) e.setAttribute(k, attrs[k]);
      }
    }
    return e;
  };

  PCAPlot.prototype._shapeForPoint = function (p) {
    if (p.is_target) return this.p.config.target_shape || 'star';
    if (this.state.modernBackground && p.is_modern_background) return 'circle';
    return p.symbol;
  };

  PCAPlot.prototype._marker = function (p, x, y, r) {
    var c = this._color(p);
    var a = this._dim(p) ? 0.12 : this._alpha(p);
    var g = this._el('g', {});
    var shape = this._shapeForPoint(p);
    var self = this;
    function shapeEl() {
      if (shape === 'square') {
        return self._el('rect', {
          x: x - r, y: y - r, width: 2 * r, height: 2 * r
        });
      }
      if (shape === 'triangle') {
        return self._el('polygon', {
          points: x + ',' + (y - r) + ' ' + (x - r) + ',' + (y + r)
            + ' ' + (x + r) + ',' + (y + r)
        });
      }
      if (shape === 'diamond') {
        return self._el('polygon', {
          points: x + ',' + (y - r) + ' ' + (x - r) + ',' + y + ' '
            + x + ',' + (y + r) + ' ' + (x + r) + ',' + y
        });
      }
      if (shape === 'star') {
        return self._el('polygon', {
          points: starPoints(x, y, r * 1.35, r * 0.55)
        });
      }
      if (shape === 'pentagon' || shape === 'hexagon') {
        // The legend helpers draw these; the plot used to fall through to the
        // circle branch, so a population's legend symbol and its points disagreed.
        var n = shape === 'pentagon' ? 5 : 6;
        var polyPts = [];
        for (var i = 0; i < n; i++) {
          var ang = -Math.PI / 2 + i * 2 * Math.PI / n;
          polyPts.push((x + Math.cos(ang) * r * 1.15) + ','
            + (y + Math.sin(ang) * r * 1.15));
        }
        return self._el('polygon', { points: polyPts.join(' ') });
      }
      if (shape === 'cross') {
        return self._el('path', {
          d: 'M' + x + ',' + (y - r) + 'L' + x + ',' + (y + r)
            + 'M' + (x - r) + ',' + y + 'L' + (x + r) + ',' + y
        });
      }
      if (shape === 'x') {
        return self._el('path', {
          d: 'M' + (x - r) + ',' + (y - r) + 'L' + (x + r) + ',' + (y + r)
            + 'M' + (x + r) + ',' + (y - r) + 'L' + (x - r) + ',' + (y + r)
        });
      }
      return self._el('circle', { cx: x, cy: y, r: r });
    }
    var attrs = {
      fill: c,
      // Filled shapes get a white hairline rather than an outline in their own
      // colour: with hundreds of overlapping samples a same-colour stroke just
      // thickens the blob, while a light edge keeps neighbouring points readable
      // as separate samples. It also matches the PDF renderer.
      stroke: p.is_target
        ? (this.p.config.target_outline_color || '#FF0000')
        : '#ffffff',
      'stroke-width': p.is_target ? 1.4
        : (p.is_modern_background ? 0.4 : 0.6),
      opacity: a
    };
    var el = shapeEl();
    if (shape === 'cross' || shape === 'x') {
      el.setAttribute('fill', 'none');
      el.setAttribute('stroke', c);
      el.setAttribute('stroke-width', 0.7);
      el.setAttribute('opacity', a);
    } else {
      for (var k in attrs) el.setAttribute(k, attrs[k]);
    }
    g.appendChild(el);
    if (this._highlighted(p)) {
      // The isolate ring is a second outline at full opacity: at a background
      // point's own 0.35 alpha a dark stroke would read as one more faint
      // hairline. Line symbols have no fill to outline, so they get a circle.
      var ring = (shape === 'cross' || shape === 'x')
        ? this._el('circle', { cx: x, cy: y, r: r + 2 })
        : shapeEl();
      ring.setAttribute('fill', 'none');
      ring.setAttribute('stroke', '#1b252e');
      ring.setAttribute('stroke-width', 2);
      ring.setAttribute('opacity', 1);
      g.appendChild(ring);
    }
    return g;
  };

  PCAPlot.prototype._pointRadius = function (p) {
    var base = (this.p.config.point_size || 5) * this.state.pointScale;
    if (this.state.modernBackground && p.is_modern_background) {
      // Same meaning as in the PDF: a diameter ratio against a foreground
      // point of this renderer, never an area ratio. Read as a number so a
      // configured 0 means "zero" instead of falling back to the default.
      var ratio = Number(this.p.config.modern_background_size_multiplier);
      return base * (isFinite(ratio) && ratio > 0 ? ratio : 1);
    }
    return base;
  };

  PCAPlot.prototype._targetRadius = function () {
    return (this.p.config.point_size || 5) * this.state.pointScale
      * (this.p.config.target_size_multiplier || 1.8) * this.state.targetScale;
  };

  PCAPlot.prototype._pointLabel = function (p) {
    if (this.state.labelMode === 'group') return p.group;
    if (this.state.labelMode === 'sample_id') return p.sample_id;
    if (this.state.labelMode === 'population') return p.population;
    return '';
  };

  /* The hover chip, placed next to the cursor.  Split out of _bindTooltip because
     a batched background point has no element to listen on — the hit index calls
     this directly with the pointer position. */
  PCAPlot.prototype._showTooltip = function (p, clientX, clientY) {
    // The chip shows the colour the point is actually drawn in (so a muted
    // background point is not labelled with its saturated legend colour), and
    // the label/value rows let the eye scan down instead of parsing prose.
    this.tip.innerHTML = '<div class="tipHead">'
      + '<span class="tipChip" style="background:' + esc(sanitizeColor(this._color(p), '#999999')) + '"></span>'
      + '<b>' + esc(p.sample_id) + '</b>'
      + (p.is_target ? '<span class="tipTag">target</span>' : '')
      + '</div>'
      + '<div class="tipRow"><span>group</span><em>' + esc(p.group) + '</em></div>'
      + '<div class="tipRow"><span>population</span><em>' + esc(p.population) + '</em></div>'
      + '<div class="tipRow"><span>PC1</span><em>' + (+p.PC1).toFixed(5) + '</em></div>'
      + '<div class="tipRow"><span>PC2</span><em>' + (+p.PC2).toFixed(5) + '</em></div>';
    this.tip.style.display = 'block';
    // #tooltip is position:absolute inside the <section>, so its origin is the
    // section's box, not the viewport: clientX/clientY have to be offset by the
    // section's own position or the tooltip trails the cursor by the sidebar width.
    var host = this.tip.parentNode.getBoundingClientRect();
    var x = clientX - host.left + 12;
    var y = clientY - host.top + 12;
    var tw = this.tip.offsetWidth, th = this.tip.offsetHeight;
    if (x + tw > host.width - 4) x = clientX - host.left - tw - 12;
    if (y + th > host.height - 4) y = clientY - host.top - th - 12;
    this.tip.style.left = Math.max(2, x) + 'px';
    this.tip.style.top = Math.max(2, y) + 'px';
  };

  PCAPlot.prototype._hideTooltip = function () {
    this.tip.style.display = 'none';
  };

  /* Click, or shift-click: selection stores point indices, which is what the
     sidebar and the CSV export read back. */
  PCAPlot.prototype._selectPoint = function (p, shiftKey) {
    if (shiftKey) {
      if (this.state.selected.has(p.idx)) this.state.selected.delete(p.idx);
      else this.state.selected.add(p.idx);
    } else {
      this.state.selected = new Set([p.idx]);
    }
    this.draw();
  };

  PCAPlot.prototype._bindTooltip = function (node, p) {
    var self = this;
    // Every interactive marker carries its index: the canvas-level tooltip
    // handler uses it to stand aside when the browser already hit-tested a real
    // point under the cursor.
    node.dataset.idx = String(p.idx);
    node.addEventListener('mousemove', function (ev) {
      self._showTooltip(p, ev.clientX, ev.clientY);
    });
    node.addEventListener('mouseleave', function () {
      self._hideTooltip();
    });
    node.addEventListener('click', function (ev) {
      // A click that ends a box-select drag must not throw the selection away.
      if (self._suppressNextClick) { self._suppressNextClick = false; return; }
      self._selectPoint(p, ev.shiftKey);
    });
  };

  /* ---------------------------------------------------------------
     Background batching and the hit index (large samples)
     --------------------------------------------------------------- */

  /* How many modern background samples make the cloud worth merging into paths.
     Below it every point keeps its own element, because one <path> paints its
     union in a single fill: overlapping semi-transparent circles stop darkening
     where they overlap, and a 782-point cloud printed at 600 dpi would show it.
     Above it the alternative is worse — at 20k samples the page carries 20k <g>
     + 20k shape + 60k listeners, and it stutters on every zoom long before the
     figure itself stops being readable. */
  var BACKGROUND_BATCH_LIMIT = 3000;

  function circleSubpath(x, y, r) {
    var a = (x - r).toFixed(2), b = (y).toFixed(2), d = (2 * r).toFixed(2);
    var rr = r.toFixed(2);
    return 'M' + a + ',' + b + 'a' + rr + ',' + rr + ' 0 1,0 ' + d + ',0 a'
      + rr + ',' + rr + ' 0 1,0 -' + d + ',0Z';
  }

  /* Draw the whole cloud as one <path> per colour/opacity/size, and keep a grid
     over the same points so hovering and clicking still reach individual
     samples (see _hitTest). */
  PCAPlot.prototype._drawBatchedBackground = function (layer, points) {
    var self = this;
    var buckets = Object.create(null);
    var order = [];
    points.forEach(function (p) {
      var r = self._pointRadius(p);
      var key = self._color(p) + '|' + (self._dim(p) ? 0.12 : self._alpha(p))
        + '|' + r.toFixed(2);
      var b = buckets[key];
      if (!b) {
        b = buckets[key] = { color: self._color(p), r: r,
          opacity: self._dim(p) ? 0.12 : self._alpha(p), d: [] };
        order.push(b);
      }
      b.d.push(circleSubpath(self._sx(+p.PC1), self._sy(+p.PC2), r));
    });
    order.forEach(function (b) {
      layer.appendChild(self._el('path', {
        d: b.d.join(''),
        fill: b.color, stroke: '#ffffff', 'stroke-width': 0.4,
        opacity: b.opacity, 'pointer-events': 'none'
      }));
    });
    this._buildHitIndex(points);
  };

  /* A uniform grid in screen space, rebuilt with the frame it describes.  A
     linear scan over 20k points per mousemove is 20k square roots per frame,
     which is the cost this replaces; 3x3 cells of 24 px is about a dozen. */
  PCAPlot.prototype._buildHitIndex = function (points) {
    var cell = 24;
    var map = Object.create(null);
    var maxReach = 0;
    for (var i = 0; i < points.length; i++) {
      var p = points[i];
      var x = this._sx(+p.PC1), y = this._sy(+p.PC2);
      var r = p.is_target ? this._targetRadius() : this._pointRadius(p);
      if (r + 3 > maxReach) maxReach = r + 3;
      var key = Math.floor(x / cell) + ',' + Math.floor(y / cell);
      if (!map[key]) map[key] = [];
      map[key].push({ p: p, x: x, y: y, r: r });
    }
    this._hit = { cell: cell, map: map, maxReach: maxReach };
  };

  PCAPlot.prototype._hitTest = function (px, py) {
    var h = this._hit;
    if (!h) return null;
    var cx = Math.floor(px / h.cell), cy = Math.floor(py / h.cell);
    var rad = Math.max(1, Math.ceil((h.maxReach || 0) / h.cell));
    var best = null, bestD = Infinity;
    for (var i = -rad; i <= rad; i++) {
      for (var j = -rad; j <= rad; j++) {
        var bucket = h.map[(cx + i) + ',' + (cy + j)];
        if (!bucket) continue;
        for (var k = 0; k < bucket.length; k++) {
          var e = bucket[k];
          var dx = e.x - px, dy = e.y - py;
          var d = dx * dx + dy * dy;
          var reach = e.r + 3;
          if (d <= reach * reach && d < bestD) { bestD = d; best = e.p; }
        }
      }
    }
    return best;
  };

  /* Pointer coordinates in the SVG's own user space (its viewBox is the client
     box, so a plain offset is enough — no getScreenCTM matrix to invert). */
  PCAPlot.prototype._pointerPos = function (ev) {
    var rect = this.svg.getBoundingClientRect();
    var sx = rect.width ? this.svg.viewBox.baseVal.width / rect.width : 1;
    var sy = rect.height ? this.svg.viewBox.baseVal.height / rect.height : 1;
    return {
      x: (ev.clientX - rect.left) * (isFinite(sx) && sx > 0 ? sx : 1),
      y: (ev.clientY - rect.top) * (isFinite(sy) && sy > 0 ? sy : 1)
    };
  };

  /* ---------------------------------------------------------------
     95% data ellipses
     --------------------------------------------------------------- */

  /* The same layer the static figure draws with group_envelope: ellipse95 —
     render_matplotlib.py's _group_stats / _ellipse_axes, ported.  The payload
     carries no statistics, so the browser computes them; it is one O(n) pass
     per class and it is cached, keyed on the colouring dimension.

     scipy.stats.chi2.ppf(0.95, 2): the radius factor that turns a covariance
     ellipse of two PC coordinates into the region holding 95% of the class. */
  var CHISQ_95_TWO_DOF = 5.991464547107979;
  var ELLIPSE_SCALE = Math.sqrt(CHISQ_95_TWO_DOF);
  /* The static figure's print weights (0.5 pt at 600 dpi) are too faint on
     screen, so the interactive layer uses its own; the opacities are the ones
     _add_group_envelopes uses. */
  var ELLIPSE_FILL_OPACITY = 0.06;
  var ELLIPSE_STROKE_OPACITY = 0.50;
  var ELLIPSE_STROKE_WIDTH = 1;
  var ELLIPSE_DIM_OPACITY = 0.15;
  /* The layer is built only over samples the run marked modern background, so a
     page rendered without --modern-poplist has nothing to draw.  Until this
     round it said so nowhere: every box looked ticked and not one of them could
     change what was on the screen.  These are the two sentences that admit it —
     the second is what the master switch is asked to show, in its own tooltip,
     because the button itself still works. */
  var BOX_NO_ELLIPSE = ' - draws nothing: no sample of this class is marked'
    + ' modern background';
  var ELLIPSE_LAYER_HELP = 'One 95% data ellipse per modern-background class of'
    + ' the current colouring - the reference populations, not the ancient or'
    + ' target samples.  Leave one out with the small box at the right of its'
    + ' name.';

  /* The statistics of one class in the plane spanned by two coordinate arrays:
     the mean, the sample covariance, its two eigenvalues and the angle of the
     major axis.  Axis-agnostic on purpose — the 3D view asks for the same
     statistic on other pairs of columns, and a helper that took column names
     would force this file to know which axes exist. */
  PCAPlot.prototype._pairEllipse = function (xs, ys) {
    var len = Math.min(xs.length, ys.length);
    // Two passes, in payload order, because that is what the Python does: the
    // contract test compares the two float-for-float and a one-pass sum of
    // squares would not agree bit for bit.
    var n = 0, meanX = 0, meanY = 0;
    for (var k = 0; k < len; k++) {
      var xk = +xs[k], yk = +ys[k];
      if (!isFinite(xk) || !isFinite(yk)) continue;
      meanX += xk; meanY += yk; n++;
    }
    if (n < 3) return null;   // a hull of 2 is a line and of 1 a dot: same rule here
    meanX /= n; meanY /= n;
    var vx = 0, vy = 0, cov = 0;
    for (var m = 0; m < len; m++) {
      var xm = +xs[m], ym = +ys[m];
      if (!isFinite(xm) || !isFinite(ym)) continue;
      var dx = xm - meanX, dy = ym - meanY;
      vx += dx * dx; vy += dy * dy; cov += dx * dy;
    }
    vx /= (n - 1); vy /= (n - 1); cov /= (n - 1);
    if (!isFinite(vx) || !isFinite(vy) || !isFinite(cov)) return null;

    var trace = vx + vy;
    var dd = Math.sqrt(Math.max((vx - vy) * (vx - vy) + 4.0 * cov * cov, 0.0));
    var lam1 = Math.max((trace + dd) / 2.0, 0.0);
    var lam2 = Math.max((trace - dd) / 2.0, 0.0);
    return {
      n: n,
      meanX: meanX, meanY: meanY,
      // The two marginal SDs are handed back with the ellipse because the
      // analysis context wants them.  Recomputing them elsewhere would put a
      // second covariance accumulation in this file, which is exactly the
      // divergence the 3D view was built to avoid.
      sdX: Math.sqrt(Math.max(vx, 0.0)), sdY: Math.sqrt(Math.max(vy, 0.0)),
      a: Math.sqrt(lam1) * ELLIPSE_SCALE,
      b: Math.sqrt(lam2) * ELLIPSE_SCALE,
      // degrees, counter-clockwise from +x in data space, as matplotlib's
      // Ellipse(angle=) takes it.  The multiply order mirrors math.degrees()
      // in _ellipse_axes: half the angle first, then the conversion factor,
      // so the two agree bit for bit rather than merely closely.
      theta: Math.atan2(2.0 * cov, vx - vy) * 0.5 * (180.0 / Math.PI)
    };
  };

  /* One ellipse per class of the dimension currently coloured by, built over
     the members the run marked modern background — samples the user has hidden
     still define the spread, exactly as in the static figure, which knows
     nothing about the browser's visibility state.  The gate is the same one
     there: this layer characterises the reference clouds, and an ancient or
     target class is a few individuals placed among them, not a population being
     sampled.  So a class with no modern-background member has no ellipse here
     either, and the static figure's group_envelope layer draws none for it. */
  PCAPlot.prototype._buildClassEllipses = function (dim) {
    var names = Object.create(null);
    var order = [];
    var pts = this.p.points;
    for (var i = 0; i < pts.length; i++) {
      var p = pts[i];
      if (!p.is_modern_background) continue;
      var name = Object.prototype.hasOwnProperty.call(p, dim) ? p[dim] : undefined;
      if (name === undefined || name === null) continue;
      var bucket = names[name];
      if (!bucket) {
        var colKey = dim + '_color';
        bucket = names[name] = { xs: [], ys: [], rows: [],
          color: (Object.prototype.hasOwnProperty.call(p, colKey) && p[colKey]) || '#666666' };
        order.push(name);
      }
      bucket.xs.push(+p.PC1);
      bucket.ys.push(+p.PC2);
      // The members themselves, so another view can take the same class over a
      // different pair of columns without re-deciding who belongs to it.
      bucket.rows.push(p);
    }

    var self = this;
    var byName = Object.create(null);
    order.forEach(function (name) {
      var bucket = names[name];
      var e = self._pairEllipse(bucket.xs, bucket.ys);
      if (!e) return;
      e.color = bucket.color;
      byName[name] = e;
    });
    return { dim: dim, order: order, byName: byName, members: names };
  };

  PCAPlot.prototype._classEllipses = function () {
    var dim = this.state.colorBy === 'population' ? 'population' : 'group';
    if (!this._ellipseCache || this._ellipseCache.dim !== dim) {
      this._ellipseCache = this._buildClassEllipses(dim);
    }
    return this._ellipseCache;
  };

  /* Pixels per PC unit.  The view is squared by _squareView and _plotFrame
     forces a square axes box, so the x and y scales are equal and a data-space
     ellipse reaches the screen as a similarity transform — semi-axes scale by
     one factor, and the only other change is the sign of the rotation, because
     screen y grows downwards. */
  PCAPlot.prototype._ellipsePixelScale = function () {
    var f = this._frame();
    var v = this._viewNow();
    return (f.right - f.left) / (v.maxX - v.minX);
  };

  /* Whether one class's ellipse is drawn, and how faintly.  Shared by the SVG
     and the canvas path so the two cannot drift apart: a class the samples of
     which are hidden gets no outline (it would assert a spread for points that
     are not on the page), and isolation dims the rest instead of deleting them. */
  PCAPlot.prototype._ellipseStyle = function (name) {
    var byPop = this.state.colorBy === 'population';
    var hidden = byPop ? this.state.ellipseOffPops : this.state.ellipseOffGroups;
    if (hidden.has(name)) return null;
    var invisible = byPop ? this.state.hiddenPops : this.state.hiddenGroups;
    if (invisible.has(name)) return null;
    if (this.state.highlightTarget) return { opacity: ELLIPSE_DIM_OPACITY };
    var highlight = byPop ? this.state.highlightPop : this.state.highlightGroup;
    if (highlight && highlight !== name) return { opacity: ELLIPSE_DIM_OPACITY };
    return { opacity: 1 };
  };

  /* How the layer is inked: the three weights the flat figure's envelope uses,
     handed out as one object so the SVG path, the canvas export and the 3D view
     cannot each carry their own copy of a number. */
  PCAPlot.prototype._ellipseInk = function () {
    return {
      fill: ELLIPSE_FILL_OPACITY,
      stroke: ELLIPSE_STROKE_OPACITY,
      width: ELLIPSE_STROKE_WIDTH,
      dim: ELLIPSE_DIM_OPACITY
    };
  };

  PCAPlot.prototype._drawClassEllipses = function (layer) {
    if (!this.state.showEllipses) return;
    var cache = this._classEllipses();
    var k = this._ellipsePixelScale();
    var ink = this._ellipseInk();
    var self = this;
    cache.order.forEach(function (name) {
      var e = cache.byName[name];
      if (!e) return;
      var style = self._ellipseStyle(name);
      if (!style) return;
      layer.appendChild(self._el('ellipse', {
        // Which class this outline is: the exported SVG stays self-describing,
        // and a test or a probe can address one ellipse by name.
        'data-class': name,
        cx: self._sx(e.meanX), cy: self._sy(e.meanY),
        rx: e.a * k, ry: e.b * k,
        transform: 'rotate(' + (-e.theta) + ' ' + self._sx(e.meanX)
          + ' ' + self._sy(e.meanY) + ')',
        fill: e.color, 'fill-opacity': ink.fill,
        stroke: e.color, 'stroke-opacity': ink.stroke,
        'stroke-width': ink.width,
        opacity: style.opacity,
        'pointer-events': 'none'
      }));
    });
  };

  PCAPlot.prototype._drawClassEllipsesOnCanvas = function (ctx) {
    if (!this.state.showEllipses) return;
    var cache = this._classEllipses();
    var k = this._ellipsePixelScale();
    var ink = this._ellipseInk();
    var self = this;
    cache.order.forEach(function (name) {
      var e = cache.byName[name];
      if (!e) return;
      var style = self._ellipseStyle(name);
      if (!style) return;
      var cx = self._sx(e.meanX), cy = self._sy(e.meanY);
      ctx.save();
      ctx.globalAlpha = style.opacity;
      ctx.beginPath();
      ctx.ellipse(cx, cy, e.a * k, e.b * k, -e.theta * Math.PI / 180, 0, 2 * Math.PI);
      ctx.fillStyle = e.color;
      ctx.globalAlpha = style.opacity * ink.fill;
      ctx.fill();
      ctx.strokeStyle = e.color;
      ctx.lineWidth = ink.width;
      ctx.globalAlpha = style.opacity * ink.stroke;
      ctx.stroke();
      ctx.restore();
    });
  };

  /* ---------------------------------------------------------------
     Main draw
     --------------------------------------------------------------- */



  PCAPlot.prototype.draw = function () {
    // The view this frame puts on screen, recorded before anything is projected.
    // A gesture that starts a travel cannot ask _viewNow() where it began — by
    // then it has already committed state.view, so _viewNow() answers with the
    // destination and the travel finds nothing left to cross.  It reads this
    // instead, which is why the first wheel of a session travels rather than
    // jumps.  A page that has not drawn yet has no presented view and a load
    // therefore falls straight into place, which is right: there was nothing on
    // screen to move away from.
    // Copied, not aliased.  _viewNow() answers with the live animation object and
    // the step mutates it in place, so a reference here would record where the
    // frame is *going* the moment the step runs after this draw — and a grab that
    // started from it would begin a frame ahead of the pixels it was meant to
    // match.  One object per render, next to the frame cache below.
    var shown = this._viewNow();
    this._presented = {
      minX: shown.minX, maxX: shown.maxX, minY: shown.minY, maxY: shown.maxY
    };
    this._clear();
    // One forced layout per render, not per point (see _frame).
    var f = this._plotFrame();
    this._f = f;
    var w = f.w;
    var h = f.h;
    this.svg.setAttribute('viewBox', '0 0 ' + w + ' ' + h);

    // White background
    this.svg.appendChild(this._el('rect', {
      x: 0, y: 0, width: w, height: h, fill: 'white'
    }));

    // Everything data-driven is clipped to the axes box. Without it, points,
    // labels and the density overlay spilled over the frame and the axis labels
    // as soon as the view was zoomed or panned.
    var defs = this._el('defs', {});
    var clip = this._el('clipPath', { id: 'pcaDataClip' });
    clip.appendChild(this._el('rect', {
      x: f.left, y: f.top, width: f.right - f.left, height: f.bottom - f.top
    }));
    defs.appendChild(clip);
    this.svg.appendChild(defs);

    // Gridlines and tick text go under the data, so they are drawn before the
    // clipped layer exists.
    this._drawTicks(f);

    var layer = this._el('g', { 'clip-path': 'url(#pcaDataClip)' });
    this.svg.appendChild(layer);

    // KDE heatmap overlay. Anchored to the sample bounds the grid was computed
    // over, then projected through the current view, so it tracks zoom and pan
    // without drifting off the samples it describes.
    if (this.state.showDensity && this.p.kdeImage) {
      var gv = this._dataBounds();
      var kx0 = this._sx(gv.minX), kx1 = this._sx(gv.maxX);
      var ky0 = this._sy(gv.maxY), ky1 = this._sy(gv.minY);
      layer.appendChild(this._el('image', {
        href: 'data:image/png;base64,' + this.p.kdeImage,
        x: kx0, y: ky0,
        width: Math.max(1, kx1 - kx0), height: Math.max(1, ky1 - ky0),
        preserveAspectRatio: 'none'
      }));
    }

    // 95% data ellipses for the classes being coloured, under the points: the
    // outline describes a cloud, it must not replace it.
    this._drawClassEllipses(layer);

    // Plot border
    this.svg.appendChild(this._el('rect', {
      x: f.left, y: f.top,
      width: f.right - f.left, height: f.bottom - f.top,
      fill: 'none', stroke: '#1b252e', 'stroke-width': 1
    }));

    // X axis label
    var xl = this._el('text', {
      x: (f.left + f.right) / 2, y: f.bottom + 38,
      'text-anchor': 'middle', 'font-family': 'Arial,Helvetica,sans-serif',
      'font-size': 13, fill: '#1b252e'
    });
    xl.textContent = this.p.xLabel;
    this.svg.appendChild(xl);

    // Y axis label
    var yl = this._el('text', {
      x: f.left - 48, y: (f.top + f.bottom) / 2,
      'text-anchor': 'middle', 'font-family': 'Arial,Helvetica,sans-serif',
      'font-size': 13, fill: '#1b252e',
      transform: 'rotate(-90 ' + (f.left - 48) + ' ' + ((f.top + f.bottom) / 2) + ')'
    });
    yl.textContent = this.p.yLabel;
    this.svg.appendChild(yl);

    var self = this;

    // The isolated class is collected here and drawn once, above everything
    // else, at the end. The base passes skip its points: painting a 0.35-alpha
    // fill twice would darken the very class the reader asked to see.
    var hlPts = [];

    // Layer 1: Modern background as points (not per-sample text)
    if (this.state.modernBackground) {
      var bg = [];
      var bgTotal = 0;
      this.p.points.forEach(function (p) {
        if (!p.is_modern_background || p.is_target) return;
        if (!self._visible(p)) return;
        bgTotal++;
        if (self._highlighted(p)) { hlPts.push(p); return; }
        bg.push(p);
      });
      // The merge decision stays on the full cloud size: isolating a class
      // must not push the remaining cloud under the limit and explode it
      // back into thousands of per-point nodes.
      if (bgTotal >= BACKGROUND_BATCH_LIMIT) {
        // One path per colour plus a grid the pointer can query — see
        // _drawBatchedBackground for what the merge costs and what it buys.
        self._drawBatchedBackground(layer, bg);
      } else {
        self._hit = null;
        bg.forEach(function (p) {
          var x = self._sx(+p.PC1);
          var y = self._sy(+p.PC2);
          var m = self._marker(p, x, y, self._pointRadius(p));
          self._bindTooltip(m, p);
          layer.appendChild(m);
        });
      }
    } else {
      this._hit = null;
    }

    // Population centroid labels (one per modern population)
    this._drawPopulationCentroidLabels(layer);

    // Layer 2: Non-target, non-modern points
    this.p.points.forEach(function (p) {
      if (p.is_target) return;
      if (self.state.modernBackground && p.is_modern_background) return;
      if (!self._visible(p)) return;
      var x = self._sx(+p.PC1);
      var y = self._sy(+p.PC2);
      var r = self._pointRadius(p);
      if (self._highlighted(p)) {
        hlPts.push(p);
      } else {
        var m = self._marker(p, x, y, r);
        self._bindTooltip(m, p);
        layer.appendChild(m);
        self._drawPointLabelSvg(p, x, y, r, false, layer);
      }
    });

    // Layer 3: Target points
    this.p.points.forEach(function (p) {
      if (!p.is_target) return;
      if (!self._visible(p)) return;
      var x = self._sx(+p.PC1);
      var y = self._sy(+p.PC2);
      var r = self._targetRadius();
      if (self._highlighted(p)) {
        hlPts.push(p);
      } else {
        var m = self._marker(p, x, y, r);
        self._bindTooltip(m, p);
        layer.appendChild(m);
        if (self.state.showTargetLabels) {
          var t = self._el('text', {
            x: x + 9, y: y - 9,
            'font-family': 'Arial,Helvetica,sans-serif',
            'font-size': 12, 'font-weight': '700', fill: '#111',
            // paint-order puts the thick white stroke *under* the glyphs, so a
            // label stays readable where it crosses the cloud while remaining
            // real, selectable text (a background rect would hide the points).
            stroke: '#ffffff', 'stroke-width': 3,
            'paint-order': 'stroke', 'stroke-linejoin': 'round'
          });
          t.textContent = p.target_label || p.sample_id;
          layer.appendChild(t);
        }
        self._drawPointLabelSvg(p, x, y, r, true, layer);
      }
    });

    // Selection circles
    if (this.state.selected.size) {
      var selArr = Array.from(this.state.selected);
      selArr.forEach(function (idx) {
        var p = self.p.points[idx];
        if (!self._visible(p)) return;
        // Sized off the point itself. The old fixed r=10 sat *inside* a modern
        // background point (2.5x the foreground radius in the old demo config)
        // and floated well off a 4.5 px foreground point, so neither read as
        // "this sample is selected".
        var rr = (p.is_target ? self._targetRadius() : self._pointRadius(p)) + 4.5;
        layer.appendChild(self._el('circle', {
          cx: self._sx(+p.PC1), cy: self._sy(+p.PC2),
          r: rr, fill: 'none', stroke: '#0f1d2b', 'stroke-width': 1.6,
          'stroke-dasharray': '3 2'
        }));
      });
    }

    // The isolated class on top: its own clipped group after the data layer
    // (above every point and the selection rings) but before the plot border,
    // which stays the outermost stroke on the axes box.
    if (hlPts.length) {
      var hlLayer = this._el('g', { 'clip-path': 'url(#pcaDataClip)' });
      this.svg.insertBefore(hlLayer, layer.nextSibling);
      hlPts.forEach(function (p) {
        var r = p.is_target ? self._targetRadius() : self._pointRadius(p);
        var m = self._marker(p, self._sx(+p.PC1), self._sy(+p.PC2), r);
        self._bindTooltip(m, p);
        hlLayer.appendChild(m);
      });
      hlPts.forEach(function (p) {
        if (!p.is_target && self.state.modernBackground && p.is_modern_background) return;
        var x = self._sx(+p.PC1);
        var y = self._sy(+p.PC2);
        var r = p.is_target ? self._targetRadius() : self._pointRadius(p);
        if (p.is_target && self.state.showTargetLabels) {
          var t = self._el('text', {
            x: x + 9, y: y - 9,
            'font-family': 'Arial,Helvetica,sans-serif',
            'font-size': 12, 'font-weight': '700', fill: '#111',
            stroke: '#ffffff', 'stroke-width': 3,
            'paint-order': 'stroke', 'stroke-linejoin': 'round'
          });
          t.textContent = p.target_label || p.sample_id;
          hlLayer.appendChild(t);
        }
        self._drawPointLabelSvg(p, x, y, r, !!p.is_target, hlLayer);
      });
    }

    this._drawLegend();
    this._applyHighlightClasses();
    this._updateSelected();
    this._scheduleHashWrite();
  };

  PCAPlot.prototype._ticks = function (min, max) {
    if (!isFinite(min) || !isFinite(max)) return [0];
    var span = max - min;
    if (!isFinite(span) || !(span > 0)) return [min];
    var raw = span / 6;
    var mag = Math.pow(10, Math.floor(Math.log(raw) / Math.LN10));
    var norm = raw / mag;
    var step = (norm >= 5 ? 5 : norm >= 2 ? 2 : 1) * mag;
    if (!isFinite(step) || !(step > 0)) return [min];
    var out = [];
    var limit = max + step * 1e-6;
    for (var v = Math.ceil(min / step) * step, iter = 0; v <= limit && iter < 1000; iter++) {
      out.push(Math.abs(v) < step * 1e-6 ? 0 : v);
      var next = v + step;
      if (next === v || !isFinite(next)) break;
      v = next;
    }
    return out.length ? out : [min];
  };

  PCAPlot.prototype._fmtTick = function (v) {
    var a = Math.abs(v);
    if (a > 0 && (a >= 10000 || a < 0.01)) return v.toExponential(1);
    return String(Math.round(v * 1000) / 1000);
  };

  PCAPlot.prototype._tickPositions = function () {
    var v = this._viewNow();
    return { xs: this._ticks(v.minX, v.maxX), ys: this._ticks(v.minY, v.maxY) };
  };

  PCAPlot.prototype._drawTicks = function (f) {
    var self = this;
    var pos = this._tickPositions();
    pos.xs.forEach(function (t) {
      var x = self._sx(t);
      if (x < f.left - 0.5 || x > f.right + 0.5) return;
      self.svg.appendChild(self._el('line', {
        x1: x, y1: f.top, x2: x, y2: f.bottom,
        stroke: '#e8edf2', 'stroke-width': 0.6
      }));
      self.svg.appendChild(self._el('line', {
        x1: x, y1: f.bottom, x2: x, y2: f.bottom + 5,
        stroke: '#1b252e', 'stroke-width': 1
      }));
      var label = self._el('text', {
        x: x, y: f.bottom + 18, 'text-anchor': 'middle',
        'font-family': 'Arial,Helvetica,sans-serif', 'font-size': 10,
        fill: '#3d4b57'
      });
      label.textContent = self._fmtTick(t);
      self.svg.appendChild(label);
    });
    pos.ys.forEach(function (t) {
      var y = self._sy(t);
      if (y < f.top - 0.5 || y > f.bottom + 0.5) return;
      self.svg.appendChild(self._el('line', {
        x1: f.left, y1: y, x2: f.right, y2: y,
        stroke: '#e8edf2', 'stroke-width': 0.6
      }));
      self.svg.appendChild(self._el('line', {
        x1: f.left - 5, y1: y, x2: f.left, y2: y,
        stroke: '#1b252e', 'stroke-width': 1
      }));
      var label = self._el('text', {
        x: f.left - 8, y: y + 3.5, 'text-anchor': 'end',
        'font-family': 'Arial,Helvetica,sans-serif', 'font-size': 10,
        fill: '#3d4b57'
      });
      label.textContent = self._fmtTick(t);
      self.svg.appendChild(label);
    });
  };

  PCAPlot.prototype._drawPointLabelSvg = function (p, x, y, r, isTarget, host) {
    var label = this._pointLabel(p);
    if (!label) return;
    var t = this._el('text', {
      x: x + r + 4, y: y + 4,
      'font-family': 'Arial,Helvetica,sans-serif',
      'font-size': 10,
      fill: this._color(p),
      opacity: this._dim(p) ? 0.2 : 0.95
    });
    t.textContent = label;
    (host || this.svg).appendChild(t);
  };

  /* ---------------------------------------------------------------
     Population centroid labels (one per modern population)
     --------------------------------------------------------------- */

  /* The centroids the label layer is drawn from, shared by the SVG and the
     canvas export so the two cannot drift apart. */
  PCAPlot.prototype._populationCentroids = function () {
    var self = this;
    var centroids = Object.create(null);
    this.p.points.forEach(function (p) {
      if (!p.is_modern_background || p.is_target) return;
      if (!self._visible(p)) return;
      var x = +p.PC1, y = +p.PC2;
      if (!isFinite(x) || !isFinite(y)) return;
      var pop = p.population;
      if (!centroids[pop]) {
        centroids[pop] = { sumPC1: 0, sumPC2: 0, n: 0, color: p.group_color };
      }
      centroids[pop].sumPC1 += x;
      centroids[pop].sumPC2 += y;
      centroids[pop].n += 1;
    });
    return centroids;
  };

  PCAPlot.prototype._drawPopulationCentroidLabels = function (host) {
    if (!this.state.modernBackground || !this.state.showPopLabels) return;
    host = host || this.svg;
    var self = this;
    var centroids = this._populationCentroids();

    Object.keys(centroids).sort().forEach(function (pop) {
      var c = centroids[pop];
      var cx = self._sx(c.sumPC1 / c.n);
      var cy = self._sy(c.sumPC2 / c.n);
      // Leader line from centroid to label position (offset slightly)
      var lx = cx + 12, ly = cy - 8;
      var line = self._el('line', {
        x1: cx, y1: cy, x2: lx, y2: ly,
        stroke: mutedColor(c.color), 'stroke-width': 0.4, opacity: 0.6
      });
      host.appendChild(line);
      // The label uses the group's full colour, not the muted tint: the old
      // clamp (s<=0.38, l>=0.75) produced L* 0.74-0.82 and only 1.6-2.0:1
      // against the page, i.e. a 10 px string unreadable over the cloud it is
      // meant to name.  Palette colours are >= 2.8:1 by construction.
      var t = self._el('text', {
        x: lx + 3, y: ly + 3,
        'font-family': 'Arial,Helvetica,sans-serif',
        'font-size': 10,
        fill: c.color,
        stroke: '#ffffff', 'stroke-width': 2.4,
        'paint-order': 'stroke', 'stroke-linejoin': 'round',
        opacity: 0.92
      });
      t.textContent = pop;
      host.appendChild(t);
    });
  };

  /* The canvas copy of the same layer.  It used to not exist at all: the PNG
     and the preview PDF came out without a single population name while the
     screen showed fifteen of them, so the figure you exported was not the
     figure you were looking at.  Same offsets, same colours, same white
     under-stroke as the SVG above. */
  PCAPlot.prototype._drawPopulationCentroidLabelsOnCanvas = function (ctx) {
    if (!this.state.modernBackground || !this.state.showPopLabels) return;
    var centroids = this._populationCentroids();
    Object.keys(centroids).sort().forEach(function (pop) {
      var c = centroids[pop];
      var cx = this._sx(c.sumPC1 / c.n);
      var cy = this._sy(c.sumPC2 / c.n);
      var lx = cx + 12, ly = cy - 8;
      ctx.save();
      ctx.strokeStyle = mutedColor(c.color);
      ctx.globalAlpha = 0.6;
      ctx.lineWidth = 0.4;
      ctx.beginPath();
      ctx.moveTo(cx, cy);
      ctx.lineTo(lx, ly);
      ctx.stroke();
      ctx.restore();
      ctx.save();
      ctx.font = '10px Arial, Helvetica, sans-serif';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'alphabetic';
      ctx.globalAlpha = 0.92;
      ctx.lineJoin = 'round';
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 2.4;
      ctx.strokeText(pop, lx + 3, ly + 3);
      ctx.fillStyle = c.color;
      ctx.fillText(pop, lx + 3, ly + 3);
      ctx.restore();
    }, this);
  };

  // The legend layout belongs to the user: a rebuild must not move a panel he
  // dragged, and only the explicit "Reset legend layout" button re-flows.  The
  // drag handler below is therefore the only thing that records a position.
  // Snapshotting every panel here instead made the packer's own output just as
  // pinned as his, so a toggle that reflows the panels re-packed nothing — on the
  // monk page the modern-background panels kept the pre-toggle x-cursor and two
  // of them landed 22 px inside each other.
  var legendUserPos = Object.create(null);

  function rebuildLegendLayer() {
    var layer = document.getElementById('legend');
    layer.innerHTML = '';
    layer.dataset.ready = '';
  }

  /* What colour does a legend row carry?  Whatever the points are coloured by
     right now, because a row is a promise about the mark next to it.  Keeping
     the group colour while the scatter has moved to per-population colours
     points the reader at a hue no sample on the page wears. */
  PCAPlot.prototype._legendRowColor = function (population, fallback) {
    if (this.state.colorBy === 'population') {
      var map = this.p.populationColors;
      if (map && Object.prototype.hasOwnProperty.call(map, population) && map[population]) {
        return map[population];
      }
    }
    return fallback;
  };

  /* Repaint the rows already in the DOM.  A rebuild would re-flow the bands, and
     the legend layout is the user's, so colour follows "Color by" without moving
     a single panel: only the two paint attributes of each marker change. */
  PCAPlot.prototype._syncLegendColors = function () {
    var self = this;
    document.querySelectorAll('#legend .legendPanel').forEach(function (panel) {
      // Target rows are painted with the target colour by design, not the class
      // colour, so they are not this switch's business.
      if (panel.dataset.target === '1') return;
      var base = panel.dataset.color || '#999';
      var pops = [];
      try { pops = JSON.parse(panel.dataset.populations || '[]'); } catch (e) { return; }
      var rows = panel.querySelectorAll('.pop');
      if (rows.length !== pops.length) return;
      pops.forEach(function (p, i) {
        var shape = rows[i].querySelector('.legendMarker > *');
        if (!shape) return;
        var col = self._legendRowColor(p.population, base);
        // A cross and an x are strokes with nothing inside (see P93): painting
        // their fill would fill them in.
        if (shape.getAttribute('fill') !== 'none') shape.setAttribute('fill', col);
        shape.setAttribute('stroke', col);
      });
    });
  };

  PCAPlot.prototype._drawLegend = function () {
    var layer = document.getElementById('legend');
    if (layer.dataset.ready === '1') return;

    var self = this;
    var blocks = [];

    // Target block
    var targetRows = this.p.points.filter(function (p) { return p.is_target; });
    if (targetRows.length) {
      blocks.push({
        group: 'Target',
        posKey: TARGET_LEGEND_KEY,
        color: sanitizeColor(this.p.config.target_color, '#FFD400'),
        target: true,
        populations: Array.from(new Set(targetRows.map(function (p) { return p.population; }))).map(function (pop) {
          return { population: pop, symbol: self.p.config.target_shape || 'star' };
        })
      });
    }

    // Group blocks
    var gColors = this.p.groupColors || {};
    (this.p.groupedPopulationLegend || []).forEach(function (g) {
      var rawCol = Object.prototype.hasOwnProperty.call(gColors, g.group)
        ? gColors[g.group] : '#999999';
      var safeCol = sanitizeColor(rawCol, '#999999');
      if (self.state.modernBackground
        && (self.p.config.modern_groups || []).indexOf(g.group) !== -1) {
        blocks.push({
          group: g.group,
          posKey: g.group,
          color: safeCol,
          target: false,
          populations: g.populations,
          modernBg: true
        });
        return;
      }
      blocks.push({
        group: g.group,
        posKey: g.group,
        color: safeCol,
        target: false,
        populations: g.populations
      });
    });

    blocks.forEach(function (g) {
      var panel = document.createElement('div');
      panel.className = 'legendPanel flow';
      panel.dataset.group = g.group;
      panel.dataset.posKey = g.posKey;
      panel.dataset.color = g.color;
      panel.dataset.target = g.target ? '1' : '0';
      panel.dataset.populations = JSON.stringify(g.populations);
      panel.dataset.modernBg = g.modernBg ? '1' : '0';

      var bgAlpha = sanitizeAlpha(self.p.config.modern_background_alpha, 0.35);
      // The swatch tracks the point opacity so the legend previews how faint the
      // cloud is. The *text* keeps a floor: at 0.45 a group name on a white card
      // is a grey smudge, and an unreadable legend entry is worse than one that
      // understates how faint its points are.
      var textAlpha = sanitizeAlpha(Math.max(0.72, bgAlpha), 0.72);
      var title = g.group + (g.modernBg ? ' (bg)' : '');
      var safeColor = sanitizeColor(g.color, '#999999');
      var mutedCol = sanitizeColor(g.modernBg ? mutedColor(safeColor) : safeColor, '#999999');
      var markerStyle = g.modernBg
        ? '<span class="swatch" style="background:' + esc(mutedCol) + ';opacity:' + esc(bgAlpha) + '"></span>'
        : '<span class="swatch" style="background:' + esc(safeColor) + '"></span>';
      var titleMarker = g.target
        ? legendMarkerHtml(self.p.config.target_shape || 'star', safeColor, true)
        : markerStyle;
      var titleOpacity = sanitizeAlpha(g.modernBg ? textAlpha : 1, 1);
      /* One <div> per population made a 95-row column, and its width was set by
         the longest name in it — lower_YR_Dinggong_Longshan_o1 measures 166 px
         at this size, so no panel holding it could ever be narrow enough for a
         side gutter.  The names now run on as a paragraph: each .pop is an
         atomic inline box (marker and name never split across lines), the block
         between them wraps.  The separators are real elements with real spaces,
         not ::after content — generated text inherits the nowrap of the item it
         hangs off, which turned the whole list into one unbreakable 1,141 px
         line. */
      var popItems = g.modernBg
        ? ''
        : '<div class="poplist" style="opacity:' + esc(titleOpacity) + '">'
          + g.populations.map(function (p) {
              return '<span class="pop">'
                + legendMarkerHtml(p.symbol,
                  sanitizeColor(self._legendRowColor(p.population, safeColor), '#999999'), g.target)
                + '<span>' + esc(p.population) + '</span></span>';
            }).join('<span class="sep">, </span>')
          + '</div>';

      panel.innerHTML = '<div class="legendTitle" style="opacity:' + esc(titleOpacity) + '">'
        + titleMarker + '<span class="legend-group-label" style="margin-left:4px;cursor:pointer">' + esc(title) + '</span></div>'
        + popItems;

      // Click group name in legend → highlight
      var titleSpan = panel.querySelector('.legend-group-label');
      if (titleSpan) {
        makeHighlightToggle(titleSpan, g.target ? 'target' : 'group', g.group, function () {
          if (g.target) {
            self.state.highlightTarget = !self.state.highlightTarget;
            self.state.highlightGroup = null;
            self.state.highlightPop = null;
          } else {
            self.state.highlightGroup = self.state.highlightGroup === g.group ? null : g.group;
            self.state.highlightPop = null;
            self.state.highlightTarget = false;
          }
          self.draw();
        });
      }

      layer.appendChild(panel);
      applyLegendScale(panel);
      makeDraggable(panel);
    });

    this._layoutLegend(layer);
    layer.dataset.ready = '1';
    if (this._hashArmed && typeof this._updateExportNote === 'function') {
      this._updateExportNote();
    }
  };

  var LEGEND_BAND_GAP = 6;
  // Tick labels and the axis title live between the box and the bottom of the
  // drawing area; the band has to start below them or it covers them.
  var LEGEND_AXIS_ROOM = 44;
  // The bottom band scrolls, so it has to leave room for the bar: a panel packed
  // to the band's right edge would otherwise be cut by the scrollbar.
  var LEGEND_SCROLLBAR_ROOM = 16;
  // A short window leaves almost no strip below the tick labels.  Under this the
  // pane would be a slit nobody can grab, so it borrows a little of the plot.
  var LEGEND_PANE_MIN = 120;

  /* Where the scrolling pane sits and how tall it may get.  The height is a
     maximum: a legend that needs 60 px gets a 60 px pane and no wall of white
     under it, a legend that needs 900 px gets this box and a scrollbar. */
  function legendPaneRect(f) {
    var y = f.bottom + LEGEND_AXIS_ROOM;
    return {
      x: 4, y: y,
      w: f.w - 8 - LEGEND_SCROLLBAR_ROOM,
      // Leave room for the 28 px status bar plus the 4 px bottom margin.
      h: Math.max(LEGEND_PANE_MIN, f.h - 28 - 4 - y)
    };
  }

  /* Three regions, tried in reading order: above the box, beside it, below it.
     The third has no bottom — the pane that shows it scrolls — so more groups
     than a screen can hold is not a failure case any more, and the page stops
     growing. */
  function legendBandRegions(f) {
    var pane = legendPaneRect(f);
    return [
      { x0: 4, x1: f.w - 4, y0: 4, y1: f.top - 6 },
      { x0: f.right + 4, x1: f.w - 4, y0: f.top, y1: f.bottom },
      { x0: pane.x, x1: pane.x + pane.w, y0: pane.y, y1: Infinity }
    ];
  }

  function hitsKeepOut(boxes, x, y, w, h) {
    for (var k = 0; k < boxes.length; k++) {
      var o = boxes[k];
      if (x < o.x + o.w && o.x < x + w && y < o.y + o.h && o.y < y + h) return o;
    }
    return null;
  }

  /* Shelves, tallest panel first: sorting by height lets the short panels
     finish the row a tall one started, where equal-height rows leave a ragged
     band at the bottom of every column.  Regions are tried above the plot, then
     down the right side, then in the pane below it, so the legend stays where a
     reader's eye is already travelling and only the overflow has to be scrolled
     to.  Panels the user parked are kept out of, so a rebuild can cover a new
     group but never lands on top of an arrangement he left.  Nothing here is
     random: the same panels in the same window always pack the same way, and
     every box carries the region it landed in — that is what decides whether the
     panel lives in the layer or inside the scrolling pane — together with the
     size that decided it, which is what the pane's scroll length is measured
     against. */
  function packLegendBands(f, sizes, indices, keepOut) {
    var regions = legendBandRegions(f);
    var obs = keepOut || [];
    var shelves = regions.map(function (r) {
      return { x: r.x0, y: r.y0, h: 0 };
    });
    var placed = {};
    var unplaced = [];
    indices.slice().sort(function (a, b) {
      return (sizes[b].h - sizes[a].h) || (a - b);
    }).forEach(function (i) {
      var s = sizes[i];
      for (var r = 0; r < regions.length; r++) {
        var reg = regions[r], sh = shelves[r];
        var block = hitsKeepOut(obs, sh.x, sh.y, s.w, s.h);
        if (!block && sh.x + s.w <= reg.x1 && sh.y + s.h <= reg.y1) {
          placed[i] = { x: sh.x, y: sh.y, w: s.w, h: s.h, r: r };
          sh.x += s.w + LEGEND_BAND_GAP;
          sh.h = Math.max(sh.h, s.h);
          return;
        }
        // Jump past whatever is actually in the way, which is lower than the
        // shelf's own panels whenever a parked panel sits inside it.
        var nextY = sh.y + Math.max(sh.h,
          block ? block.y + block.h - sh.y : 0) + LEGEND_BAND_GAP;
        if (reg.x0 + s.w <= reg.x1 && nextY + s.h <= reg.y1) {
          sh.y = nextY;
          sh.x = reg.x0;
          sh.h = 0;
          placed[i] = { x: sh.x, y: sh.y, w: s.w, h: s.h, r: r };
          sh.x += s.w + LEGEND_BAND_GAP;
          sh.h = Math.max(sh.h, s.h);
          return;
        }
      }
      unplaced.push(i);
    });
    return { placed: placed, unplaced: unplaced };
  }

  /* Decide where each panel goes, and how far the pane has to scroll to show it.
     Pure arithmetic: the frame and the packer are both functions of a size, so
     the hazards this layer kept hitting — a panel the user parked outside the
     area that shows it, a rebuild landing on one he left, a group too wide for
     any band — are testable without a browser.  There used to be a search here
     that asked for extra page height instead; at 33 groups that made a 1,983 px
     page in a 1,059 px window, so the overflow now goes down into the pane. */
  function layoutLegendPanels(baseW, baseH, keepOut, sizes, auto) {
    var f = plotFrameFromSize(baseW, baseH);
    var pane = legendPaneRect(f);
    var pack = packLegendBands(f, sizes, auto, keepOut);
    var placed = {};
    var deepest = pane.y;
    (keepOut || []).forEach(function (o) {
      deepest = Math.max(deepest, o.y + o.h);
    });
    auto.forEach(function (i) {
      var at = pack.placed[i];
      if (!at) return;
      placed[i] = at;
      deepest = Math.max(deepest, at.y + sizes[i].h);
    });
    /* A panel wider than any region — the min-content floor of a long population
       name on a narrow window — gets the column at the pane's left edge, below
       everything else.  Out of the visible strip but reachable by scrolling,
       which beats the old default of piling it at the layer origin under its
       neighbours, out of reach and undraggable. */
    pack.unplaced.forEach(function (i) {
      placed[i] = {
        x: pane.x, y: deepest + LEGEND_BAND_GAP,
        w: sizes[i].w, h: sizes[i].h, r: 2
      };
      deepest += sizes[i].h + LEGEND_BAND_GAP;
    });
    return { pane: pane, placed: placed };
  }

  /* Panels the user has dragged keep the position he left them at; everything
     else is laid out around them.  Positions in legendUserPos — and in the lg=
     key of a shared link — are always in the layer's own coordinates, whichever
     of the two hosts a panel ends up in, so a link written before the pane
     existed still lands where it did. */
  PCAPlot.prototype._layoutLegend = function (layer) {
    var panels = Array.from(layer.querySelectorAll('.legendPanel'));
    if (!panels.length) return;

    // One read pass before any writing: offsetWidth forces layout, and
    // interleaving the reads with the position writes below would pay for a
    // reflow per panel.
    var sizes = panels.map(function (p) {
      return { w: scaledPanelWidth(p), h: scaledPanelHeight(p) };
    });
    /* Never a clientHeight read in the same task as a style write: this page
       used to change its own height here, and the read could still return the
       old box, which put 24 of the 26 panels in the leftovers stack.  The pane
       replaced the growth, so the frame below it cannot move — but the rule
       stays: the one read first, then only writes. */
    var base = this._plotFrame();
    var f = plotFrameFromSize(base.w, base.h);
    var pane = legendPaneRect(f);
    var auto = [];
    var keepOut = [];
    var boxes = [];
    panels.forEach(function (panel, i) {
      var posKey = panel.dataset.posKey || panel.dataset.group;
      var saved = Object.prototype.hasOwnProperty.call(legendUserPos, posKey)
        ? legendUserPos[posKey] : null;
      if (!saved) { auto.push(i); return; }
      var box = parkedBox(saved, sizes[i], f, pane);
      keepOut.push(box);
      boxes.push({ panel: panel, box: box });
    });
    var lay = layoutLegendPanels(base.w, base.h, keepOut, sizes, auto);
    auto.forEach(function (i) {
      var at = lay.placed[i];
      if (at) boxes.push({ panel: panels[i], box: at });
    });

    var paneEl = ensureLegendPane(layer, pane);
    var inner = paneEl.firstChild;
    var content = pane.y;
    boxes.forEach(function (b) {
      var host = b.box.r === 2 ? inner : layer;
      if (b.panel.parentNode !== host) host.appendChild(b.panel);
      b.panel.style.left = (b.box.x - (b.box.r === 2 ? pane.x : 0)) + 'px';
      b.panel.style.top = (b.box.y - (b.box.r === 2 ? pane.y : 0)) + 'px';
      if (b.box.r === 2) content = Math.max(content, b.box.y + b.box.h);
    });
    // The scroll length has to reach the last panel in here, or the bottom of
    // the legend is unreachable however hard the reader drags the bar.
    inner.style.height = Math.max(0, content - pane.y) + 'px';
  };

  /* A panel the user parked, in the coordinates the layout works in.  A box that
     reaches below the fold belongs to the pane, whatever the link said: the pane
     is the only host that can show something deeper than the drawing area, and it
     scrolls to it.  Clamping that box back inside the drawing area — which is what
     this used to do — moved a pane panel up over the points, so an ``lg=`` link
     that had been written correctly came back in the wrong place. */
  function parkedBox(saved, size, f, pane) {
    var box = {
      x: parseFloat(saved.left) || 0,
      y: parseFloat(saved.top) || 0,
      w: size.w, h: size.h
    };
    box.y = Math.max(0, box.y);
    if (box.y + box.h > f.h - 4) {
      /* Bounded by one drawing-area of scroll content: past that a y is a broken
         link rather than an arrangement he left, and it would leave the reader
         dragging a long empty strip to find one card. */
      var deepest = Math.max(pane.y, pane.y + f.h - 4 - box.h);
      box.y = Math.min(Math.max(box.y, pane.y), deepest);
      box.x = Math.max(0, Math.min(box.x, Math.max(0, pane.x + pane.w - box.w)));
      box.r = 2;
      return box;
    }
    /* The right edge depends on which host ends up holding it: the pane is
       narrower than the drawing area, because it has to leave room for its own
       scrollbar, and a panel clamped to the wide edge would sit inside the
       strip without scrolling with it. */
    var right = box.y >= pane.y ? pane.x + pane.w : f.w - 4;
    box.x = Math.max(0, Math.min(box.x, Math.max(0, right - box.w)));
    box.r = inPane(pane, box) ? 2 : 0;
    return box;
  }

  function inPane(pane, box) {
    return box.x >= pane.x - 1e-6 && box.x + box.w <= pane.x + pane.w + 1e-6
      && box.y >= pane.y - 1e-6 && box.y + box.h <= pane.y + pane.h + 1e-6;
  }

  /* One pane per legend layer.  Later layouts move and resize the box it already
     has instead of building a second one, so a scroll position the reader chose
     survives a re-flow; only an explicit rebuild — which wipes the layer — starts
     the pane at the top again.  The inner div is the coordinate space the packed
     panels hang in: the pane is the viewport, so its children move when it
     scrolls while a panel stays put relative to its neighbours. */
  function ensureLegendPane(layer, rect) {
    var pane = layer.querySelector('.legendPane');
    if (!pane) {
      pane = document.createElement('div');
      pane.className = 'legendPane';
      pane.setAttribute('role', 'group');
      pane.setAttribute('aria-label', 'Legend groups below the plot (scrollable)');
      pane.appendChild(document.createElement('div'));
      pane.firstChild.className = 'legendPaneInner';
      layer.appendChild(pane);
    }
    pane.style.left = rect.x + 'px';
    pane.style.top = rect.y + 'px';
    pane.style.width = rect.w + 'px';
    pane.style.maxHeight = rect.h + 'px';
    return pane;
  }

  /* Where a panel sits in the layer's own coordinates — the space legendUserPos
     and the lg= key speak, whichever of the two hosts holds it.  The offset
     parents are walked instead of one known host being added back, because a pane
     panel has two: its inner box answers 0,0, so unwrapping only that handed back
     the panel's place *inside the scroll*, and the link came back with the panel
     over the points.  Offsets ignore scrolling by design: a shared link and an
     exported figure describe the legend as it was laid out, not as it happens to
     be scrolled. */
  function panelPagePos(panel) {
    var x = 0, y = 0;
    for (var node = panel; node && node.id !== 'legend';
         node = node.offsetParent) {
      x += node.offsetLeft;
      y += node.offsetTop;
    }
    return { x: x, y: y };
  }

  /* The pane's box is a function of the drawing area, so a window that changes
     shape has to be told where the plot now ends.  Re-lay-out without a
     rebuild: the panels the user parked keep their positions and the scroll he
     reached is not thrown away, which a rebuild would do. */
  PCAPlot.prototype._relayoutLegend = function () {
    var layer = document.getElementById('legend');
    if (!layer || layer.dataset.ready !== '1') return;
    this._layoutLegend(layer);
    if (typeof this._updateExportNote === 'function') this._updateExportNote();
  };

  function scaledPanelWidth(panel) {
    var s = (typeof window.__legendScale === 'number' && isFinite(window.__legendScale) && window.__legendScale > 0)
      ? window.__legendScale : 1;
    return Math.max(1, panel.offsetWidth * s);
  }
  function scaledPanelHeight(panel) {
    var s = (typeof window.__legendScale === 'number' && isFinite(window.__legendScale) && window.__legendScale > 0)
      ? window.__legendScale : 1;
    return Math.max(1, panel.offsetHeight * s);
  }
  function applyLegendScale(panel) {
    panel.style.transformOrigin = 'top left';
    panel.style.transform = 'scale(' + window.__legendScale + ')';
  }
  function applyLegendScaleAll() {
    document.querySelectorAll('.legendPanel').forEach(applyLegendScale);
  }
  function resetLegendLayout() {
    var layer = document.getElementById('legend');
    legendUserPos = Object.create(null);
    layer.innerHTML = '';
    layer.dataset.ready = '';
    if (window.plot) {
      window.plot._drawLegend();
      window.plot._updateExportNote();
    }
  }
  /* A legend name is the only way to isolate one group, and it used to be a
     plain <span> with an onclick: unreachable by Tab, invisible to an assistive
     technology, and with nothing on screen to say which name is currently
     isolated or that a second click undoes it.  Role, tabindex and aria-pressed
     turn it into the toggle button it always pretended to be, and Enter/Space
     do exactly what the mouse does.  The data-hl-* attributes are what
     _applyHighlightClasses() reads, because the drawn title carries suffixes
     like " (bg)" that are not part of the group name. */
  function makeHighlightToggle(span, kind, name, toggle) {
    span.setAttribute('tabindex', '0');
    span.setAttribute('role', 'button');
    span.setAttribute('aria-pressed', 'false');
    span.setAttribute('aria-label', (kind === 'group' ? 'Group ' : 'Population ') + name);
    span.title = 'Click to isolate; click again or press Esc to clear';
    span.dataset.hlKind = kind;
    span.dataset.hlName = name;
    span.onclick = function (ev) {
      // The canvas pan listens on the document for Space; a click here is not a
      // key, but the span sits inside panels that do drag, so stop the bubble.
      ev.stopPropagation();
      toggle();
    };
    span.onkeydown = function (ev) {
      if (ev.key === 'Enter' || ev.key === ' ' || ev.key === 'Spacebar') {
        // stopPropagation keeps the page-wide Space handler from turning the
        // canvas into a pan surface while a name is being toggled.
        ev.preventDefault();
        ev.stopPropagation();
        toggle();
      }
    };
  }

  /* The bottom a layer panel may be dropped at.  The pane swallows every pointer
     event inside its own box, so a panel of the layer left under it could not be
     grabbed again anywhere it overlapped — and if the drop was fully inside the
     strip, not at all until the window was resized.  A pane panel never meets
     this limit: its host is the inner box, which is the pane's own content. */
  function dragLimitY(host) {
    var bottom = host.clientHeight;
    if (host.id !== 'legend') return bottom;
    var pane = host.querySelector('.legendPane');
    return pane ? Math.min(bottom, parseFloat(pane.style.top) || bottom) : bottom;
  }

  /* Pointer events rather than mousedown: the legend panels get dragged on
     tablets too, and setPointerCapture holds the drag together when the pointer
     leaves the panel mid-move — the old document-level handler lost its events
     on a fast flick.  The fragment is refreshed on release because dragging a
     panel does not redraw the plot, so nothing else would put the new position
     in the URL.
     The move is a delta added to where the panel started, in its own parent's
     coordinates.  The old arithmetic was viewport-anchored (clientX minus
     offsetLeft), which silently assumed the panel's parent sits at the viewport
     origin: on a page taller than the window it put the panel under the cursor
     by however far the document had scrolled, and a panel inside the scrolling
     pane would jump by the pane's scroll offset the moment it moved.  Working
     from the parent also means a drop is clamped to the area that shows it, so
     a panel cannot be dragged into the part of the layer overflow:hidden clips. */
  function makeDraggable(elm) {
    /* This panel's own return flight.  One slot per panel, because makeDraggable
       is called per panel: two panels settling at once are two gestures that
       happen to look alike, and neither may cancel the other. */
    var settle = null;
    var activePointer = null;
    elm.onpointerdown = function (e) {
      if (e.pointerType === 'mouse' && e.button !== 0) return;
      if (e.target && e.target.closest && e.target.closest('.legend-group-label')) return;
      if (activePointer !== null) return;
      activePointer = e.pointerId;
      // Drop the flight, keep the pixels: `start` is read from the live style
      // below, so a panel grabbed on its way home continues from where the reader
      // sees it rather than jumping to where it was headed.
      settle = null;
      var host = elm.parentNode;
      var start = {
        x: parseFloat(elm.style.left) || 0,
        y: parseFloat(elm.style.top) || 0
      };
      var max = {
        x: Math.max(0, host.clientWidth - scaledPanelWidth(elm)),
        y: Math.max(0, dragLimitY(host) - scaledPanelHeight(elm))
      };
      var sx = e.clientX, sy = e.clientY;
      var last = { x: start.x, y: start.y };
      var moved = false;
      var hist = [{ t: e.timeStamp, x: start.x, y: start.y }];
      e.preventDefault();
      e.stopPropagation();
      try { elm.setPointerCapture(e.pointerId); } catch (err) { /* no capture */ }
      var move = function (ev) {
        if (ev.pointerId !== activePointer) return;
        /* Inside its host the panel is under the cursor, 1:1, exactly as it was.
           Past an edge it still follows, but less and less — the layer clips what
           goes there, so the resistance is the only way the boundary can say it is
           a boundary rather than a wall the panel ran into. */
        last = {
          x: dragBand(start.x + ev.clientX - sx, 0, max.x),
          y: dragBand(start.y + ev.clientY - sy, 0, max.y)
        };
        if (last.x !== start.x || last.y !== start.y) moved = true;
        elm.style.left = last.x + 'px';
        elm.style.top = last.y + 'px';
        hist.push({ t: ev.timeStamp, x: last.x, y: last.y });
        while (hist.length > 2 && ev.timeStamp - hist[0].t > FLICK_WINDOW_MS) hist.shift();
      };
      /* Set for exactly one commit: the position the panel is *going to* rest
         at, in layer coordinates.  The panel itself is still sitting at the
         rubber-banded release position while the spring flies, so writing
         panelPagePos() here would pin an unreachable, out-of-host coordinate
         into lg= for the whole flight (and for anyone who shares the link in
         those ~350 ms).  The offset is applied to the measured page position,
         which keeps the scrolling-pane coordinate convention intact. */
      var commitAt = null;
      var commit = function () {
        // Recorded in the layer's coordinates even for a panel that lives in the
        // scrolling pane, so lg= means the same thing it did before the pane and
        // a link survives being read at a different scroll position.
        var at = panelPagePos(elm);
        if (commitAt) {
          at = {
            x: at.x + (commitAt.x - last.x),
            y: at.y + (commitAt.y - last.y)
          };
        }
        var posKey = elm.dataset.posKey || elm.dataset.group;
        legendUserPos[posKey] = {
          left: at.x + 'px', top: at.y + 'px'
        };
        if (window.plot) {
          window.plot._scheduleHashWrite();
          window.plot._updateExportNote();
        }
      };
      var up = function (ev) {
        if (ev.pointerId !== activePointer) return;
        activePointer = null;
        elm.removeEventListener('pointermove', move);
        elm.removeEventListener('pointerup', up);
        elm.removeEventListener('pointercancel', up);
        var lastT = hist.length ? hist[hist.length - 1].t : ev.timeStamp;
        var isFlick = ev.type === 'pointerup' && (ev.timeStamp - lastT <= FLICK_WINDOW_MS);
        var vel = isFlick ? dragVelocity(hist) : { x: 0, y: 0 };
        /* Where it belongs: as far along as the flick would carry it, then clamped
           home.  Clamped *after* the projection, so a hard throw at the edge is
           answered by the edge instead of by a longer flight — a position that
           goes into the URL fragment has to be one the next reader can reach.
           pointercancel lands here too, which is the point: a gesture the system
           took back must not leave a panel parked outside its host. */
        var to = {
          x: Math.max(0, Math.min(last.x + projectTravel(vel.x, FLICK_DECELERATION), max.x)),
          y: Math.max(0, Math.min(last.y + projectTravel(vel.y, FLICK_DECELERATION), max.y))
        };
        if (!moved && to.x === start.x && to.y === start.y) return;
        // The asset holds the resting place, not the release: publish `to` at
        // once rather than only when the spring happens to settle.
        commitAt = to;
        commit();
        commitAt = null;
        if (to.x === last.x && to.y === last.y) return;
        if (prefersReducedMotion()) {
          elm.style.left = to.x + 'px';
          elm.style.top = to.y + 'px';
          commit();
          return;
        }
        /* Critically damped, on purpose: a panel that bounced past its host and
           back would be showing the reader a position it cannot be left in. */
        settle = { pos: last, vel: vel, to: to, at: 0 };
        requestAnimationFrame(function step(now) {
          var s = settle;
          if (!s) return;
          if (!elm.parentNode) { settle = null; return; }
          var dt = s.at ? (now - s.at) / 1000 : 1 / 60;
          s.at = now;
          if (dt >= 0.2) dt = 1 / 60;   // a hidden tab: no flight to resume
          var nx = springStep(s.pos.x, s.vel.x, to.x, dt, VIEW_OMEGA);
          var ny = springStep(s.pos.y, s.vel.y, to.y, dt, VIEW_OMEGA);
          s.pos = { x: nx.value, y: ny.value };
          s.vel = { x: nx.vel, y: ny.vel };
          elm.style.left = s.pos.x + 'px';
          elm.style.top = s.pos.y + 'px';
          if (Math.abs(nx.error) < 0.5 && Math.abs(ny.error) < 0.5
            && Math.abs(s.vel.x) < 20 && Math.abs(s.vel.y) < 20) {
            settle = null;
            elm.style.left = to.x + 'px';
            elm.style.top = to.y + 'px';
            commit();   // the asset holds the resting place, not the release
            return;
          }
          requestAnimationFrame(step);
        });
      };
      elm.addEventListener('pointermove', move);
      elm.addEventListener('pointerup', up);
      elm.addEventListener('pointercancel', up);
    };
  }

  /* ---------------------------------------------------------------
     Shareable state in the URL fragment
     --------------------------------------------------------------- */

  /* Everything the user arranges lived in memory, so a refresh dropped the view,
     the hidden groups, the isolated name, the legend arrangement and every
     toggle — including the legend positions that were asked for specifically.
     location.hash is the one storage that is right for a page opened from disk:
     localStorage is keyed by origin, and file:// pages share an origin, so two
     projects' HTML would read each other's state.  A fragment also makes the
     arrangement a URL that can be pasted into an email.
     The box selection is deliberately not encoded: a 400-sample lasso is more
     characters than any address bar keeps. */

  function hashNum(v) {
    return String(Math.round(v * 1e6) / 1e6);
  }

  /* Set a <select> from the fragment and keep the value only if the browser
     accepted it — assigning an unknown option leaves select.value empty, and a
     half-applied state is worse than an ignored one. */
  function pickSelect(id, raw) {
    var el = document.getElementById(id);
    if (!el || raw === undefined) return null;
    var v = decodeURIComponent(raw);
    el.value = v;
    return el.value === v ? v : null;
  }

  PCAPlot.prototype._encodeState = function () {
    var s = this.state;
    var q = [];
    if (s.view) {
      q.push('v=' + [hashNum(s.view.minX), hashNum(s.view.maxX),
        hashNum(s.view.minY), hashNum(s.view.maxY)].join(','));
    }
    q.push('cg=' + encodeURIComponent(s.colorBy));
    q.push('lm=' + encodeURIComponent(s.labelMode));
    q.push('ps=' + hashNum(s.pointScale));
    q.push('ts=' + hashNum(s.targetScale));
    q.push('ls=' + hashNum(s.legendScale));
    var maVal = this.p.config.modern_background_alpha;
    q.push('ma=' + hashNum((typeof maVal === 'number' && isFinite(maVal)) ? maVal : 0));
    var flags = '';
    if (s.modernBackground) flags += 'M';
    if (s.showDensity) flags += 'D';
    if (s.showTargetLabels) flags += 'T';
    if (s.zoomMode) flags += 'Z';
    if (s.showPopLabels) flags += 'P';
    if (s.showEllipses) flags += 'E';
    if (s.highlightTarget) flags += 'H';
    if (flags) q.push('f=' + flags);
    if (s.hiddenGroups.size) {
      q.push('hg=' + Array.from(s.hiddenGroups).map(encodeURIComponent).join(','));
    }
    if (s.hiddenPops.size) {
      q.push('ho=' + Array.from(s.hiddenPops).map(encodeURIComponent).join(','));
    }
    if (s.ellipseOffGroups.size) {
      q.push('eg=' + Array.from(s.ellipseOffGroups).map(encodeURIComponent).join(','));
    }
    if (s.ellipseOffPops.size) {
      q.push('ep=' + Array.from(s.ellipseOffPops).map(encodeURIComponent).join(','));
    }
    if (s.highlightGroup) q.push('gi=' + encodeURIComponent(s.highlightGroup));
    if (s.highlightPop) q.push('po=' + encodeURIComponent(s.highlightPop));
    var pos = [];
    Object.keys(legendUserPos).forEach(function (k) {
      var p = legendUserPos[k];
      pos.push(encodeURIComponent(k) + ':' + parseFloat(p.left) + ','
        + parseFloat(p.top));
    });
    if (pos.length) q.push('lg=' + pos.join('|'));
    return q.join('&');
  };

  /* Read a fragment into state, UI controls included.  Unknown keys are ignored
     and bad numbers are dropped: a hand-edited or stale link should give a
     partial restore, never a page that refuses to draw.  The view is re-squared
     because the 1:1 scale is a property of the figure, not of the link. */
  PCAPlot.prototype._applyState = function (raw) {
    var self = this;
    var s = this.state;
    var q = Object.create(null);
    String(raw || '').replace(/^#/, '').split('&').forEach(function (kv) {
      var i = kv.indexOf('=');
      if (i > 0) q[kv.slice(0, i)] = kv.slice(i + 1);
    });
    if (!Object.keys(q).length) return false;

    if (q.v) {
      var n = q.v.split(',').map(parseFloat);
      if (n.length === 4 && n.every(isFinite) && n[1] > n[0] && n[3] > n[2]) {
        s.view = this._squareView({
          minX: n[0], maxX: n[1], minY: n[2], maxY: n[3]
        });
      }
    }
    var cg = pickSelect('colorBy', q.cg);
    if (cg) s.colorBy = cg;
    var lm = pickSelect('labelMode', q.lm);
    if (lm) s.labelMode = lm;
    var slider = function (id, valueId, raw, apply) {
      if (raw === undefined) return;
      var v = parseFloat(raw);
      var el = document.getElementById(id);
      if (!isFinite(v) || !el) return;
      var minRaw = Number(el.min);
      var maxRaw = Number(el.max);
      var lo = (el.min !== '' && el.min !== undefined && isFinite(minRaw) && minRaw > 0)
        ? minRaw / 100 : -Infinity;
      var hi = (el.max !== '' && el.max !== undefined && isFinite(maxRaw) && maxRaw > 0)
        ? maxRaw / 100 : Infinity;
      if (lo <= hi) {
        if (v < lo) v = lo;
        if (v > hi) v = hi;
      }
      apply(v);
      el.value = Math.round(v * 100);
      var out = document.getElementById(valueId);
      if (out) out.textContent = Math.round(v * 100) + '%';
    };
    slider('pointScale', 'pointScaleValue', q.ps, function (v) { s.pointScale = v; });
    slider('targetScale', 'targetScaleValue', q.ts, function (v) { s.targetScale = v; });
    slider('legendScale', 'legendScaleValue', q.ls, function (v) {
      s.legendScale = v;
      window.__legendScale = v;
    });
    if (q.ma !== undefined) {
      var ma = parseFloat(q.ma);
      if (isFinite(ma) && ma >= 0 && ma <= 1) {
        this.p.config.modern_background_alpha = ma;
      }
    }
    var curMa = this.p.config.modern_background_alpha;
    if (typeof curMa === 'number' && isFinite(curMa)) {
      var clampedMa = Math.max(0, Math.min(1, curMa));
      var as = document.getElementById('modernAlpha');
      if (as) as.value = Math.round(clampedMa * 100);
      var av = document.getElementById('modernAlphaValue');
      if (av) av.textContent = clampedMa.toFixed(2);
    }
    var flags = q.f === undefined ? null : q.f;
    if (flags !== null) {
      s.modernBackground = flags.indexOf('M') >= 0;
      s.showDensity = flags.indexOf('D') >= 0;
      s.showTargetLabels = flags.indexOf('T') >= 0;
      s.zoomMode = flags.indexOf('Z') >= 0;
      s.showPopLabels = flags.indexOf('P') >= 0;
      s.showEllipses = flags.indexOf('E') >= 0;
      s.highlightTarget = flags.indexOf('H') >= 0;
      setToggleState('toggleModern', s.modernBackground);
      setToggleState('toggleDensity', s.showDensity);
      setToggleState('toggleTargetLabels', s.showTargetLabels);
      setToggleState('toggleZoom', s.zoomMode);
      setToggleState('toggleModernPopLabels', s.showPopLabels);
      this._syncEllipseUi();
      var row = document.getElementById('modernAlphaRow');
      if (row) row.style.display = s.modernBackground ? 'grid' : 'none';
    }
    var known = function (list) {
      var m = Object.create(null);
      list.forEach(function (n) { m[n] = 1; });
      return m;
    };
    var names = function (raw, list) {
      var m = known(list);
      return String(raw).split(',').filter(Boolean).map(decodeURIComponent)
        .filter(function (n) { return m[n]; });
    };
    if (q.hg !== undefined) s.hiddenGroups = new Set(names(q.hg, this.p.groups));
    if (q.ho !== undefined) s.hiddenPops = new Set(names(q.ho, this.p.populations));
    if (q.eg !== undefined) {
      s.ellipseOffGroups = new Set(names(q.eg, this.p.groups));
    }
    if (q.ep !== undefined) {
      s.ellipseOffPops = new Set(names(q.ep, this.p.populations));
    }
    if (q.gi !== undefined) {
      s.highlightGroup = names(q.gi, this.p.groups)[0] || null;
      if (s.highlightGroup) s.highlightTarget = false;
    }
    if (q.po !== undefined) {
      s.highlightPop = names(q.po, this.p.populations)[0] || null;
      if (s.highlightPop) s.highlightTarget = false;
    }
    if (s.highlightTarget) {
      s.highlightGroup = null;
      s.highlightPop = null;
    }
    if (q.lg !== undefined) {
      q.lg.split('|').forEach(function (entry) {
        var i = entry.indexOf(':');
        if (i <= 0) return;
        var xy = entry.slice(i + 1).split(',').map(parseFloat);
        if (xy.length !== 2 || !xy.every(isFinite)) return;
        var lgKey = decodeURIComponent(entry.slice(0, i));
        if (!lgKey) return;
        if (Object.getPrototypeOf(legendUserPos) !== null
          && (lgKey === '__proto__' || lgKey === 'constructor' || lgKey === 'prototype')) {
          return;
        }
        legendUserPos[lgKey] = {
          left: xy[0] + 'px', top: xy[1] + 'px'
        };
      });
    }
    return true;
  };

  PCAPlot.prototype._readHash = function () {
    if (!location.hash || location.hash.length < 2) return false;
    try {
      return this._applyState(location.hash);
    } catch (e) {
      // A malformed escape must not cost the user the plot.
      console.warn('Ignoring the URL fragment:', e.message);
      return false;
    }
  };

  PCAPlot.prototype._scheduleHashWrite = function () {
    var self = this;
    if (!this._hashArmed) return;
    if (this._hashTimer) clearTimeout(this._hashTimer);
    this._hashTimer = setTimeout(function () {
      self._hashTimer = null;
      var s = '#' + self._encodeState();
      if (s === location.hash) return;
      try {
        history.replaceState(null, '', s);
      } catch (e) {
        // Some engines refuse replaceState on file:// pages.  The state is then
        // not in the address bar, but the link button builds the same string.
        self._hashString = s;
      }
    }, 250);
  };

  PCAPlot.prototype._shareUrl = function () {
    var s = '#' + this._encodeState();
    return location.href.replace(/#.*$/, '') + s;
  };

  /* The axis titles the context quotes.  Two here, because this file is not
     allowed to name a third axis — the 3D view overrides the method to append
     its own, so the context calls the extra axis exactly what the scene calls
     it, and a page that never received one never sees the word for it. */
  PCAPlot.prototype._contextAxisLabels = function () {
    return [this.p.xLabel, this.p.yLabel];
  };

  /* ================================================================
     Analysis context — this view's numbers, as text
     ================================================================ */

  /* So a reader can hand the quantities behind the figure to an assistant
     without handing over the figure, and get an answer that can be checked
     against the plot still on screen.

     Two rules hold it honest.  It adds no statistic of its own: the
     coordinates are the payload's, every mean, SD and 95% ellipse comes from
     _pairEllipse — the one place this file accumulates a covariance — and the
     variance percentages are the axis labels the run wrote (the eigenvalues
     themselves do not travel in the payload, so they are not quoted).  And it
     interprets nothing: a sentence about what a cline or an admixture signal
     would mean is not something the page can verify, so the page does not
     offer one.  The axis names come from the payload's own keys, which keep
     csv_columns order, so this still does not know how many axes exist. */
  PCAPlot.prototype._analysisContext = function () {
    var self = this;
    var pts = this.p.points;
    var s = this.state;
    // Full precision, the way the coordinates in the payload are written: a
    // number rounded here could no longer be checked against the figure.
    var num = function (v) { return String(v); };
    var list = function (set) {
      var a = [];
      set.forEach(function (k) { a.push(k); });
      return a.length ? a.sort().join(', ') : 'none';
    };
    var axes = pts.length ? Object.keys(pts[0]).filter(function (k) {
      return /^PC[0-9]+$/.test(k);
    }) : [];
    var cache = this._classEllipses();
    var dim = cache.dim;
    var hidden = dim === 'population' ? s.hiddenPops : s.hiddenGroups;
    var solo = s.highlightTarget ? 'Target'
      : (dim === 'population' ? s.highlightPop : s.highlightGroup);
    var leftOut = dim === 'population' ? s.ellipseOffPops : s.ellipseOffGroups;

    var nTarget = 0, nModernOnly = 0, nPlain = 0;
    for (var i = 0; i < pts.length; i++) {
      if (pts[i].is_target) nTarget += 1;
      else if (pts[i].is_modern_background) nModernOnly += 1;
      else nPlain += 1;
    }

    var out = [];
    out.push('# ' + this.p.project + ' — PCA structure context');
    out.push('');
    out.push('Written by the interactive figure from the data it is drawing.');
    out.push('Numbers only — nothing below is an interpretation.  Every derived');
    out.push('value comes out of the coordinates the page was given, and the axis');
    out.push('labels are quoted exactly as the run wrote them.');
    out.push('');
    out.push('Axes, as the figure labels them');
    self._contextAxisLabels().forEach(function (label) {
      out.push('  ' + label);
    });
    out.push('  (each label carries the percentage this run wrote for it.  The');
    out.push('   eigenvalues themselves are not in the page, so they are not here.)');

    out.push('');
    out.push('Samples');
    out.push('  total: ' + pts.length);
    out.push('  target: ' + nTarget
      + ' | modern background and not target: ' + nModernOnly
      + ' | neither: ' + nPlain);
    out.push('  group labels: ' + this.p.groups.length
      + ' | population labels: ' + this.p.populations.length
      + ' | ' + dim + ' classes carried by the ellipse layer: ' + cache.order.length);

    var v = s.view || this._ext();
    out.push('');
    out.push('What this view is showing');
    out.push('  coloured by: ' + dim);
    out.push('  view in PC units: x from ' + v.minX + ' to ' + v.maxX
      + ', y from ' + v.minY + ' to ' + v.maxY);
    out.push('  95% ellipse layer: ' + (s.showEllipses ? 'on' : 'off'));
    out.push('  classes left out of that layer: ' + list(leftOut));
    out.push('  hidden ' + dim + ' classes: ' + list(hidden));
    out.push('  isolated: ' + (solo || 'none'));
    out.push('  modern-as-background mode: ' + (s.modernBackground ? 'on' : 'off'));

    out.push('');
    out.push('Per-' + dim + ' statistics');
    out.push('Over every modern-background member of the class, not over what is');
    out.push('visible now — the same rule the ellipse layer and the static figure');
    out.push('use.  Only the classes that hold a modern background are listed,');
    out.push('because that is what this layer describes: an ancient or target-only');
    out.push('class gets no ellipse in the figure, so it gets no row here.');
    out.push('Every column is a quantity the drawn ellipse is made of: mean is its');
    out.push('centre, sd is the spread along that axis (the sample SD, /(n-1)), one');
    out.push('pair per axis the page was given; ellipse_a and ellipse_b are the');
    out.push('semi-axes of the 95% ellipse in the first two axes, in PC units, and');
    out.push('theta_deg its tilt, counter-clockwise from the first axis.  Nothing is');
    out.push('rounded — a number is written to the last digit the page holds.  A');
    out.push('class with fewer than 3 modern-background members has no statistics');
    out.push('under that same rule, and reads "-".');
    out.push('');
    var head = ['class', 'n'];
    axes.forEach(function (ax) { head.push(ax + '_mean'); head.push(ax + '_sd'); });
    head.push('ellipse_a'); head.push('ellipse_b'); head.push('theta_deg');
    out.push(head.join('\t'));

    cache.order.forEach(function (name) {
      var m = cache.members[name];
      var e = cache.byName[name];
      var cells = [name, String(m.xs.length)];
      if (!e) {
        for (var k = 0; k < 2 * axes.length + 3; k++) cells.push('-');
        out.push(cells.join('\t'));
        return;
      }
      cells.push(num(e.meanX), num(e.sdX), num(e.meanY), num(e.sdY));
      // Every axis past the second is paired with the first: same helper, same
      // skip rule, and no new accumulation anywhere.
      for (var j = 2; j < axes.length; j++) {
        var vs = [];
        for (var q = 0; q < m.rows.length; q++) vs.push(+m.rows[q][axes[j]]);
        var extra = self._pairEllipse(m.xs, vs);
        cells.push(extra ? num(extra.meanY) : '-', extra ? num(extra.sdY) : '-');
      }
      cells.push(num(e.a), num(e.b), num(e.theta));
      out.push(cells.join('\t'));
    });

    var rowsOf = function (sel, title, note) {
      out.push('');
      out.push(title);
      if (!sel.length) return;
      if (note) out.push(note);
      var h = ['sample_id', 'population', 'group'].concat(axes);
      var lines = [h.join('\t')];
      sel.forEach(function (p) {
        var c = [p.sample_id, p.population, p.group];
        axes.forEach(function (ax) { c.push(String(p[ax])); });
        lines.push(c.join('\t'));
      });
      out.push.apply(out, lines);
    };
    rowsOf(
      pts.filter(function (p) { return p.is_target; }),
      'Target samples (' + nTarget + ')',
      'Coordinates are the values the page draws with.'
    );
    var chosen = pts.filter(function (p) { return s.selected.has(p.idx); });
    rowsOf(chosen, 'Samples selected in this view (' + chosen.length + ')'
      + (chosen.length ? '' : ' — none'),
      chosen.length ? 'The box or click selection, as it stands right now.' : '');

    out.push('');
    out.push('Not in this file, on purpose');
    out.push('  - no eigenvalues, no allele frequencies, no F-statistics: the page');
    out.push('    is not given them, so it cannot hand them out.');
    out.push('  - no genotypes and no per-sample data beyond the coordinates above.');
    out.push('  - no interpretation of any kind.  A claim about ancestry, migration');
    out.push('    or admixture is not something this page could check.');
    return out.join('\n') + '\n';
  };

  /* ---------------------------------------------------------------
     Asking a hosted assistant about this structure
     --------------------------------------------------------------- */

  /* Three rules are what make "the page sends, and never stores" true rather than
     hopeful.  (1) The key goes into this.ai.key and nowhere else: not into a state
     field, so _encodeState cannot carry it into the URL fragment; not into
     localStorage or sessionStorage, because a file:// page shares one origin with
     every other local page on this machine; not into the log, because every answer
     is written with textContent, never innerHTML, so a reply is text and can never
     become markup.  (2) The endpoint is checked against one host before the fetch,
     so the address field is not a way to point a pasted key at somebody else's
     server.  (3) The context is _analysisContext(), verbatim, at the moment of
     sending — the page holds no second copy of the numbers that could drift away
     from the figure, and what the assistant sees is exactly what "Copy analysis
     context" gives. */

  var AI_HOST = 'api.deepseek.com';
  var AI_URL_DEFAULT = 'https://' + AI_HOST + '/chat/completions';

  /* One server-sent event at a time: `data:` lines joined, keep-alive comments and
     blank frames dropped.  Returns the unparsed remainder, so a caller can hand it
     a chunk that stops in the middle of a line and still get the same answer.  CRLF
     is folded to LF on the way in because the spec allows either. */
  function aiSseDrain(buf) {
    var events = [];
    var cut;
    buf = buf.replace(/\r\n/g, '\n');
    while ((cut = buf.indexOf('\n\n')) >= 0) {
      var raw = buf.slice(0, cut);
      buf = buf.slice(cut + 2);
      var data = '';
      raw.split('\n').forEach(function (line) {
        // A leading space after `data:` is part of the framing, not the payload.
        if (line.indexOf('data:') === 0) {
          data += (data ? '\n' : '') + line.slice(5).replace(/^ /, '');
        }
      });
      if (data) events.push(data);
    }
    return { rest: buf, events: events };
  }

  /* Pulls the readable text out of one `data:` payload.  Reasoning tokens come back
     separately — a thinking model can spend a long time on them before it says
     anything, and a reader watching a blank panel cannot tell that from a hang.
     Unparseable frames are returned as raw rather than swallowed: the shape of
     this API is what its own error text tells us, so a frame this file cannot read
     is a fact worth showing. */
  function aiSseText(payload) {
    if (payload === '[DONE]') return { done: true, content: '', reasoning: '' };
    var j;
    try { j = JSON.parse(payload); } catch (e) { return { raw: payload }; }
    var choice = (j.choices && j.choices[0]) || {};
    var delta = choice.delta || choice.message || {};
    var usage = j.usage || null;
    var errMsg = '';
    if (j.error) {
      errMsg = typeof j.error === 'string'
        ? j.error
        : (j.error.message || j.error.code || j.error.type || JSON.stringify(j.error));
    }
    return {
      content: typeof delta.content === 'string' ? delta.content : '',
      reasoning: typeof delta.reasoning_content === 'string'
        ? delta.reasoning_content : '',
      error: errMsg ? String(errMsg) : '',
      usage: usage,
      done: false
    };
  }

  /* How much is about to leave this machine, in the units the page can actually
     count.  Lines and bytes of the context alone: the question and the framing
     sentences are small next to a class table, and a number that costs nothing to
     compute is a number that cannot go stale. */
  PCAPlot.prototype._aiContextSize = function () {
    var text = this._analysisContext();
    return {
      text: text,
      lines: text.split('\n').length,
      bytes: new Blob([text]).size
    };
  };

  PCAPlot.prototype._aiStatus = function (msg) {
    var el = document.getElementById('aiMsg');
    if (el) el.textContent = msg;
  };

  /* Only this host, and only over https — a key sent over plain http is a key
     handed to whoever is listening.  Returns null rather than falling back to the
     default, because a silently substituted address is worse than a refusal. */
  PCAPlot.prototype._aiCheckedUrl = function () {
    var field = document.getElementById('aiUrl');
    var raw = (field && field.value ? field.value : AI_URL_DEFAULT).trim();
    var u = null;
    try { u = new URL(raw); } catch (e) { u = null; }
    if (!u || u.protocol !== 'https:' || u.hostname !== AI_HOST) return null;
    if (u.username || u.password) return null;
    if (u.port && u.port !== '443') return null;
    return u.href;
  };

  /* The framing is a separate thing from the numbers on purpose: it says what the
     columns are and what the page was never given, because a model that does not
     know the second half will fill the gap with a plausible citation. */
  PCAPlot.prototype._aiSystemPrompt = function () {
    return [
      'You are given the numbers behind one PCA figure of human genome-wide',
      'genotype data, computed by Eigenstrat smartpca and written out by the',
      'interactive page that draws it.  Read them the way a population geneticist',
      'would and answer about the structure they describe.',
      '',
      'The per-class table gives, for each class of the dimension the figure is',
      'coloured by: n the member count, <axis>_mean and <axis>_sd the centre and',
      'sample spread on each principal component (divided by n-1), ellipse_a and',
      'ellipse_b the semi-axes of the 95% data ellipse in the first two axes in PC',
      'units, theta_deg its tilt counter-clockwise from the first axis.  Only',
      'modern-background classes carry these — ancient and target-only samples are',
      'plotted but never summarised, so such a class has no ellipse here and no',
      'ellipse in the figure either.  The coordinate blocks after it are the exact',
      'values the page draws with: every target sample, then whatever is selected',
      'in the view right now.',
      '',
      'Hold to these:',
      '  - Use only what is above.  Do not invent an eigenvalue, an allele',
      '    frequency, an F-statistic, a heterozygosity, a date, a sample size, a',
      '    coverage figure or a citation.  The page was not given any of them, so',
      '    it could not have written them, and a reference you have not been given',
      '    is a reference you made up.',
      '  - A placement on PC1/PC2 is not an ancestry proportion.  Say what the',
      '    geometry is consistent with — a cline, drift along an axis, admixture',
      '    pulling a sample between two clouds, a shift that looks like a different',
      '    SNP set or a projection — and name the measurement that would',
      '    distinguish them (outgroup f3, f4 or D, a projection onto reference PCs,',
      '    a damage or coverage table, an ADMIXTURE or fineSTRUCTURE run).',
      '  - Ancient samples carry platform and damage artefacts that can move them',
      '    along an axis for reasons that are not population history.  Treat a',
      '    consistent offset as a hypothesis, not a finding.',
      '  - If the numbers cannot settle the question, say so plainly and say what',
      '    would.  An empty answer is better than a confident one.',
      '  - Answer in the language the question is asked in.',
      '',
      this._analysisContext()
    ].join('\n');
  };

  /* textContent, never innerHTML: the assistant's reply is untrusted text and this
     page is opened straight off disk, so markup in a reply would run with the
     document's own rights.

     `before` is the span of a block already on screen that this one should land
     above.  The answer's block has to exist before the stream starts or the text
     would have nowhere to arrive, so a reasoning block — which is the first thing
     the model actually produced — would otherwise be appended under it. */
  PCAPlot.prototype._aiBlock = function (kind, before) {
    var log = document.getElementById('aiLog');
    if (!log) return null;
    var box = document.createElement('div');
    box.className = 'aimsg ai-' + kind;
    var who = document.createElement('b');
    who.textContent = kind === 'user' ? 'You'
      : kind === 'reason' ? 'Reasoning'
      : kind === 'note' ? 'Page' : 'Assistant';
    var body = document.createElement('span');
    box.appendChild(who);
    box.appendChild(body);
    if (before && before.parentNode) log.insertBefore(box, before.parentNode);
    else log.appendChild(box);
    log.scrollTop = log.scrollHeight;
    return body;
  };

  /* `_aiBlock` hands back the span, so dropping a failed turn has to remove its
     box — removing the span leaves an empty "Assistant" heading behind, which is
     what the first live 401 did before this existed. */
  PCAPlot.prototype._aiDrop = function (body) {
    var box = body && body.parentNode;
    if (box && box.parentNode) box.parentNode.removeChild(box);
  };

  PCAPlot.prototype._aiStop = function () {
    if (this.ai.controller) this.ai.controller.abort();
  };

  PCAPlot.prototype._aiAsk = async function () {
    var self = this;
    var qEl = document.getElementById('aiQuestion');
    var question = ((qEl && qEl.value) || '').trim();
    if (this.ai.sending) {
      this._aiStatus('Already waiting on one answer. Stop it first.');
      return;
    }
    if (!question) { this._aiStatus('Nothing asked.'); return; }
    if (!this.ai.key) {
      this._aiStatus('No key in the page. It is not stored anywhere, so it has to '
        + 'be pasted again on every reload — that is the trade for a file that gets '
        + 'forwarded.');
      return;
    }
    var url = this._aiCheckedUrl();
    if (!url) {
      this._aiStatus('Refused: the endpoint must be https://' + AI_HOST
        + '/…  Nothing was sent.');
      return;
    }
    var modelEl = document.getElementById('aiModel');
    var model = ((modelEl && modelEl.value) || '').trim();
    if (!model) {
      this._aiStatus('No model name. The field starts as whatever this run wrote '
        + 'into its config; type the string your own console shows.');
      return;
    }

    var ctx = this._aiContextSize();
    var turn = [{ role: 'system', content: this._aiSystemPrompt() }]
      .concat(this.ai.messages)
      .concat([{ role: 'user', content: question }]);
    this._aiBlock('user').textContent = question;
    if (qEl) qEl.value = '';
    var body = this._aiBlock('assistant');
    var reason = null;
    var answer = '';
    var reasoning = '';
    var ctrl = new AbortController();
    var myGen = this.ai.gen;
    var stale = function () { return myGen !== self.ai.gen; };
    this.ai.controller = ctrl;
    this.ai.usage = null;
    this.ai.sending = true;
    this._aiBusy(true);
    this._aiStatus('Asking ' + model + ' — ' + ctx.lines + ' lines / '
      + ctx.bytes + ' B of context carried, '
      + (this.ai.messages.length / 2) + ' earlier turn(s).');

    try {
      var res = await fetch(url, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': 'Bearer ' + this.ai.key
        },
        body: JSON.stringify({ model: model, messages: turn, stream: true }),
        signal: ctrl.signal
      });
      if (stale()) return;

      if (!res.ok) {
        // The status line is the only part of this API whose vocabulary is not a
        // guess, so the body goes out verbatim.  A wrong model name is answered
        // with the list the service accepts, which is how that field gets fixed.
        var raw = await res.text();
        if (stale()) return;
        var detail = raw;
        try {
          var err = JSON.parse(raw);
          detail = (err.error && (typeof err.error === 'string'
            ? err.error
            : (err.error.message || err.error.code || err.error.type || JSON.stringify(err.error))))
            || err.detail || raw;
        } catch (e) { detail = raw; }
        // statusText is empty on a cross-origin response by spec, and a bare
        // "HTTP 401  —" reads like the page lost something.
        this._aiStatus('HTTP ' + res.status
          + (res.statusText ? ' ' + res.statusText : '') + ' — '
          + String(detail).slice(0, 900));
        this._aiDrop(body);
        return;
      }

      var type = String(res.headers.get('content-type') || '');
      if (!res.body || type.indexOf('event-stream') < 0) {
        // Not a stream after all: one JSON body, read the same way.
        var whole = await res.json();
        if (stale()) return;
        var piece = aiSseText(JSON.stringify(whole));
        answer = piece.content;
        reasoning = piece.reasoning;
        if (piece.usage) this.ai.usage = piece.usage;
        if (reasoning) {
          // Above the answer, which is the order it was produced in.
          var rEl = this._aiBlock('reason', body);
          if (rEl) rEl.textContent = reasoning;
        }
        if (body) body.textContent = answer;
        if (!answer && !reasoning) this._aiStatus('The reply carried no text: '
          + JSON.stringify(whole).slice(0, 600));
      } else {
        var reader = res.body.getReader();
        var decoder = new TextDecoder();
        var buf = '';
        var done = false;
        var sawRaw = '';
        var handleSseEvent = function (rawEvent) {
          var e = aiSseText(rawEvent);
          if (e.done) { done = true; return false; }
          if (e.raw) { sawRaw += e.raw; return true; }
          if (e.usage) self.ai.usage = e.usage;
          if (e.error) throw new Error('the service answered: ' + e.error);
          if (e.reasoning) {
            if (!reason) reason = self._aiBlock('reason', answer ? null : body);
            reasoning += e.reasoning;
            if (reason) reason.textContent = reasoning;
          }
          if (e.content) {
            answer += e.content;
            if (body) body.textContent = answer;
          }
          return true;
        };
        while (!done) {
          var got = await reader.read();
          if (stale()) return;
          if (got.done) {
            buf += decoder.decode();
            var tailDrained = aiSseDrain(buf);
            buf = tailDrained.rest;
            for (var tk = 0; tk < tailDrained.events.length; tk++) {
              if (!handleSseEvent(tailDrained.events[tk])) break;
            }
            break;
          }
          buf += decoder.decode(got.value, { stream: true });
          var drained = aiSseDrain(buf);
          buf = drained.rest;
          for (var k = 0; k < drained.events.length; k++) {
            if (!handleSseEvent(drained.events[k])) break;
          }
        }
        // Whatever is left never reached a blank line: either the stream ended
        // mid-frame or the server never framed it as SSE at all.
        if (buf.trim() || sawRaw) {
          this._aiStatus('The stream ended with an unreadable frame: '
            + String(sawRaw || buf).slice(0, 600));
        }
      }

      if (stale()) return;
      if (answer) {
        this.ai.messages.push({ role: 'user', content: question });
        this.ai.messages.push({ role: 'assistant', content: answer });
        var u = this.ai.usage;
        this._aiStatus('Answered.' + (u
          ? ' The service counted ' + (u.prompt_tokens || '?') + ' tokens in, '
            + (u.completion_tokens || '?') + ' out.'
          : ''));
      } else if (!reasoning) {
        this._aiStatus('The reply came back with no text at all.');
      }
    } catch (err) {
      if (stale()) return;
      if (err && err.name === 'AbortError') {
        // A half answer stays on the screen but is not pushed into `messages`:
        // a truncated sentence sent as history would be read as a finished one.
        this._aiStatus('Stopped.' + (answer ? ' ' + answer.length
          + ' characters are on screen, and are not part of the next question.'
          : ''));
        // Stopped before any answer text arrived: nothing was said, so the
        // heading must not stay up claiming an empty reply.
        if (!answer && reason) this._aiDrop(reason);
        if (!answer) this._aiDrop(body);
      } else {
        // A rejected fetch is what both a network failure and a CORS refusal look
        // like from inside a page — the browser hides which one it was, on purpose.
        this._aiStatus('The request did not come back: '
          + (err && err.message ? err.message : String(err))
          + '. From a file:// document this is also exactly what a refusal at the '
          + 'browser boundary looks like, and the page cannot tell the two apart.');
        if (reason) this._aiDrop(reason);
        this._aiDrop(body);
      }
    } finally {
      if (this.ai.controller === ctrl) {
        this.ai.sending = false;
        this.ai.controller = null;
        this._aiBusy(false);
      }
    }
  };

  PCAPlot.prototype._aiBusy = function (on) {
    var send = document.getElementById('aiSend');
    if (send) send.disabled = on;
    var stop = document.getElementById('aiStop');
    if (stop) {
      stop.disabled = !on;
      setToggleState('aiStop', on);
    }
  };

  /* ---------------------------------------------------------------
     Control panel / event binding
     --------------------------------------------------------------- */

  PCAPlot.prototype._controls = function () {
    var self = this;

    // Groups list
    var gd = document.getElementById('groups');
    var groupColors = this.p.groupColors || {};
    gd.innerHTML = '';
    this.p.groups.forEach(function (g) {
      var d = document.createElement('div');
      d.className = 'item';
      var gc = sanitizeColor(
        Object.prototype.hasOwnProperty.call(groupColors, g) ? groupColors[g] : '#999999',
        '#999999'
      );
      // The box has to start in the state the page is in, otherwise a restored
      // fragment draws the group away while its checkbox still looks ticked.
      d.innerHTML = '<input type="checkbox"'
        + (self.state.hiddenGroups.has(g) ? '' : ' checked')
        + ' data-group="' + esc(g) + '">'
        + '<span class="swatch" style="background:'
        + esc(gc) + '"></span>'
        + '<input type="checkbox" class="ellip"'
        + (self.state.ellipseOffGroups.has(g) ? '' : ' checked')
        + ' data-ellip-group="' + esc(g) + '"'
        + ' title="95% ellipse for ' + esc(g) + '">'
        + '<span>' + esc(g) + '</span>';
      d.querySelector('input').onchange = function (e) {
        if (e.target.checked) self.state.hiddenGroups.delete(g);
        else self.state.hiddenGroups.add(g);
        self.draw();
      };
      // The second box is the per-class ellipse switch (see .item input.ellip:
      // it is kept out of the last-child position on purpose).
      d.querySelectorAll('input')[1].onchange = function (e) {
        if (e.target.checked) self.state.ellipseOffGroups.delete(g);
        else self.state.ellipseOffGroups.add(g);
        self.draw();
      };
      makeHighlightToggle(d.querySelector('span:last-child'), 'group', g, function () {
        self.state.highlightGroup = self.state.highlightGroup === g ? null : g;
        self.state.highlightPop = null;
        self.state.highlightTarget = false;
        self.draw();
      });
      gd.appendChild(d);
    });

    // Populations list
    var pd = document.getElementById('populations');
    var popColors = this.p.populationColors || {};
    pd.innerHTML = '';
    this.p.populations.forEach(function (p) {
      var d = document.createElement('div');
      d.className = 'item';
      var pc = sanitizeColor(
        Object.prototype.hasOwnProperty.call(popColors, p) ? popColors[p] : '#999999',
        '#999999'
      );
      d.innerHTML = '<input type="checkbox"'
        + (self.state.hiddenPops.has(p) ? '' : ' checked')
        + ' data-pop="' + esc(p) + '">'
        + '<span class="swatch" style="background:'
        + esc(pc) + '"></span>'
        + '<input type="checkbox" class="ellip"'
        + (self.state.ellipseOffPops.has(p) ? '' : ' checked')
        + ' data-ellip-pop="' + esc(p) + '"'
        + ' title="95% ellipse for ' + esc(p) + '">'
        + '<span>' + esc(p) + '</span>';
      d.querySelector('input').onchange = function (e) {
        if (e.target.checked) self.state.hiddenPops.delete(p);
        else self.state.hiddenPops.add(p);
        self.draw();
      };
      d.querySelectorAll('input')[1].onchange = function (e) {
        if (e.target.checked) self.state.ellipseOffPops.delete(p);
        else self.state.ellipseOffPops.add(p);
        self.draw();
      };
      makeHighlightToggle(d.querySelector('span:last-child'), 'pop', p, function () {
        self.state.highlightPop = self.state.highlightPop === p ? null : p;
        self.state.highlightGroup = null;
        self.state.highlightTarget = false;
        self.draw();
      });
      pd.appendChild(d);
    });

    this._syncEllipseUi();
  };

  /* The per-row boxes mean nothing while the layer itself is off, so they are
     marked inactive.  The button handler and a restored fragment both come
     through here, so the two cannot disagree about what the sidebar looks like.

     A box whose class has no ellipse is a different case, and it used to look
     exactly like a working one: the layer is built only over samples the run
     marked modern background, so without --modern-poplist every box was ticked
     and none of them could change what is on screen.  Those are now switched off
     in the DOM rather than only dimmed, so they cannot be set into a preference
     that does nothing, and both the row and the master say why. */
  PCAPlot.prototype._syncEllipseUi = function () {
    setToggleState('toggleEllipses', this.state.showEllipses);
    ['groups', 'populations'].forEach(function (id) {
      var el = document.getElementById(id);
      if (el) el.classList.toggle('ellipses-off', !this.state.showEllipses);
    }.bind(this));

    var fillable = this._ellipseFillable();
    var boxes = document.querySelectorAll('input.ellip');
    for (var i = 0; i < boxes.length; i++) {
      var box = boxes[i];
      var group = box.getAttribute('data-ellip-group');
      var dim = group !== null ? 'group' : 'population';
      var name = group !== null ? group : box.getAttribute('data-ellip-pop');
      var can = fillable[dim].has(name);
      box.disabled = !can;
      // The box that can draw already carries "95% ellipse for <name>", written
      // when its row was built; only the dead one has to say more than its name.
      if (!can) box.title = '95% ellipse for ' + name + BOX_NO_ELLIPSE;
    }

    var master = document.getElementById('toggleEllipses');
    if (master) {
      master.title = ELLIPSE_LAYER_HELP + '\n' + (
        (fillable.group.size || fillable.population.size)
          ? 'This page: ' + fillable.group.size + ' of ' + this.p.groups.length
            + ' groups and ' + fillable.population.size + ' of '
            + this.p.populations.length + ' populations have a modern-background'
            + ' spread.  A greyed row draws nothing.'
          : 'This page: no sample is marked modern background, so no class has a'
            + ' spread to draw and every row is greyed.  Pass --modern-poplist to'
            + ' the run to get them.');
    }
  };

  /* Which classes the layer can actually produce, per dimension.  Taken from
     the same build the drawing uses, so a greyed row and a missing ellipse can
     never disagree about being the same fact; byName rather than members,
     because a class with fewer than three points is in the latter and draws
     nothing.  The answer depends only on the data, so it is worked out once. */
  PCAPlot.prototype._ellipseFillable = function () {
    if (!this._fillable) {
      this._fillable = {
        group: new Set(Object.keys(this._buildClassEllipses('group').byName)),
        population: new Set(Object.keys(this._buildClassEllipses('population').byName))
      };
    }
    return this._fillable;
  };

  /* Frame a set of samples.  One sample has no extent at all: the 6 % padding
     _ext computes on its 1e-9 box used to zoom the canvas onto a single dot,
     which is the opposite of finding it.  A framed view therefore never comes
     closer than a fraction of the whole cloud — the neighbourhood is what tells
     the reader the hit is in the right cluster. */
  PCAPlot.prototype._focus = function (points) {
    if (!points.length) return;
    var box = this._ext(points);
    var g = this._ext();
    var cx = (box.minX + box.maxX) / 2, cy = (box.minY + box.maxY) / 2;
    var span = Math.max(box.maxX - box.minX, (g.maxX - g.minX) / 20);
    this.state.view = this._squareView({
      minX: cx - span / 2, maxX: cx + span / 2,
      minY: cy - span / 2, maxY: cy + span / 2
    });
    this._startViewTravel();
    this.draw();
  };

  /* Zoom by `factor` keeping the data point under (dataX, dataY) exactly where
     it is on screen — that is what makes a wheel feel attached to the feature
     under the cursor instead of to the middle of the canvas.
     Both axes scale by the same number, so a view that was square stays square
     and the 1:1 rule survives the gesture without re-squaring.  The clamp is
     what stops a long scroll from collapsing the span onto one sample (which
     looked like an empty plot) or flying out to a speck. */
  PCAPlot.prototype._zoomAbout = function (dataX, dataY, factor) {
    // The anchor maths work from the view *on screen*, not the one a previous
    // gesture asked for.  Wheeling while the plot is still travelling then
    // re-targets from where the reader's cursor actually is — the current value
    // and current velocity carry into the new destination instead of being cut
    // off against it.
    var v = this._viewNow();
    var g = this._ext();
    var globalSpan = g.maxX - g.minX;
    var span = (v.maxX - v.minX) * factor;
    span = Math.min(Math.max(span, globalSpan / 2000), globalSpan * 20);
    var k = span / (v.maxX - v.minX);
    if (!isFinite(k) || k === 1) return false;
    this.state.view = {
      minX: dataX - (dataX - v.minX) * k,
      maxX: dataX + (v.maxX - dataX) * k,
      minY: dataY - (dataY - v.minY) * k,
      maxY: dataY + (v.maxY - dataY) * k
    };
    this._startViewTravel();
    return true;
  };

  /* Mirror the highlight state into the legend and the sidebar.
     The legend is not rebuilt while `data-ready` is set, so a highlight that
     only lived in state.view was invisible: nothing on screen showed which
     group was isolated or that the name is a toggle.  Calling this from draw()
     covers every writer — the legend, the sidebar, the Esc key and reset. */
  PCAPlot.prototype._applyHighlightClasses = function () {
    var hg = this.state.highlightGroup;
    var hp = this.state.highlightPop;
    var ht = !!this.state.highlightTarget;
    Array.prototype.forEach.call(
      document.querySelectorAll('[data-hl-kind]'),
      function (el) {
        var on = (el.dataset.hlKind === 'target' && ht)
          || (el.dataset.hlKind === 'group' && hg != null
            && el.dataset.hlName === hg)
          || (el.dataset.hlKind === 'pop' && hp != null
            && el.dataset.hlName === hp);
        if (el.classList) el.classList.toggle('highlighted', !!on);
        el.setAttribute('aria-pressed', on ? 'true' : 'false');
      }
    );
  };

  PCAPlot.prototype._updateSelected = function () {
    var rows = [];
    var self = this;
    this.state.selected.forEach(function (i) {
      rows.push(self.p.points[i]);
    });
    document.getElementById('selected').textContent = rows.map(function (p) {
      return p.sample_id + '\t' + p.population + '\t' + p.group
        + '\t' + p.PC1 + '\t' + p.PC2;
    }).join('\n');
    this._updateStatusBar();
  };

  PCAPlot.prototype._bindEvents = function () {
    var self = this;

    // ── Button handlers ──
    document.getElementById('colorBy').onchange = function (e) {
      self.state.colorBy = e.target.value;
      self._syncLegendColors();
      self.draw();
    };

    document.getElementById('focusTargets').onclick = self._safe(function () {
      self._focus(self.p.points.filter(function (p) { return p.is_target; }));
    });

    document.getElementById('resetView').onclick = self._safe(function () {
      self.state.view = self._ext();
      self.state.highlightGroup = null;
      self.state.highlightPop = null;
      self.state.highlightTarget = false;
      self.state.selected.clear();
      self.state.zoomMode = false;
      setToggleState('toggleZoom', false);
      self.svg.style.cursor = '';
      document.getElementById('searchBox').value = '';
      document.getElementById('searchMsg').textContent = '';
      self._startViewTravel();
      self.draw();
    });

    document.getElementById('toggleZoom').onclick = self._safe(function () {
      self.state.zoomMode = !self.state.zoomMode;
      setToggleState('toggleZoom', self.state.zoomMode);
      self.svg.style.cursor = self.state.zoomMode ? 'crosshair' : '';
      self.draw();
    });

    var syncModernAlphaUi = function () {
      var alphaVal = sanitizeAlpha(self.p.config.modern_background_alpha, 0.35);
      var slider = document.getElementById('modernAlpha');
      var label = document.getElementById('modernAlphaValue');
      if (slider) slider.value = Math.round(alphaVal * 100);
      if (label) label.textContent = alphaVal.toFixed(2);
    };

    // ── Toggle: Modern as background ──
    document.getElementById('toggleModern').onclick = self._safe(function () {
      self.state.modernBackground = !self.state.modernBackground;
      setToggleState('toggleModern', self.state.modernBackground);
      var row = document.getElementById('modernAlphaRow');
      row.style.display = self.state.modernBackground ? 'grid' : 'none';
      if (self.state.modernBackground) syncModernAlphaUi();
      // Rebuild legend to reflect modern bg state
      rebuildLegendLayer();
      self.draw();
    });

    // ── Toggle: Modern population labels ──
    document.getElementById('toggleModernPopLabels').onclick = self._safe(function () {
      self.state.showPopLabels = !self.state.showPopLabels;
      setToggleState('toggleModernPopLabels', self.state.showPopLabels);
      // If modern background is off, turn it on so labels are visible
      if (!self.state.modernBackground) {
        self.state.modernBackground = true;
        setToggleState('toggleModern', true);
        document.getElementById('modernAlphaRow').style.display = 'grid';
        syncModernAlphaUi();
      }
      rebuildLegendLayer();
      self.draw();
    });

    // ── Slider: Modern background alpha ──
    document.getElementById('modernAlpha').oninput = self._safe(function () {
      var slider = document.getElementById('modernAlpha');
      var v = parseInt(slider.value, 10) / 100;
      self.p.config.modern_background_alpha = v;
      document.getElementById('modernAlphaValue').textContent = v.toFixed(2);
      // Update legend panel alphas in-place (preserve drag positions). Same
      // split as _drawLegend: the swatch follows the points, the text keeps a
      // readable floor.
      var textAlpha = Math.max(0.72, v);
      document.querySelectorAll('#legend .legendPanel[data-modern-bg="1"]').forEach(function (p) {
        var swatch = p.querySelector('.swatch');
        if (swatch) swatch.style.opacity = v;
        var title = p.querySelector('.legendTitle');
        if (title) title.style.opacity = textAlpha;
        var items = p.querySelectorAll('.item');
        items.forEach(function (item) { item.style.opacity = textAlpha; });
      });
      self.draw();
    });

    // ── Toggle: Density heatmap ──
    document.getElementById('toggleDensity').onclick = self._safe(function () {
      self.state.showDensity = !self.state.showDensity;
      setToggleState('toggleDensity', self.state.showDensity);
      self.draw();
    });

    // ── 95% ellipse layer ──
    document.getElementById('toggleEllipses').onclick = self._safe(function () {
      self.state.showEllipses = !self.state.showEllipses;
      self._syncEllipseUi();
      self.draw();
    });

    // ── Target label toggle ──
    document.getElementById('toggleTargetLabels').onclick = self._safe(function () {
      self.state.showTargetLabels = !self.state.showTargetLabels;
      setToggleState('toggleTargetLabels', self.state.showTargetLabels);
      self.draw();
    });

    // ── Target size slider ──
    document.getElementById('targetScale').oninput = function (e) {
      self.state.targetScale = (+e.target.value) / 100;
      document.getElementById('targetScaleValue').textContent = e.target.value + '%';
      self.draw();
    };

    // ── Search (fuzzy match by sample_id, population, group) ──
    var runSearch = self._safe(function (jump) {
      var q = document.getElementById('searchBox').value.trim().toLowerCase();
      var msg = document.getElementById('searchMsg');
      if (!q) { msg.textContent = ''; return; }
      var matches = [];
      self.p.points.forEach(function (p) {
        if (p.sample_id.toLowerCase().indexOf(q) !== -1
          || p.population.toLowerCase().indexOf(q) !== -1
          || p.group.toLowerCase().indexOf(q) !== -1) {
          matches.push(p.idx);
        }
      });
      if (matches.length === 1) {
        msg.textContent = 'Found: ' + self.p.points[matches[0]].sample_id;
        self.state.selected = new Set(matches);
      } else if (matches.length > 1) {
        msg.textContent = 'Found ' + matches.length + ' matches';
        self.state.selected = new Set(matches);
      } else {
        msg.textContent = 'Not found: ' + q;
        self.state.selected.clear();
      }
      // Enter and the button go one step further and frame the hits: selecting
      // 30 samples of a population you cannot see is only half an answer.
      // _focus() squares the box, so jumping to a match never stretches the view.
      if (jump && matches.length) {
        self._focus(matches.map(function (i) { return self.p.points[i]; }));
        return;
      }
      self.draw();
    });
    document.getElementById('searchBtn').onclick = function () { runSearch(true); };
    // Live as you type, but only after the reader stops for 120 ms: one redraw
    // per keystroke of a 20k-point payload is not something to spend casually,
    // and a partially typed query has no answer worth framing the view on yet.
    var searchTimer = null;
    document.getElementById('searchBox').oninput = function () {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(function () { runSearch(false); }, 120);
    };
    document.getElementById('searchBox').onkeydown = function (ev) {
      if (ev.key === 'Enter') {
        clearTimeout(searchTimer);
        runSearch(true);
      }
    };

    document.getElementById('legendScale').oninput = function (e) {
      var s = (+e.target.value) / 100;
      self.state.legendScale = s;
      window.__legendScale = s;
      document.getElementById('legendScaleValue').textContent = e.target.value + '%';
      applyLegendScaleAll();
      self._relayoutLegend();
    };

    document.getElementById('pointScale').oninput = function (e) {
      self.state.pointScale = (+e.target.value) / 100;
      document.getElementById('pointScaleValue').textContent = e.target.value + '%';
      self.draw();
    };

    document.getElementById('labelMode').onchange = function (e) {
      self.state.labelMode = e.target.value;
      self.draw();
    };

    document.getElementById('resetLegendLayout').onclick = resetLegendLayout;

    // ── Export buttons ──
    document.getElementById('exportSvg').onclick = self._safe(function () {
      download(
        self.p.project + '_current_layout.svg',
        self._currentLayoutSvgString(),
        'image/svg+xml'
      );
    });

    document.getElementById('exportPng').onclick = self._safe(async function () {
      try {
        var r = await self._renderLayoutToCanvas();
        r.canvas.toBlob(function (b) {
          if (!b) { alert('PNG export failed.'); return; }
          downloadBlob(self.p.project + '_current_layout.png', b);
          self._reportExportResolution('PNG', r);
        }, 'image/png');
      } catch (e) {
        alert('PNG export failed: ' + e.message);
      }
    });

    document.getElementById('exportPdf').onclick = self._safe(
      self._exportCurrentLayoutPdf.bind(self)
    );

    document.getElementById('previewLayout').onclick = self._safe(function () {
      var s = self._currentLayoutSvgString();
      var win = window.open('', '_blank');
      if (win) {
        win.document.write(
          '<!doctype html><html><head>'
          + '<title>' + esc(self.p.project) + ' current layout preview</title>'
          + '<style>body{margin:0;background:#f4f6f8;padding:16px;box-sizing:border-box}'
          + 'svg{background:white;max-width:100%;height:auto;display:block;margin:auto;'
          + 'box-shadow:0 2px 14px rgba(25,35,45,.16)}</style></head><body>' + s
          + '</body></html>'
        );
        win.document.close();
        win.opener = null;
      } else {
        download(self.p.project + '_current_layout.svg', s, 'image/svg+xml');
      }
    });

    // The dpi control re-plans the export: the note under it is the only place a
    // user can see, before clicking, how many pixels a given dpi implies and
    // whether the canvas limit is about to clamp it.
    var dpiSelect = document.getElementById('exportDpi');
    if (dpiSelect) {
      dpiSelect.onchange = self._safe(function () {
        self._updateExportNote();
      });
    }
    self._updateExportNote();

    // ── Share this view ──
    // The fragment is written as it changes, but "copy the address" is not
    // something a page can do for you, and on a file:// page the address bar is
    // easy to lose.  The button hands over the same string; if the clipboard is
    // refused (it needs a secure context and a user gesture) the URL is shown in
    // full so it can still be copied by hand.
    var copyView = document.getElementById('copyView');
    if (copyView) {
      copyView.onclick = self._safe(function () {
        var msg = document.getElementById('shareMsg');
        var url = self._shareUrl();
        var show = function (copied) {
          if (!msg) return;
          msg.textContent = copied
            ? 'Copied. The link carries the view, the hidden groups and pops, the'
              + ' isolated name, the legend arrangement and every toggle — not the'
              + ' box selection.'
            : url;
        };
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(url).then(
            function () { show(true); },
            function () { show(false); }
          );
        } else {
          show(false);
        }
      });
    }
    var clearView = document.getElementById('clearView');
    if (clearView) {
      clearView.onclick = self._safe(function () {
        try {
          history.replaceState(null, '', location.pathname + location.search);
        } catch (e) {
          self._hashArmed = false;
          location.hash = '';
        }
        location.reload();
      });
    }

    /* Same shape as the Copy-link button above: try the clipboard, and if the
       page has no clipboard (a file:// document without a secure context, or a
       browser that refuses the write) fall back to a file rather than leaving
       the reader with a button that did nothing. */
    var copyContext = document.getElementById('copyContext');
    if (copyContext) {
      copyContext.onclick = self._safe(function () {
        var msg = document.getElementById('contextMsg');
        var text = self._analysisContext();
        var name = self.p.project + '_analysis_context.txt';
        var lines = text.split('\n').length;
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).then(
            function () {
              if (msg) msg.textContent = 'Copied ' + lines + ' lines — numbers only.';
            },
            function () {
              download(name, text, 'text/plain');
              if (msg) msg.textContent = 'The clipboard refused ' + lines
                + ' lines here, so the same text was saved as ' + name + '.';
            }
          );
        } else {
          download(name, text, 'text/plain');
          if (msg) msg.textContent = 'This page has no clipboard, so the '
            + lines + ' lines were saved as ' + name + '.';
        }
      });
    }

    /* ── Ask an assistant about this structure ──
       Prefill comes from the payload and nowhere else: this file cannot check a
       model name, so it does not carry one of its own. */
    var modelEl = document.getElementById('aiModel');
    if (modelEl) modelEl.value = this.p.config.ai_model || '';
    var urlEl = document.getElementById('aiUrl');
    if (urlEl) urlEl.value = AI_URL_DEFAULT;
    var keyEl = document.getElementById('aiKey');
    if (keyEl) keyEl.oninput = function () { self.ai.key = keyEl.value; };
    var forgetBtn = document.getElementById('aiForget');
    if (forgetBtn) {
      forgetBtn.onclick = self._safe(function () {
        self.ai.key = '';
        if (keyEl) keyEl.value = '';
        self._aiStatus('Key forgotten. The page holds none now, and it never wrote '
          + 'one into the file, into storage, or into the address bar.');
      });
    }
    var clearBtn = document.getElementById('aiClear');
    if (clearBtn) {
      clearBtn.onclick = self._safe(function () {
        self.ai.gen += 1;
        if (self.ai.controller) {
          self.ai.controller.abort();
          self.ai.controller = null;
        }
        self.ai.sending = false;
        self.ai.usage = null;
        self.ai.messages.length = 0;
        self._aiBusy(false);
        var log = document.getElementById('aiLog');
        if (log) log.innerHTML = '';
        self._aiStatus('Conversation cleared. The next ask starts from the view as '
          + 'it stands then — the numbers are rebuilt every time, on purpose.');
      });
    }

    // `_aiAsk` is async, so the wrapper that catches synchronous throws cannot
    // see a rejection from it; the pre-flight half needs its own channel or a bad
    // field reads as a button that did nothing.
    var ask = function () {
      self._aiAsk().catch(function (e) {
        self._aiStatus('The page itself failed before sending: '
          + (e && e.message ? e.message : String(e)));
      });
    };
    var sendBtn = document.getElementById('aiSend');
    if (sendBtn) sendBtn.onclick = self._safe(ask);
    var stopBtn = document.getElementById('aiStop');
    if (stopBtn) {
      stopBtn.onclick = self._safe(function () { self._aiStop(); });
    }
    var askEl = document.getElementById('aiQuestion');
    if (askEl) {
      // Read out the size of the upload only when the reader is about to use the
      // panel: building the context costs a few milliseconds and boot is not the
      // moment, and the number has to describe the view as it stands.
      askEl.onfocus = self._safe(function () {
        var note = document.getElementById('aiCtx');
        if (!note) return;
        var c = self._aiContextSize();
        note.textContent = 'What this would send: ' + c.lines + ' lines / ' + c.bytes
          + ' B of numbers, the same text the button above copies — plus the '
          + 'sentences that frame it and everything asked in this panel since the '
          + 'reload. Nothing else about this run.';
      });
      askEl.onkeydown = function (ev) {
        if (ev.key === 'Enter' && !ev.shiftKey) {
          ev.preventDefault();
          ask();
        }
      };
    }
    this._aiBusy(false);

    document.getElementById('exportSelected').onclick = self._safe(function () {
      var rows = [];
      self.state.selected.forEach(function (i) {
        rows.push(self.p.points[i]);
      });
      var csv = 'sample_id,population,group,PC1,PC2\n'
        + rows.map(function (p) {
            return [p.sample_id, p.population, p.group, p.PC1, p.PC2]
              .map(function (v, idx) {
                var isNumCol = idx >= 3;
                if (isNumCol && typeof v === 'number' && isFinite(v)) {
                  return '"' + String(v) + '"';
                }
                var s = String(v === null || v === undefined ? '' : v);
                if ((!isNumCol || !/^-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?$/.test(s))
                  && /^[=+\-@\t\r]/.test(s)) {
                  s = "'" + s;
                }
                return '"' + s.replaceAll('"', '""') + '"';
              }).join(',');
          }).join('\n');
      download(self.p.project + '_selected.csv', csv, 'text/csv');
    });

    // ── Wheel zoom, centred on the cursor ──
    // The page had no wheel handler at all: scrolling over the plot scrolled the
    // document, and the only ways in were the drag box and the dblclick reset.
    // passive:false is what lets preventDefault actually fire — with the default
    // passive listener the browser ignores the call and the plot stays put while
    // the page moves.
    this.svg.addEventListener('wheel', function (ev) {
      var r = self.svg.getBoundingClientRect();
      var f = self._plotFrame();
      var px = ev.clientX - r.left;
      var py = ev.clientY - r.top;
      // Only the data box carries data. A wheel over the legend lanes or the
      // axis titles must not zoom into the margin.
      if (px < f.left || px > f.right || py < f.top || py > f.bottom) return;
      ev.preventDefault();
      // deltaMode: 0 = pixels, 1 = lines (Firefox), 2 = pages.
      var unit = ev.deltaMode === 1 ? 16 : ev.deltaMode === 2 ? 100 : 1;
      var factor = Math.exp((ev.deltaY * unit) / 600);
      if (self._zoomAbout(self._invSx(px), self._invSy(py), factor)) {
        self._requestDraw();
      }
    }, { passive: false });

    // ── Keyboard control of the view ──
    // Bound to the canvas rather than the document: the plot only sees these
    // when it has focus, so typing "+3" in the search box still types "+3".
    this.svg.addEventListener('keydown', function (ev) {
      var f = self._plotFrame();
      var cx = (f.left + f.right) / 2, cy = (f.top + f.bottom) / 2;
      var dataX = self._invSx(cx), dataY = self._invSy(cy);
      if (ev.key === '+' || ev.key === '=') {
        ev.preventDefault();
        if (self._zoomAbout(dataX, dataY, 1 / 1.25)) self._requestDraw();
      } else if (ev.key === '-' || ev.key === '_') {
        ev.preventDefault();
        if (self._zoomAbout(dataX, dataY, 1.25)) self._requestDraw();
      } else if (ev.key === '0') {
        ev.preventDefault();
        self.state.view = self._ext();
        self._startViewTravel();
        self.draw();
      }
    });

    // Escape clears an isolation from anywhere, not only when the canvas happens
    // to have focus — a highlighted group is something the reader wants out of
    // as soon as they see it, wherever the cursor is.  It is deliberately not
    // one of the canvas keys above: those must not fire while a name is being
    // typed into the search box, and Esc is the one key that is safe there too.
    document.addEventListener('keydown', function (ev) {
      if (ev.key !== 'Escape') return;
      if (!self.state.highlightGroup && !self.state.highlightPop
        && !self.state.highlightTarget) return;
      self.state.highlightGroup = null;
      self.state.highlightPop = null;
      self.state.highlightTarget = false;
      self.draw();
    });

    // ── SVG drag (box-select / zoom) ──
    // Pointer events rather than mouse events: one code path then covers mouse,
    // touch and stylus (the page already sets touch-action:none, so a finger on
    // a tablet used to do nothing at all), and setPointerCapture below keeps the
    // stream coming to the canvas even when a fast drag leaves it — with mouse
    // events the move simply stopped arriving and the box froze where the
    // cursor had been.
    var drag = null;
    this.svg.addEventListener('pointerdown', function (ev) {
      if (ev.button !== 0 || drag || panState) return;
      try { self.svg.setPointerCapture(ev.pointerId); } catch (e) { /* older engines */ }
      // A previous drag may have left the guard set with no marker under the
      // cursor to consume it; starting a new gesture invalidates it.
      self._suppressNextClick = false;
      var r = self.svg.getBoundingClientRect();
      drag = {
        pointerId: ev.pointerId,
        x0: ev.clientX - r.left,
        y0: ev.clientY - r.top,
        rect: self._el('rect', {
          fill: 'rgba(20,90,160,.12)',
          stroke: '#145aa0',
          'stroke-width': 1
        })
      };
      self.svg.appendChild(drag.rect);
    });

    this.svg.addEventListener('pointermove', function (ev) {
      if (!drag || ev.pointerId !== drag.pointerId) return;
      var r = self.svg.getBoundingClientRect();
      var x = ev.clientX - r.left;
      var y = ev.clientY - r.top;
      // A drag becomes a real gesture at the threshold, so that is where a
      // travel is handed over rather than at pointerdown: a tap on a moving
      // figure stays a tap on the figure and the zoom keeps going, while a box
      // being drawn needs frozen pixels — otherwise it would select whatever
      // happened to slide underneath when the pointer came up.
      if (self._anim && (Math.abs(x - drag.x0) > 3 || Math.abs(y - drag.y0) > 3)) {
        self._grabView();
      }
      if (self.state.zoomMode) {
        // Draw the box the zoom can actually deliver: the view stays 1:1, so a
        // rectangle drag would show a frame that is not the one that lands.
        var side = Math.max(Math.abs(x - drag.x0), Math.abs(y - drag.y0));
        var zx = drag.x0 + (x >= drag.x0 ? side : -side);
        var zy = drag.y0 + (y >= drag.y0 ? side : -side);
        drag.rect.setAttribute('x', Math.min(drag.x0, zx));
        drag.rect.setAttribute('y', Math.min(drag.y0, zy));
        drag.rect.setAttribute('width', side);
        drag.rect.setAttribute('height', side);
        return;
      }
      drag.rect.setAttribute('x', Math.min(x, drag.x0));
      drag.rect.setAttribute('y', Math.min(y, drag.y0));
      drag.rect.setAttribute('width', Math.abs(x - drag.x0));
      drag.rect.setAttribute('height', Math.abs(y - drag.y0));
    });

    this.svg.addEventListener('pointerup', function (ev) {
      if (!drag || ev.pointerId !== drag.pointerId) return;
      try { self.svg.releasePointerCapture(ev.pointerId); } catch (e) { /* already gone */ }
      if (drag.rect.parentNode) drag.rect.parentNode.removeChild(drag.rect);
      var r = self.svg.getBoundingClientRect();
      var x = ev.clientX - r.left;
      var y = ev.clientY - r.top;
      var x0 = drag.x0, y0 = drag.y0;
      var x1 = Math.min(x, x0), x2 = Math.max(x, x0);
      var y1 = Math.min(y, y0), y2 = Math.max(y, y0);
      // A drag that travelled is a selection gesture; the click event that the
      // browser still fires on the marker under the cursor must not replace it.
      if (Math.abs(x - x0) > 3 || Math.abs(y - y0) > 3) {
        self._suppressNextClick = true;
      }
      drag = null;

      if (self.state.zoomMode) {
        // Land on the exact square shown during pointermove.
        var span = Math.max(Math.abs(x - x0), Math.abs(y - y0));
        if (span >= 4) {
          var qx = x0 + (x >= x0 ? span : -span);
          var qy = y0 + (y >= y0 ? span : -span);
          var bx1 = Math.min(x0, qx), bx2 = bx1 + span;
          var by1 = Math.min(y0, qy), by2 = by1 + span;
          var zx1 = self._invSx(bx1), zx2 = self._invSx(bx2);
          var zy1 = self._invSy(by2), zy2 = self._invSy(by1);
          self.state.view = self._squareView({
            minX: zx1, maxX: zx2,
            minY: zy1, maxY: zy2
          });
          self.state.selected.clear();
          self._startViewTravel();
          self.draw();
        } else {
          self._updateStatusBar();
        }
        return;
      }

      var f = self._plotFrame();
      var sx1 = Math.max(x1, f.left), sx2 = Math.min(x2, f.right);
      var sy1 = Math.max(y1, f.top), sy2 = Math.min(y2, f.bottom);
      self.state.selected = new Set();
      if (sx2 >= sx1 && sy2 >= sy1) {
        self.p.points.forEach(function (p) {
          var px = self._sx(+p.PC1), py = self._sy(+p.PC2);
          if (px >= sx1 && px <= sx2 && py >= sy1 && py <= sy2 && self._visible(p)) {
            self.state.selected.add(p.idx);
          }
        });
      }
      self.draw();
    });

    // A touch that the browser takes back (a system gesture, or the palm being
    // lifted) fires pointercancel instead of pointerup; without this the box
    // would stay on screen and the next pointermove would keep dragging it.
    this.svg.addEventListener('pointercancel', function (ev) {
      if (!drag || ev.pointerId !== drag.pointerId) return;
      if (drag.rect.parentNode) drag.rect.parentNode.removeChild(drag.rect);
      drag = null;
      self._suppressNextClick = false;
    });

    // ── Hovering and clicking a merged background point ──
    // The merged paths are pointer-events:none, so the pointer lands on the
    // canvas instead: the hit index is what turns that position back into a
    // sample.  A marker that still has its own element answers for itself — the
    // browser has already hit-tested it, and two handlers writing the same chip
    // would fight over where it sits.
    this.svg.addEventListener('pointermove', function (ev) {
      if (drag || panState) return;
      if (ev.target.closest && ev.target.closest('[data-idx]')) return;
      if (!self._hit) return;
      var pos = self._pointerPos(ev);
      var p = self._hitTest(pos.x, pos.y);
      if (p) self._showTooltip(p, ev.clientX, ev.clientY);
      else if (self.tip.style.display === 'block') self._hideTooltip();
    });

    this.svg.addEventListener('click', function (ev) {
      // The click that closes a box-select drag must be consumed even when no
      // hit index is active, or it swallows the next unrelated point click.
      if (self._suppressNextClick) { self._suppressNextClick = false; return; }
      if (ev.target.closest && ev.target.closest('[data-idx]')) return;
      if (!self._hit) return;
      var pos = self._pointerPos(ev);
      var p = self._hitTest(pos.x, pos.y);
      if (p) self._selectPoint(p, ev.shiftKey);
    });

    // ── Double-click zoom out ──
    this.svg.addEventListener('dblclick', function () {
      self.state.view = self._ext();
      self.state.selected.clear();
      self._startViewTravel();
      self.draw();
    });

    // ── Space+drag pan ──
    var panState = null;
    // Track space key state
    this._spaceDown = false;
    var abandonPan = function () {
      self._spaceDown = false;
      panState = null;
      if (!self.state.zoomMode) self.svg.style.cursor = '';
    };
    document.addEventListener('keydown', function (ev) {
      if (ev.code !== 'Space') return;
      var t = ev.target;
      var tag = t && t.tagName ? t.tagName.toUpperCase() : '';
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'BUTTON'
        || tag === 'SELECT' || tag === 'SUMMARY' || tag === 'A'
        || (t && t.isContentEditable)
        || (t && t.closest && t.closest('[role="button"]'))) {
        return;
      }
      self._spaceDown = true;
      ev.preventDefault();
      self.svg.style.cursor = 'grab';
    });
    document.addEventListener('keyup', function (ev) {
      if (ev.code === 'Space') abandonPan();
    });
    /* A keyup never arrives if the window loses focus while Space is held
       (Alt+Tab, a notification, a tab switch).  Without this the flag stays
       true, every later pointerdown is claimed by the pan handler in capture
       phase, and the selection box can no longer be drawn at all. */
    window.addEventListener('blur', abandonPan);
    document.addEventListener('visibilitychange', function () {
      if (document.hidden) abandonPan();
    });
    // The pan gesture takes the pointer before the box handlers do.
    // A finger has no Space key, so on touch a plain drag pans the view instead
    // of drawing a selection box — unless zoom mode is on, where the box is the
    // whole point of the gesture.  Picking up the pointer below is what keeps a
    // drag that runs off the canvas alive.
    this.svg.addEventListener('pointerdown', function (ev) {
      var touchPan = ev.pointerType === 'touch' && !self.state.zoomMode;
      if (ev.button !== 0 || panState || !(self._spaceDown || touchPan)) return;
      ev.stopImmediatePropagation();
      try { self.svg.setPointerCapture(ev.pointerId); } catch (e) { /* older engines */ }
      var r = self.svg.getBoundingClientRect();
      // Grab the view the reader *sees* — a pan interrupts a travel in flight.
      // The two objects below must stay distinct: the move handler writes
      // state.view in place, and viewStart has to remain the span it began from.
      var live = self._grabView();
      panState = {
        pointerId: ev.pointerId,
        startX: ev.clientX - r.left,
        startY: ev.clientY - r.top,
        viewStart: { minX: live.minX, maxX: live.maxX, minY: live.minY, maxY: live.maxY },
        // Recent history of where the *view* went, not where the cursor is: at
        // release this is the velocity the cloud inherits.  In view units, so the
        // glide comes out the same size however far the plot is zoomed in.
        samples: [{ t: ev.timeStamp, x: live.minX, y: live.minY }]
      };
      self.svg.style.cursor = 'grabbing';
    }, true); // capture phase so it fires first
    this.svg.addEventListener('pointermove', function (ev) {
      if (!panState || ev.pointerId !== panState.pointerId) return;
      var r = self.svg.getBoundingClientRect();
      // Normalise by the *plot* box, not the whole SVG: the data only spans
      // f.left..f.right, so dividing by the host width made the cloud slide at
      // 1.5x the cursor (and by different rates on x and y once the view went
      // 1:1, which reads as the picture slipping sideways under the mouse).
      var f = self._plotFrame();
      var dx = (ev.clientX - r.left - panState.startX) / (f.right - f.left);
      var dy = (ev.clientY - r.top - panState.startY) / (f.bottom - f.top);
      var rx = panState.viewStart.maxX - panState.viewStart.minX;
      var ry = panState.viewStart.maxY - panState.viewStart.minY;
      self.state.view.minX = panState.viewStart.minX - dx * rx;
      self.state.view.maxX = panState.viewStart.maxX - dx * rx;
      self.state.view.minY = panState.viewStart.minY + dy * ry;
      self.state.view.maxY = panState.viewStart.maxY + dy * ry;
      // The history the release reads: keep the window, never the whole drag.
      var hist = panState.samples;
      hist.push({ t: ev.timeStamp, x: self.state.view.minX, y: self.state.view.minY });
      while (hist.length > 2 && ev.timeStamp - hist[0].t > FLICK_WINDOW_MS) hist.shift();
      self._requestDraw();
    });
    this.svg.addEventListener('pointerup', function (ev) {
      if (!panState || ev.pointerId !== panState.pointerId) return;
      try { self.svg.releasePointerCapture(ev.pointerId); } catch (e) { /* already gone */ }
      // The move window records motion that may have ended before the release:
      // a pointer that rested before letting go has already stopped, so it must
      // not fling. Measure staleness against the release time, not sample span.
      var hist = panState.samples;
      var lastT = hist.length ? hist[hist.length - 1].t : ev.timeStamp;
      var flick = (ev.timeStamp - lastT <= FLICK_WINDOW_MS) && self._panGlide(hist);
      panState = null;
      if (self._spaceDown) self.svg.style.cursor = 'grab';
      else if (!self.state.zoomMode) self.svg.style.cursor = '';
      if (flick) self._requestDraw();
    });
    this.svg.addEventListener('pointercancel', function (ev) {
      if (!panState || ev.pointerId !== panState.pointerId) return;
      panState = null;
      if (self._spaceDown) self.svg.style.cursor = 'grab';
      else if (!self.state.zoomMode) self.svg.style.cursor = '';
    });
  };

  /* ---------------------------------------------------------------
     Status bar
     --------------------------------------------------------------- */

  PCAPlot.prototype._updateStatusBar = function () {
    var total = this.p.points.length;
    var sel = this.state.selected.size;
    // The on-screen view, so the px-per-unit number is the one a reader could
    // verify with a ruler on the frame they are looking at — including while the
    // frame is still moving, when the asked-for span is not the drawn one.
    var v = this._viewNow();
    var el = document.getElementById('statusBar');
    if (!el) return;
    // The global view is cached, so this is one lookup, not a full scan of the
    // points; it used to run twice per render inside this very comparison.
    var g = this._ext();
    var tol = Math.max((g.maxX - g.minX) * 1e-4, 1e-9);
    var isGlobal = Math.abs(v.minX - g.minX) < tol
      && Math.abs(v.maxX - g.maxX) < tol
      && Math.abs(v.minY - g.minY) < tol
      && Math.abs(v.maxY - g.maxY) < tol;
    var f = this._plotFrame();
    // One number, because the view is square and the plot box is square: a unit
    // of PC1 and a unit of PC2 are the same length on screen.  Showing it makes
    // the 1:1 claim checkable without a ruler.
    var span = v.maxX - v.minX;
    var pxPerUnit = (isFinite(span) && span > 0) ? (f.right - f.left) / span : 0;
    // The same reason the legend gets a border: a highlight that only dims the
    // other points has no name attached to it, and no visible way out.
    var hl = this.state.highlightTarget ? 'Target'
      : (this.state.highlightGroup || this.state.highlightPop);
    el.innerHTML = '<span><b>' + total + '</b> points</span>'
      + '<span><b>' + sel + '</b> selected</span>'
      + (hl ? '<span class="hl-note">isolated: <b>' + esc(String(hl))
          + '</b> — click the name again, or Esc</span>' : '')
      + '<span>' + (isGlobal ? 'Global view' : 'Zoomed') + '</span>'
      + '<span>1:1 &mdash; ' + pxPerUnit.toFixed(1) + ' px per PC unit</span>'
      + '<span>PC1 [' + v.minX.toFixed(3) + ', ' + v.maxX.toFixed(3) + ']'
      + ' &middot; PC2 [' + v.minY.toFixed(3) + ', ' + v.maxY.toFixed(3) + ']</span>';
  };

  /* ---------------------------------------------------------------
     Export methods
     --------------------------------------------------------------- */

  function legendPanelLayoutItems(panel, plot, scale) {
    var s = (typeof scale === 'number' && isFinite(scale) && scale > 0) ? scale : 1;
    var color = sanitizeColor(panel.dataset.color, '#999999');
    var target = panel.dataset.target === '1';
    var group = panel.dataset.group || '';
    var isBg = panel.dataset.modernBg === '1';
    var pops = [];
    try { pops = JSON.parse(panel.dataset.populations || '[]'); } catch (e) { pops = []; }
    if (!Array.isArray(pops)) pops = [];

    var titleText = isBg ? (group + ' (bg)') : group;
    var pRect = panel.getBoundingClientRect ? panel.getBoundingClientRect() : null;
    var titleEl = panel.querySelector ? panel.querySelector('.legendTitle') : null;
    var titleLabelEl = panel.querySelector ? panel.querySelector('.legend-group-label') : null;
    var titleMarkerEl = titleEl ? titleEl.querySelector('.legendMarker, .swatch') : null;
    var popEls = panel.querySelectorAll ? Array.from(panel.querySelectorAll('.pop')) : [];
    var sepEls = panel.querySelectorAll ? Array.from(panel.querySelectorAll('.sep')) : [];

    var canMeasureDom = !!(pRect && pRect.width > 0 && pRect.height > 0 && titleLabelEl);
    var rel = function (el) {
      var r = el.getBoundingClientRect();
      return {
        x: (r.left - pRect.left) / s,
        y: (r.top - pRect.top) / s,
        w: r.width / s,
        h: r.height / s
      };
    };
    var baselineY = function (box, fontSize) {
      return box.y + (box.h - fontSize) / 2 + fontSize * 0.82;
    };

    var out = {
      width: 0,
      height: 0,
      color: color,
      target: target,
      isBg: isBg,
      title: null,
      items: [],
      seps: []
    };

    if (canMeasureDom) {
      var tl = rel(titleLabelEl);
      var titleFs = 12;
      var tm = titleMarkerEl ? rel(titleMarkerEl)
        : { x: 7, y: tl.y + (tl.h - 8) / 2, w: 8, h: 8 };
      out.title = {
        text: titleText,
        tx: tl.x,
        ty: baselineY(tl, titleFs),
        fontSize: titleFs,
        mcx: tm.x + tm.w / 2,
        mcy: tm.y + tm.h / 2,
        mw: tm.w,
        mh: tm.h,
        isSwatch: !!(titleMarkerEl && titleMarkerEl.classList
          && titleMarkerEl.classList.contains('swatch'))
      };
      out.width = Math.max(pRect.width / s, tl.x + tl.w + 4);
      out.height = Math.max(pRect.height / s, tl.y + tl.h + 4, tm.y + tm.h + 4);

      if (!isBg && popEls.length === pops.length) {
        popEls.forEach(function (popEl, i) {
          var mEl = popEl.querySelector('.legendMarker');
          var tEl = popEl.querySelector('span:last-child');
          if (!tEl) return;
          var tr = rel(tEl);
          var mr = mEl ? rel(mEl) : { x: tr.x - 13, y: tr.y + 1, w: 10, h: 10 };
          var fs = 10.5;
          out.items.push({
            pop: pops[i],
            tx: tr.x,
            ty: baselineY(tr, fs),
            fontSize: fs,
            mcx: mr.x + mr.w / 2,
            mcy: mr.y + mr.h / 2,
            mw: mr.w,
            mh: mr.h
          });
          out.width = Math.max(out.width, tr.x + tr.w + 4, mr.x + mr.w + 4);
          out.height = Math.max(out.height, tr.y + tr.h + 4, mr.y + mr.h + 4);
        });
        sepEls.forEach(function (sepEl) {
          var sr = rel(sepEl);
          if (!(sr.w > 0 || sr.h > 0)) return;
          out.seps.push({
            text: ',',
            x: sr.x,
            y: baselineY(sr, 10.5),
            fontSize: 10.5
          });
        });
      }
      return out;
    }

    var padX = 7, padY = 4, contentMax = 200 - padX * 2;
    var titleW = titleText.length * 7.2 + 16;
    out.title = {
      text: titleText,
      tx: padX + 12,
      ty: padY + 12,
      fontSize: 12,
      mcx: padX + 4,
      mcy: padY + 8,
      mw: target ? 12 : 8,
      mh: target ? 12 : 8,
      isSwatch: !target
    };
    out.width = Math.max(titleW + padX * 2, 40);
    out.height = padY * 2 + 16;
    if (!isBg && pops.length) {
      var curX = padX;
      var curY = padY + 28;
      var lineH = 14.5;
      pops.forEach(function (pop, i) {
        var name = String(pop.population || '');
        var itemW = 13 + name.length * 6.0;
        var sepW = (i < pops.length - 1) ? 7 : 0;
        if (curX > padX && curX + itemW > padX + contentMax) {
          curX = padX;
          curY += lineH;
        }
        out.items.push({
          pop: pop,
          tx: curX + 13,
          ty: curY,
          fontSize: 10.5,
          mcx: curX + 5,
          mcy: curY - 3.5,
          mw: 10,
          mh: 10
        });
        out.width = Math.max(out.width, curX + itemW + sepW + padX);
        out.height = Math.max(out.height, curY + 4 + padY);
        if (i < pops.length - 1) {
          out.seps.push({ text: ',', x: curX + itemW, y: curY, fontSize: 10.5 });
        }
        curX += itemW + sepW;
      });
    }
    return out;
  }

  PCAPlot.prototype._currentLayoutSvgString = function () {
    var w = this.svg.clientWidth || 900;
    var h = this.svg.clientHeight || 650;
    var panels = Array.from(document.querySelectorAll('.legendPanel'));
    var outW = w, outH = h;
    var ls = (typeof window.__legendScale === 'number' && isFinite(window.__legendScale) && window.__legendScale > 0)
      ? window.__legendScale : 1;
    var self = this;
    panels.forEach(function (p) {
      // panelPagePos, not the raw offsets: a panel that lives in the scrolling
      // pane reports its place inside the pane, and the export shows the whole
      // legend, not the part the reader happens to have scrolled to.
      var at = panelPagePos(p);
      var lay = legendPanelLayoutItems(p, self, ls);
      outW = Math.max(outW, at.x + Math.max(scaledPanelWidth(p), lay.width * ls) + 16);
      outH = Math.max(outH, at.y + Math.max(scaledPanelHeight(p), lay.height * ls) + 16);
    });
    var plotText = this._exportPlotContent();
    var legends = panels.map(function (p) { return panelToSvg(p, self); }).join('');
    return '<svg xmlns="http://www.w3.org/2000/svg" width="' + outW
      + '" height="' + outH + '" viewBox="0 0 ' + outW + ' ' + outH + '">'
      + '<rect width="' + outW + '" height="' + outH + '" fill="white"/>'
      + plotText + legends + '</svg>';
  };

  PCAPlot.prototype._exportPlotContent = function () {
    var out = [];
    Array.from(this.svg.childNodes).forEach(function (node) {
      if (node.nodeType === 1) {
        out.push(new XMLSerializer().serializeToString(node));
      }
    });
    return '<g>' + out.join('') + '</g>';
  };

  function panelToSvg(panel, plot) {
    var at = panelPagePos(panel);
    var x = at.x, y = at.y;
    var ls = (typeof window.__legendScale === 'number' && isFinite(window.__legendScale) && window.__legendScale > 0)
      ? window.__legendScale : 1;
    var lay = legendPanelLayoutItems(panel, plot, ls);
    var color = sanitizeColor(lay.color, '#999999');
    var target = lay.target;
    var isBg = lay.isBg;
    var rows = [];
    var tCol = sanitizeColor(PAYLOAD.config.target_color, '#FFD400');
    var tShape = PAYLOAD.config.target_shape || 'star';
    if (isBg) {
      var mc = sanitizeColor(mutedColor(color), '#999999');
      var bgA = sanitizeAlpha(PAYLOAD.config.modern_background_alpha, 0.35);
      var textA = sanitizeAlpha(Math.max(0.72, bgA), 0.72);
      var bgR = Math.max(3, Math.min(lay.title.mw, lay.title.mh) / 2);
      rows.push('<circle cx="' + lay.title.mcx.toFixed(2) + '" cy="' + lay.title.mcy.toFixed(2)
        + '" r="' + bgR.toFixed(2) + '" fill="' + esc(mc) + '" opacity="' + esc(bgA) + '"/>');
      rows.push('<text x="' + lay.title.tx.toFixed(2) + '" y="' + lay.title.ty.toFixed(2)
        + '" font-family="Arial,Helvetica,sans-serif"'
        + ' font-size="' + lay.title.fontSize + '" font-weight="700" fill="' + esc(mc)
        + '" opacity="' + esc(textA) + '">'
        + esc(lay.title.text) + '</text>');
    } else {
      if (lay.title.isSwatch) {
        var swR = Math.max(3, Math.min(lay.title.mw, lay.title.mh) / 2);
        rows.push('<circle cx="' + lay.title.mcx.toFixed(2) + '" cy="' + lay.title.mcy.toFixed(2)
          + '" r="' + swR.toFixed(2) + '" fill="' + esc(color) + '"/>');
      } else {
        var tScale = Math.min(lay.title.mw, lay.title.mh) / 13;
        rows.push('<g transform="translate(' + lay.title.mcx.toFixed(2) + ' '
          + lay.title.mcy.toFixed(2) + ') scale(' + tScale.toFixed(3) + ')">'
          + exportLegendMarker(target ? tShape : 'circle', target ? tCol : color, target, 0, 0)
          + '</g>');
      }
      rows.push('<text x="' + lay.title.tx.toFixed(2) + '" y="' + lay.title.ty.toFixed(2)
        + '" font-family="Arial,Helvetica,sans-serif"'
        + ' font-size="' + lay.title.fontSize + '" font-weight="700" fill="#1b252e">'
        + esc(lay.title.text) + '</text>');
    }
    lay.items.forEach(function (item) {
      var rowCol = sanitizeColor(
        target ? tCol : plot._legendRowColor(item.pop.population, color),
        '#999999'
      );
      var mScale = Math.min(item.mw, item.mh) / 13;
      rows.push('<g transform="translate(' + item.mcx.toFixed(2) + ' '
        + item.mcy.toFixed(2) + ') scale(' + mScale.toFixed(3) + ')">'
        + exportLegendMarker(item.pop.symbol, rowCol, target, 0, 0) + '</g>');
      rows.push('<text x="' + item.tx.toFixed(2) + '" y="' + item.ty.toFixed(2)
        + '" font-family="Arial,Helvetica,sans-serif"'
        + ' font-size="' + item.fontSize + '" fill="#1b252e">'
        + esc(item.pop.population) + '</text>');
    });
    lay.seps.forEach(function (sep) {
      rows.push('<text x="' + sep.x.toFixed(2) + '" y="' + sep.y.toFixed(2)
        + '" font-family="Arial,Helvetica,sans-serif"'
        + ' font-size="' + sep.fontSize + '" fill="#9aa7b4">'
        + esc(sep.text) + '</text>');
    });
    return '<g transform="translate(' + x + ' ' + y + ') scale(' + ls + ')">'
      + rows.join('') + '</g>';
  }

  PCAPlot.prototype._layoutSizeFromSvg = function (s) {
    var m = s.match(/viewBox="0 0 ([0-9.]+) ([0-9.]+)"/);
    return {
      w: m ? Math.ceil(+m[1]) : (this.svg.clientWidth || 900),
      h: m ? Math.ceil(+m[2]) : (this.svg.clientHeight || 650)
    };
  };

  /* The width the exported raster is meant to be printed at, in mm.
     payload.printWidthMm is the figure width the PDF renderer measured (see
     cli.py); the fallback is the requested column width from the config. */
  PCAPlot.prototype._printWidthMm = function () {
    return this.p.printWidthMm
      || (this.p.config.pdf_nature_col_width || 3.5) * 25.4;
  };

  /* Turn the dpi in the export control into a canvas scale.
     "scale = scale || 2" tied the resolution to the window: an 807 px layout
     came out at roughly 176 dpi for a 120 mm figure, while the methods text
     promises a journal 300-600.  Scaling from the measured print width is what
     makes the number in the control the number on the page. */
  PCAPlot.prototype._exportScaleFor = function (layoutWidthPx, layoutHeightPx) {
    var el = document.getElementById('exportDpi');
    var dpi = el ? parseInt(el.value, 10) : NaN;
    if (!isFinite(dpi) || dpi <= 0) return 2;
    var px = dpi * (this._printWidthMm() / 25.4);
    // Engines refuse canvases past roughly 16384 px on a side, and silently
    // hand back a blank surface; clamping beats exporting a white page.
    var maxDim = Math.max(layoutWidthPx || 0, layoutHeightPx || 0, 1);
    var maxScale = Math.min(20, 16000 / maxDim);
    return Math.min(maxScale, Math.max(0.5, px / Math.max(layoutWidthPx, 1)));
  };

  PCAPlot.prototype._renderLayoutToCanvas = function () {
    var self = this;
    var size = this._layoutSizeFromSvg(this._currentLayoutSvgString());
    var scale = this._exportScaleFor(size.w, size.h);
    var c = document.createElement('canvas');
    c.width = Math.max(1, Math.round(size.w * scale));
    c.height = Math.max(1, Math.round(size.h * scale));
    var ctx = c.getContext('2d');
    if (!ctx) {
      return Promise.reject(new Error(
        'the browser would not allocate a ' + c.width + ' x ' + c.height
        + ' canvas; choose a lower dpi'));
    }
    ctx.scale(scale, scale);
    // Wait for the density layer to decode, or the first export after the page
    // opens comes out without it.
    return this._kdeCanvasReady.then(function () {
      self._drawCurrentLayoutOnCanvas(ctx, size.w, size.h);
      var gotDpi = c.width / (self._printWidthMm() / 25.4);
      return {
        canvas: c, width: size.w, height: size.h, scale: scale,
        requestedDpi: (function () {
          var el = document.getElementById('exportDpi');
          var d = el ? parseInt(el.value, 10) : NaN;
          return isFinite(d) && d > 0 ? d : null;
        })(),
        dpi: gotDpi
      };
    });
  };

  /* Say, before the click, what the dpi control means in pixels and mm.
     The number in the control is only honest if the canvas it implies is
     reachable; past the ~16384 px engine limit the scale is clamped, and the
     note has to admit that instead of the export quietly coming out smaller. */
  PCAPlot.prototype._updateExportNote = function () {
    var el = document.getElementById('exportDpiNote');
    if (!el) return;
    var size = this._layoutSizeFromSvg(this._currentLayoutSvgString());
    var scale = this._exportScaleFor(size.w, size.h);
    var mm = this._printWidthMm();
    var dpi = size.w * scale / (mm / 25.4);
    var sel = document.getElementById('exportDpi');
    var want = sel ? parseInt(sel.value, 10) : NaN;
    var txt = Math.round(dpi) + ' dpi — ' + Math.round(size.w * scale) + '×'
      + Math.round(size.h * scale) + ' px at ' + (Math.round(mm * 10) / 10) + ' mm';
    if (isFinite(want) && want > 0 && dpi < want - 1) {
      txt += ' (capped by the canvas limit)';
    }
    el.textContent = txt;
    el.title = this.p.printWidthMm
      ? 'Anchored on the figure width measured by the PDF renderer ('
        + mm.toFixed(1) + ' mm).'
      : 'No measured figure width in the payload, so this is anchored on the '
        + 'requested column width (' + mm.toFixed(1) + ' mm), not the width the'
        + ' PDF actually came out at.';
  };

  /* Report what actually came out.  The note under the dpi control is where the
     plan was shown, so it is where the result belongs — the status bar gets
     rebuilt by the next draw() and would swallow the line. */
  PCAPlot.prototype._reportExportResolution = function (kind, r) {
    var el = document.getElementById('exportDpiNote');
    var line = kind + ' ' + r.canvas.width + '×' + r.canvas.height + ' px at '
      + Math.round(r.dpi) + ' dpi / '
      + (Math.round(this._printWidthMm() * 10) / 10) + ' mm'
      + (r.requestedDpi && r.dpi < r.requestedDpi - 1
        ? ' (capped below the requested ' + r.requestedDpi + ')' : '');
    this._exportResult = line;
    if (el) el.textContent = line;
  };

  PCAPlot.prototype._drawCurrentLayoutOnCanvas = function (ctx, w, h) {
    ctx.fillStyle = 'white';
    ctx.fillRect(0, 0, w, h);
    this._drawPlotOnCanvas(ctx);
    var self = this;
    Array.from(document.querySelectorAll('.legendPanel')).forEach(function (p) {
      self._drawLegendPanelOnCanvas(ctx, p);
    });
  };

  PCAPlot.prototype._drawPlotOnCanvas = function (ctx) {
    var f = this._plotFrame();
    this._f = f;

    // Border
    ctx.strokeStyle = '#1b252e';
    ctx.lineWidth = 1;
    ctx.strokeRect(f.left, f.top, f.right - f.left, f.bottom - f.top);

    // Axis labels
    ctx.fillStyle = '#1b252e';
    ctx.font = '13px Arial, Helvetica, sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(this.p.xLabel, (f.left + f.right) / 2, f.bottom + 38);
    ctx.save();
    ctx.translate(f.left - 48, (f.top + f.bottom) / 2);
    ctx.rotate(-Math.PI / 2);
    ctx.fillText(this.p.yLabel, 0, 0);
    ctx.restore();

    var self = this;

    // Gridlines and ticks, matching the on-screen SVG
    var pos = this._tickPositions();
    ctx.strokeStyle = '#e8edf2';
    ctx.lineWidth = 0.6;
    ctx.beginPath();
    pos.xs.forEach(function (t) {
      var x = self._sx(t);
      if (x < f.left - 0.5 || x > f.right + 0.5) return;
      ctx.moveTo(x, f.top); ctx.lineTo(x, f.bottom);
    });
    pos.ys.forEach(function (t) {
      var y = self._sy(t);
      if (y < f.top - 0.5 || y > f.bottom + 0.5) return;
      ctx.moveTo(f.left, y); ctx.lineTo(f.right, y);
    });
    ctx.stroke();
    ctx.strokeStyle = '#1b252e';
    ctx.lineWidth = 1;
    ctx.fillStyle = '#3d4b57';
    ctx.font = '10px Arial, Helvetica, sans-serif';
    ctx.beginPath();
    pos.xs.forEach(function (t) {
      var x = self._sx(t);
      if (x < f.left - 0.5 || x > f.right + 0.5) return;
      ctx.moveTo(x, f.bottom); ctx.lineTo(x, f.bottom + 5);
      ctx.textAlign = 'center';
      ctx.textBaseline = 'top';
      ctx.fillText(self._fmtTick(t), x, f.bottom + 8);
    });
    pos.ys.forEach(function (t) {
      var y = self._sy(t);
      if (y < f.top - 0.5 || y > f.bottom + 0.5) return;
      ctx.moveTo(f.left - 5, y); ctx.lineTo(f.left, y);
      ctx.textAlign = 'right';
      ctx.textBaseline = 'middle';
      ctx.fillText(self._fmtTick(t), f.left - 8, y);
    });
    ctx.stroke();

    // Clip to the axes box, as the SVG layer does
    ctx.save();
    ctx.beginPath();
    ctx.rect(f.left, f.top, f.right - f.left, f.bottom - f.top);
    ctx.clip();

    // KDE heatmap overlay (canvas export), same anchor as the SVG layer
    if (this.state.showDensity && this._kdeCanvasImg && this._kdeCanvasImg.complete && this._kdeCanvasImg.naturalWidth > 0) {
      var gv = this._dataBounds();
      var kx0 = this._sx(gv.minX), kx1 = this._sx(gv.maxX);
      var ky0 = this._sy(gv.maxY), ky1 = this._sy(gv.minY);
      try {
        ctx.drawImage(this._kdeCanvasImg, kx0, ky0, kx1 - kx0, ky1 - ky0);
      } catch (e) {}
    }

    // 95% data ellipses, same place in the stack as the SVG layer
    this._drawClassEllipsesOnCanvas(ctx);

    // The isolated class, collected here and drawn last inside the clip — the
    // same order the screen uses (see draw's hlLayer).
    var hl = [];

    // Modern background as points (not text)
    if (this.state.modernBackground) {
      this.p.points.forEach(function (p) {
        if (!p.is_modern_background || p.is_target) return;
        if (!self._visible(p)) return;
        var x = self._sx(+p.PC1), y = self._sy(+p.PC2), r = self._pointRadius(p);
        var shape = self._shapeForPoint(p);
        var col = self._color(p);
        var isLine = shape === 'cross' || shape === 'x';
        if (self._highlighted(p)) {
          hl.push({ p: p, x: x, y: y, r: r, shape: shape,
            fill: col, stroke: isLine ? col : '#ffffff', lw: 0.5, filled: !isLine });
          return;
        }
        drawCanvasMarker(ctx, shape, x, y, r,
          col, isLine ? col : '#ffffff',
          self._dim(p) ? 0.12 : self._alpha(p), !isLine, 0.5);
      });
    }

    // Population centroid labels, in the same place and the same style the SVG
    // layer uses (they used to be screen-only, so an exported figure lost every
    // one of them).
    this._drawPopulationCentroidLabelsOnCanvas(ctx);

    // Non-target, non-modern
    this.p.points.forEach(function (p) {
      if (p.is_target) return;
      if (self.state.modernBackground && p.is_modern_background) return;
      if (!self._visible(p)) return;
      var x = self._sx(+p.PC1), y = self._sy(+p.PC2), r = self._pointRadius(p);
      var shape = p.symbol;
      var col = self._color(p);
      var isLine = shape === 'cross' || shape === 'x';
      if (self._highlighted(p)) {
        hl.push({ p: p, x: x, y: y, r: r, shape: shape,
          fill: col, stroke: isLine ? col : '#ffffff', lw: 0.7, filled: !isLine });
      } else {
        drawCanvasMarker(ctx, shape, x, y, r,
          col, isLine ? col : '#ffffff',
          self._dim(p) ? 0.12 : self._alpha(p), !isLine, 0.7);
        self._drawPointLabelCanvas(ctx, p, x, y, r);
      }
    });

    // Targets
    this.p.points.forEach(function (p) {
      if (!p.is_target) return;
      if (!self._visible(p)) return;
      var x = self._sx(+p.PC1), y = self._sy(+p.PC2), r = self._targetRadius();
      var shape = self._shapeForPoint(p);
      var tCol = self.p.config.target_color || '#FFD400';
      var tOut = self.p.config.target_outline_color || '#FF0000';
      var isLine = shape === 'cross' || shape === 'x';
      if (self._highlighted(p)) {
        hl.push({ p: p, x: x, y: y, r: r, shape: shape,
          fill: tCol,
          stroke: isLine ? tCol : tOut, lw: 0, filled: !isLine });
      } else {
        drawCanvasMarker(ctx, shape, x, y, r,
          tCol,
          isLine ? tCol : tOut, 1, !isLine);
        // state.showTargetLabels, not config.label_targets: the config value is
        // the *default* the checkbox was seeded from, and the canvas used to read
        // it while the screen read the switch — untick "Target labels" and the
        // exported PNG still came out labelled.
        if (self.state.showTargetLabels) {
          // Same white under-stroke the on-screen label uses, so the exported PNG
          // matches what the user is looking at.
          ctx.strokeStyle = '#ffffff';
          ctx.lineWidth = 3;
          ctx.lineJoin = 'round';
          ctx.font = 'bold 12px Arial, Helvetica, sans-serif';
          ctx.textAlign = 'left';
          ctx.strokeText(p.target_label || p.sample_id, x + 9, y - 9);
          ctx.fillStyle = '#111';
          ctx.fillText(p.target_label || p.sample_id, x + 9, y - 9);
        }
        self._drawPointLabelCanvas(ctx, p, x, y, r);
      }
    });

    // Selection circles: the same dashed ring the screen draws, sized off the
    // point.  A fixed r=10 solid circle sat inside a background point and far
    // off a small foreground one, so the export marked the wrong things.
    if (this.state.selected.size) {
      ctx.strokeStyle = '#0f1d2b';
      ctx.lineWidth = 1.6;
      ctx.setLineDash([3, 2]);
      var self2 = this;
      this.state.selected.forEach(function (idx) {
        var p = self2.p.points[idx];
        if (!self2._visible(p)) return;
        var rr = (p.is_target ? self2._targetRadius() : self2._pointRadius(p)) + 4.5;
        ctx.beginPath();
        ctx.arc(self2._sx(+p.PC1), self2._sy(+p.PC2), rr, 0, Math.PI * 2);
        ctx.stroke();
      });
      ctx.setLineDash([]);
    }

    // The isolated class above everything else in the clip: the base marker
    // with its usual hairline, then the dark ring at full opacity — the same
    // two-element marker the screen draws (see _marker).
    hl.forEach(function (h) {
      var a = self._alpha(h.p);
      if (h.shape === 'cross' || h.shape === 'x') {
        drawCanvasMarker(ctx, h.shape, h.x, h.y, h.r, h.fill, h.stroke, a, false, h.lw || undefined);
        ctx.save();
        ctx.strokeStyle = '#1b252e';
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.arc(h.x, h.y, h.r + 2, 0, Math.PI * 2);
        ctx.stroke();
        ctx.restore();
      } else {
        drawCanvasMarker(ctx, h.shape, h.x, h.y, h.r,
          h.fill, h.stroke, a, h.filled !== false, h.lw || undefined);
        // Transparent fill: drawCanvasMarker always fills a star, and the ring
        // must outline the shape, not paint over it.
        drawCanvasMarker(ctx, h.shape, h.x, h.y, h.r,
          'rgba(0,0,0,0)', '#1b252e', 1, true, 2);
      }
    });
    hl.forEach(function (h) {
      var p = h.p;
      if (!p.is_target && self.state.modernBackground && p.is_modern_background) return;
      if (p.is_target && self.state.showTargetLabels) {
        ctx.strokeStyle = '#ffffff';
        ctx.lineWidth = 3;
        ctx.lineJoin = 'round';
        ctx.font = 'bold 12px Arial, Helvetica, sans-serif';
        ctx.textAlign = 'left';
        ctx.strokeText(p.target_label || p.sample_id, h.x + 9, h.y - 9);
        ctx.fillStyle = '#111';
        ctx.fillText(p.target_label || p.sample_id, h.x + 9, h.y - 9);
      }
      self._drawPointLabelCanvas(ctx, p, h.x, h.y, h.r);
    });

    ctx.restore();   // undo the axes-box clip
  };

  PCAPlot.prototype._drawPointLabelCanvas = function (ctx, p, x, y, r) {
    var label = this._pointLabel(p);
    if (!label) return;
    ctx.save();
    ctx.globalAlpha = this._dim(p) ? 0.2 : 0.95;
    ctx.fillStyle = this._color(p);
    ctx.font = '10px Arial, Helvetica, sans-serif';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    ctx.fillText(label, x + r + 4, y + 4);
    ctx.restore();
  };

  PCAPlot.prototype._drawLegendPanelOnCanvas = function (ctx, panel) {
    var self = this;
    var at = panelPagePos(panel);
    var x = at.x, y = at.y;
    var s = (typeof this.state.legendScale === 'number' && isFinite(this.state.legendScale) && this.state.legendScale > 0)
      ? this.state.legendScale : 1;
    var lay = legendPanelLayoutItems(panel, this, s);
    var color = sanitizeColor(lay.color, '#999999');
    var target = lay.target;
    var isBg = lay.isBg;
    var tCol = sanitizeColor(this.p.config.target_color, '#FFD400');
    var tOut = sanitizeColor(this.p.config.target_outline_color, '#FF0000');
    var tShape = this.p.config.target_shape || 'star';

    ctx.save();
    ctx.translate(x, y);
    ctx.scale(s, s);

    if (isBg) {
      var mc = sanitizeColor(mutedColor(color), '#999999');
      var bgA = sanitizeAlpha(this.p.config.modern_background_alpha, 0.35);
      var bgR = Math.max(3, Math.min(lay.title.mw, lay.title.mh) / 2);
      ctx.globalAlpha = bgA;
      ctx.fillStyle = mc;
      ctx.beginPath();
      ctx.arc(lay.title.mcx, lay.title.mcy, bgR, 0, Math.PI * 2);
      ctx.fill();
      // Text keeps the same readability floor the on-screen legend uses.
      ctx.globalAlpha = Math.max(0.72, bgA);
      ctx.fillStyle = mc;
      ctx.font = 'bold ' + lay.title.fontSize + 'px Arial, Helvetica, sans-serif';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'alphabetic';
      ctx.fillText(lay.title.text, lay.title.tx, lay.title.ty);
    } else {
      if (lay.title.isSwatch) {
        var swR = Math.max(3, Math.min(lay.title.mw, lay.title.mh) / 2);
        ctx.fillStyle = color;
        ctx.beginPath();
        ctx.arc(lay.title.mcx, lay.title.mcy, swR, 0, Math.PI * 2);
        ctx.fill();
      } else {
        var markerColor = target ? tCol : color;
        var titleShape = target ? tShape : 'circle';
        var titleLine = titleShape === 'cross' || titleShape === 'x';
        var tR = Math.max(3, Math.min(lay.title.mw, lay.title.mh) * 0.42);
        drawCanvasMarker(ctx, titleShape,
          lay.title.mcx, lay.title.mcy, tR, markerColor,
          target ? (titleLine ? tCol : tOut) : color,
          1, !titleLine, titleLine ? 1.5 : 1.0);
      }
      ctx.fillStyle = '#1b252e';
      ctx.font = 'bold ' + lay.title.fontSize + 'px Arial, Helvetica, sans-serif';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'alphabetic';
      ctx.fillText(lay.title.text, lay.title.tx, lay.title.ty);
    }

    lay.items.forEach(function (item) {
      var rowCol = sanitizeColor(self._legendRowColor(item.pop.population, color), '#999999');
      var isLinePop = item.pop.symbol === 'cross' || item.pop.symbol === 'x';
      var mr = Math.max(2.5, Math.min(item.mw, item.mh) * 0.42);
      drawCanvasMarker(ctx, item.pop.symbol, item.mcx, item.mcy, mr,
        target ? tCol : rowCol,
        target ? (isLinePop ? tCol : tOut) : rowCol,
        1, !isLinePop, isLinePop ? 1.4 : 1.0);
      ctx.font = item.fontSize + 'px Arial, Helvetica, sans-serif';
      ctx.fillStyle = '#1b252e';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'alphabetic';
      ctx.fillText(item.pop.population, item.tx, item.ty);
    });

    lay.seps.forEach(function (sep) {
      ctx.font = sep.fontSize + 'px Arial, Helvetica, sans-serif';
      ctx.fillStyle = '#9aa7b4';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'alphabetic';
      ctx.fillText(sep.text, sep.x, sep.y);
    });

    ctx.restore();
  };

  PCAPlot.prototype._exportCurrentLayoutPdf = async function () {
    try {
      var r = await this._renderLayoutToCanvas();
      var jpeg = r.canvas.toDataURL('image/jpeg', 0.95);
      // The page is the print width, not US Letter, so the dpi named in the
      // control is the dpi the raster really is once someone opens the PDF.
      var pageW = this._printWidthMm() * 72 / 25.4;
      var pdf = makePdfFromJpegDataUrl(jpeg, r.canvas.width, r.canvas.height, pageW);
      downloadBlob(this.p.project + '_current_layout.pdf', pdf);
      this._reportExportResolution('PDF', r);
    } catch (e) {
      alert('PDF export failed: ' + e.message);
    }
  };

  /* ================================================================
     Bootstrap
     ================================================================ */

  window.__legendScale = 1;
  window.plot = new PCAPlot(PAYLOAD);

})();
