// Getting footage in: "Upload video" (mp4/mov up to 1 minute) and "Record live video"
// (phone/laptop camera, up to 1 minute per drone, optionally one drone after another).
import { api, putFile } from './api.js';

const MAX_SECONDS = 60;

export class Capture {
  constructor({ onCreated, onStatus, toast }) {
    this.onCreated = onCreated;
    this.onStatus = onStatus;
    this.toast = toast;
    this.jobs = 0;

    const input = document.getElementById('file-input');
    document.getElementById('btn-upload').onclick = () => input.click();
    input.onchange = () => {
      const f = input.files[0];
      input.value = '';
      if (f) this.uploadFile(f).catch(e => this.toast(e.message, true));
    };
    document.getElementById('btn-record').onclick = () => this.openRecorder();
  }

  status(msg) { this.onStatus(msg); }

  // ------------------------------------------------------------------ upload

  async uploadFile(file) {
    const ext = (file.name.match(/\.[^.]+$/) || ['.mp4'])[0].toLowerCase();
    if (!['.mp4', '.mov', '.m4v'].includes(ext)) throw new Error('Please choose an .mp4 or .mov video.');
    const type = file.type || (ext === '.mov' ? 'video/quicktime' : 'video/mp4');
    const duration = await videoDuration(file);
    if (duration && duration > 300) {
      throw new Error(`This video is ${Math.round(duration / 60)} minutes long. Please use one under 5 minutes (only the first minute is analysed).`);
    }
    if (duration && duration > MAX_SECONDS + 1) {
      this.toast(`This video is ${Math.round(duration)} s long: the AI will analyse the first minute.`);
    }
    this.status(`Checking ${file.name}…`);
    const hash = await sha256(file);
    await this._send({ source: 'upload', blob: file, filename: file.name, type, duration: duration || MAX_SECONDS, hash });
  }

  async _send({ source, blob, filename, type, duration, hash = null, lat = null, lon = null, telemetry = [] }) {
    this.jobs++;
    try {
      const d = await api('/api/drones', { method: 'POST', body: {
        source, filename, content_type: type, size_bytes: blob.size, duration_s: Math.min(duration, MAX_SECONDS),
        content_hash: hash, lat, lon, telemetry } });
      this.onCreated(d.drone_id);
      if (d.cached) {
        this.toast(`Drone ${d.number}: this video was analysed before, so its results were reused instantly.`);
        this.status('');
        return d;
      }
      await putFile(d.upload_url, blob, type, p => this.status(`Drone ${d.number}: uploading ${Math.round(p * 100)}%`));
      await api(`/api/videos/${d.video_id}/uploaded`, { method: 'POST' });
      this.status('');
      this.toast(`Drone ${d.number}: video received, AI detection started.`);
      this.onCreated(d.drone_id, true);
      return d;
    } finally {
      this.jobs--;
    }
  }

  // ------------------------------------------------------------------ live recording

