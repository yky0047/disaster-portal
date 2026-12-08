// Main page logic: who is signed in, the MAIN view (map + drone video) and the DATA view.
import { api, session, clearSession } from './api.js';
import { icon, hydrateIcons } from './icons.js';
import { DisasterMap, renderLegend } from './map.js';
import { VideoPanels } from './video.js';
import { Capture } from './capture.js';

const me = session();
if (!me) location.href = 'index.html';
const isAdmin = me && me.role === 'admin';

const $ = id => document.getElementById(id);
const fmtInt = n => (Number.isInteger(n) ? n : Math.round(n * 10) / 10).toLocaleString('en-IN');
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

hydrateIcons();
$('who').textContent = isAdmin ? 'Office administrator' : 'Rescue operator';
$('tab-data').hidden = !isAdmin;
$('logout').onclick = () => { clearSession(); location.href = 'index.html'; };

// ------------------------------------------------------------------ toast + status
let toastTimer;
function toast(msg, bad = false) {
  const t = $('toast');
  t.textContent = msg;
  t.className = 'toast show' + (bad ? ' bad' : '');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.className = 'toast'; }, bad ? 7000 : 4000);
}
function setJobStatus(msg) { $('job-status').textContent = msg || ''; }

// ------------------------------------------------------------------ tabs
let view = 'main';
document.querySelectorAll('.tab').forEach(b => b.onclick = () => {
  view = b.dataset.view;
  document.querySelectorAll('.tab').forEach(x => x.classList.toggle('active', x === b));
  $('view-main').hidden = view !== 'main';
  $('view-data').hidden = view !== 'data';
  if (view === 'main') dmap.invalidate();
  if (view === 'data') loadData();
});

// ------------------------------------------------------------------ MAIN
renderLegend($('legend'));
const dmap = new DisasterMap($('map'));
let overview = null;
let selectedId = null;
let detail = null;

const panels = new VideoPanels((drone, p, nBoxes) => {
  dmap.moveDrone(drone.id, p.lat, p.lon);
  $('ds-alt').textContent = p.alt != null ? `${Math.round(p.alt)} m` : '–';
  $('ds-gps').textContent = `${p.lat.toFixed(4)}° N, ${p.lon.toFixed(4)}° E`;
  $('ds-batt').innerHTML = p.battery != null ? battery(p.battery) : '–';
  $('ds-det').textContent = nBoxes ? `${nBoxes} in view now` : (drone.video && drone.video.status === 'done' ? 'none in view' : '–');
});

const capture = new Capture({
  toast,
  onStatus: setJobStatus,
  onCreated: (droneId) => { selectedId = droneId; refresh(true); },
});

$('drone-select').onchange = e => { selectedId = Number(e.target.value) || null; refresh(true); };

function battery(pct) {
  const c = pct > 50 ? '#16a34a' : pct > 20 ? '#f59e0b' : '#dc2626';
  return `<span class="batt"><span style="width:${Math.max(4, pct)}%;background:${c}"></span></span> ${Math.round(pct)}%`;
}

function droneLabel(d) {
  const v = d.video;
  let s = `${d.name} · ${d.source === 'live' ? 'live camera' : 'upload'}`;
  if (!v) return s;
  if (v.status === 'done') return `${s} · ${v.n_people} people`;
  if (v.status === 'failed') return `${s} · failed`;
  if (v.status === 'waiting_upload') return `${s} · uploading`;
  return `${s} · AI ${Math.round((v.progress || 0) * 100)}%`;
}

async function refresh(selectionChanged = false) {
  try {
    overview = await api('/api/overview');
  } catch (e) {
    toast(e.message, true);
    return;
  }
  const drones = overview.drones;
  if (!selectedId && drones.length) selectedId = drones[drones.length - 1].id;
  if (selectedId && !drones.find(d => d.id === selectedId)) selectedId = drones.length ? drones[drones.length - 1].id : null;

  const sel = $('drone-select');
  sel.innerHTML = drones.length
    ? drones.map(d => `<option value="${d.id}" ${d.id === selectedId ? 'selected' : ''}>${esc(droneLabel(d))}</option>`).join('')
    : '<option value="">No drones yet</option>';

  dmap.setHazards(overview.hazards);
  dmap.setDrones(drones, selectedId);
  dmap.setPeople(overview.people, selectedId);
  renderSide(overview.summary);

  const d = drones.find(x => x.id === selectedId);
  $('map-sub').textContent = d ? `· ${d.name}` : '';
  if (d) {
    const v = d.video;
    const needDetail = selectionChanged || !detail || detail.id !== d.id ||
      !v || !detail.video || detail.video.status !== v.status || v.status !== 'done' || !detail.video.video_url;
    if (needDetail) {
      try {
        detail = await api(`/api/drones/${d.id}`);
        dmap.setFlightPath(detail.telemetry);
        await panels.show(detail);
      } catch (e) { toast(e.message, true); }
    }
    dmap.focusDrone(d, selectionChanged);
    renderDroneStatus(d);
  } else {
    detail = null;
    panels.show(null);
  }
  schedule();
}

