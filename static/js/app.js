/**
 * LaserTrace AI Studio — 前端交互核心
 * 1. CorelDRAW X4 同款单调三次 Hermite (PCHIP) 调和曲线编辑器 (带 256 阶灰度直方图 + 60fps 实时灰度预览)
 * 2. 平移缩放双联检视画布 (分屏对比 / 纯矢量 / 尖角与镂空复合路径透视 / .AI 源码核验)
 * 3. 一键导出 EzCad2 专用 Illustrator 8.0 / 3.2 (.ai) 及 .plt / .dxf / .svg 与批量 ZIP
 */

(() => {
  // CorelDRAW 风格调和曲线预设库
  const CURVE_PRESETS = {
    crisp_text: [
      { x: 0, y: 0 },
      { x: 74, y: 18 },
      { x: 180, y: 238 },
      { x: 255, y: 255 },
    ],
    bold_thin: [
      { x: 0, y: 0 },
      { x: 95, y: 18 },
      { x: 198, y: 145 },
      { x: 242, y: 250 },
      { x: 255, y: 255 },
    ],
    clean_bleed: [
      { x: 0, y: 0 },
      { x: 45, y: 16 },
      { x: 122, y: 176 },
      { x: 195, y: 248 },
      { x: 255, y: 255 },
    ],
    hard_clip: [
      { x: 0, y: 0 },
      { x: 108, y: 8 },
      { x: 152, y: 247 },
      { x: 255, y: 255 },
    ],
    linear: [
      { x: 0, y: 0 },
      { x: 255, y: 255 },
    ],
  };

  const state = {
    imageBlob: null,
    fileName: "sample_font_plate.png",
    origUrl: null,
    baseGrayImageData: null, // 原始 8-bit 灰度像素缓存，用于 60fps 前端实时调和曲线映射
    histogram: new Array(256).fill(0),
    curvePoints: JSON.parse(JSON.stringify(CURVE_PRESETS.crisp_text)),
    draggingPointIdx: -1,
    currentLut: new Uint8ClampedArray(256),

    jobId: null,
    svgClean: "",
    svgDebug: "",
    imgWidth: 820,
    imgHeight: 460,

    viewMode: "split", // split | vector | nodes | orig | aicode
    darkMetalBg: false,
    zoom: 1.0,
    panX: 28,
    panY: 36,
    isPanning: false,
    panStartX: 0,
    panStartY: 0,
    traceTimer: null,
  };

  // DOM 引用
  const el = {
    dropZone: document.getElementById("dropZone"),
    fileInput: document.getElementById("fileInput"),
    batchFileInput: document.getElementById("batchFileInput"),
    currentFileName: document.getElementById("currentFileName"),
    chkInvert: document.getElementById("chkInvert"),
    chkBgWhite: document.getElementById("chkBgWhite"),
    rngUpscale: document.getElementById("rngUpscale"),
    valUpscale: document.getElementById("valUpscale"),
    rngSharpen: document.getElementById("rngSharpen"),
    valSharpen: document.getElementById("valSharpen"),
    rngDenoise: document.getElementById("rngDenoise"),
    valDenoise: document.getElementById("valDenoise"),

    curveCanvas: document.getElementById("curveCanvas"),
    curveCoordHint: document.getElementById("curveCoordHint"),

    rngThreshold: document.getElementById("rngThreshold"),
    valThreshold: document.getElementById("valThreshold"),
    rngCorner: document.getElementById("rngCorner"),
    valCorner: document.getElementById("valCorner"),
    rngTolerance: document.getElementById("rngTolerance"),
    valTolerance: document.getElementById("valTolerance"),
    rngTurdsize: document.getElementById("rngTurdsize"),
    valTurdsize: document.getElementById("valTurdsize"),

    inpWidthMm: document.getElementById("inpWidthMm"),
    selAiVersion: document.getElementById("selAiVersion"),
    selPathMode: document.getElementById("selPathMode"),
    selCombine: document.getElementById("selCombine"),

    btnTrace: document.getElementById("btnTrace"),
    btnDownloadAi: document.getElementById("btnDownloadAi"),
    altBtns: document.querySelectorAll(".btn-alt"),

    viewport: document.getElementById("viewport"),
    canvasTransform: document.getElementById("canvasTransform"),
    paneRaster: document.getElementById("paneRaster"),
    paneVector: document.getElementById("paneVector"),
    paneAiCode: document.getElementById("paneAiCode"),
    rasterBadge: document.getElementById("rasterBadge"),
    vectorBadge: document.getElementById("vectorBadge"),
    grayPreviewCanvas: document.getElementById("grayPreviewCanvas"),
    origPreviewImg: document.getElementById("origPreviewImg"),
    svgContainer: document.getElementById("svgContainer"),
    aiCodeBlock: document.getElementById("aiCodeBlock"),
    aiFileSizeTag: document.getElementById("aiFileSizeTag"),
    loadingOverlay: document.getElementById("loadingOverlay"),
    loadingText: document.getElementById("loadingText"),

    btnBgToggle: document.getElementById("btnBgToggle"),
    btnZoomIn: document.getElementById("btnZoomIn"),
    btnZoomOut: document.getElementById("btnZoomOut"),
    btnZoomFit: document.getElementById("btnZoomFit"),
    zoomLabel: document.getElementById("zoomLabel"),

    stRes: document.getElementById("stRes"),
    stSizeMm: document.getElementById("stSizeMm"),
    stPaths: document.getElementById("stPaths"),
    stCompounds: document.getElementById("stCompounds"),
    stNodes: document.getElementById("stNodes"),
    stCorners: document.getElementById("stCorners"),
    stTime: document.getElementById("stTime"),
    toast: document.getElementById("toast"),
  };

  function showToast(msg, duration = 2800) {
    el.toast.textContent = msg;
    el.toast.classList.remove("hidden");
    clearTimeout(showToast._t);
    showToast._t = setTimeout(() => el.toast.classList.add("hidden"), duration);
  }

  // ==================== PCHIP 单调三次样条 LUT 计算 (与后端数学严格一致) ====================
  function rebuildCurveLut() {
    const pts = [...state.curvePoints]
      .map((p) => ({
        x: Math.max(0, Math.min(255, p.x)),
        y: Math.max(0, Math.min(255, p.y)),
      }))
      .sort((a, b) => a.x - b.x);

    const xs = [];
    const ys = [];
    for (const p of pts) {
      if (xs.length && Math.abs(p.x - xs[xs.length - 1]) < 0.5) {
        ys[ys.length - 1] = p.y;
      } else {
        xs.push(p.x);
        ys.push(p.y);
      }
    }

    const lut = new Uint8ClampedArray(256);
    const n = xs.length;
    if (n === 0) {
      for (let i = 0; i < 256; i++) lut[i] = i;
      state.currentLut = lut;
      return;
    }
    if (n === 1) {
      lut.fill(Math.round(ys[0]));
      state.currentLut = lut;
      return;
    }

    const h = new Array(n - 1);
    const delta = new Array(n - 1);
    for (let i = 0; i < n - 1; i++) {
      h[i] = xs[i + 1] - xs[i];
      delta[i] = (ys[i + 1] - ys[i]) / h[i];
    }

    const m = new Array(n).fill(0);
    m[0] = delta[0];
    m[n - 1] = delta[n - 1];
    for (let k = 1; k < n - 1; k++) {
      if (delta[k - 1] * delta[k] <= 0) {
        m[k] = 0;
      } else {
        const w1 = 2 * h[k] + h[k - 1];
        const w2 = h[k] + 2 * h[k - 1];
        m[k] = (w1 + w2) / (w1 / delta[k - 1] + w2 / delta[k]);
      }
    }

    let seg = 0;
    for (let x = 0; x < 256; x++) {
      if (x <= xs[0]) {
        lut[x] = Math.round(ys[0]);
      } else if (x >= xs[n - 1]) {
        lut[x] = Math.round(ys[n - 1]);
      } else {
        while (seg < n - 2 && x > xs[seg + 1]) seg++;
        const hk = h[seg];
        const t = (x - xs[seg]) / hk;
        const t2 = t * t;
        const t3 = t2 * t;
        const val =
          (2 * t3 - 3 * t2 + 1) * ys[seg] +
          (t3 - 2 * t2 + t) * hk * m[seg] +
          (-2 * t3 + 3 * t2) * ys[seg + 1] +
          (t3 - t2) * hk * m[seg + 1];
        lut[x] = Math.max(0, Math.min(255, Math.round(val)));
      }
    }
    state.currentLut = lut;
  }

  // 绘制调和曲线交互面板 (直方图 + 网格 + 阈值线 + 曲线 + 控制点)
  function renderCurveEditor() {
    rebuildCurveLut();
    const cvs = el.curveCanvas;
    const ctx = cvs.getContext("2d");
    const W = cvs.width;
    const H = cvs.height;
    ctx.clearRect(0, 0, W, H);

    // 1. 4x4 辅助参考网格
    ctx.strokeStyle = "rgba(148, 163, 184, 0.14)";
    ctx.lineWidth = 1;
    for (let i = 1; i < 4; i++) {
      const gx = (W * i) / 4;
      const gy = (H * i) / 4;
      ctx.beginPath();
      ctx.moveTo(gx, 0);
      ctx.lineTo(gx, H);
      ctx.moveTo(0, gy);
      ctx.lineTo(W, gy);
      ctx.stroke();
    }

    // 对角基准虚线
    ctx.save();
    ctx.setLineDash([4, 4]);
    ctx.strokeStyle = "rgba(148, 163, 184, 0.25)";
    ctx.beginPath();
    ctx.moveTo(0, H);
    ctx.lineTo(W, 0);
    ctx.stroke();
    ctx.restore();

    // 2. 绘制 256 阶灰度直方图 (对数压缩高度以清晰呈现文字暗部像素峰)
    const maxHist = Math.max(1, ...state.histogram.map((v) => Math.log1p(v)));
    ctx.fillStyle = "rgba(59, 130, 246, 0.22)";
    for (let i = 0; i < 256; i++) {
      const barH = (Math.log1p(state.histogram[i]) / maxHist) * (H * 0.82);
      const bx = (i / 255) * W;
      ctx.fillRect(bx, H - barH, Math.max(1.2, W / 256), barH);
    }

    // 3. 绘制当前描摹二值分割阈值水平参考线
    const threshVal = parseFloat(el.rngThreshold.value);
    const ty = H - (threshVal / 255) * H;
    ctx.save();
    ctx.setLineDash([3, 3]);
    ctx.strokeStyle = "rgba(244, 63, 94, 0.55)";
    ctx.beginPath();
    ctx.moveTo(0, ty);
    ctx.lineTo(W, ty);
    ctx.stroke();
    ctx.restore();

    // 4. 绘制平滑单调调和曲线
    ctx.strokeStyle = "#38bdf8";
    ctx.lineWidth = 2.2;
    ctx.beginPath();
    for (let x = 0; x < 256; x++) {
      const px = (x / 255) * W;
      const py = H - (state.currentLut[x] / 255) * H;
      if (x === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    }
    ctx.stroke();

    // 5. 绘制可拖拽控制锚点
    state.curvePoints.forEach((pt, idx) => {
      const px = (pt.x / 255) * W;
      const py = H - (pt.y / 255) * H;
      ctx.beginPath();
      ctx.arc(px, py, idx === state.draggingPointIdx ? 6.5 : 5, 0, Math.PI * 2);
      ctx.fillStyle = idx === state.draggingPointIdx ? "#f59e0b" : "#0ea5e9";
      ctx.fill();
      ctx.lineWidth = 1.8;
      ctx.strokeStyle = "#ffffff";
      ctx.stroke();
    });
  }

  // 前端 60fps 实时刷新调和曲线灰度预览图
  function applyRealtimeGrayPreview() {
    if (!state.baseGrayImageData) return;
    const cvs = el.grayPreviewCanvas;
    const ctx = cvs.getContext("2d");
    const src = state.baseGrayImageData.data;
    const outImg = ctx.createImageData(state.baseGrayImageData.width, state.baseGrayImageData.height);
    const dst = outImg.data;
    const lut = state.currentLut;

    for (let i = 0; i < src.length; i += 4) {
      const v = lut[src[i]];
      dst[i] = v;
      dst[i + 1] = v;
      dst[i + 2] = v;
      dst[i + 3] = 255;
    }
    ctx.putImageData(outImg, 0, 0);
  }

  // ==================== 调和曲线鼠标拖拽事件 ====================
  function canvasEventToCurveXY(evt) {
    const rect = el.curveCanvas.getBoundingClientRect();
    const rx = Math.max(0, Math.min(1, (evt.clientX - rect.left) / rect.width));
    const ry = Math.max(0, Math.min(1, (evt.clientY - rect.top) / rect.height));
    return {
      x: Math.round(rx * 255),
      y: Math.round((1 - ry) * 255),
    };
  }

  function findNearestPointIdx(cx, cy, thresholdDist = 14) {
    let bestIdx = -1;
    let bestDist = Infinity;
    state.curvePoints.forEach((p, idx) => {
      const d = Math.hypot(p.x - cx, p.y - cy);
      if (d < bestDist && d <= thresholdDist) {
        bestDist = d;
        bestIdx = idx;
      }
    });
    return bestIdx;
  }

  function clearActivePresetPill() {
    document.querySelectorAll(".pill").forEach((b) => b.classList.remove("active"));
  }

  el.curveCanvas.addEventListener("mousedown", (evt) => {
    if (evt.button === 2) return; // 右键由 contextmenu 处理
    const { x, y } = canvasEventToCurveXY(evt);
    let idx = findNearestPointIdx(x, y, 15);
    if (idx === -1) {
      state.curvePoints.push({ x, y });
      state.curvePoints.sort((a, b) => a.x - b.x);
      idx = state.curvePoints.findIndex((p) => p.x === x && p.y === y);
    }
    state.draggingPointIdx = idx;
    clearActivePresetPill();
    renderCurveEditor();
    applyRealtimeGrayPreview();
  });

  window.addEventListener("mousemove", (evt) => {
    if (state.draggingPointIdx === -1) return;
    const { x, y } = canvasEventToCurveXY(evt);
    const idx = state.draggingPointIdx;
    const n = state.curvePoints.length;

    // 首尾节点锁定在左/右边界范围附近或允许黑场/白场截断移动
    let clampedX = x;
    if (idx > 0) clampedX = Math.max(state.curvePoints[idx - 1].x + 2, clampedX);
    if (idx < n - 1) clampedX = Math.min(state.curvePoints[idx + 1].x - 2, clampedX);

    state.curvePoints[idx].x = clampedX;
    state.curvePoints[idx].y = y;
    el.curveCoordHint.textContent = `当前调整节点: 输入灰阶 ${clampedX} → 输出灰阶 ${y}`;

    renderCurveEditor();
    applyRealtimeGrayPreview();
  });

  window.addEventListener("mouseup", () => {
    if (state.draggingPointIdx !== -1) {
      state.draggingPointIdx = -1;
      renderCurveEditor();
      scheduleTrace(180);
    }
  });

  function removeCurvePointAt(evt) {
    evt.preventDefault();
    const { x, y } = canvasEventToCurveXY(evt);
    const idx = findNearestPointIdx(x, y, 16);
    // 至少保留首尾 2 个端点
    if (idx > 0 && idx < state.curvePoints.length - 1 && state.curvePoints.length > 2) {
      state.curvePoints.splice(idx, 1);
      clearActivePresetPill();
      renderCurveEditor();
      applyRealtimeGrayPreview();
      scheduleTrace(150);
    }
  }

  el.curveCanvas.addEventListener("dblclick", removeCurvePointAt);
  el.curveCanvas.addEventListener("contextmenu", removeCurvePointAt);

  // 调和曲线预设切换
  document.querySelectorAll(".pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".pill").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const key = btn.dataset.preset;
      if (CURVE_PRESETS[key]) {
        state.curvePoints = JSON.parse(JSON.stringify(CURVE_PRESETS[key]));
        renderCurveEditor();
        applyRealtimeGrayPreview();
        scheduleTrace(120);
      }
    });
  });

  // ==================== 图像载入与后端分析/描摹流水线 ====================
  async function loadNewImageBlob(blob, filename) {
    state.imageBlob = blob;
    state.fileName = filename || "uploaded_image.png";
    el.currentFileName.textContent = state.fileName;

    if (state.origUrl) URL.revokeObjectURL(state.origUrl);
    state.origUrl = URL.createObjectURL(blob);
    el.origPreviewImg.src = state.origUrl;

    await analyzeBaseGrayscale();
    await runVectorTrace(true);
  }

  async function analyzeBaseGrayscale() {
    if (!state.imageBlob) return;
    const fd = new FormData();
    fd.append("image", state.imageBlob, state.fileName);
    fd.append("invert", el.chkInvert.checked ? "true" : "false");
    fd.append("bg_white", el.chkBgWhite.checked ? "true" : "false");

    try {
      const resp = await fetch("/api/analyze", { method: "POST", body: fd });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "灰度转换失败");

      state.imgWidth = data.width;
      state.imgHeight = data.height;
      state.histogram = data.histogram;

      await new Promise((resolve, reject) => {
        const img = new Image();
        img.onload = () => {
          const cvs = el.grayPreviewCanvas;
          cvs.width = img.width;
          cvs.height = img.height;
          const ctx = cvs.getContext("2d");
          ctx.drawImage(img, 0, 0);
          state.baseGrayImageData = ctx.getImageData(0, 0, img.width, img.height);
          renderCurveEditor();
          applyRealtimeGrayPreview();
          resolve();
        };
        img.onerror = reject;
        img.src = data.gray_png_base64;
      });
    } catch (err) {
      showToast(err.message);
    }
  }

  function scheduleTrace(delayMs = 260) {
    clearTimeout(state.traceTimer);
    state.traceTimer = setTimeout(() => runVectorTrace(false), delayMs);
  }

  async function runVectorTrace(fitAfter = false) {
    if (!state.imageBlob) return;

    el.loadingOverlay.classList.remove("hidden");
    el.loadingText.textContent = "正在执行亚像素等值线提取与三次贝塞尔尖角拟合...";

    const fd = new FormData();
    fd.append("image", state.imageBlob, state.fileName);
    fd.append("control_points", JSON.stringify(state.curvePoints.map((p) => [p.x, p.y])));
    fd.append("invert", el.chkInvert.checked ? "true" : "false");
    fd.append("bg_white", el.chkBgWhite.checked ? "true" : "false");
    fd.append("upscale", el.rngUpscale.value);
    fd.append("sharpen_amount", el.rngSharpen.value);
    fd.append("denoise_strength", el.rngDenoise.value);

    fd.append("threshold", el.rngThreshold.value);
    fd.append("corner_angle_deg", el.rngCorner.value);
    fd.append("curve_tolerance", el.rngTolerance.value);
    fd.append("turdsize", el.rngTurdsize.value);

    fd.append("target_width_mm", el.inpWidthMm.value || "50");
    fd.append("ai_version", el.selAiVersion.value);
    fd.append("path_mode", el.selPathMode.value);
    fd.append("combine_all", el.selCombine.value);

    try {
      const resp = await fetch("/api/trace", { method: "POST", body: fd });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "描摹失败");

      state.jobId = data.job_id;
      state.svgClean = data.svg_clean;
      state.svgDebug = data.svg_debug;
      state.histogram = data.histogram;

      renderCurveEditor();
      updateStageSvg();

      el.aiCodeBlock.textContent = data.ai_code_preview;
      el.aiFileSizeTag.textContent = `Illustrator ${data.stats.ai_version} · ${data.ai_size_kb} KB`;

      // 更新底部统计指标
      const st = data.stats;
      el.stRes.textContent = `${st.orig_width} × ${st.orig_height} px`;
      el.stSizeMm.textContent = `${st.width_mm} × ${st.height_mm} mm`;
      el.stPaths.textContent = `${st.total_paths} 条闭合曲线`;
      el.stCompounds.textContent = `${st.compound_holes_groups} 组镂空字`;
      el.stNodes.textContent = `${st.total_nodes} 个`;
      el.stCorners.textContent = `${st.total_corners} 个`;
      el.stTime.textContent = `${st.elapsed_ms} ms`;

      // 激活导出按钮
      el.btnDownloadAi.disabled = false;
      el.altBtns.forEach((b) => (b.disabled = false));

      if (fitAfter) {
        fitArtboardToViewport();
      }
    } catch (err) {
      showToast("转换出错：" + err.message, 4000);
    } finally {
      el.loadingOverlay.classList.add("hidden");
    }
  }

  function updateStageSvg() {
    const rawSvg = state.viewMode === "nodes" ? state.svgDebug : state.svgClean;
    el.svgContainer.innerHTML = rawSvg;
    const svgEl = el.svgContainer.querySelector("svg");
    if (svgEl) {
      svgEl.style.width = `${state.imgWidth}px`;
      svgEl.style.height = `${state.imgHeight}px`;
    }
  }

  // ==================== 视图模式切换与平移缩放 ====================
  function applyViewMode() {
    const mode = state.viewMode;
    el.paneAiCode.classList.toggle("hidden", mode !== "aicode");
    el.canvasTransform.classList.toggle("hidden", mode === "aicode");

    if (mode === "split") {
      el.paneRaster.classList.remove("hidden");
      el.paneVector.classList.remove("hidden");
      el.grayPreviewCanvas.classList.remove("hidden");
      el.origPreviewImg.classList.add("hidden");
      el.rasterBadge.textContent = "调和曲线灰度实时预览";
      el.vectorBadge.textContent = "EzCad2 矢量轮廓预览 (.AI 同源路径)";
    } else if (mode === "vector") {
      el.paneRaster.classList.add("hidden");
      el.paneVector.classList.remove("hidden");
      el.vectorBadge.textContent = "纯矢量雕刻填充预览";
    } else if (mode === "nodes") {
      el.paneRaster.classList.add("hidden");
      el.paneVector.classList.remove("hidden");
      el.vectorBadge.textContent = "尖角保护(琥珀方块) & 镂空复合路径(*u..*U 红虚线)透视";
    } else if (mode === "orig") {
      el.paneRaster.classList.remove("hidden");
      el.paneVector.classList.add("hidden");
      el.grayPreviewCanvas.classList.add("hidden");
      el.origPreviewImg.classList.remove("hidden");
      el.rasterBadge.textContent = "原始输入图片";
    }

    updateStageSvg();
  }

  function updateTransformCss() {
    el.canvasTransform.style.transform = `translate(${state.panX}px, ${state.panY}px) scale(${state.zoom})`;
    el.zoomLabel.textContent = `${Math.round(state.zoom * 100)}%`;
  }

  function fitArtboardToViewport() {
    const vw = el.viewport.clientWidth;
    const vh = el.viewport.clientHeight;
    if (!vw || !vh || !state.imgWidth || !state.imgHeight) return;

    const isSplit = state.viewMode === "split";
    const contentW = isSplit ? state.imgWidth * 2 + 24 : state.imgWidth;
    const contentH = state.imgHeight;

    const scaleX = (vw - 80) / contentW;
    const scaleY = (vh - 90) / contentH;
    state.zoom = Math.max(0.15, Math.min(2.5, Math.min(scaleX, scaleY)));
    state.panX = Math.round((vw - contentW * state.zoom) / 2 - 28 * state.zoom);
    state.panY = Math.round((vh - contentH * state.zoom) / 2 - 28 * state.zoom + 10);
    updateTransformCss();
  }

  // 滚轮定点缩放与拖拽平移
  el.viewport.addEventListener(
    "wheel",
    (evt) => {
      if (state.viewMode === "aicode") return;
      evt.preventDefault();
      const rect = el.viewport.getBoundingClientRect();
      const mx = evt.clientX - rect.left;
      const my = evt.clientY - rect.top;

      const factor = evt.deltaY < 0 ? 1.14 : 1 / 1.14;
      const newZoom = Math.max(0.12, Math.min(18.0, state.zoom * factor));
      const ratio = newZoom / state.zoom;

      state.panX = mx - (mx - state.panX) * ratio;
      state.panY = my - (my - state.panY) * ratio;
      state.zoom = newZoom;
      updateTransformCss();
    },
    { passive: false }
  );

  el.viewport.addEventListener("mousedown", (evt) => {
    if (state.viewMode === "aicode" || evt.button !== 0) return;
    state.isPanning = true;
    state.panStartX = evt.clientX - state.panX;
    state.panStartY = evt.clientY - state.panY;
  });

  window.addEventListener("mousemove", (evt) => {
    if (!state.isPanning) return;
    state.panX = evt.clientX - state.panStartX;
    state.panY = evt.clientY - state.panStartY;
    updateTransformCss();
  });

  window.addEventListener("mouseup", () => {
    state.isPanning = false;
  });

  el.btnZoomIn.addEventListener("click", () => {
    state.zoom = Math.min(18.0, state.zoom * 1.25);
    updateTransformCss();
  });
  el.btnZoomOut.addEventListener("click", () => {
    state.zoom = Math.max(0.12, state.zoom / 1.25);
    updateTransformCss();
  });
  el.btnZoomFit.addEventListener("click", fitArtboardToViewport);

  el.btnBgToggle.addEventListener("click", () => {
    state.darkMetalBg = !state.darkMetalBg;
    el.paneVector.classList.toggle("metal-dark", state.darkMetalBg);
    el.btnBgToggle.textContent = state.darkMetalBg ? "模拟底色: 黑氧化铝" : "模拟底色: 白纸";
  });

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const prevMode = state.viewMode;
      state.viewMode = btn.dataset.view;
      applyViewMode();
      if ((prevMode === "split") !== (state.viewMode === "split") && state.viewMode !== "aicode") {
        fitArtboardToViewport();
      }
    });
  });

  // ==================== 参数滑块与文件上传绑定 ====================
  const upscaleText = { "1": "1x 原尺寸", "2": "2x 高清推荐", "3": "3x 极细字超分" };
  el.rngUpscale.addEventListener("input", () => {
    el.valUpscale.textContent = upscaleText[el.rngUpscale.value];
  });
  el.rngUpscale.addEventListener("change", () => scheduleTrace(100));

  el.rngSharpen.addEventListener("input", () => {
    el.valSharpen.textContent = parseFloat(el.rngSharpen.value).toFixed(2);
  });
  el.rngSharpen.addEventListener("change", () => scheduleTrace(120));

  el.rngDenoise.addEventListener("input", () => {
    el.valDenoise.textContent = parseFloat(el.rngDenoise.value).toFixed(2);
  });
  el.rngDenoise.addEventListener("change", () => scheduleTrace(120));

  el.rngThreshold.addEventListener("input", () => {
    el.valThreshold.textContent = el.rngThreshold.value;
    renderCurveEditor();
  });
  el.rngThreshold.addEventListener("change", () => scheduleTrace(100));

  el.rngCorner.addEventListener("input", () => {
    el.valCorner.textContent = `${el.rngCorner.value}°`;
  });
  el.rngCorner.addEventListener("change", () => scheduleTrace(120));

  el.rngTolerance.addEventListener("input", () => {
    el.valTolerance.textContent = `${parseFloat(el.rngTolerance.value).toFixed(2)} px`;
  });
  el.rngTolerance.addEventListener("change", () => scheduleTrace(120));

  el.rngTurdsize.addEventListener("input", () => {
    el.valTurdsize.textContent = `${el.rngTurdsize.value} px²`;
  });
  el.rngTurdsize.addEventListener("change", () => scheduleTrace(120));

  [el.chkInvert, el.chkBgWhite].forEach((chk) => {
    chk.addEventListener("change", async () => {
      await analyzeBaseGrayscale();
      await runVectorTrace(false);
    });
  });

  [el.inpWidthMm, el.selAiVersion, el.selPathMode, el.selCombine].forEach((ctrl) => {
    ctrl.addEventListener("change", () => scheduleTrace(100));
  });

  el.btnTrace.addEventListener("click", () => runVectorTrace(false));

  // 上传、拖拽与 Ctrl+V 粘贴
  el.dropZone.addEventListener("click", () => el.fileInput.click());
  el.fileInput.addEventListener("change", (evt) => {
    const f = evt.target.files[0];
    if (f) loadNewImageBlob(f, f.name);
  });

  el.dropZone.addEventListener("dragover", (evt) => {
    evt.preventDefault();
    el.dropZone.classList.add("dragover");
  });
  el.dropZone.addEventListener("dragleave", () => el.dropZone.classList.remove("dragover"));
  el.dropZone.addEventListener("drop", (evt) => {
    evt.preventDefault();
    el.dropZone.classList.remove("dragover");
    const f = evt.dataTransfer.files[0];
    if (f) loadNewImageBlob(f, f.name);
  });

  window.addEventListener("paste", (evt) => {
    const items = evt.clipboardData?.items || [];
    for (const item of items) {
      if (item.type.startsWith("image/")) {
        const blob = item.getAsFile();
        if (blob) {
          loadNewImageBlob(blob, `clipboard_${Date.now()}.png`);
          showToast("已从剪贴板导入截图并自动执行矢量化！");
        }
        break;
      }
    }
  });

  // 测试样图按钮
  document.querySelectorAll("[data-sample]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const kind = btn.dataset.sample;
      try {
        const resp = await fetch(`/api/sample/${kind}`);
        const blob = await resp.blob();
        const ext = kind === "blurry_jpg" ? "jpg" : "png";
        await loadNewImageBlob(blob, `sample_${kind}.${ext}`);
      } catch (e) {
        showToast("加载测试样图失败");
      }
    });
  });

  // 下载 .AI 及辅助格式
  function downloadVectorFormat(fmt) {
    if (!state.jobId) return;
    window.location.href = `/api/download/${state.jobId}/${fmt}`;
    showToast(`正在下载 EzCad2 兼容 .${fmt.toUpperCase()} 矢量文件`);
  }

  el.btnDownloadAi.addEventListener("click", () => downloadVectorFormat("ai"));
  el.altBtns.forEach((btn) => {
    btn.addEventListener("click", () => downloadVectorFormat(btn.dataset.fmt));
  });

  const btnOpenDir = document.getElementById("btnOpenExportDir");
  if (btnOpenDir) {
    btnOpenDir.addEventListener("click", async () => {
      try {
        const resp = await fetch("/api/open-export-dir", { method: "POST" });
        const data = await resp.json();
        if (data.ok) {
          showToast(`已打开导出目录: ${data.path}`);
        } else {
          showToast(`导出目录路径: ${data.path}`);
        }
      } catch (_) {
        showToast("打开导出文件夹失败");
      }
    });
  }

  // 批量转 .AI (ZIP)
  el.batchFileInput.addEventListener("change", async (evt) => {
    const files = Array.from(evt.target.files || []);
    if (!files.length) return;

    el.loadingOverlay.classList.remove("hidden");
    el.loadingText.textContent = `正在批量转换 ${files.length} 张图片为 EzCad2 .AI 压缩包...`;

    const fd = new FormData();
    files.forEach((f) => fd.append("images", f, f.name));
    fd.append("control_points", JSON.stringify(state.curvePoints.map((p) => [p.x, p.y])));
    fd.append("invert", el.chkInvert.checked ? "true" : "false");
    fd.append("bg_white", el.chkBgWhite.checked ? "true" : "false");
    fd.append("upscale", el.rngUpscale.value);
    fd.append("sharpen_amount", el.rngSharpen.value);
    fd.append("denoise_strength", el.rngDenoise.value);
    fd.append("threshold", el.rngThreshold.value);
    fd.append("corner_angle_deg", el.rngCorner.value);
    fd.append("curve_tolerance", el.rngTolerance.value);
    fd.append("turdsize", el.rngTurdsize.value);
    fd.append("target_width_mm", el.inpWidthMm.value || "50");
    fd.append("ai_version", el.selAiVersion.value);
    fd.append("path_mode", el.selPathMode.value);
    fd.append("combine_all", el.selCombine.value);

    try {
      const resp = await fetch("/api/batch", { method: "POST", body: fd });
      if (!resp.ok) {
        const err = await resp.json();
        throw new Error(err.error || "批量转换失败");
      }
      const zipBlob = await resp.blob();
      const url = URL.createObjectURL(zipBlob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `ezcad2_batch_${files.length}_ai_files.zip`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      showToast(`已完成 ${files.length} 张图片批量转 .AI 并开始下载！`, 3500);
    } catch (err) {
      showToast(err.message, 4000);
    } finally {
      el.batchFileInput.value = "";
      el.loadingOverlay.classList.add("hidden");
    }
  });

  // 初始化自动载入首张中英文+多重镂空字测试样图
  (async function init() {
    renderCurveEditor();
    try {
      const resp = await fetch("/api/sample/font_plate");
      const blob = await resp.blob();
      await loadNewImageBlob(blob, "激光雕刻字体与镂空测试标牌.png");
    } catch (_) {
      // 忽略离线首屏异常
    }
  })();
})();
