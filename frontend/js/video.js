// Video panels: plays a drone's footage, draws the AI boxes on top ("Human #3"),
// makes the simulated thermal view, and reports where the drone is at each moment.

const THERMAL_W = 320;

// "Ironbow" colours used by thermal cameras: cold = dark purple, hot = yellow/white.
const LUT = (() => {
  const stops = [[0, [8, 0, 30]], [0.2, [40, 0, 110]], [0.4, [120, 0, 150]], [0.58, [205, 30, 90]],
    [0.72, [240, 90, 20]], [0.86, [255, 180, 0]], [1, [255, 250, 200]]];
  const lut = new Uint8ClampedArray(256 * 3);
  for (let i = 0; i < 256; i++) {
    const t = i / 255;
    let j = 0;
    while (j < stops.length - 2 && t > stops[j + 1][0]) j++;
    const [t0, c0] = stops[j], [t1, c1] = stops[j + 1];
    const k = (t - t0) / (t1 - t0);
    for (let c = 0; c < 3; c++) lut[i * 3 + c] = c0[c] + (c1[c] - c0[c]) * k;
  }
  return lut;
})();

export function interpolate(tel, t) {
  if (!tel || !tel.length) return null;
  if (t <= tel[0].t) return tel[0];
  for (let i = 1; i < tel.length; i++) {
    if (t <= tel[i].t) {
      const a = tel[i - 1], b = tel[i], k = (t - a.t) / ((b.t - a.t) || 1);
      return { ...a, t, lat: a.lat + (b.lat - a.lat) * k, lon: a.lon + (b.lon - a.lon) * k,
        alt: a.alt == null ? b.alt : a.alt + ((b.alt ?? a.alt) - a.alt) * k };
    }
  }
  return tel[tel.length - 1];
}

export class VideoPanels {
  constructor(onTime) {
    this.v = document.getElementById('rgb-video');
    this.ov = document.getElementById('rgb-overlay');
    this.th = document.getElementById('th-canvas');
    this.small = document.createElement('canvas');
    this.onTime = onTime;
    this.drone = null;
    this.videoId = null;
    this.boxes = null;
    this.thermalBlocked = false;
    document.getElementById('rgb-fs').onclick = () => {
      const w = document.getElementById('rgb-wrap');
      (w.requestFullscreen || w.webkitRequestFullscreen || (() => {})).call(w);
    };
    this.v.addEventListener('error', () => this._msg('This browser cannot play this video format (try Chrome or Safari).'));
    const loop = () => { this._frame(); requestAnimationFrame(loop); };
    requestAnimationFrame(loop);
  }

  async show(drone) {
    this.drone = drone;
    const v = drone && drone.video;
    const empty = !v || !v.video_url;
    document.getElementById('rgb-empty').hidden = !empty;
    document.getElementById('th-empty').hidden = !empty;
    if (empty) {
      document.getElementById('rgb-empty').textContent = v ? 'Uploading video…' : 'Upload or record a video to start';
      this.v.removeAttribute('src'); this.v.load();
      this.videoId = null; this.boxes = null;
      this._badge(v ? 'UPLOADING' : '', false);
      return;
    }
    if (this.videoId !== v.id) {
      this.videoId = v.id;
      this.boxes = null;
      this.thermalBlocked = false;
      this.v.src = v.video_url;
      this.v.play().catch(() => {});
    }
    if (v.status === 'done' && v.boxes_url && !this.boxes) {
      const id = v.id;
      try {
        const b = await (await fetch(v.boxes_url)).json();
        if (this.videoId === id) this.boxes = b;
      } catch { /* shown as no boxes */ }
    }
    if (v.status === 'done') this._badge('LIVE', true);
    else if (v.status === 'failed') this._badge('AI FAILED', false);
    else this._badge(`AI DETECTION ${Math.round((v.progress || 0) * 100)}%`, false, true);
  }

  _badge(text, live, busy = false) {
    const b = document.getElementById('rgb-badge');
    b.hidden = !text;
    b.classList.toggle('busy', busy);
    b.classList.toggle('live', live);
    document.getElementById('rgb-badge-text').textContent = text;
  }

  _msg(text) {
    const e = document.getElementById('rgb-empty');
    e.hidden = false; e.textContent = text;
  }

  _currentBoxes() {
    const b = this.boxes;
    if (!b || !b.frames.length) return [];
    const f = Math.round(this.v.currentTime * b.fps);
    let lo = 0, hi = b.frames.length - 1, idx = -1;
    while (lo <= hi) {                     // last processed frame at or before f
      const mid = (lo + hi) >> 1;
      if (b.frames[mid][0] <= f) { idx = mid; lo = mid + 1; } else hi = mid - 1;
    }
    if (idx < 0 || f - b.frames[idx][0] > b.stride * 2) return [];
    return b.frames[idx][1];
  }

  // where the picture actually sits inside the element (object-fit: contain)
  _contentRect(el, vw, vh) {
    const W = el.clientWidth, H = el.clientHeight;
    const s = Math.min(W / vw, H / vh);
    return { x: (W - vw * s) / 2, y: (H - vh * s) / 2, w: vw * s, h: vh * s, W, H };
  }