function renderSide(s) {
  $('s-area').textContent = `${s.area_affected_km2} km²`;
  $('s-loss').textContent = `₹${fmtInt(s.est_loss_crore)} crore`;
  const rows = [['Deceased', s.deceased, '#dc2626', 'deceased'], ['Displaced', s.displaced, '#f97316', 'team'],
    ['Hospitalised', s.hospitalised, '#2563eb', 'hospital'], ['Missing', s.missing, '#7c3aed', 'missing']];
  const max = Math.max(1, ...rows.map(r => r[1]));
  $('s-people').innerHTML = rows.map(([l, v, c, ic]) => `
    <div class="bar-row"><span class="bar-ico" style="color:${c}">${icon(ic)}</span><span class="bar-lab">${l}</span>
      <span class="bar-val">${fmtInt(v)}</span>
      <span class="bar"><span style="width:${Math.max(3, v / max * 100)}%;background:${c}"></span></span></div>`).join('');
  $('s-detected').textContent = s.people_detected;
  $('s-detections').textContent = s.detections ? `(${fmtInt(s.detections)} detections in frames)` : '';
}

function renderDroneStatus(d) {
  const v = d.video;
  let st = 'Online';
  if (!v) st = 'Waiting for video';
  else if (v.status === 'waiting_upload') st = 'Uploading video';
  else if (v.status === 'queued') st = 'Starting AI (GPU warming up)';
  else if (v.status === 'processing') st = `AI detection ${Math.round(v.progress * 100)}% · ${v.live_people} people so far`;
  else if (v.status === 'failed') st = `Failed: ${v.error || 'unknown error'}`;
  else if (v.status === 'done') st = `Online · ${v.n_people} distinct people`;
  $('ds-status').innerHTML = `<span class="st-dot ${v && v.status === 'failed' ? 'bad' : ''}"></span>${esc(st)}`;
  $('ds-scan').textContent = overview ? `${overview.summary.area_scanned_km2} km² (all drones)` : '–';
  if (!detail || !detail.telemetry.length) {
    $('ds-gps').textContent = d.position ? `${d.position[0].toFixed(4)}° N, ${d.position[1].toFixed(4)}° E` : '–';
    $('ds-alt').textContent = d.altitude != null ? `${Math.round(d.altitude)} m` : '–';
    $('ds-batt').innerHTML = d.battery != null ? battery(d.battery) : '–';
  }
  $('ds-source').textContent = d.telemetry_source === 'phone'
    ? 'Telemetry from the phone’s GPS (altitude/battery simulated where the phone gives none).'
    : 'Telemetry simulated for this demo, near DIT University.';
  if (v && v.status === 'failed' && !$('ds-status').querySelector('button')) {
    const b = document.createElement('button');
    b.className = 'btn small'; b.textContent = 'Retry';
    b.onclick = async () => { try { await api(`/api/videos/${v.id}/retry`, { method: 'POST' }); refresh(); } catch (e) { toast(e.message, true); } };
    $('ds-status').append(' ', b);
  }
}

let timer;
function schedule() {
  clearTimeout(timer);
  const busy = capture.jobs > 0 || (overview && overview.drones.some(d => d.video && ['waiting_upload', 'queued', 'processing'].includes(d.video.status)));
  timer = setTimeout(() => (view === 'main' ? refresh() : loadData()), busy ? 2500 : 15000);
}

// ------------------------------------------------------------------ DATA (administrators)
const HUMAN_ICONS = { deceased: ['deceased', '#dc2626'], displaced: ['team', '#f97316'], hospitalised: ['hospital', '#2563eb'],
  missing: ['missing', '#7c3aed'], requiring_rescue: ['boat', '#0891b2'], in_shelter: ['shelter', '#334155'] };
const LOGI_ICONS = { property_damage: ['building', '#b45309'], roads_blocked: ['blocked', '#dc2626'], power_stations: ['bolt', '#eab308'],
  public_infra: ['bridge', '#475569'], private_infra: ['home', '#7c2d12'], road_network: ['road', '#0f766e'], est_loss: ['coins', '#ca8a04'] };
const RESCUE_ICONS = { active_medics: ['medic', '#dc2626'], food: ['food', '#ea580c'], water: ['water', '#0284c7'],
  shelter_kits: ['shelter', '#334155'], medicine: ['pill', '#16a34a'] };