  async openRecorder() {
    const dlg = document.getElementById('rec-dialog');
    const err = document.getElementById('rec-error');
    const startBtn = document.getElementById('rec-start');
    const stopBtn = document.getElementById('rec-stop');
    const preview = document.getElementById('rec-preview');
    err.textContent = '';
    dlg.showModal();

    if (!navigator.mediaDevices || !window.MediaRecorder) {
      err.textContent = 'This browser cannot record video. Use Chrome, Safari or Edge, on the https:// website.';
      return;
    }
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 720 } } });
    } catch (e) {
      err.textContent = 'Camera permission was refused or no camera was found.';
      return;
    }
    preview.srcObject = this.stream;
    this._startGps();
    startBtn.disabled = false;
    stopBtn.disabled = true;

    startBtn.onclick = () => this._record();
    stopBtn.onclick = () => { this.autoNext = false; this._finish(); };
    document.getElementById('rec-close').onclick = () => this.closeRecorder();
    dlg.oncancel = e => { e.preventDefault(); this.closeRecorder(); };
  }

  closeRecorder() {
    this.autoNext = false;
    if (this.rec && this.rec.state === 'recording') this._finish();
    if (this.stream) this.stream.getTracks().forEach(t => t.stop());
    this.stream = null;
    if (this.gpsWatch != null) navigator.geolocation.clearWatch(this.gpsWatch);
    this.gpsWatch = null;
    clearInterval(this.tick);
    document.getElementById('rec-dialog').close();
  }

  _startGps() {
    const out = document.getElementById('rec-gps');
    this.fix = null;
    if (!navigator.geolocation) { out.textContent = 'Location: not available, a demo location will be used.'; return; }
    this.gpsWatch = navigator.geolocation.watchPosition(p => {
      this.fix = p.coords;
      out.textContent = `Location: ${p.coords.latitude.toFixed(5)}, ${p.coords.longitude.toFixed(5)} (±${Math.round(p.coords.accuracy)} m)` +
        (p.coords.altitude != null ? ` · altitude ${Math.round(p.coords.altitude)} m` : '');
    }, () => { out.textContent = 'Location permission refused: a demo location near DIT University will be used.'; },
    { enableHighAccuracy: true, maximumAge: 2000, timeout: 20000 });
    this.battery = null;
    if (navigator.getBattery) navigator.getBattery().then(b => { this.battery = b; }).catch(() => {});
  }

  _record() {
    const mime = ['video/mp4;codecs=avc1', 'video/mp4', 'video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm']
      .find(m => MediaRecorder.isTypeSupported(m)) || '';
    this.rec = new MediaRecorder(this.stream, mime ? { mimeType: mime, videoBitsPerSecond: 4_000_000 } : undefined);
    this.chunks = [];
    this.samples = [];
    this.autoNext = document.getElementById('rec-auto').checked;
    this.rec.ondataavailable = e => e.data.size && this.chunks.push(e.data);
    this.rec.start(1000);
    this.t0 = performance.now();
    const timer = document.getElementById('rec-timer');
    document.getElementById('rec-start').disabled = true;
    document.getElementById('rec-stop').disabled = false;
    document.getElementById('rec-dialog').classList.add('recording');
    const sample = () => {
      const t = (performance.now() - this.t0) / 1000;
      if (this.fix) {
        this.samples.push({ t: Math.round(t * 10) / 10, lat: this.fix.latitude, lon: this.fix.longitude,
          alt: this.fix.altitude, heading: Number.isFinite(this.fix.heading) ? this.fix.heading : null,
          speed: Number.isFinite(this.fix.speed) ? this.fix.speed : null,
          battery: this.battery ? Math.round(this.battery.level * 100) : null });
      }
      const s = Math.floor(t);
      timer.textContent = `${fmt(s)} / ${fmt(MAX_SECONDS)}`;
      if (t >= MAX_SECONDS) this._finish();
    };
    sample();
    this.tick = setInterval(sample, 1000);
  }

  _finish() {
    if (!this.rec || this.rec.state !== 'recording') return;
    clearInterval(this.tick);
    const rec = this.rec, samples = this.samples, t0 = this.t0;
    const duration = Math.min(MAX_SECONDS, (performance.now() - t0) / 1000);
    rec.onstop = () => {
      const type = (rec.mimeType || 'video/webm').split(';')[0];
      const blob = new Blob(this.chunks, { type });
      const ext = type.includes('mp4') ? '.mp4' : type.includes('quicktime') ? '.mov' : '.webm';
      const first = samples[0];
      this._send({ source: 'live', blob, filename: `live-${new Date().toISOString().slice(0, 19)}${ext}`, type,
        duration, lat: first ? first.lat : null, lon: first ? first.lon : null, telemetry: samples })
        .catch(e => this.toast(e.message, true));
      document.getElementById('rec-dialog').classList.remove('recording');
      document.getElementById('rec-timer').textContent = `00:00 / ${fmt(MAX_SECONDS)}`;
      if (this.autoNext && this.stream) {
        this.toast('Next drone: recording started automatically.');
        this._record();
      } else {
        document.getElementById('rec-start').disabled = false;
        document.getElementById('rec-stop').disabled = true;
      }
    };
    rec.stop();
  }
}

function fmt(s) { return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`; }

function videoDuration(file) {
  return new Promise(resolve => {
    const v = document.createElement('video');
    const url = URL.createObjectURL(file);
    const done = d => { URL.revokeObjectURL(url); resolve(d); };
    v.preload = 'metadata';
    v.onloadedmetadata = () => done(Number.isFinite(v.duration) ? v.duration : null);
    v.onerror = () => done(null);            // e.g. a .mov this browser can't read: the server checks later
    setTimeout(() => done(null), 8000);
    v.src = url;
  });
}

async function sha256(file) {
  if (!crypto.subtle) return null;
  const buf = await file.arrayBuffer();
  const h = await crypto.subtle.digest('SHA-256', buf);
  return [...new Uint8Array(h)].map(b => b.toString(16).padStart(2, '0')).join('');
}
