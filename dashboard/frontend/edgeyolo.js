// YOLO in the viewer's browser ("edge"): when the server has no CPU for YOLO (Render's free plan), the camera
// tab runs the café's own ONNX models (people + tables) here with onnxruntime-web, on the live camera frame,
// and sends the boxes back to the server, which uses them exactly like its own (table states, staff counters).
// Same maths as backend/live_vision.py OnnxYolo: letterbox 640, output (1, 4+classes, anchors), class-aware NMS.
window.EdgeYolo = (() => {
  const ORT = "https://cdn.jsdelivr.net/npm/onnxruntime-web@1.20.1/dist/";
  let ortReady = null;
  function loadOrt() {
    if (window.ort) return Promise.resolve(window.ort);
    if (ortReady) return ortReady;
    ortReady = new Promise((ok, fail) => {
      const s = document.createElement("script");
      s.src = ORT + "ort.min.js";
      s.onload = () => { window.ort.env.wasm.wasmPaths = ORT; window.ort.env.wasm.numThreads = 1; ok(window.ort); };
      s.onerror = () => fail(new Error("onnxruntime-web did not load"));
      document.head.appendChild(s);
    });
    return ortReady;
  }

  // letterbox an image (ImageBitmap / canvas) into size x size, grey 114 padding -> Float32 CHW 0..1
  function prep(img, size, cv) {
    const w = img.width, h = img.height, r = Math.min(size / h, size / w);
    const nw = Math.round(w * r), nh = Math.round(h * r), px = Math.floor((size - nw) / 2), py = Math.floor((size - nh) / 2);
    cv.width = size; cv.height = size;
    const c = cv.getContext("2d", { willReadFrequently: true });
    c.fillStyle = "rgb(114,114,114)"; c.fillRect(0, 0, size, size);
    c.drawImage(img, px, py, nw, nh);
    const px8 = c.getImageData(0, 0, size, size).data, n = size * size, x = new Float32Array(3 * n);
    for (let i = 0; i < n; i++) { x[i] = px8[i * 4] / 255; x[n + i] = px8[i * 4 + 1] / 255; x[2 * n + i] = px8[i * 4 + 2] / 255; }
    return { x, r, px, py, w, h };
  }

  // out: Float32Array (4+nc) x A  ->  [[x0,y0,x1,y1,conf,cls]] in picture pixels
  function decode(out, nc, A, g, conf, iou = 0.5) {
    const cand = [];
    for (let a = 0; a < A; a++) {
      let best = 0, cls = 0;
      for (let c = 0; c < nc; c++) { const v = out[(4 + c) * A + a]; if (v > best) { best = v; cls = c; } }
      if (best < conf) continue;
      const cx = out[a], cy = out[A + a], bw = out[2 * A + a], bh = out[3 * A + a];
      const cl = (v, m) => Math.max(0, Math.min(m, v));
      cand.push([cl((cx - bw / 2 - g.px) / g.r, g.w), cl((cy - bh / 2 - g.py) / g.r, g.h),
                 cl((cx + bw / 2 - g.px) / g.r, g.w), cl((cy + bh / 2 - g.py) / g.r, g.h), best, cls]);
    }
    cand.sort((p, q) => q[4] - p[4]);
    const keep = [], area = (b) => (b[2] - b[0]) * (b[3] - b[1]);
    for (const b of cand.slice(0, 300)) {
      if (keep.every((k) => k[5] !== b[5] || (() => {
        const ix = Math.max(0, Math.min(k[2], b[2]) - Math.max(k[0], b[0])), iy = Math.max(0, Math.min(k[3], b[3]) - Math.max(k[1], b[1]));
        const inter = ix * iy; return inter / (area(k) + area(b) - inter + 1e-9) < iou;
      })())) keep.push(b);
    }
    return keep;
  }

  async function detect(models, img, cfg, cv) {
    const boxes = [];
    for (const m of models) {
      const g = prep(img, m.size, cv);
      const t = new window.ort.Tensor("float32", g.x, [1, 3, m.size, m.size]);
      const res = await m.sess.run({ [m.sess.inputNames[0]]: t });
      const o = res[m.sess.outputNames[0]];
      const [, ch, A] = o.dims, nc = ch - 4;
      for (const [x0, y0, x1, y1, cf, cls] of decode(o.data, nc, A, g, cfg.conf)) {
        const name = m.names[String(cls)] ?? String(cls);
        boxes.push({ cls, name, ar: (cfg.class_ar || {})[name] || name, model: m.slot, conf: +cf.toFixed(3),
                     bbox: [x0 / g.w, y0 / g.h, x1 / g.w, y1 / g.h].map((v) => +v.toFixed(4)) });
      }
    }
    return boxes;
  }

  // start(cfg, frame, done): frame() -> {img, camera, seq} or null; done(boxes, info) per analysed frame
  async function start(cfg, frame, done, onError) {
    try {
      const ort = await loadOrt();
      const models = [];
      for (const m of cfg.models) {
        const sess = await ort.InferenceSession.create(m.url, { executionProviders: ["wasm"], graphOptimizationLevel: "all" });
        models.push({ ...m, sess });
      }
      const cv = document.createElement("canvas");
      const gap = 1000 / Math.max(0.2, cfg.max_fps || 2);
      let n = 0, t0 = performance.now(), fps = 0, lastSeq = null;
      const loop = async () => {
        const f = !document.hidden && frame();
        if (f && f.seq !== lastSeq) {
          lastSeq = f.seq;
          const t = performance.now();
          try {
            const boxes = await detect(models, f.img, cfg, cv);
            n++; if (performance.now() - t0 > 3000) { fps = n * 1000 / (performance.now() - t0); n = 0; t0 = performance.now(); }
            done(boxes, { camera: f.camera, seq: f.seq, fps: +fps.toFixed(1), ms: Math.round(performance.now() - t) });
          } catch (e) { onError?.(e); }
          setTimeout(loop, Math.max(50, gap - (performance.now() - t)));
        } else setTimeout(loop, 200);
      };
      loop();
      return true;
    } catch (e) { onError?.(e); return false; }
  }

  return { start, decode, prep };
})();