async function loadData() {
  if (!isAdmin) return;
  let d;
  try { d = await api('/api/data'); } catch (e) { toast(e.message, true); schedule(); return; }
  const by = cat => d.metrics.filter(m => m.category === cat);
  renderMetrics($('d-human'), by('human'), HUMAN_ICONS);
  renderMetrics($('d-logistic'), by('logistic'), LOGI_ICONS);
  renderMetrics($('d-rescue'), by('rescue'), RESCUE_ICONS);
  $('d-total').textContent = fmtInt(by('human').reduce((a, m) => a + m.value, 0));
  $('d-area').textContent = `${d.summary.area_affected_km2} km²`;
  $('data-sub').textContent = `Totals for the whole disaster, from ${d.drones} drone${d.drones === 1 ? '' : 's'}.`;
  $('d-people-count').textContent = `· ${d.people.length} people, newest first`;
  renderPeople(d.people);
  schedule();
}

function renderMetrics(el, metrics, icons) {
  const max = Math.max(1, ...metrics.map(m => m.value));
  el.innerHTML = metrics.map(m => {
    const [ic, c] = icons[m.key] || ['chart', '#475569'];
    return `<div class="metric"><span class="m-ico" style="color:${c}">${icon(ic)}</span>
      <span class="m-lab">${esc(m.label)}</span>
      <button class="m-val" data-key="${m.key}" title="Click to change">${fmtInt(m.value)}${m.unit ? ` <small>${esc(m.unit)}</small>` : ''}</button>
      <span class="bar"><span style="width:${Math.max(3, m.value / max * 100)}%;background:${c}"></span></span></div>`;
  }).join('');
  el.querySelectorAll('.m-val').forEach(b => b.onclick = () => editMetric(b, metrics.find(m => m.key === b.dataset.key)));
}

function editMetric(btn, m) {
  const input = document.createElement('input');
  input.type = 'number'; input.value = m.value; input.className = 'm-edit'; input.step = 'any';
  btn.replaceWith(input);
  input.focus(); input.select();
  let done = false;
  const save = async ok => {
    if (done) return; done = true;
    if (ok && input.value !== '' && Number(input.value) !== m.value) {
      try { await api(`/api/metrics/${m.key}`, { method: 'PATCH', body: { value: Number(input.value) } }); toast('Saved'); }
      catch (e) { toast(e.message, true); }
    }
    loadData();
  };
  input.onkeydown = e => { if (e.key === 'Enter') save(true); if (e.key === 'Escape') save(false); };
  input.onblur = () => save(true);
}

const STATUSES = ['Waiting', 'In progress', 'Rescued', 'Hospitalised', 'Deceased'];
function renderPeople(people) {
  const list = $('d-people');
  if (document.activeElement && list.contains(document.activeElement)) return;   // don't redraw while choosing
  if (!people.length) { list.innerHTML = '<li class="empty">No people detected yet. Upload or record drone footage on MAIN.</li>'; return; }
  list.innerHTML = people.map((p, i) => `
    <li>
      <span class="p-no">${i + 1}.</span>
      <span class="p-photo">${p.photo_url ? `<img src="${esc(p.photo_url)}" alt="Human #${p.person_no}" loading="lazy">` : icon('person')}</span>
      <span class="p-info"><strong>Human #${p.person_no} · Drone ${p.drone}</strong>
        <span class="muted small">${new Date(p.detected_at).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'medium' })}</span>
        <span class="muted small">seen ${p.seen_from}–${p.seen_to} s · ${p.n_detections} detections · ${Math.round(p.confidence * 100)}% sure</span></span>
      <span class="p-loc">${icon('pin')} ${p.lat.toFixed(4)}° N<br>${p.lon.toFixed(4)}° E
        ${p.nearest_shelter ? `<span class="muted small">${p.shelter_distance_m} m to shelter</span>` : ''}</span>
      <select class="p-status st-${p.status.replace(' ', '-').toLowerCase()}" data-id="${p.id}">
        ${STATUSES.map(s => `<option ${s === p.status ? 'selected' : ''}>${s}</option>`).join('')}</select>
    </li>`).join('');
  list.querySelectorAll('.p-status').forEach(s => s.onchange = async () => {
    try { await api(`/api/people/${s.dataset.id}`, { method: 'PATCH', body: { status: s.value } }); s.blur(); loadData(); }
    catch (e) { toast(e.message, true); }
  });
}

$('btn-reset').onclick = async () => {
  if (!confirm('Remove all drones, detected people and map areas, and start a fresh demo?\n\nThe Data numbers you typed are kept.')) return;
  try { await api('/api/reset', { method: 'POST' }); selectedId = null; detail = null; toast('Demo reset'); loadData(); refresh(true); }
  catch (e) { toast(e.message, true); }
};

refresh(true);
