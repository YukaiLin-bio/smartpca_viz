/* smartpca_viz — modular interactive HTML enhancements.
 * Loaded inside the same script tag right after app.js (and optional extra view
 * script). Adds PC axis switching, scree plot, kNN & centroid distances,
 * freehand lasso, optional sample metadata filtering/coloring, convex hulls &
 * SD crosshairs, draggable labels with leader lines & config export,
 * collapsible sidebar & responsive drawer, live/batch search, group/pop counts
 * + bulk actions + custom colors, minimap & target inset, undo/redo, shortcut
 * help, publication export presets + separate legend/plot exports, AI prompt
 * builder + opt-in loopback endpoint check, EN/中文 UI toggle, high-density 2D
 * canvas point layer, and dark mode.
 *
 * Uses zero browser persistence APIs and zero external dependencies.
 */
(function () {
  'use strict';

  if (typeof window === 'undefined' || !window.plot || !document || !document.querySelector) return;

  var plot = window.plot;
  var P = plot.p || window.PAYLOAD || {};
  var svg = plot.svg || document.getElementById('plot');
  var aside = document.querySelector('aside');
  var section = document.querySelector('section');
  if (!svg || !aside || !section) return;

  var SVG_NS = 'http://www.w3.org/2000/svg';
  var hasOwn = Object.prototype.hasOwnProperty;
  var MAX_UNDO = 40;
  var DEFAULT_AXIS_PAIR = [0, 1];

  /* ── Safe helpers ─────────────────────────────────────────── */

  function escHtml(s) {
    return String(s === null || s === undefined ? '' : s).replace(/[&<>"']/g, function (c) {
      return c === '&' ? '&amp;' : c === '<' ? '&lt;' : c === '>' ? '&gt;' : c === '"' ? '&quot;' : '&#39;';
    });
  }

  function safeHex(c, fallback) {
    if (typeof c !== 'string') return fallback || '#999999';
    var v = c.trim();
    if (/^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/.test(v)) {
      if (v.length === 4) {
        return ('#' + v[1] + v[1] + v[2] + v[2] + v[3] + v[3]).toUpperCase();
      }
      return v.toUpperCase();
    }
    if (/^([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/.test(v)) {
      return safeHex('#' + v, fallback);
    }
    return fallback || '#999999';
  }

  function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
  }

  function isSecondaryView() {
    return !!(plot._suppressViewTravel && plot._suppressViewTravel());
  }

  function svgCreate(tag, attrs) {
    var el = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        el.setAttribute(k, String(attrs[k]));
      });
    }
    return el;
  }

  function toast(msg) {
    var el = document.getElementById('enhToast');
    if (!el) {
      el = document.createElement('div');
      el.id = 'enhToast';
      el.className = 'enh-toast';
      document.body.appendChild(el);
    }
    el.textContent = String(msg);
    el.classList.add('show');
    clearTimeout(toast._t);
    toast._t = setTimeout(function () { el.classList.remove('show'); }, 2200);
  }

  function copyText(text, label) {
    var done = function () { toast(label || (lang === 'zh' ? '已复制' : 'Copied')); };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, function () { fallbackCopy(text, done); });
    } else {
      fallbackCopy(text, done);
    }
  }

  function fallbackCopy(text, cb) {
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.left = '-9999px';
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand('copy'); } catch (e) { /* ignore */ }
    document.body.removeChild(ta);
    if (cb) cb();
  }

  function dlBlob(name, blob) {
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }

  /* ── State for enhancements ───────────────────────────────── */

  var points = Array.isArray(P.points) ? P.points : [];
  var origPC = points.map(function (p) { return [Number(p.PC1), Number(p.PC2)]; });
  var origGroupColor = Object.create(null);
  var origPopColor = Object.create(null);
  var origPointColors = points.map(function (p) {
    return [p.group_color, p.population_color];
  });
  Object.keys(P.groupColors || {}).forEach(function (k) { origGroupColor[k] = P.groupColors[k]; });
  Object.keys(P.populationColors || {}).forEach(function (k) { origPopColor[k] = P.populationColors[k]; });

  // Build axis catalog from extraPCs when supplied, else PC1/PC2 (plus PC3 if present on rows).
  var axisNames = ['PC1', 'PC2'];
  var axisMatrix = null;
  if (P.extraPCs && Array.isArray(P.extraPCs.names) && Array.isArray(P.extraPCs.rows) &&
      P.extraPCs.rows.length === points.length && P.extraPCs.names.length >= 2) {
    axisNames = P.extraPCs.names.slice();
    axisMatrix = P.extraPCs.rows;
  } else if (points.length && hasOwn.call(points[0], 'PC3') &&
             points.every(function (p) { return p.PC3 !== null && p.PC3 !== '' && isFinite(Number(p.PC3)); })) {
    axisNames = ['PC1', 'PC2', 'PC3'];
    axisMatrix = points.map(function (p) { return [Number(p.PC1), Number(p.PC2), Number(p.PC3)]; });
  } else {
    axisMatrix = origPC;
  }

  var eigvals = Array.isArray(P.eigvals) ? P.eigvals.filter(function (v) {
    return typeof v === 'number' && isFinite(v);
  }) : [];
  var eigvalTotal = (typeof P.eigvalTotal === 'number' && isFinite(P.eigvalTotal) && P.eigvalTotal > 0)
    ? P.eigvalTotal : null;

  var origXLabel = P.xLabel || 'PC1';
  var origYLabel = P.yLabel || 'PC2';

  var sampleMeta = (P.sampleMeta && Array.isArray(P.sampleMeta.columns) && P.sampleMeta.bySample)
    ? P.sampleMeta : null;
  var metaByCol = Object.create(null);
  if (sampleMeta) {
    sampleMeta.columns.forEach(function (c) { metaByCol[c.name] = c; });
  }

  var lang = (P.config && String(P.config.pdf_language).toLowerCase() === 'chinese') ? 'zh' : 'en';
  var enh = {
    xAxis: DEFAULT_AXIS_PAIR[0],
    yAxis: DEFAULT_AXIS_PAIR[1],
    envelopeMode: 'inherit',   // 'inherit' | 'none' | 'convex' | 'sd' | 'ellipse_sd'
    lassoMode: false,
    dragLabelsMode: false,
    labelOffsets: Object.create(null), // key -> { dx, dy } in data units
    customGroupColors: Object.create(null),
    customPopColors: Object.create(null),
    metaColorCol: '',
    metaNumFilters: Object.create(null), // col -> { lo, hi }
    metaCatFilters: Object.create(null), // col -> Set of allowed values (null=all)
    metaHidden: new Uint8Array(points.length), // 1 if filtered out by metadata
    showMinimap: false,
    showInset: false,
    canvasMode: 'auto', // 'auto' | 'canvas' | 'svg'
    theme: 'light',
    transparentExport: false,
    knnMode: '2d',      // '2d' | 'all'
    knnWeighted: false,
    knnK: 10,
    knnRefIdx: -1,
    allowLocalLoopback: false
  };

  var undoStack = [];
  var redoStack = [];
  var restoringHistory = false;

  /* ── i18n dictionary ──────────────────────────────────────── */

  var I18N = {
    en: {
      sidebarCollapse: 'Hide', sidebarExpand: 'Panel',
      themeDark: 'Dark', themeLight: 'Light',
      langToggle: '中文', helpBtn: '?', undo: 'Undo', redo: 'Redo',
      axesTitle: 'Axes & Scree Plot', xAxis: 'X axis', yAxis: 'Y axis', swap: 'Swap', scree: 'Scree plot',
      knnTitle: 'kNN & Centroid Distances', knnSample: 'Reference sample', knnSpace: 'Space', knnUnw: 'Unweighted', knnW: 'Eigen-weighted',
      knnCopyTsv: 'Copy TSV', knnCopyPops: 'Copy pop list', knnCopyGroups: 'Copy group list',
      knnNearestInd: 'Nearest individuals', knnNearestPop: 'Nearest population centroids', knnNearestGrp: 'Nearest group centroids',
      knnEmpty: 'Select a sample or target to compute nearest neighbours.',
      metaTitle: 'Sample Metadata', metaColor: 'Color overlay', metaClear: 'Reset filters', metaNone: '(none — use Group/Population)',
      metaEmpty: 'No --sample-meta attached to this run. Pass --sample-meta meta.tsv to enable date/coverage filtering and continuous colouring.',
      envelopeTitle: 'Envelopes & Overlays', envelopeMode: 'Overlay',
      envInherit: 'Default (95% button)', envNone: 'Off', envConvex: 'Convex hull', envSd: 'Centroid ±1 SD', envBoth: 'Ellipse + ±1 SD',
      lasso: 'Lasso', dragLabels: 'Drag labels', minimap: 'Minimap', targetInset: 'Target inset',
      canvasToggle: 'Render:', canvasAuto: 'Auto', canvasOn: 'Canvas', canvasOff: 'SVG',
      exportConfigJson: 'Export config JSON', exportConfigYaml: 'Export config YAML',
      exportPresets: 'Presets', presetN1: 'Nature 1-col', presetN2: 'Nature 2-col', presetPpt: 'PPT 16:9',
      transparentPng: 'Transparent PNG', exportPlotOnly: 'Plot only (SVG)', exportLegendOnly: 'Legend only (SVG)',
      promptWithKnn: 'Copy AI prompt (with kNN)',
      localLoopback: 'Allow local loopback (http://127.0.0.1 / localhost)',
      bulkAll: 'All', bulkNone: 'None', bulkInvert: 'Invert', bulkIsolated: 'Only isolated',
      batchHint: 'Tip: /regex/ or comma/newline-separated sample IDs',
      screeTitle: 'Scree Plot (Variance Explained)',
      screeNoEig: 'Eigenvalues are not included in this HTML. Re-run with --view-3d or --html-extra-pcs.',
      helpTitle: 'Keyboard Shortcuts',
      shortcuts: [
        ['[', 'Toggle sidebar'],
        ['+ / − / 0', 'Zoom in / out / reset view'],
        ['Space + drag', 'Pan view'],
        ['Esc', 'Clear isolation / close modal'],
        ['Ctrl/Cmd + Z', 'Undo'],
        ['Ctrl/Cmd + Shift + Z', 'Redo'],
        ['?', 'Show this help']
      ],
      headings: {
        'View': 'View', 'Layers': 'Layers', 'Encoding': 'Encoding', 'Legend': 'Legend',
        'Search sample_id': 'Search sample_id', 'Export': 'Export', 'Share this view': 'Share this view',
        'Analysis context': 'Analysis context', 'Ask an assistant': 'Ask an assistant',
        'Groups': 'Groups', 'Populations': 'Populations', 'Selected samples': 'Selected samples'
      }
    },
    zh: {
      sidebarCollapse: '收起', sidebarExpand: '面板',
      themeDark: '深色', themeLight: '浅色',
      langToggle: 'EN', helpBtn: '?', undo: '撤销', redo: '重做',
      axesTitle: '主成分轴切换与碎石图', xAxis: 'X 轴', yAxis: 'Y 轴', swap: '互换', scree: '碎石图',
      knnTitle: 'kNN 最近邻与质心距离', knnSample: '目标/参考样本', knnSpace: '距离空间', knnUnw: '等权', knnW: '特征值加权',
      knnCopyTsv: '复制 TSV', knnCopyPops: '复制群体列表', knnCopyGroups: '复制分组列表',
      knnNearestInd: '最近参考个体', knnNearestPop: '最近群体质心', knnNearestGrp: '最近分组质心',
      knnEmpty: '请先在图中点选样本，或在上方选择目标个体。',
      metaTitle: '样本元信息筛选与着色', metaColor: '连续/分类着色', metaClear: '重置筛选', metaNone: '（无 — 使用分组/群体）',
      metaEmpty: '本次未附带 --sample-meta。运行时传入 --sample-meta meta.tsv 即可启用年代滑块、覆盖度筛选与连续着色。',
      envelopeTitle: '包络层与辅助视图', envelopeMode: '叠加层',
      envInherit: '跟随 95% 按钮', envNone: '关闭', envConvex: '凸包 (Convex hull)', envSd: '质心 ±1 SD 十字', envBoth: '95% 椭圆 + ±1 SD',
      lasso: '套索', dragLabels: '拖标签', minimap: '小地图', targetInset: '目标放大框',
      canvasToggle: '渲染:', canvasAuto: '自动', canvasOn: 'Canvas', canvasOff: 'SVG',
      exportConfigJson: '导出配置 JSON', exportConfigYaml: '导出配置 YAML',
      exportPresets: '出版预设', presetN1: 'Nature 单栏', presetN2: 'Nature 双栏', presetPpt: 'PPT 16:9',
      transparentPng: '透明背景 PNG', exportPlotOnly: '仅主图 (SVG)', exportLegendOnly: '仅图例 (SVG)',
      promptWithKnn: '复制 AI 提示词（含 kNN）',
      localLoopback: '允许本地回环地址（http://127.0.0.1 / localhost）',
      bulkAll: '全选', bulkNone: '全不选', bulkInvert: '反选', bulkIsolated: '仅看高亮组',
      batchHint: '支持 /正则/ 或逗号、换行批量粘贴样本 ID',
      screeTitle: '碎石图（方差解释率）',
      screeNoEig: '当前 HTML 未携带特征值。请加 --view-3d 或 --html-extra-pcs 重新生成。',
      helpTitle: '键盘快捷键',
      shortcuts: [
        ['[', '折叠/展开侧栏'],
        ['+ / − / 0', '放大 / 缩小 / 全局视图'],
        ['Space + 拖拽', '平移视图'],
        ['Esc', '取消高亮或关闭弹窗'],
        ['Ctrl/Cmd + Z', '撤销'],
        ['Ctrl/Cmd + Shift + Z', '重做'],
        ['?', '显示快捷键帮助']
      ],
      headings: {
        'View': '视图', 'Layers': '图层', 'Encoding': '编码', 'Legend': '图例',
        'Search sample_id': '搜索样本 / 群体', 'Export': '导出', 'Share this view': '分享视图',
        'Analysis context': '分析摘要', 'Ask an assistant': 'AI 助手',
        'Groups': '分组 (Groups)', 'Populations': '群体 (Populations)', 'Selected samples': '已选样本'
      }
    }
  };

  function tr(key) {
    return (I18N[lang] && I18N[lang][key]) || I18N.en[key] || key;
  }

  /* Record original h2 headings so EN/中文 toggling is lossless. */
  var origHeadings = [];
  Array.prototype.forEach.call(aside.querySelectorAll(':scope > h2'), function (h) {
    origHeadings.push({ el: h, en: h.textContent.trim() });
  });

  var i18nBindings = []; // [{ el, key, attr? }]
  function bindText(el, key, attr) {
    i18nBindings.push({ el: el, key: key, attr: attr });
    applyBinding({ el: el, key: key, attr: attr });
  }
  function applyBinding(b) {
    var v = tr(b.key);
    if (b.attr) b.el.setAttribute(b.attr, v);
    else b.el.textContent = v;
  }

  /* ── Axis helpers & coordinate swapping ───────────────────── */

  function axisLabel(idx) {
    var name = axisNames[idx] || ('PC' + (idx + 1));
    if (eigvalTotal !== null && idx < eigvals.length && eigvals[idx] >= 0) {
      return name + ' (' + ((eigvals[idx] / eigvalTotal) * 100).toFixed(2) + '%)';
    }
    if (idx === 0 && origXLabel) return origXLabel;
    if (idx === 1 && origYLabel) return origYLabel;
    return name;
  }

  function finiteCoord(v) {
    if (v === null || v === undefined || v === '') return NaN;
    var n = Number(v);
    return isFinite(n) ? n : NaN;
  }

  function applyAxes(xi, yi, recordUndo) {
    if (xi === yi || xi < 0 || yi < 0 || xi >= axisNames.length || yi >= axisNames.length) return;
    if (recordUndo !== false) pushUndo();
    enh.xAxis = xi;
    enh.yAxis = yi;
    for (var i = 0; i < points.length; i++) {
      var row = axisMatrix[i];
      points[i].PC1 = finiteCoord(row[xi]);
      points[i].PC2 = finiteCoord(row[yi]);
    }
    P.xLabel = axisLabel(xi);
    P.yLabel = axisLabel(yi);
    plot._ellipsesCache = null;
    plot._ellipsesDim = null;
    plot._stopViewTravel();
    plot.state.view = null;
    if (selX) selX.value = String(xi);
    if (selY) selY.value = String(yi);
    if (plot.draw) plot.draw();
    renderKnn();
    renderMinimap();
  }

  /* ── Metadata filtering & continuous colorscale ───────────── */

  var VIRIDIS = [
    [68, 1, 84], [59, 82, 139], [33, 145, 140], [94, 201, 98], [253, 231, 37]
  ];
  var CAT_PALETTE = [
    '#1F6FB2', '#D9822B', '#2E8B57', '#CC5A7F', '#00A3C4', '#C0392B',
    '#7B5AA6', '#9A8C2E', '#44AA99', '#EF6C00', '#332288', '#882222'
  ];

  function lerpColor(stops, t) {
    var x = clamp(t, 0, 1) * (stops.length - 1);
    var i = Math.floor(x);
    var j = Math.min(stops.length - 1, i + 1);
    var f = x - i;
    var r = Math.round(stops[i][0] + (stops[j][0] - stops[i][0]) * f);
    var g = Math.round(stops[i][1] + (stops[j][1] - stops[i][1]) * f);
    var b = Math.round(stops[i][2] + (stops[j][2] - stops[i][2]) * f);
    return '#' + [r, g, b].map(function (n) { return n.toString(16).padStart(2, '0'); }).join('').toUpperCase();
  }

  function metaValue(p, col) {
    if (!sampleMeta || !hasOwn.call(sampleMeta.bySample, p.sample_id)) return null;
    var rec = sampleMeta.bySample[p.sample_id];
    return rec && hasOwn.call(rec, col) ? rec[col] : null;
  }

  function recomputeMetaFilter() {
    if (!sampleMeta) return;
    var cols = sampleMeta.columns;
    for (var i = 0; i < points.length; i++) {
      var p = points[i];
      var hidden = 0;
      for (var c = 0; c < cols.length; c++) {
        var col = cols[c];
        if (col.type === 'numeric' && hasOwn.call(enh.metaNumFilters, col.name)) {
          var rng = enh.metaNumFilters[col.name];
          var val = metaValue(p, col.name);
          if (val !== null && isFinite(val) && (val < rng.lo || val > rng.hi)) {
            hidden = 1;
            break;
          }
        } else if (col.type === 'categorical' && hasOwn.call(enh.metaCatFilters, col.name)) {
          var allowed = enh.metaCatFilters[col.name];
          if (allowed) {
            var cv = metaValue(p, col.name);
            var key = cv === null || cv === undefined ? '(missing)' : String(cv);
            if (!allowed.has(key)) { hidden = 1; break; }
          }
        }
      }
      enh.metaHidden[i] = hidden;
    }
  }

  /* Wrap _visible so metadata filters apply consistently to plot, hit-testing, and exports. */
  var origVisible = plot._visible.bind(plot);
  plot._visible = function (p) {
    if (sampleMeta && typeof p.idx === 'number' && enh.metaHidden[p.idx]) return false;
    return origVisible(p);
  };

  /* Wrap _color so custom colors and metadata continuous/categorical overlays work everywhere. */
  var metaCatColorMap = Object.create(null);
  var origColor = plot._color.bind(plot);
  plot._color = function (p) {
    if (enh.metaColorCol && metaByCol[enh.metaColorCol]) {
      var col = metaByCol[enh.metaColorCol];
      var val = metaValue(p, col.name);
      if (col.type === 'numeric') {
        if (val === null || !isFinite(val) || col.max === null || col.min === null) return '#B8C0CC';
        var span = col.max - col.min;
        return lerpColor(VIRIDIS, span > 0 ? (val - col.min) / span : 0.5);
      }
      if (val === null || val === undefined || val === '') return '#B8C0CC';
      var s = String(val);
      if (!metaCatColorMap[col.name]) metaCatColorMap[col.name] = Object.create(null);
      if (!hasOwn.call(metaCatColorMap[col.name], s)) {
        var idx = Object.keys(metaCatColorMap[col.name]).length;
        metaCatColorMap[col.name][s] = CAT_PALETTE[idx % CAT_PALETTE.length];
      }
      return metaCatColorMap[col.name][s];
    }
    if (plot.state.colorBy === 'population' && hasOwn.call(enh.customPopColors, p.population)) {
      return enh.customPopColors[p.population];
    }
    if (plot.state.colorBy !== 'population' && !p.is_target && hasOwn.call(enh.customGroupColors, p.group)) {
      return enh.customGroupColors[p.group];
    }
    return origColor(p);
  };

  /* Append sample metadata rows to hover tooltip safely via DOM APIs. */
  var origShowTooltip = plot._showTooltip.bind(plot);
  plot._showTooltip = function (p, cx, cy) {
    origShowTooltip(p, cx, cy);
    if (!sampleMeta || !p) return;
    var tip = document.getElementById('tooltip');
    if (!tip || !hasOwn.call(sampleMeta.bySample, p.sample_id)) return;
    var rec = sampleMeta.bySample[p.sample_id];
    var extras = [];
    sampleMeta.columns.forEach(function (col) {
      var v = rec[col.name];
      if (v !== null && v !== undefined && v !== '') {
        extras.push(col.name + ': ' + v);
      }
    });
    if (!extras.length) return;
    var div = document.createElement('div');
    div.className = 'enh-tip-meta';
    div.textContent = extras.join(' · ');
    tip.appendChild(div);
  };

  /* ── Custom color application helper ──────────────────────── */

  function applyCustomColor(kind, name, hex) {
    var col = safeHex(hex, '#666666');
    pushUndo();
    if (kind === 'group') {
      enh.customGroupColors[name] = col;
      if (P.groupColors) P.groupColors[name] = col;
      points.forEach(function (p) { if (p.group === name) p.group_color = col; });
    } else {
      enh.customPopColors[name] = col;
      if (P.populationColors) P.populationColors[name] = col;
      points.forEach(function (p) { if (p.population === name) p.population_color = col; });
    }
    if (plot._syncLegendColors) plot._syncLegendColors();
    if (plot._drawLegend) plot._drawLegend();
    if (plot.draw) plot.draw();
    enhanceLists();
  }

  /* ── Undo / Redo history ──────────────────────────────────── */

  function snapshotState() {
    return {
      hiddenGroups: Array.from(plot.state.hiddenGroups || []),
      hiddenPops: Array.from(plot.state.hiddenPops || []),
      highlightGroup: plot.state.highlightGroup,
      highlightPop: plot.state.highlightPop,
      highlightTarget: !!plot.state.highlightTarget,
      colorBy: plot.state.colorBy,
      modernBackground: !!plot.state.modernBackground,
      showEllipses: !!plot.state.showEllipses,
      view: plot.state.view ? {
        minX: plot.state.view.minX, maxX: plot.state.view.maxX,
        minY: plot.state.view.minY, maxY: plot.state.view.maxY
      } : null,
      xAxis: enh.xAxis,
      yAxis: enh.yAxis,
      envelopeMode: enh.envelopeMode,
      metaColorCol: enh.metaColorCol,
      customGroupColors: Object.assign(Object.create(null), enh.customGroupColors),
      customPopColors: Object.assign(Object.create(null), enh.customPopColors),
      labelOffsets: JSON.parse(JSON.stringify(enh.labelOffsets))
    };
  }

  function applySnapshot(s) {
    if (!s) return;
    restoringHistory = true;
    try {
      plot.state.hiddenGroups = new Set(s.hiddenGroups || []);
      plot.state.hiddenPops = new Set(s.hiddenPops || []);
      plot.state.highlightGroup = s.highlightGroup || null;
      plot.state.highlightPop = s.highlightPop || null;
      plot.state.highlightTarget = !!s.highlightTarget;
      plot.state.colorBy = s.colorBy || 'group';
      plot.state.modernBackground = !!s.modernBackground;
      plot.state.showEllipses = !!s.showEllipses;
      enh.envelopeMode = s.envelopeMode || 'inherit';
      enh.metaColorCol = s.metaColorCol || '';
      enh.customGroupColors = Object.assign(Object.create(null), s.customGroupColors || {});
      enh.customPopColors = Object.assign(Object.create(null), s.customPopColors || {});
      enh.labelOffsets = Object.assign(Object.create(null), s.labelOffsets || {});
      // Re-apply point & palette colors.
      for (var i = 0; i < points.length; i++) {
        points[i].group_color = hasOwn.call(enh.customGroupColors, points[i].group)
          ? enh.customGroupColors[points[i].group] : origPointColors[i][0];
        points[i].population_color = hasOwn.call(enh.customPopColors, points[i].population)
          ? enh.customPopColors[points[i].population] : origPointColors[i][1];
      }
      Object.keys(origGroupColor).forEach(function (k) {
        P.groupColors[k] = hasOwn.call(enh.customGroupColors, k) ? enh.customGroupColors[k] : origGroupColor[k];
      });
      Object.keys(origPopColor).forEach(function (k) {
        P.populationColors[k] = hasOwn.call(enh.customPopColors, k) ? enh.customPopColors[k] : origPopColor[k];
      });
      if (s.xAxis !== enh.xAxis || s.yAxis !== enh.yAxis) {
        applyAxes(s.xAxis, s.yAxis, false);
      }
      plot.state.view = s.view ? Object.assign({}, s.view) : null;
      if (envSelect) envSelect.value = enh.envelopeMode;
      if (metaColorSel) metaColorSel.value = enh.metaColorCol;
      if (plot._controls) plot._controls();
      if (plot._drawLegend) plot._drawLegend();
      if (plot.draw) plot.draw();
      enhanceLists();
      updateUndoBtns();
    } finally {
      restoringHistory = false;
    }
  }

  function pushUndo() {
    if (restoringHistory) return;
    undoStack.push(snapshotState());
    if (undoStack.length > MAX_UNDO) undoStack.shift();
    redoStack.length = 0;
    updateUndoBtns();
  }

  function doUndo() {
    if (!undoStack.length) return;
    redoStack.push(snapshotState());
    applySnapshot(undoStack.pop());
  }

  function doRedo() {
    if (!redoStack.length) return;
    undoStack.push(snapshotState());
    applySnapshot(redoStack.pop());
  }

  /* ── Convex hull & ±1 SD math ─────────────────────────────── */

  function convexHull(pts) {
    if (pts.length < 3) return pts.slice();
    var arr = pts.slice().sort(function (a, b) {
      return a[0] === b[0] ? a[1] - b[1] : a[0] - b[0];
    });
    function cross(o, a, b) {
      return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
    }
    var lower = [];
    for (var i = 0; i < arr.length; i++) {
      while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], arr[i]) <= 0) lower.pop();
      lower.push(arr[i]);
    }
    var upper = [];
    for (var j = arr.length - 1; j >= 0; j--) {
      while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], arr[j]) <= 0) upper.pop();
      upper.push(arr[j]);
    }
    lower.pop();
    upper.pop();
    return lower.concat(upper);
  }

  function groupStats(dim) {
    var buckets = Object.create(null);
    points.forEach(function (p) {
      if (!plot._visible(p) || p.is_target) return;
      if (!isFinite(p.PC1) || !isFinite(p.PC2)) return;
      var k = dim === 'population' ? p.population : p.group;
      if (!buckets[k]) buckets[k] = { name: k, color: plot._color(p), xs: [], ys: [], pts: [] };
      buckets[k].xs.push(p.PC1);
      buckets[k].ys.push(p.PC2);
      buckets[k].pts.push([p.PC1, p.PC2]);
    });
    var out = [];
    Object.keys(buckets).forEach(function (k) {
      var b = buckets[k];
      var n = b.xs.length;
      if (n < 2) return;
      var mx = b.xs.reduce(function (a, v) { return a + v; }, 0) / n;
      var my = b.ys.reduce(function (a, v) { return a + v; }, 0) / n;
      var vx = 0, vy = 0;
      for (var i = 0; i < n; i++) {
        vx += (b.xs[i] - mx) * (b.xs[i] - mx);
        vy += (b.ys[i] - my) * (b.ys[i] - my);
      }
      out.push({
        name: b.name,
        color: b.color,
        n: n,
        mx: mx,
        my: my,
        sx: Math.sqrt(vx / (n - 1)),
        sy: Math.sqrt(vy / (n - 1)),
        pts: b.pts
      });
    });
    return out;
  }

  /* ── kNN & Centroid distance calculation ──────────────────── */

  function computeKnn(sampleIdx) {
    if (sampleIdx < 0 || sampleIdx >= points.length) return null;
    var target = points[sampleIdx];
    var useAll = enh.knnMode === 'all' && axisNames.length > 2;
    var dims = [];
    var weights = [];
    if (useAll) {
      for (var d = 0; d < axisNames.length; d++) {
        dims.push(d);
        weights.push(enh.knnWeighted && d < eigvals.length && eigvals[d] > 0 ? eigvals[d] : 1);
      }
    } else {
      dims = [enh.xAxis, enh.yAxis];
      weights = [
        enh.knnWeighted && enh.xAxis < eigvals.length && eigvals[enh.xAxis] > 0 ? eigvals[enh.xAxis] : 1,
        enh.knnWeighted && enh.yAxis < eigvals.length && eigvals[enh.yAxis] > 0 ? eigvals[enh.yAxis] : 1
      ];
    }
    var tVec = dims.map(function (d) { return finiteCoord(axisMatrix[sampleIdx][d]); });
    if (tVec.some(function (v) { return !isFinite(v); })) return null;

    function dist(vec) {
      var s = 0;
      for (var i = 0; i < dims.length; i++) {
        var dv = vec[i] - tVec[i];
        if (!isFinite(dv)) return Infinity;
        s += weights[i] * dv * dv;
      }
      return Math.sqrt(s);
    }

    var inds = [];
    var popAcc = Object.create(null);
    var grpAcc = Object.create(null);
    for (var i = 0; i < points.length; i++) {
      if (i === sampleIdx) continue;
      var p = points[i];
      if (!plot._visible(p)) continue;
      var pv = dims.map(function (d) { return finiteCoord(axisMatrix[i][d]); });
      if (pv.some(function (v) { return !isFinite(v); })) continue;
      inds.push({ idx: i, id: p.sample_id, pop: p.population, grp: p.group, isTarget: !!p.is_target, d: dist(pv) });
      if (!p.is_target) {
        if (!popAcc[p.population]) popAcc[p.population] = { name: p.population, grp: p.group, n: 0, sum: dims.map(function () { return 0; }) };
        popAcc[p.population].n++;
        for (var j = 0; j < dims.length; j++) popAcc[p.population].sum[j] += pv[j];
        if (!grpAcc[p.group]) grpAcc[p.group] = { name: p.group, n: 0, sum: dims.map(function () { return 0; }) };
        grpAcc[p.group].n++;
        for (var k = 0; k < dims.length; k++) grpAcc[p.group].sum[k] += pv[k];
      }
    }
    inds.sort(function (a, b) { return a.d - b.d; });

    function finalize(acc) {
      return Object.keys(acc).map(function (key) {
        var rec = acc[key];
        var mean = rec.sum.map(function (v) { return v / rec.n; });
        return { name: rec.name, grp: rec.grp || rec.name, n: rec.n, d: dist(mean) };
      }).sort(function (a, b) { return a.d - b.d; });
    }

    var kMax = clamp(parseInt(enh.knnK, 10) || 10, 1, 50);
    return {
      target: target,
      dims: dims.map(function (d) { return axisNames[d]; }),
      weighted: enh.knnWeighted,
      inds: inds.slice(0, kMax),
      pops: finalize(popAcc).slice(0, kMax),
      grps: finalize(grpAcc).slice(0, kMax)
    };
  }

  /* ── Build floating topbar & collapsible sidebar cards ────── */

  var topbar = document.createElement('div');
  topbar.className = 'enh-topbar';

  var btnSidebar = document.createElement('button');
  btnSidebar.type = 'button';
  var btnTheme = document.createElement('button');
  btnTheme.type = 'button';
  var btnLang = document.createElement('button');
  btnLang.type = 'button';
  var btnUndo = document.createElement('button');
  btnUndo.type = 'button';
  var btnRedo = document.createElement('button');
  btnRedo.type = 'button';
  var btnHelp = document.createElement('button');
  btnHelp.type = 'button';
  topbar.appendChild(btnSidebar);
  topbar.appendChild(btnUndo);
  topbar.appendChild(btnRedo);
  topbar.appendChild(btnTheme);
  topbar.appendChild(btnLang);
  topbar.appendChild(btnHelp);
  section.appendChild(topbar);

  var drawerBackdrop = document.createElement('div');
  drawerBackdrop.className = 'enh-backdrop';
  document.body.appendChild(drawerBackdrop);

  function updateUndoBtns() {
    btnUndo.disabled = !undoStack.length;
    btnRedo.disabled = !redoStack.length;
  }

  function toggleSidebar(forceOpen) {
    var narrow = window.matchMedia && window.matchMedia('(max-width: 900px)').matches;
    if (narrow) {
      var open = forceOpen !== undefined ? forceOpen : !document.body.classList.contains('drawer-open');
      document.body.classList.toggle('drawer-open', open);
      btnSidebar.textContent = open ? tr('sidebarCollapse') : tr('sidebarExpand');
    } else {
      var collapsed = forceOpen !== undefined ? !forceOpen : !document.body.classList.contains('sidebar-collapsed');
      document.body.classList.toggle('sidebar-collapsed', collapsed);
      btnSidebar.textContent = collapsed ? tr('sidebarExpand') : tr('sidebarCollapse');
      setTimeout(function () {
        if (plot._relayoutLegend) plot._relayoutLegend();
        if (plot.draw) plot.draw();
        window.dispatchEvent(new Event('resize'));
      }, 60);
    }
  }

  btnSidebar.onclick = function () { toggleSidebar(); };
  drawerBackdrop.onclick = function () { toggleSidebar(false); };
  btnUndo.onclick = doUndo;
  btnRedo.onclick = doRedo;
  btnTheme.onclick = function () {
    enh.theme = enh.theme === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', enh.theme);
    btnTheme.textContent = enh.theme === 'dark' ? tr('themeLight') : tr('themeDark');
    renderCanvasLayer();
    renderMinimap();
  };
  btnLang.onclick = function () {
    lang = lang === 'zh' ? 'en' : 'zh';
    applyLanguage();
  };
  btnHelp.onclick = function () { openHelpModal(); };

  function makeCard(titleKey, openByDefault) {
    var det = document.createElement('details');
    det.className = 'enh-card';
    if (openByDefault) det.open = true;
    var sum = document.createElement('summary');
    bindText(sum, titleKey);
    det.appendChild(sum);
    var body = document.createElement('div');
    body.className = 'enh-card-body';
    det.appendChild(body);
    return { det: det, body: body };
  }

  /* Add Lasso button next to Zoom by drag */
  var toggleZoomBtn = document.getElementById('toggleZoom');
  var lassoBtn = null;
  if (toggleZoomBtn && (!P.config || P.config.enable_lasso !== false)) {
    lassoBtn = document.createElement('button');
    lassoBtn.type = 'button';
    lassoBtn.id = 'enhLasso';
    lassoBtn.className = 'toggle';
    bindText(lassoBtn, 'lasso');
    toggleZoomBtn.parentNode.appendChild(lassoBtn);
    lassoBtn.onclick = function () {
      enh.lassoMode = !enh.lassoMode;
      lassoBtn.classList.toggle('active', enh.lassoMode);
      if (enh.lassoMode && plot.state.zoomMode) {
        plot.state.zoomMode = false;
        toggleZoomBtn.classList.remove('active');
      }
      svg.style.cursor = enh.lassoMode ? 'crosshair' : '';
    };
    var origZoomClick = toggleZoomBtn.onclick;
    toggleZoomBtn.onclick = function (ev) {
      if (enh.lassoMode) {
        enh.lassoMode = false;
        lassoBtn.classList.remove('active');
      }
      if (origZoomClick) origZoomClick.call(this, ev);
    };
  }

  /* 1. Axes & Scree Plot card */
  var axesCard = makeCard('axesTitle', true);
  var rowX = document.createElement('div');
  rowX.className = 'enh-row';
  var lblX = document.createElement('label');
  bindText(lblX, 'xAxis');
  var selX = document.createElement('select');
  var lblY = document.createElement('label');
  bindText(lblY, 'yAxis');
  var selY = document.createElement('select');
  axisNames.forEach(function (name, idx) {
    var o1 = document.createElement('option'); o1.value = String(idx); o1.textContent = name; selX.appendChild(o1);
    var o2 = document.createElement('option'); o2.value = String(idx); o2.textContent = name; selY.appendChild(o2);
  });
  selX.value = '0';
  selY.value = '1';
  selX.onchange = function () {
    var xi = parseInt(selX.value, 10);
    if (xi === enh.yAxis) { selX.value = String(enh.xAxis); return; }
    applyAxes(xi, enh.yAxis, true);
  };
  selY.onchange = function () {
    var yi = parseInt(selY.value, 10);
    if (yi === enh.xAxis) { selY.value = String(enh.yAxis); return; }
    applyAxes(enh.xAxis, yi, true);
  };
  rowX.appendChild(lblX); rowX.appendChild(selX);
  rowX.appendChild(lblY); rowX.appendChild(selY);
  axesCard.body.appendChild(rowX);
  var axesBtns = document.createElement('div');
  axesBtns.className = 'enh-btns';
  var btnSwap = document.createElement('button'); btnSwap.type = 'button'; bindText(btnSwap, 'swap');
  btnSwap.onclick = function () { applyAxes(enh.yAxis, enh.xAxis, true); };
  var btnScree = document.createElement('button'); btnScree.type = 'button'; bindText(btnScree, 'scree');
  btnScree.onclick = openScreeModal;
  axesBtns.appendChild(btnSwap); axesBtns.appendChild(btnScree);
  axesCard.body.appendChild(axesBtns);

  /* 2. Envelopes & Overlays card */
  var envCard = makeCard('envelopeTitle', false);
  var envRow = document.createElement('div');
  envRow.className = 'enh-row';
  var envLbl = document.createElement('label'); bindText(envLbl, 'envelopeMode');
  var envSelect = document.createElement('select');
  [['inherit', 'envInherit'], ['none', 'envNone'], ['convex', 'envConvex'], ['sd', 'envSd'], ['ellipse_sd', 'envBoth']].forEach(function (pair) {
    var o = document.createElement('option'); o.value = pair[0]; bindText(o, pair[1]); envSelect.appendChild(o);
  });
  envSelect.onchange = function () {
    pushUndo();
    enh.envelopeMode = envSelect.value;
    if (enh.envelopeMode === 'ellipse_sd') {
      plot.state.showEllipses = true;
      var te = document.getElementById('toggleEllipses');
      if (te) te.classList.add('active');
    } else if (enh.envelopeMode === 'none') {
      plot.state.showEllipses = false;
      var te2 = document.getElementById('toggleEllipses');
      if (te2) te2.classList.remove('active');
    }
    if (plot.draw) plot.draw();
  };
  envRow.appendChild(envLbl); envRow.appendChild(envSelect);
  envCard.body.appendChild(envRow);

  var ovBtns = document.createElement('div'); ovBtns.className = 'enh-btns';
  var btnDragLbl = document.createElement('button'); btnDragLbl.type = 'button'; btnDragLbl.className = 'toggle'; bindText(btnDragLbl, 'dragLabels');
  btnDragLbl.onclick = function () {
    enh.dragLabelsMode = !enh.dragLabelsMode;
    btnDragLbl.classList.toggle('active', enh.dragLabelsMode);
    if (plot.draw) plot.draw();
  };
  var btnMinimap = document.createElement('button'); btnMinimap.type = 'button'; btnMinimap.className = 'toggle'; bindText(btnMinimap, 'minimap');
  btnMinimap.onclick = function () {
    enh.showMinimap = !enh.showMinimap;
    btnMinimap.classList.toggle('active', enh.showMinimap);
    renderMinimap();
  };
  var btnInset = document.createElement('button'); btnInset.type = 'button'; btnInset.className = 'toggle'; bindText(btnInset, 'targetInset');
  btnInset.onclick = function () {
    enh.showInset = !enh.showInset;
    btnInset.classList.toggle('active', enh.showInset);
    renderInset();
  };
  var btnCanvas = document.createElement('button'); btnCanvas.type = 'button';
  btnCanvas.onclick = function () {
    enh.canvasMode = enh.canvasMode === 'auto' ? 'canvas' : (enh.canvasMode === 'canvas' ? 'svg' : 'auto');
    updateCanvasBtn();
    if (plot.draw) plot.draw();
  };
  ovBtns.appendChild(btnDragLbl); ovBtns.appendChild(btnMinimap); ovBtns.appendChild(btnInset); ovBtns.appendChild(btnCanvas);
  envCard.body.appendChild(ovBtns);

  /* 3. Metadata card */
  var metaCard = makeCard('metaTitle', !!sampleMeta);
  var metaColorSel = null;
  var colorbarEl = document.createElement('div');
  colorbarEl.className = 'enh-colorbar-wrap';
  if (!sampleMeta) {
    var mp = document.createElement('p');
    mp.className = 'muted';
    bindText(mp, 'metaEmpty');
    metaCard.body.appendChild(mp);
  } else {
    var mRow = document.createElement('div'); mRow.className = 'enh-row';
    var mLbl = document.createElement('label'); bindText(mLbl, 'metaColor');
    metaColorSel = document.createElement('select');
    var noneOpt = document.createElement('option'); noneOpt.value = ''; bindText(noneOpt, 'metaNone');
    metaColorSel.appendChild(noneOpt);
    sampleMeta.columns.forEach(function (col) {
      var o = document.createElement('option');
      o.value = col.name;
      o.textContent = col.name + (col.type === 'numeric' ? ' (num)' : ' (cat)');
      metaColorSel.appendChild(o);
    });
    metaColorSel.onchange = function () {
      pushUndo();
      enh.metaColorCol = metaColorSel.value;
      renderColorbar();
      if (plot.draw) plot.draw();
    };
    mRow.appendChild(mLbl); mRow.appendChild(metaColorSel);
    metaCard.body.appendChild(mRow);
    metaCard.body.appendChild(colorbarEl);

    sampleMeta.columns.forEach(function (col) {
      if (col.type === 'numeric' && col.min !== null && col.max !== null && col.max > col.min) {
        var rWrap = document.createElement('div');
        rWrap.className = 'enh-range';
        var head = document.createElement('div');
        head.className = 'enh-range-head';
        var title = document.createElement('span'); title.textContent = col.name;
        var readout = document.createElement('span'); readout.textContent = col.min + ' .. ' + col.max;
        head.appendChild(title); head.appendChild(readout);
        var sliders = document.createElement('div'); sliders.className = 'enh-range-sliders';
        var sMin = document.createElement('input'); sMin.type = 'range';
        var sMax = document.createElement('input'); sMax.type = 'range';
        var step = (col.max - col.min) / 200;
        [sMin, sMax].forEach(function (sl) {
          sl.min = String(col.min); sl.max = String(col.max); sl.step = String(step);
        });
        sMin.value = String(col.min); sMax.value = String(col.max);
        function updateRange() {
          var a = Number(sMin.value), b = Number(sMax.value);
          if (a > b) { var t = a; a = b; b = t; }
          enh.metaNumFilters[col.name] = { lo: a, hi: b };
          readout.textContent = a.toFixed(1) + ' .. ' + b.toFixed(1);
          recomputeMetaFilter();
          if (plot.draw) plot.draw();
          renderMinimap();
        }
        sMin.oninput = updateRange; sMax.oninput = updateRange;
        sliders.appendChild(sMin); sliders.appendChild(sMax);
        rWrap.appendChild(head); rWrap.appendChild(sliders);
        rWrap._col = col; rWrap._sMin = sMin; rWrap._sMax = sMax; rWrap._readout = readout;
        metaCard.body.appendChild(rWrap);
      } else if (col.type === 'categorical' && Array.isArray(col.values) && col.values.length <= 24) {
        var cWrap = document.createElement('div'); cWrap.className = 'enh-cat-filter';
        var cHead = document.createElement('div'); cHead.className = 'enh-range-head'; cHead.textContent = col.name;
        cWrap.appendChild(cHead);
        var allowed = new Set(col.values.concat(['(missing)']));
        enh.metaCatFilters[col.name] = null;
        var chips = document.createElement('div'); chips.className = 'enh-chips';
        col.values.forEach(function (v) {
          var lab = document.createElement('label'); lab.className = 'enh-chip';
          var cb = document.createElement('input'); cb.type = 'checkbox'; cb.checked = true;
          cb.onchange = function () {
            if (cb.checked) allowed.add(v); else allowed.delete(v);
            enh.metaCatFilters[col.name] = allowed.size >= col.values.length + 1 ? null : new Set(allowed);
            recomputeMetaFilter();
            if (plot.draw) plot.draw();
          };
          lab.appendChild(cb); lab.appendChild(document.createTextNode(' ' + v));
          chips.appendChild(lab);
        });
        cWrap.appendChild(chips);
        metaCard.body.appendChild(cWrap);
      }
    });

    var mReset = document.createElement('button'); mReset.type = 'button'; bindText(mReset, 'metaClear');
    mReset.onclick = function () {
      enh.metaNumFilters = Object.create(null);
      enh.metaCatFilters = Object.create(null);
      enh.metaHidden.fill(0);
      Array.prototype.forEach.call(metaCard.body.querySelectorAll('.enh-range'), function (w) {
        w._sMin.value = String(w._col.min); w._sMax.value = String(w._col.max);
        w._readout.textContent = w._col.min + ' .. ' + w._col.max;
      });
      Array.prototype.forEach.call(metaCard.body.querySelectorAll('.enh-cat-filter input'), function (cb) {
        cb.checked = true;
      });
      if (plot.draw) plot.draw();
      renderMinimap();
    };
    metaCard.body.appendChild(mReset);
  }

  function renderColorbar() {
    colorbarEl.innerHTML = '';
    if (!enh.metaColorCol || !metaByCol[enh.metaColorCol]) return;
    var col = metaByCol[enh.metaColorCol];
    if (col.type === 'numeric' && col.min !== null && col.max !== null) {
      var bar = document.createElement('div'); bar.className = 'enh-colorbar';
      var labels = document.createElement('div'); labels.className = 'enh-colorbar-labels';
      var l1 = document.createElement('span'); l1.textContent = String(col.min);
      var l2 = document.createElement('span'); l2.textContent = col.name;
      var l3 = document.createElement('span'); l3.textContent = String(col.max);
      labels.appendChild(l1); labels.appendChild(l2); labels.appendChild(l3);
      colorbarEl.appendChild(bar); colorbarEl.appendChild(labels);
    }
  }

  /* 4. kNN & Centroid Distances card */
  var knnCard = makeCard('knnTitle', false);
  var knnTop = document.createElement('div'); knnTop.className = 'enh-row';
  var knnPick = document.createElement('select');
  knnPick.setAttribute('aria-label', 'kNN reference sample');
  var knnSpaceSel = document.createElement('select');
  var o2d = document.createElement('option'); o2d.value = '2d'; o2d.textContent = '2D';
  var oAll = document.createElement('option'); oAll.value = 'all'; oAll.textContent = 'All PCs (' + axisNames.length + ')';
  knnSpaceSel.appendChild(o2d); knnSpaceSel.appendChild(oAll);
  knnSpaceSel.onchange = function () { enh.knnMode = knnSpaceSel.value; renderKnn(); };
  var knnWeightBtn = document.createElement('button'); knnWeightBtn.type = 'button'; knnWeightBtn.className = 'toggle';
  bindText(knnWeightBtn, 'knnUnw');
  knnWeightBtn.onclick = function () {
    enh.knnWeighted = !enh.knnWeighted;
    knnWeightBtn.classList.toggle('active', enh.knnWeighted);
    knnWeightBtn.textContent = enh.knnWeighted ? tr('knnW') : tr('knnUnw');
    renderKnn();
  };
  knnTop.appendChild(knnPick); knnTop.appendChild(knnSpaceSel); knnTop.appendChild(knnWeightBtn);
  knnCard.body.appendChild(knnTop);

  var knnTargets = points.filter(function (p) { return p.is_target; });
  var knnDefaultOpt = document.createElement('option');
  knnDefaultOpt.value = '-1';
  knnDefaultOpt.textContent = '(use selected)';
  knnPick.appendChild(knnDefaultOpt);
  knnTargets.forEach(function (p) {
    var o = document.createElement('option');
    o.value = String(p.idx);
    o.textContent = p.target_label || p.sample_id;
    knnPick.appendChild(o);
  });
  knnPick.onchange = function () {
    enh.knnRefIdx = parseInt(knnPick.value, 10);
    renderKnn();
  };

  var knnActions = document.createElement('div'); knnActions.className = 'enh-btns';
  var btnCopyKnnTsv = document.createElement('button'); btnCopyKnnTsv.type = 'button'; bindText(btnCopyKnnTsv, 'knnCopyTsv');
  var btnCopyKnnPops = document.createElement('button'); btnCopyKnnPops.type = 'button'; bindText(btnCopyKnnPops, 'knnCopyPops');
  var btnCopyKnnGrps = document.createElement('button'); btnCopyKnnGrps.type = 'button'; bindText(btnCopyKnnGrps, 'knnCopyGroups');
  knnActions.appendChild(btnCopyKnnTsv); knnActions.appendChild(btnCopyKnnPops); knnActions.appendChild(btnCopyKnnGrps);
  knnCard.body.appendChild(knnActions);
  var knnOut = document.createElement('div'); knnOut.className = 'enh-knn-out';
  knnCard.body.appendChild(knnOut);

  var lastKnn = null;
  function activeKnnIdx() {
    if (enh.knnRefIdx >= 0) return enh.knnRefIdx;
    if (plot.state.selected && plot.state.selected.size > 0) {
      return plot.state.selected.values().next().value;
    }
    if (knnTargets.length) return knnTargets[0].idx;
    return -1;
  }

  function formatKnnTsv(res) {
    var lines = ['# target=' + res.target.sample_id + ' dims=' + res.dims.join(',') + ' weighted=' + res.weighted];
    lines.push('kind\tname\tgroup\tn\tdistance');
    res.inds.forEach(function (r) { lines.push(['ind', r.id, r.grp, 1, r.d.toFixed(6)].join('\t')); });
    res.pops.forEach(function (r) { lines.push(['pop', r.name, r.grp, r.n, r.d.toFixed(6)].join('\t')); });
    res.grps.forEach(function (r) { lines.push(['group', r.name, r.name, r.n, r.d.toFixed(6)].join('\t')); });
    return lines.join('\n');
  }

  btnCopyKnnTsv.onclick = function () { if (lastKnn) copyText(formatKnnTsv(lastKnn)); };
  btnCopyKnnPops.onclick = function () {
    if (lastKnn) copyText(lastKnn.pops.map(function (r) { return r.name; }).join('\n'));
  };
  btnCopyKnnGrps.onclick = function () {
    if (lastKnn) copyText(lastKnn.grps.map(function (r) { return r.name; }).join('\n'));
  };

  function makeKnnTable(titleKey, rows, cols) {
    var wrap = document.createElement('div');
    var h = document.createElement('div'); h.className = 'enh-subhead'; h.textContent = tr(titleKey);
    wrap.appendChild(h);
    var tbl = document.createElement('table'); tbl.className = 'enh-table';
    rows.forEach(function (r) {
      var trEl = document.createElement('tr');
      cols.forEach(function (c) {
        var td = document.createElement('td');
        td.textContent = c(r);
        trEl.appendChild(td);
      });
      tbl.appendChild(trEl);
    });
    wrap.appendChild(tbl);
    return wrap;
  }

  function renderKnn() {
    knnOut.innerHTML = '';
    var idx = activeKnnIdx();
    if (idx < 0) {
      var p = document.createElement('div'); p.className = 'muted'; p.textContent = tr('knnEmpty');
      knnOut.appendChild(p);
      lastKnn = null;
      return;
    }
    var res = computeKnn(idx);
    lastKnn = res;
    if (!res) {
      var p2 = document.createElement('div'); p2.className = 'muted'; p2.textContent = tr('knnEmpty');
      knnOut.appendChild(p2);
      return;
    }
    var hdr = document.createElement('div'); hdr.className = 'enh-knn-hdr';
    hdr.textContent = (res.target.target_label || res.target.sample_id) + ' · ' + res.dims.join('/');
    knnOut.appendChild(hdr);
    knnOut.appendChild(makeKnnTable('knnNearestPop', res.pops.slice(0, 8), [
      function (r) { return r.name; },
      function (r) { return 'n=' + r.n; },
      function (r) { return r.d.toFixed(4); }
    ]));
    knnOut.appendChild(makeKnnTable('knnNearestInd', res.inds.slice(0, 6), [
      function (r) { return r.id; },
      function (r) { return r.pop; },
      function (r) { return r.d.toFixed(4); }
    ]));
  }

  /* Insert new collapsible cards cleanly right after Layers/View/Encoding */
  var firstRefHeading = origHeadings.filter(function (h) { return h.en === 'Legend'; })[0];
  if (firstRefHeading) {
    aside.insertBefore(axesCard.det, firstRefHeading.el);
    aside.insertBefore(envCard.det, firstRefHeading.el);
    aside.insertBefore(metaCard.det, firstRefHeading.el);
    aside.insertBefore(knnCard.det, firstRefHeading.el);
  } else {
    aside.appendChild(axesCard.det);
    aside.appendChild(envCard.det);
    aside.appendChild(metaCard.det);
    aside.appendChild(knnCard.det);
  }

  /* ── Export presets, separate exports, config export ──────── */

  var exportPdfBtn = document.getElementById('exportPdf');
  if (exportPdfBtn && exportPdfBtn.parentNode) {
    var expWrap = document.createElement('div');
    expWrap.className = 'enh-export-extra';
    var presetRow = document.createElement('div'); presetRow.className = 'enh-btns';
    function addPreset(labelKey, mm, dpi) {
      var b = document.createElement('button'); b.type = 'button'; bindText(b, labelKey);
      b.onclick = function () {
        P.printWidthMm = mm;
        var dpiSel = document.getElementById('exportDpi');
        if (dpiSel) { dpiSel.value = String(dpi); dpiSel.dispatchEvent(new Event('change')); }
        if (plot._updateExportNote) plot._updateExportNote();
        toast(tr(labelKey) + ' · ' + mm + ' mm @ ' + dpi + ' dpi');
      };
      presetRow.appendChild(b);
    }
    addPreset('presetN1', 89, 600);
    addPreset('presetN2', 180, 600);
    addPreset('presetPpt', 338.7, 150);
    expWrap.appendChild(presetRow);

    var transLbl = document.createElement('label'); transLbl.className = 'enh-chip';
    var transCb = document.createElement('input'); transCb.type = 'checkbox';
    transCb.onchange = function () { enh.transparentExport = transCb.checked; };
    transLbl.appendChild(transCb);
    var transTxt = document.createElement('span'); bindText(transTxt, 'transparentPng');
    transLbl.appendChild(transTxt);
    expWrap.appendChild(transLbl);

    var sepRow = document.createElement('div'); sepRow.className = 'enh-btns';
    var btnPlotOnly = document.createElement('button'); btnPlotOnly.type = 'button'; bindText(btnPlotOnly, 'exportPlotOnly');
    btnPlotOnly.onclick = exportPlotOnlySvg;
    var btnLegOnly = document.createElement('button'); btnLegOnly.type = 'button'; bindText(btnLegOnly, 'exportLegendOnly');
    btnLegOnly.onclick = exportLegendOnlySvg;
    var btnCfgJson = document.createElement('button'); btnCfgJson.type = 'button'; bindText(btnCfgJson, 'exportConfigJson');
    btnCfgJson.onclick = function () {
      dlBlob((P.project || 'smartpca') + '_view_overrides.json', new Blob([JSON.stringify(buildConfigOverride(), null, 2)], { type: 'application/json' }));
    };
    var btnCfgYaml = document.createElement('button'); btnCfgYaml.type = 'button'; bindText(btnCfgYaml, 'exportConfigYaml');
    btnCfgYaml.onclick = function () {
      dlBlob((P.project || 'smartpca') + '_view_overrides.yaml', new Blob([toSimpleYaml(buildConfigOverride())], { type: 'text/yaml' }));
    };
    sepRow.appendChild(btnPlotOnly); sepRow.appendChild(btnLegOnly);
    sepRow.appendChild(btnCfgJson); sepRow.appendChild(btnCfgYaml);
    expWrap.appendChild(sepRow);
    exportPdfBtn.parentNode.parentNode.insertBefore(expWrap, exportPdfBtn.parentNode.nextSibling);
  }

  function exportPlotOnlySvg() {
    var f = plot._plotFrame();
    var body = plot._exportPlotContent ? plot._exportPlotContent() : svg.innerHTML;
    var bg = enh.transparentExport ? '' : '<rect x="0" y="0" width="' + f.w + '" height="' + f.h + '" fill="#ffffff"/>';
    var out = '<svg xmlns="http://www.w3.org/2000/svg" width="' + f.w + '" height="' + f.h + '" viewBox="0 0 ' + f.w + ' ' + f.h + '">' + bg + body + '</svg>';
    dlBlob((P.project || 'smartpca') + '_plot_only.svg', new Blob([out], { type: 'image/svg+xml' }));
  }

  function exportLegendOnlySvg() {
    var layer = document.getElementById('legend');
    if (!layer) return;
    var panels = Array.from(layer.querySelectorAll('.legendPanel'));
    if (!panels.length) { toast(lang === 'zh' ? '当前无图例' : 'No legend panels'); return; }
    var x = 10, y = 10, maxW = 0, parts = [];
    panels.forEach(function (panel) {
      var w = panel.offsetWidth || 160;
      var h = panel.offsetHeight || 60;
      var title = (panel.querySelector('.legend-group-label') || {}).textContent || panel.dataset.group || '';
      parts.push('<g transform="translate(' + x + ',' + y + ')">');
      parts.push('<rect x="0" y="0" width="' + w + '" height="' + h + '" rx="4" fill="#ffffff" stroke="#d0d7de"/>');
      parts.push('<text x="8" y="16" font-family="sans-serif" font-size="11" font-weight="700" fill="#111">' + escHtml(title) + '</text>');
      var py = 32;
      Array.prototype.forEach.call(panel.querySelectorAll('.pop'), function (popEl) {
        var sw = popEl.querySelector('.swatch');
        var bg = (sw && sw.style && sw.style.background) ? sw.style.background : '#666';
        parts.push('<rect x="8" y="' + (py - 8) + '" width="8" height="8" fill="' + escHtml(bg) + '"/>');
        parts.push('<text x="20" y="' + py + '" font-family="sans-serif" font-size="10" fill="#222">' + escHtml(popEl.textContent.trim()) + '</text>');
        py += 14;
      });
      parts.push('</g>');
      maxW = Math.max(maxW, w + 20);
      y += Math.max(h, py) + 10;
    });
    var out = '<svg xmlns="http://www.w3.org/2000/svg" width="' + maxW + '" height="' + y + '" viewBox="0 0 ' + maxW + ' ' + y + '">' + parts.join('') + '</svg>';
    dlBlob((P.project || 'smartpca') + '_legend_only.svg', new Blob([out], { type: 'image/svg+xml' }));
  }

  /* Support transparent background checkbox when clicking standard PNG export. */
  var exportPngBtn = document.getElementById('exportPng');
  if (exportPngBtn) {
    var origExportPng = exportPngBtn.onclick;
    exportPngBtn.onclick = function (ev) {
      if (!enh.transparentExport) {
        if (origExportPng) origExportPng.call(this, ev);
        return;
      }
      var r = plot._renderLayoutToCanvas ? plot._renderLayoutToCanvas() : null;
      if (!r || !r.canvas) return;
      var ctx = r.canvas.getContext('2d');
      var img = ctx.getImageData(0, 0, r.canvas.width, r.canvas.height);
      var d = img.data;
      for (var i = 0; i < d.length; i += 4) {
        if (d[i] >= 252 && d[i + 1] >= 252 && d[i + 2] >= 252) d[i + 3] = 0;
      }
      ctx.putImageData(img, 0, 0);
      r.canvas.toBlob(function (blob) {
        if (blob) dlBlob((P.project || 'smartpca') + '_transparent.png', blob);
      }, 'image/png');
    };
  }

  function buildConfigOverride() {
    var out = {
      color_by: plot.state.colorBy,
      modern_background: !!plot.state.modernBackground,
      group_envelope: enh.envelopeMode === 'convex' ? 'convex' : (plot.state.showEllipses || enh.envelopeMode === 'ellipse_sd' ? 'ellipse95' : 'none'),
      axes: [axisNames[enh.xAxis], axisNames[enh.yAxis]],
      hidden_groups: Array.from(plot.state.hiddenGroups || []),
      hidden_populations: Array.from(plot.state.hiddenPops || []),
      custom_group_colors: enh.customGroupColors,
      custom_population_colors: enh.customPopColors,
      label_offsets: enh.labelOffsets
    };
    return out;
  }

  function toSimpleYaml(obj, indent) {
    indent = indent || '';
    var lines = [];
    Object.keys(obj).forEach(function (k) {
      var v = obj[k];
      if (Array.isArray(v)) {
        if (!v.length) lines.push(indent + k + ': []');
        else {
          lines.push(indent + k + ':');
          v.forEach(function (item) { lines.push(indent + '  - ' + JSON.stringify(item)); });
        }
      } else if (v && typeof v === 'object') {
        var keys = Object.keys(v);
        if (!keys.length) lines.push(indent + k + ': {}');
        else {
          lines.push(indent + k + ':');
          lines.push(toSimpleYaml(v, indent + '  '));
        }
      } else {
        lines.push(indent + k + ': ' + JSON.stringify(v));
      }
    });
    return lines.join('\n') + '\n';
  }

  /* ── AI Prompt template + opt-in local loopback guard ─────── */

  var copyCtxBtn = document.getElementById('copyContext');
  if (copyCtxBtn && copyCtxBtn.parentNode) {
    var btnPrompt = document.createElement('button');
    btnPrompt.type = 'button';
    bindText(btnPrompt, 'promptWithKnn');
    btnPrompt.onclick = function () {
      var base = plot._analysisContext ? plot._analysisContext() : '';
      var idx = activeKnnIdx();
      var knn = idx >= 0 ? computeKnn(idx) : null;
      var parts = [
        'Please analyze the PCA population structure below and propose concrete follow-up tests (e.g., f4 / qpAdm / ADMIXTURE).',
        '',
        base
      ];
      if (knn) {
        parts.push('');
        parts.push('--- Nearest neighbours (kNN) ---');
        parts.push(formatKnnTsv(knn));
      }
      if (eigvals.length) {
        parts.push('');
        parts.push('--- Leading eigenvalues ---');
        parts.push(eigvals.slice(0, 10).map(function (v, i) { return 'PC' + (i + 1) + '=' + v.toFixed(4); }).join(', '));
      }
      copyText(parts.join('\n'), lang === 'zh' ? '已复制 AI 提示词' : 'AI prompt copied');
    };
    copyCtxBtn.parentNode.appendChild(btnPrompt);
  }

  var aiDetails = document.querySelector('details.aiAdvanced');
  if (aiDetails && plot._aiCheckedUrl) {
    var lbLab = document.createElement('label');
    lbLab.className = 'enh-chip';
    var lbCb = document.createElement('input');
    lbCb.type = 'checkbox';
    lbCb.id = 'enhAllowLoopback';
    lbCb.onchange = function () { enh.allowLocalLoopback = lbCb.checked; };
    var lbTxt = document.createElement('span'); bindText(lbTxt, 'localLoopback');
    lbLab.appendChild(lbCb); lbLab.appendChild(lbTxt);
    aiDetails.appendChild(lbLab);

    var origAiCheckedUrl = plot._aiCheckedUrl.bind(plot);
    plot._aiCheckedUrl = function () {
      var ok = origAiCheckedUrl();
      if (ok) return ok;
      if (!enh.allowLocalLoopback) return null;
      var field = document.getElementById('aiUrl');
      if (!field) return null;
      try {
        var u = new URL(field.value.trim());
        if ((u.protocol === 'http:' || u.protocol === 'https:') &&
            !u.username && !u.password &&
            (u.hostname === '127.0.0.1' || u.hostname === 'localhost')) {
          return u.href;
        }
      } catch (e) { /* invalid url */ }
      return null;
    };
  }

  /* ── Search autocomplete + regex + batch paste ────────────── */

  var searchBox = document.getElementById('searchBox');
  var searchBtn = document.getElementById('searchBtn');
  var searchMsg = document.getElementById('searchMsg');
  var suggestBox = null;
  if (searchBox && searchBox.parentNode) {
    searchBox.parentNode.style.position = 'relative';
    suggestBox = document.createElement('div');
    suggestBox.className = 'enh-suggest';
    suggestBox.style.display = 'none';
    searchBox.parentNode.appendChild(suggestBox);

    function showSuggestions(q) {
      var term = (q || '').trim().toLowerCase();
      if (!term || term.length < 1 || /[,\n\r]/.test(q) || term.charAt(0) === '/') {
        suggestBox.style.display = 'none';
        return;
      }
      var hits = [];
      var seen = Object.create(null);
      function push(kind, val) {
        var k = kind + ':' + val;
        if (seen[k] || hits.length >= 10) return;
        seen[k] = 1;
        hits.push({ kind: kind, val: val });
      }
      (P.groups || []).forEach(function (g) { if (g.toLowerCase().indexOf(term) >= 0) push('group', g); });
      (P.populations || []).forEach(function (p) { if (p.toLowerCase().indexOf(term) >= 0) push('pop', p); });
      for (var i = 0; i < points.length && hits.length < 10; i++) {
        var sid = points[i].sample_id || '';
        if (sid.toLowerCase().indexOf(term) >= 0) push('id', sid);
      }
      suggestBox.innerHTML = '';
      if (!hits.length) { suggestBox.style.display = 'none'; return; }
      hits.forEach(function (h) {
        var item = document.createElement('button');
        item.type = 'button';
        item.className = 'enh-suggest-item';
        var b = document.createElement('span'); b.className = 'enh-badge'; b.textContent = h.kind;
        var t = document.createElement('span'); t.textContent = h.val;
        item.appendChild(b); item.appendChild(t);
        item.onmousedown = function (ev) {
          ev.preventDefault();
          searchBox.value = h.val;
          suggestBox.style.display = 'none';
          if (searchBtn) searchBtn.click();
        };
        suggestBox.appendChild(item);
      });
      suggestBox.style.display = 'block';
    }

    searchBox.addEventListener('input', function () { showSuggestions(searchBox.value); });
    searchBox.addEventListener('blur', function () { setTimeout(function () { suggestBox.style.display = 'none'; }, 120); });
    var hint = document.createElement('div');
    hint.className = 'muted enh-hint';
    bindText(hint, 'batchHint');
    searchBox.parentNode.parentNode.insertBefore(hint, searchBox.parentNode.nextSibling);

    if (searchBtn) {
      var origSearch = searchBtn.onclick;
      searchBtn.onclick = function (ev) {
        var raw = (searchBox.value || '').trim();
        suggestBox.style.display = 'none';
        // Regex search: /pattern/i
        var reMatch = /^\/(.+)\/([gimsuy]*)$/.exec(raw);
        if (reMatch) {
          try {
            var re = new RegExp(reMatch[1], reMatch[2].replace('g', '') || 'i');
            var hits = points.filter(function (p) { return re.test(p.sample_id) || re.test(p.population) || re.test(p.group); });
            plot.state.selected = new Set(hits.map(function (p) { return p.idx; }));
            if (hits.length) plot._focus(hits);
            if (plot._updateSelected) plot._updateSelected();
            if (plot.draw) plot.draw();
            if (searchMsg) searchMsg.textContent = hits.length + ' match(es) for ' + raw;
          } catch (err) {
            if (searchMsg) searchMsg.textContent = 'Invalid regex: ' + err.message;
          }
          return;
        }
        // Batch paste: comma, whitespace, semicolon or newline separated IDs
        var tokens = raw.split(/[,;\n\r\t]+/).map(function (s) { return s.trim(); }).filter(Boolean);
        if (tokens.length > 1) {
          var want = Object.create(null);
          tokens.forEach(function (t) { want[t.toLowerCase()] = t; });
          var matched = [], found = Object.create(null);
          points.forEach(function (p) {
            var k = (p.sample_id || '').toLowerCase();
            if (hasOwn.call(want, k)) { matched.push(p); found[k] = 1; }
          });
          var missed = tokens.filter(function (t) { return !found[t.toLowerCase()]; });
          plot.state.selected = new Set(matched.map(function (p) { return p.idx; }));
          if (matched.length) plot._focus(matched);
          if (plot._updateSelected) plot._updateSelected();
          if (plot.draw) plot.draw();
          if (searchMsg) {
            searchMsg.textContent = matched.length + '/' + tokens.length + ' matched' +
              (missed.length ? ' (missing: ' + missed.slice(0, 5).join(', ') + (missed.length > 5 ? '…' : '') + ')' : '');
          }
          return;
        }
        if (origSearch) origSearch.call(this, ev);
      };
    }
  }

  /* ── Groups / Populations bulk actions, counts & color pickers ─ */

  var groupsBox = document.getElementById('groups');
  var popsBox = document.getElementById('populations');

  function makeBulkBar(kind, targetEl) {
    if (!targetEl || !targetEl.parentNode) return;
    var bar = document.createElement('div'); bar.className = 'enh-btns enh-bulk';
    var items = kind === 'group' ? (P.groups || []) : (P.populations || []);
    function setRef() { return kind === 'group' ? plot.state.hiddenGroups : plot.state.hiddenPops; }
    function addBtn(key, fn) {
      var b = document.createElement('button'); b.type = 'button'; bindText(b, key);
      b.onclick = function () { pushUndo(); fn(); if (plot._controls) plot._controls(); if (plot.draw) plot.draw(); enhanceLists(); };
      bar.appendChild(b);
    }
    addBtn('bulkAll', function () { setRef().clear(); });
    addBtn('bulkNone', function () { items.forEach(function (n) { setRef().add(n); }); });
    addBtn('bulkInvert', function () {
      var s = setRef();
      items.forEach(function (n) { if (s.has(n)) s.delete(n); else s.add(n); });
    });
    addBtn('bulkIsolated', function () {
      var iso = kind === 'group' ? plot.state.highlightGroup : plot.state.highlightPop;
      if (!iso) return;
      var s = setRef(); s.clear();
      items.forEach(function (n) { if (n !== iso) s.add(n); });
    });
    targetEl.parentNode.insertBefore(bar, targetEl);
  }
  makeBulkBar('group', groupsBox);
  makeBulkBar('population', popsBox);

  var groupCounts = Object.create(null);
  var popCounts = Object.create(null);
  points.forEach(function (p) {
    groupCounts[p.group] = (groupCounts[p.group] || 0) + 1;
    popCounts[p.population] = (popCounts[p.population] || 0) + 1;
  });

  function enhanceLists() {
    [
      { box: groupsBox, kind: 'group', counts: groupCounts, colors: P.groupColors || {} },
      { box: popsBox, kind: 'population', counts: popCounts, colors: P.populationColors || {} }
    ].forEach(function (cfg) {
      if (!cfg.box) return;
      Array.prototype.forEach.call(cfg.box.querySelectorAll('.item'), function (row) {
        if (row.dataset.enhRow) return;
        var sw = row.querySelector('.swatch');
        var nameEl = row.querySelector('span:last-child');
        if (!sw || !nameEl) return;
        var name = nameEl.textContent.trim();
        if (!name || !hasOwn.call(cfg.counts, name)) return;
        row.dataset.enhRow = '1';
        var cnt = document.createElement('span');
        cnt.className = 'enh-count';
        cnt.textContent = ' (' + cfg.counts[name] + ')';
        nameEl.appendChild(cnt);
        var picker = document.createElement('input');
        picker.type = 'color';
        picker.className = 'enh-swatch-input';
        picker.title = lang === 'zh' ? '点击修改颜色' : 'Click to customize color';
        picker.value = safeHex(cfg.colors[name], '#666666');
        picker.oninput = function (ev) {
          ev.stopPropagation();
          applyCustomColor(cfg.kind, name, picker.value);
        };
        picker.onclick = function (ev) { ev.stopPropagation(); };
        sw.parentNode.insertBefore(picker, sw);
        sw.style.display = 'none';
      });
    });
  }

  var origControls = plot._controls.bind(plot);
  plot._controls = function () {
    origControls();
    enhanceLists();
  };

  /* ── High-density 2D Canvas point cloud layer ─────────────── */

  var canvasClip = document.createElement('div');
  canvasClip.style.position = 'absolute';
  canvasClip.style.overflow = 'hidden';
  canvasClip.style.pointerEvents = 'none';
  canvasClip.style.zIndex = '0';
  canvasClip.style.display = 'none';
  var canvasLayer = document.createElement('canvas');
  canvasLayer.className = 'enh-canvas-layer';
  canvasClip.appendChild(canvasLayer);
  section.insertBefore(canvasClip, svg);

  function useCanvasLayer() {
    if (isSecondaryView()) return false;
    if (enh.canvasMode === 'canvas') return true;
    if (enh.canvasMode === 'svg') return false;
    var thr = (P.config && typeof P.config.html_use_webgl_threshold === 'number')
      ? P.config.html_use_webgl_threshold : 2000;
    return points.length > thr;
  }

  var canvasWasActive = false;
  var lastCanvasBtnKey = '';
  function updateCanvasBtn() {
    var modeTxt = enh.canvasMode === 'auto' ? tr('canvasAuto') : (enh.canvasMode === 'canvas' ? tr('canvasOn') : tr('canvasOff'));
    var active = useCanvasLayer();
    var key = lang + ':' + enh.canvasMode + ':' + (active ? '1' : '0');
    if (key === lastCanvasBtnKey) return;
    lastCanvasBtnKey = key;
    btnCanvas.textContent = tr('canvasToggle') + ' ' + modeTxt;
    btnCanvas.classList.toggle('active', active);
  }

  function renderCanvasLayer() {
    var active = useCanvasLayer();
    canvasClip.style.display = active ? 'block' : 'none';
    canvasLayer.style.display = active ? 'block' : 'none';
    if (!active) {
      if (canvasWasActive) {
        canvasWasActive = false;
        svg.classList.remove('enh-canvas-active');
        Array.prototype.forEach.call(svg.querySelectorAll('[data-enh-canvas-hidden]'), function (el) {
          el.style.opacity = '';
          el.removeAttribute('data-enh-canvas-hidden');
        });
      }
      return;
    }
    canvasWasActive = true;
    svg.classList.add('enh-canvas-active');
    Array.prototype.forEach.call(svg.querySelectorAll('[data-idx]'), function (el) {
      var idx = parseInt(el.getAttribute('data-idx'), 10);
      if (!isNaN(idx) && points[idx] && !points[idx].is_target) {
        el.style.opacity = '0';
        el.setAttribute('data-enh-canvas-hidden', '1');
      }
    });
    Array.prototype.forEach.call(svg.querySelectorAll('path[pointer-events="none"]'), function (el) {
      if (!el.closest('#enhOverlayLayer') && el.closest('[clip-path]')) {
        el.style.opacity = '0';
        el.setAttribute('data-enh-canvas-hidden', '1');
      }
    });
    var f = plot._plotFrame();
    var sr = svg.getBoundingClientRect();
    var sxr = f.w ? sr.width / f.w : 1;
    var syr = f.h ? sr.height / f.h : 1;
    canvasClip.style.left = (f.left * sxr) + 'px';
    canvasClip.style.top = (f.top * syr) + 'px';
    canvasClip.style.width = Math.max(0, (f.right - f.left) * sxr) + 'px';
    canvasClip.style.height = Math.max(0, (f.bottom - f.top) * syr) + 'px';
    canvasLayer.style.inset = 'auto';
    canvasLayer.style.left = (-f.left * sxr) + 'px';
    canvasLayer.style.top = (-f.top * syr) + 'px';
    canvasLayer.style.width = sr.width + 'px';
    canvasLayer.style.height = sr.height + 'px';
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    var w = Math.max(1, Math.round(f.w));
    var h = Math.max(1, Math.round(f.h));
    if (canvasLayer.width !== Math.round(w * dpr) || canvasLayer.height !== Math.round(h * dpr)) {
      canvasLayer.width = Math.round(w * dpr);
      canvasLayer.height = Math.round(h * dpr);
    }
    var ctx = canvasLayer.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    ctx.save();
    ctx.beginPath();
    ctx.rect(f.left, f.top, Math.max(0, f.right - f.left), Math.max(0, f.bottom - f.top));
    ctx.clip();
    for (var i = 0; i < points.length; i++) {
      var p = points[i];
      if (!plot._visible(p)) continue;
      if (p.is_target) continue; // keep target symbols crisp on SVG
      var x = plot._sx(p.PC1), y = plot._sy(p.PC2);
      if (!isFinite(x) || !isFinite(y)) continue;
      var r = plot._pointRadius(p);
      var col = plot._color(p);
      var a = plot._dim(p) ? 0.12 : plot._alpha(p);
      ctx.globalAlpha = a;
      ctx.fillStyle = col;
      ctx.beginPath();
      ctx.arc(x, y, Math.max(1.2, r), 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.restore();
  }

  /* ── Custom SVG overlay: Convex hull, ±1 SD, Lasso, Leader lines ─ */

  function ensureEnhLayer() {
    var g = svg.querySelector('#enhOverlayLayer');
    if (!g) {
      g = svgCreate('g', { id: 'enhOverlayLayer' });
      svg.appendChild(g);
    }
    return g;
  }

  var lastEnvelopeHadNodes = false;
  function renderEnvelopesOverlay() {
    if (isSecondaryView()) {
      if (lastEnvelopeHadNodes) {
        var lg0 = svg.querySelector('#enhOverlayLayer');
        if (lg0) while (lg0.firstChild) lg0.removeChild(lg0.firstChild);
        lastEnvelopeHadNodes = false;
      }
      return;
    }
    var mode = enh.envelopeMode;
    if (mode !== 'convex' && mode !== 'sd' && mode !== 'ellipse_sd') {
      if (lastEnvelopeHadNodes) {
        var lg1 = svg.querySelector('#enhOverlayLayer');
        if (lg1) while (lg1.firstChild) lg1.removeChild(lg1.firstChild);
        lastEnvelopeHadNodes = false;
      }
      return;
    }
    var layer = ensureEnhLayer();
    while (layer.firstChild) layer.removeChild(layer.firstChild);
    lastEnvelopeHadNodes = true;
    var f = plot._plotFrame();
    var clip = svgCreate('g', { 'clip-path': 'url(#pcaDataClip)' });
    var dim = plot.state.colorBy === 'population' ? 'population' : 'group';
    var stats = groupStats(dim);
    stats.forEach(function (st) {
      var col = safeHex(st.color, '#666666');
      if (mode === 'convex' && st.pts.length >= 3) {
        var hull = convexHull(st.pts);
        if (hull.length >= 3) {
          var ptsAttr = hull.map(function (pt) {
            return plot._sx(pt[0]).toFixed(1) + ',' + plot._sy(pt[1]).toFixed(1);
          }).join(' ');
          clip.appendChild(svgCreate('polygon', {
            points: ptsAttr, fill: col, 'fill-opacity': '0.09',
            stroke: col, 'stroke-width': '1.2', 'stroke-opacity': '0.75',
            'pointer-events': 'none'
          }));
        }
      }
      if (mode === 'sd' || mode === 'ellipse_sd') {
        var cx = plot._sx(st.mx), cy = plot._sy(st.my);
        var x1 = plot._sx(st.mx - st.sx), x2 = plot._sx(st.mx + st.sx);
        var y1 = plot._sy(st.my - st.sy), y2 = plot._sy(st.my + st.sy);
        if ([cx, cy, x1, x2, y1, y2].every(isFinite)) {
          clip.appendChild(svgCreate('line', { x1: x1, y1: cy, x2: x2, y2: cy, stroke: col, 'stroke-width': '1.4', 'pointer-events': 'none' }));
          clip.appendChild(svgCreate('line', { x1: cx, y1: y1, x2: cx, y2: y2, stroke: col, 'stroke-width': '1.4', 'pointer-events': 'none' }));
          clip.appendChild(svgCreate('circle', { cx: cx, cy: cy, r: '3', fill: col, stroke: '#ffffff', 'stroke-width': '0.8', 'pointer-events': 'none' }));
        }
      }
    });
    if (f && f.right > f.left) layer.appendChild(clip);
  }

  /* ── Draggable individual labels + leader lines ───────────── */

  function applyLabelOffsetsAndDrag() {
    if (!enh.dragLabelsMode) {
      var hasOffsets = false;
      for (var ok in enh.labelOffsets) {
        if (hasOwn.call(enh.labelOffsets, ok)) { hasOffsets = true; break; }
      }
      if (!hasOffsets) return;
    }
    var layer = ensureEnhLayer();
    var texts = svg.querySelectorAll('text');
    var anchorMap = Object.create(null);
    points.forEach(function (p) {
      var lbl = (p.target_label || p.sample_id);
      if (p.is_target) {
        anchorMap[lbl] = p;
        anchorMap[p.sample_id] = p;
      }
    });
    Array.prototype.forEach.call(texts, function (t) {
      var txt = (t.textContent || '').trim();
      var anchor = anchorMap[txt];
      if (!anchor) return;
      var key = anchor.sample_id;
      var off = hasOwn.call(enh.labelOffsets, key) ? enh.labelOffsets[key] : null;
      var bx = parseFloat(t.getAttribute('x'));
      var by = parseFloat(t.getAttribute('y'));
      if (!isFinite(bx) || !isFinite(by)) return;
      var ax = plot._sx(anchor.PC1);
      var ay = plot._sy(anchor.PC2);
      if (off && isFinite(off.dx) && isFinite(off.dy)) {
        var nx = plot._sx(anchor.PC1 + off.dx);
        var ny = plot._sy(anchor.PC2 + off.dy);
        t.setAttribute('x', String(nx));
        t.setAttribute('y', String(ny));
        layer.appendChild(svgCreate('line', {
          x1: ax, y1: ay, x2: nx, y2: ny,
          'class': 'enh-leader', 'pointer-events': 'none'
        }));
      }
      if (enh.dragLabelsMode) {
        t.style.cursor = 'grab';
        t.style.pointerEvents = 'auto';
        t.onpointerdown = function (ev) {
          ev.stopPropagation(); ev.preventDefault();
          var startPos = plot._pointerPos(ev);
          var sx0 = parseFloat(t.getAttribute('x')) || bx;
          var sy0 = parseFloat(t.getAttribute('y')) || by;
          pushUndo();
          var move = function (mv) {
            var cur = plot._pointerPos(mv);
            var tx = sx0 + (cur.x - startPos.x);
            var ty = sy0 + (cur.y - startPos.y);
            t.setAttribute('x', String(tx));
            t.setAttribute('y', String(ty));
            enh.labelOffsets[key] = {
              dx: plot._invSx(tx) - anchor.PC1,
              dy: plot._invSy(ty) - anchor.PC2
            };
          };
          var up = function () {
            window.removeEventListener('pointermove', move);
            window.removeEventListener('pointerup', up);
            if (plot.draw) plot.draw();
          };
          window.addEventListener('pointermove', move);
          window.addEventListener('pointerup', up);
        };
      } else {
        t.onpointerdown = null;
        t.style.cursor = '';
      }
    });
  }

  /* ── Freehand Lasso pointer interaction ───────────────────── */

  function pointInPoly(px, py, poly) {
    var inside = false;
    for (var i = 0, j = poly.length - 1; i < poly.length; j = i++) {
      var xi = poly[i][0], yi = poly[i][1];
      var xj = poly[j][0], yj = poly[j][1];
      var intersect = ((yi > py) !== (yj > py)) && (px < (xj - xi) * (py - yi) / ((yj - yi) || 1e-12) + xi);
      if (intersect) inside = !inside;
    }
    return inside;
  }

  var lassoState = null;
  svg.addEventListener('pointerdown', function (ev) {
    if (!enh.lassoMode || isSecondaryView() || ev.button !== 0 || lassoState) return;
    ev.stopPropagation();
    ev.preventDefault();
    var p0 = plot._pointerPos(ev);
    var pathEl = svgCreate('polygon', { 'class': 'enh-lasso', points: p0.x + ',' + p0.y });
    ensureEnhLayer().appendChild(pathEl);
    lassoState = { id: ev.pointerId, pts: [[p0.x, p0.y]], el: pathEl, additive: ev.shiftKey };
    try { svg.setPointerCapture(ev.pointerId); } catch (e) { /* ignore */ }
  }, true);

  svg.addEventListener('pointermove', function (ev) {
    if (!lassoState || ev.pointerId !== lassoState.id) return;
    ev.stopPropagation();
    var p = plot._pointerPos(ev);
    var last = lassoState.pts[lassoState.pts.length - 1];
    if ((p.x - last[0]) * (p.x - last[0]) + (p.y - last[1]) * (p.y - last[1]) >= 9) {
      lassoState.pts.push([p.x, p.y]);
      lassoState.el.setAttribute('points', lassoState.pts.map(function (pt) { return pt[0].toFixed(1) + ',' + pt[1].toFixed(1); }).join(' '));
    }
  }, true);

  function finishLasso(ev) {
    if (!lassoState || ev.pointerId !== lassoState.id) return;
    ev.stopPropagation();
    var st = lassoState; lassoState = null;
    if (st.el.parentNode) st.el.parentNode.removeChild(st.el);
    if (st.pts.length >= 3) {
      var f = plot._plotFrame();
      var next = st.additive ? new Set(plot.state.selected) : new Set();
      var added = 0;
      for (var i = 0; i < points.length; i++) {
        var pt = points[i];
        if (!plot._visible(pt)) continue;
        var sx = plot._sx(pt.PC1), sy = plot._sy(pt.PC2);
        if (sx < f.left || sx > f.right || sy < f.top || sy > f.bottom) continue;
        if (pointInPoly(sx, sy, st.pts)) { next.add(pt.idx); added++; }
      }
      plot.state.selected = next;
      if (plot._updateSelected) plot._updateSelected();
      if (plot.draw) plot.draw();
      renderKnn();
      toast((lang === 'zh' ? '套索选中 ' : 'Lasso selected ') + added);
    }
  }
  svg.addEventListener('pointerup', finishLasso, true);
  svg.addEventListener('pointercancel', finishLasso, true);

  /* ── Interactive Minimap & Target Inset ───────────────────── */

  var minimapEl = document.createElement('div');
  minimapEl.className = 'enh-minimap';
  minimapEl.style.display = 'none';
  var miniCanvas = document.createElement('canvas');
  miniCanvas.width = 160; miniCanvas.height = 112;
  var miniBox = document.createElement('div'); miniBox.className = 'enh-minimap-box';
  minimapEl.appendChild(miniCanvas); minimapEl.appendChild(miniBox);
  section.appendChild(minimapEl);

  function renderMinimap() {
    var show = enh.showMinimap && !isSecondaryView();
    minimapEl.style.display = show ? 'block' : 'none';
    if (!show) return;
    var g = plot._dataBounds ? plot._dataBounds() : { minX: -1, maxX: 1, minY: -1, maxY: 1 };
    var w = miniCanvas.width, h = miniCanvas.height;
    var ctx = miniCanvas.getContext('2d');
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = enh.theme === 'dark' ? '#1b212c' : '#f8fafc';
    ctx.fillRect(0, 0, w, h);
    var sx = (g.maxX - g.minX) || 1, sy = (g.maxY - g.minY) || 1;
    function mx(x) { return 6 + ((x - g.minX) / sx) * (w - 12); }
    function my(y) { return h - 6 - ((y - g.minY) / sy) * (h - 12); }
    for (var i = 0; i < points.length; i++) {
      var p = points[i];
      if (!plot._visible(p)) continue;
      ctx.fillStyle = p.is_target ? '#D81B60' : plot._color(p);
      ctx.fillRect(mx(p.PC1) - 1, my(p.PC2) - 1, p.is_target ? 3 : 2, p.is_target ? 3 : 2);
    }
    var v = plot.state.view || g;
    var x1 = clamp(mx(v.minX), 0, w), x2 = clamp(mx(v.maxX), 0, w);
    var y1 = clamp(my(v.maxY), 0, h), y2 = clamp(my(v.minY), 0, h);
    miniBox.style.left = Math.min(x1, x2) + 'px';
    miniBox.style.top = Math.min(y1, y2) + 'px';
    miniBox.style.width = Math.max(4, Math.abs(x2 - x1)) + 'px';
    miniBox.style.height = Math.max(4, Math.abs(y2 - y1)) + 'px';
  }

  minimapEl.addEventListener('pointerdown', function (ev) {
    var rect = minimapEl.getBoundingClientRect();
    var g = plot._dataBounds();
    var sx = (g.maxX - g.minX) || 1, sy = (g.maxY - g.minY) || 1;
    var v = plot.state.view || g;
    var vw = v.maxX - v.minX, vh = v.maxY - v.minY;
    function panTo(clientX, clientY) {
      var fx = clamp((clientX - rect.left - 6) / (rect.width - 12), 0, 1);
      var fy = clamp(1 - (clientY - rect.top - 6) / (rect.height - 12), 0, 1);
      var cx = g.minX + fx * sx, cy = g.minY + fy * sy;
      plot.state.view = { minX: cx - vw / 2, maxX: cx + vw / 2, minY: cy - vh / 2, maxY: cy + vh / 2 };
      if (plot.draw) plot.draw();
      renderMinimap();
    }
    panTo(ev.clientX, ev.clientY);
    var move = function (mv) { panTo(mv.clientX, mv.clientY); };
    var up = function () { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', up); };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up);
  });

  var insetEl = document.createElement('div');
  insetEl.className = 'enh-inset';
  insetEl.style.display = 'none';
  var insetCanvas = document.createElement('canvas');
  insetCanvas.width = 210; insetCanvas.height = 170;
  var insetTitle = document.createElement('div'); insetTitle.className = 'enh-inset-title';
  insetTitle.textContent = 'Target inset';
  insetEl.appendChild(insetTitle); insetEl.appendChild(insetCanvas);
  section.appendChild(insetEl);

  function renderInset() {
    var tpts = points.filter(function (p) { return p.is_target && plot._visible(p); });
    var show = enh.showInset && !isSecondaryView() && tpts.length > 0;
    insetEl.style.display = show ? 'block' : 'none';
    if (!show) return;
    var minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    tpts.forEach(function (p) {
      if (p.PC1 < minX) minX = p.PC1; if (p.PC1 > maxX) maxX = p.PC1;
      if (p.PC2 < minY) minY = p.PC2; if (p.PC2 > maxY) maxY = p.PC2;
    });
    var px = Math.max((maxX - minX) * 0.25, 1e-4);
    var py = Math.max((maxY - minY) * 0.25, 1e-4);
    minX -= px; maxX += px; minY -= py; maxY += py;
    var w = insetCanvas.width, h = insetCanvas.height;
    var ctx = insetCanvas.getContext('2d');
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = enh.theme === 'dark' ? '#141922' : '#ffffff';
    ctx.fillRect(0, 0, w, h);
    function ix(x) { return 10 + ((x - minX) / (maxX - minX)) * (w - 20); }
    function iy(y) { return h - 10 - ((y - minY) / (maxY - minY)) * (h - 20); }
    points.forEach(function (p) {
      if (!plot._visible(p) || p.PC1 < minX || p.PC1 > maxX || p.PC2 < minY || p.PC2 > maxY) return;
      ctx.fillStyle = p.is_target ? '#D81B60' : plot._color(p);
      ctx.globalAlpha = p.is_target ? 1 : 0.65;
      ctx.beginPath();
      ctx.arc(ix(p.PC1), iy(p.PC2), p.is_target ? 4.2 : 2.5, 0, Math.PI * 2);
      ctx.fill();
    });
    ctx.globalAlpha = 1;
    ctx.fillStyle = enh.theme === 'dark' ? '#e5e7eb' : '#111827';
    ctx.font = '9px sans-serif';
    tpts.slice(0, 25).forEach(function (p) {
      ctx.fillText(p.target_label || p.sample_id, ix(p.PC1) + 5, iy(p.PC2) + 3);
    });
  }

  /* ── Scree Plot & Keyboard Shortcuts modals ───────────────── */

  function openModal(title, contentEl) {
    closeModals();
    var bd = document.createElement('div');
    bd.className = 'enh-modal-backdrop';
    bd.id = 'enhModal';
    var box = document.createElement('div'); box.className = 'enh-modal';
    var hdr = document.createElement('div'); hdr.className = 'enh-modal-hdr';
    var h = document.createElement('h3'); h.textContent = title;
    var x = document.createElement('button'); x.type = 'button'; x.textContent = '×'; x.onclick = closeModals;
    hdr.appendChild(h); hdr.appendChild(x);
    box.appendChild(hdr); box.appendChild(contentEl);
    bd.appendChild(box);
    bd.onclick = function (ev) { if (ev.target === bd) closeModals(); };
    document.body.appendChild(bd);
  }

  function closeModals() {
    var m = document.getElementById('enhModal');
    if (m && m.parentNode) m.parentNode.removeChild(m);
  }

  function openScreeModal() {
    var wrap = document.createElement('div');
    if (!eigvals.length) {
      var p = document.createElement('p'); p.className = 'muted'; p.textContent = tr('screeNoEig');
      wrap.appendChild(p);
      openModal(tr('screeTitle'), wrap);
      return;
    }
    var vals = eigvals.slice(0, 20);
    var total = eigvalTotal || vals.reduce(function (a, v) { return a + (v > 0 ? v : 0); }, 0) || 1;
    var pcts = vals.map(function (v) { return Math.max(0, v) / total * 100; });
    var maxP = Math.max.apply(null, pcts.concat([1]));
    var W = 520, H = 260, L = 46, R = 44, T = 18, B = 38;
    var sc = svgCreate('svg', { viewBox: '0 0 ' + W + ' ' + H, 'class': 'enh-scree-svg' });
    var bw = (W - L - R) / vals.length;
    var cum = 0, linePts = [];
    pcts.forEach(function (pct, i) {
      cum += pct;
      var bh = ((pct / maxP) * (H - T - B));
      var bx = L + i * bw + 2;
      var by = H - B - bh;
      var rect = svgCreate('rect', {
        x: bx, y: by, width: Math.max(3, bw - 4), height: Math.max(1, bh),
        fill: (i === enh.xAxis || i === enh.yAxis) ? '#D81B60' : '#1F6FB2', rx: '2'
      });
      rect.style.cursor = i < axisNames.length ? 'pointer' : 'default';
      var tip = svgCreate('title');
      tip.textContent = 'PC' + (i + 1) + ': ' + pct.toFixed(2) + '% (cum ' + cum.toFixed(2) + '%)';
      rect.appendChild(tip);
      if (i < axisNames.length) {
        rect.onclick = function () {
          if (i !== enh.yAxis) applyAxes(i, enh.yAxis, true);
          closeModals();
        };
      }
      sc.appendChild(rect);
      linePts.push((L + i * bw + bw / 2).toFixed(1) + ',' + (H - B - (cum / 100) * (H - T - B)).toFixed(1));
      if (vals.length <= 12 || i % 2 === 0) {
        var lbl = svgCreate('text', { x: L + i * bw + bw / 2, y: H - B + 14, 'text-anchor': 'middle', 'font-size': '10', fill: 'currentColor' });
        lbl.textContent = 'PC' + (i + 1);
        sc.appendChild(lbl);
      }
    });
    sc.appendChild(svgCreate('polyline', { points: linePts.join(' '), fill: 'none', stroke: '#D9822B', 'stroke-width': '2' }));
    var y0 = svgCreate('text', { x: L - 6, y: T + 6, 'text-anchor': 'end', 'font-size': '10', fill: 'currentColor' });
    y0.textContent = maxP.toFixed(1) + '%';
    var y1 = svgCreate('text', { x: W - R + 6, y: T + 6, 'text-anchor': 'start', 'font-size': '10', fill: '#D9822B' });
    y1.textContent = '100%';
    sc.appendChild(y0); sc.appendChild(y1);
    wrap.appendChild(sc);
    var note = document.createElement('p'); note.className = 'muted';
    note.textContent = lang === 'zh'
      ? '红色柱为当前 X/Y 轴；点击柱子可切换 X 轴，橙线为累计方差解释率。'
      : 'Pink bars mark active X/Y axes; click any available bar to jump X axis. Amber line shows cumulative variance.';
    wrap.appendChild(note);
    openModal(tr('screeTitle'), wrap);
  }

  function openHelpModal() {
    var tbl = document.createElement('table'); tbl.className = 'enh-table enh-help-table';
    tr('shortcuts').forEach(function (pair) {
      var trEl = document.createElement('tr');
      var td1 = document.createElement('td');
      var kbd = document.createElement('kbd'); kbd.textContent = pair[0]; td1.appendChild(kbd);
      var td2 = document.createElement('td'); td2.textContent = pair[1];
      trEl.appendChild(td1); trEl.appendChild(td2);
      tbl.appendChild(trEl);
    });
    openModal(tr('helpTitle'), tbl);
  }

  /* ── Language application ─────────────────────────────────── */

  function applyLanguage() {
    var map = I18N[lang].headings || {};
    origHeadings.forEach(function (h) { h.el.textContent = map[h.en] || h.en; });
    i18nBindings.forEach(applyBinding);
    btnSidebar.textContent = document.body.classList.contains('sidebar-collapsed') ? tr('sidebarExpand') : tr('sidebarCollapse');
    btnTheme.textContent = enh.theme === 'dark' ? tr('themeLight') : tr('themeDark');
    btnLang.textContent = tr('langToggle');
    btnUndo.textContent = tr('undo');
    btnRedo.textContent = tr('redo');
    btnHelp.textContent = tr('helpBtn');
    knnWeightBtn.textContent = enh.knnWeighted ? tr('knnW') : tr('knnUnw');
    updateCanvasBtn();
    renderKnn();
  }

  /* ── Global keyboard shortcuts ────────────────────────────── */

  document.addEventListener('keydown', function (ev) {
    var tag = (ev.target && ev.target.tagName) || '';
    var typing = tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (ev.target && ev.target.isContentEditable);
    if (ev.key === 'Escape' && document.getElementById('enhModal')) {
      closeModals(); ev.stopPropagation(); return;
    }
    if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'z' && !typing) {
      ev.preventDefault();
      if (ev.shiftKey) doRedo(); else doUndo();
      return;
    }
    if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'y' && !typing) {
      ev.preventDefault(); doRedo(); return;
    }
    if (typing) return;
    if (ev.key === '?') { openHelpModal(); ev.preventDefault(); }
    else if (ev.key === '[') { toggleSidebar(); ev.preventDefault(); }
  });

  /* ── Fast GPU-composited wheel zoom + legend-over-plot forwarding ─ */

  var zoomBurst = null;
  var zoomFlushTimer = null;

  function ensureZoomInner() {
    var existing = svg.querySelector('#enhZoomInner');
    if (existing) return existing;
    var clipped = Array.prototype.slice.call(svg.querySelectorAll('g[clip-path="url(#pcaDataClip)"]'));
    if (!clipped.length) return null;
    var outer = svgCreate('g', { id: 'enhZoomOuter', 'clip-path': 'url(#pcaDataClip)' });
    var inner = svgCreate('g', { id: 'enhZoomInner' });
    outer.appendChild(inner);
    svg.insertBefore(outer, clipped[0]);
    clipped.forEach(function (g) {
      g.removeAttribute('clip-path');
      inner.appendChild(g);
    });
    return inner;
  }

  function clearZoomTransform() {
    zoomBurst = null;
    if (zoomFlushTimer) { clearTimeout(zoomFlushTimer); zoomFlushTimer = null; }
    canvasLayer.style.transform = '';
    canvasLayer.style.transformOrigin = '';
    var inner = svg.querySelector('#enhZoomInner');
    if (inner) inner.removeAttribute('transform');
  }

  function flushZoomDraw() {
    var had = !!zoomBurst;
    clearZoomTransform();
    if (!had) return;
    plot._stopViewTravel();
    if (plot.draw) plot.draw();
  }

  function applyFastWheelZoom(px, py, factor, f) {
    var g = plot._ext ? plot._ext() : (plot._dataBounds ? plot._dataBounds() : null);
    if (!g) return;
    var globalSpan = g.maxX - g.minX;
    if (!isFinite(globalSpan) || globalSpan <= 0) return;

    if (!zoomBurst) {
      var cur = plot._presented || plot._viewNow();
      var base = { minX: cur.minX, maxX: cur.maxX, minY: cur.minY, maxY: cur.maxY };
      plot._stopViewTravel();
      zoomBurst = {
        base: base,
        view: { minX: base.minX, maxX: base.maxX, minY: base.minY, maxY: base.maxY },
        inner: ensureZoomInner(),
        f: f
      };
    }

    var v = zoomBurst.view;
    var bw = Math.max(1, f.right - f.left);
    var bh = Math.max(1, f.bottom - f.top);
    var dataX = v.minX + ((px - f.left) / bw) * (v.maxX - v.minX);
    var dataY = v.maxY - ((py - f.top) / bh) * (v.maxY - v.minY);
    var span = (v.maxX - v.minX) * factor;
    span = Math.min(Math.max(span, globalSpan / 2000), globalSpan * 20);
    var k = span / (v.maxX - v.minX);
    if (!isFinite(k) || k === 1) return;

    var nv = {
      minX: dataX - (dataX - v.minX) * k,
      maxX: dataX + (v.maxX - dataX) * k,
      minY: dataY - (dataY - v.minY) * k,
      maxY: dataY + (v.maxY - dataY) * k
    };
    zoomBurst.view = nv;
    plot.state.view = nv;
    plot._presented = { minX: nv.minX, maxX: nv.maxX, minY: nv.minY, maxY: nv.maxY };

    var b = zoomBurst.base;
    var scaleX = (b.maxX - b.minX) / (nv.maxX - nv.minX);
    var scaleY = (b.maxY - b.minY) / (nv.maxY - nv.minY);
    var tx = f.left + ((b.minX - nv.minX) / (nv.maxX - nv.minX)) * bw - f.left * scaleX;
    var ty = f.top + ((nv.maxY - b.maxY) / (nv.maxY - nv.minY)) * bh - f.top * scaleY;

    if (zoomBurst.inner && isFinite(scaleX) && isFinite(scaleY) && isFinite(tx) && isFinite(ty)) {
      zoomBurst.inner.setAttribute(
        'transform',
        'translate(' + tx.toFixed(2) + ',' + ty.toFixed(2) + ') scale(' + scaleX.toFixed(4) + ',' + scaleY.toFixed(4) + ')'
      );
    }
    if (useCanvasLayer() && isFinite(scaleX) && isFinite(scaleY) && isFinite(tx) && isFinite(ty)) {
      var cr = svg.getBoundingClientRect();
      var sxr = (f.w && cr.width) ? cr.width / f.w : 1;
      var syr = (f.h && cr.height) ? cr.height / f.h : 1;
      canvasLayer.style.transformOrigin = '0 0';
      canvasLayer.style.transform = 'translate(' + (tx * sxr).toFixed(2) + 'px,' + (ty * syr).toFixed(2) + 'px) scale(' + scaleX.toFixed(4) + ',' + scaleY.toFixed(4) + ')';
    }

    if (scaleX > 3.0 || scaleX < 0.35) {
      flushZoomDraw();
      return;
    }
    if (zoomFlushTimer) clearTimeout(zoomFlushTimer);
    zoomFlushTimer = setTimeout(flushZoomDraw, 90);
  }

  // Capture wheel on the whole plot section so dragged legend panels hovering
  // over the main plot never swallow zoom gestures, while keeping .legendPane
  // scrolling, modals, buttons, and the minimap completely unaffected.
  section.addEventListener('wheel', function (ev) {
    var tgt = ev.target;
    if (tgt && tgt.closest && (
      tgt.closest('.legendPane') ||
      tgt.closest('.enh-topbar') ||
      tgt.closest('.enh-minimap') ||
      tgt.closest('.enh-inset') ||
      tgt.closest('.enh-modal-backdrop')
    )) return;

    if (isSecondaryView()) {
      // Forward wheel events landing on a dragged legend panel to the 3D canvas.
      var overLegend = tgt && tgt.closest && tgt.closest('#legend');
      if (!overLegend) return;
      var c3 = section.querySelector('canvas:not(.enh-canvas-layer)');
      if (!c3) return;
      var cr = c3.getBoundingClientRect();
      if (ev.clientX < cr.left || ev.clientX > cr.right || ev.clientY < cr.top || ev.clientY > cr.bottom) return;
      ev.preventDefault();
      ev.stopPropagation();
      try {
        c3.dispatchEvent(new WheelEvent('wheel', {
          deltaX: ev.deltaX, deltaY: ev.deltaY, deltaZ: ev.deltaZ, deltaMode: ev.deltaMode,
          clientX: ev.clientX, clientY: ev.clientY,
          ctrlKey: ev.ctrlKey, shiftKey: ev.shiftKey, altKey: ev.altKey, metaKey: ev.metaKey,
          bubbles: false, cancelable: true
        }));
      } catch (err) { /* ignore synthetic event failures */ }
      return;
    }

    var r = svg.getBoundingClientRect();
    if (!r.width || !r.height) return;
    var f = plot._f || plot._plotFrame();
    var px = (ev.clientX - r.left) * (f.w / r.width);
    var py = (ev.clientY - r.top) * (f.h / r.height);
    if (px < f.left || px > f.right || py < f.top || py > f.bottom) return;

    ev.preventDefault();
    ev.stopPropagation();
    var unit = ev.deltaMode === 1 ? 16 : ev.deltaMode === 2 ? 100 : 1;
    var factor = Math.exp((ev.deltaY * unit) / 600);
    applyFastWheelZoom(px, py, factor, f);
  }, { passive: false, capture: true });

  /* ── Hook plot.draw and selection updates ─────────────────── */

  var inEnhDraw = false;
  var lastKnnKey = '';
  function knnDirtyKey() {
    var sel = plot.state.selected ? Array.from(plot.state.selected).sort().join(',') : '';
    return [sel, enh.xAxis, enh.yAxis, enh.knnMode, enh.knnWeighted ? 1 : 0, enh.knnK, enh.knnRefIdx].join('|');
  }

  var origDraw = plot.draw.bind(plot);
  plot.draw = function () {
    if (inEnhDraw) return origDraw();
    inEnhDraw = true;
    clearZoomTransform();
    try {
      origDraw();
      renderCanvasLayer();
      renderEnvelopesOverlay();
      applyLabelOffsetsAndDrag();
      renderMinimap();
      renderInset();
      updateCanvasBtn();
    } finally {
      inEnhDraw = false;
    }
  };

  var origUpdateSelected = plot._updateSelected.bind(plot);
  plot._updateSelected = function () {
    origUpdateSelected();
    var key = knnDirtyKey();
    if (key !== lastKnnKey) {
      lastKnnKey = key;
      renderKnn();
    }
  };

  window.addEventListener('resize', function () {
    renderCanvasLayer();
    renderMinimap();
    renderInset();
  });

  /* Initial sync */
  applyLanguage();
  updateUndoBtns();
  enhanceLists();
  renderCanvasLayer();
  renderEnvelopesOverlay();
  applyLabelOffsetsAndDrag();
  renderMinimap();
  renderInset();
  renderKnn();

  window.pcaEnh = {
    state: enh,
    applyAxes: applyAxes,
    undo: doUndo,
    redo: doRedo,
    openScree: openScreeModal,
    openHelp: openHelpModal,
    setLanguage: function (l) { lang = l === 'zh' ? 'zh' : 'en'; applyLanguage(); },
    computeKnn: computeKnn
  };
})();