  _frame() {
    const v = this.v;
    const ready = v.readyState >= 2 && v.videoWidth;
    const boxes = ready ? this._currentBoxes() : [];

    // --- RGB overlay
    const r = ready ? this._contentRect(v, v.videoWidth, v.videoHeight) : null;
    const dpr = window.devicePixelRatio || 1;
    const ctx = this.ov.getContext('2d');
    if (r) {
      if (this.ov.width !== Math.round(r.W * dpr) || this.ov.height !== Math.round(r.H * dpr)) {
        this.ov.width = Math.round(r.W * dpr); this.ov.height = Math.round(r.H * dpr);
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, r.W, r.H);
      drawBoxes(ctx, boxes, r, '#ef2b2b', true);
    } else {
      ctx.clearRect(0, 0, this.ov.width, this.ov.height);
    }

    // --- simulated thermal
    if (ready) this._thermal(boxes);

    // --- telemetry at this moment
    if (this.drone && ready) {
      const p = interpolate(this.drone.telemetry, v.currentTime);
      if (p) {
        const txt = `${this.drone.name} &nbsp;|&nbsp; ${p.lat.toFixed(4)}° N, ${p.lon.toFixed(4)}° E &nbsp;|&nbsp; Altitude: ${p.alt != null ? Math.round(p.alt) + ' m' : '–'}`;
        if (this._lastFoot !== txt) {
          this._lastFoot = txt;
          document.getElementById('rgb-foot').innerHTML = `<span class="foot-ico">●</span> ${txt}`;
          document.getElementById('th-foot').innerHTML = `🌡 ${txt}`;
        }
        this.onTime && this.onTime(this.drone, p, boxes.length);
      }
    }
  }

  _thermal(boxes) {
    const v = this.v;
    const w = THERMAL_W, h = Math.max(1, Math.round(THERMAL_W * v.videoHeight / v.videoWidth));
    const s = this.small;
    if (s.width !== w || s.height !== h) { s.width = w; s.height = h; }
    const sc = s.getContext('2d', { willReadFrequently: true });
    sc.drawImage(v, 0, 0, w, h);
    let img;
    if (!this.thermalBlocked) {
      try { img = sc.getImageData(0, 0, w, h); }
      catch { this.thermalBlocked = true; }
    }
    const out = this.th;
    const W = out.clientWidth, H = out.clientHeight;
    if (!W || !H) return;
    if (out.width !== W || out.height !== H) { out.width = W; out.height = H; }
    const oc = out.getContext('2d');
    if (!img) {
      oc.fillStyle = '#1a0033'; oc.fillRect(0, 0, W, H);
      oc.fillStyle = '#fff'; oc.font = '13px system-ui';
      oc.fillText('Thermal view needs CORS enabled on the R2 bucket (see setup guide).', 12, 24);
      return;
    }
    const d = img.data;
    const heat = new Float32Array(w * h);
    for (let i = 0, p = 0; p < d.length; i++, p += 4) {
      const lum = (0.299 * d[p] + 0.587 * d[p + 1] + 0.114 * d[p + 2]) / 255;
      heat[i] = 0.10 + lum * 0.40;                     // the scene: cool to lukewarm
    }
    for (const [, x1, y1, x2, y2] of boxes) {            // people: hot bodies
      const cx = (x1 + x2) / 2 * w, cy = (y1 + y2) / 2 * h;
      const rx = Math.max(2, (x2 - x1) / 2 * w), ry = Math.max(3, (y2 - y1) / 2 * h);
      for (let y = Math.max(0, Math.floor(cy - ry)); y < Math.min(h, Math.ceil(cy + ry)); y++) {
        for (let x = Math.max(0, Math.floor(cx - rx)); x < Math.min(w, Math.ceil(cx + rx)); x++) {
          const e = ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2;
          if (e < 1) heat[y * w + x] = Math.max(heat[y * w + x], 0.72 + 0.28 * (1 - e));
        }
      }
    }
    for (let i = 0, p = 0; i < heat.length; i++, p += 4) {
      const k = Math.min(255, Math.max(0, Math.round(heat[i] * 255))) * 3;
      d[p] = LUT[k]; d[p + 1] = LUT[k + 1]; d[p + 2] = LUT[k + 2];
    }
    sc.putImageData(img, 0, 0);
    const r = this._contentRect(out, w, h);
    oc.fillStyle = '#0d0020'; oc.fillRect(0, 0, W, H);
    oc.imageSmoothingEnabled = true;
    oc.drawImage(s, r.x, r.y, r.w, r.h);
    drawBoxes(oc, boxes, r, '#22c55e', false);
  }
}

function drawBoxes(ctx, boxes, r, color, numbered) {
  ctx.lineWidth = 2;
  ctx.font = '600 12px system-ui, sans-serif';
  for (const [pno, x1, y1, x2, y2] of boxes) {
    const x = r.x + x1 * r.w, y = r.y + y1 * r.h, w = (x2 - x1) * r.w, h = (y2 - y1) * r.h;
    ctx.strokeStyle = color;
    ctx.strokeRect(x, y, w, h);
    const small = h < 34;                                   // tiny people in aerial shots: short labels
    const label = numbered ? (small ? `#${pno}` : `Human #${pno}`) : (small ? '' : 'Human');
    if (!label) continue;
    const tw = ctx.measureText(label).width + 8;
    ctx.fillStyle = color;
    ctx.fillRect(x - 1, y - 17, tw, 17);
    ctx.fillStyle = '#fff';
    ctx.fillText(label, x + 3, y - 4);
  }
}
