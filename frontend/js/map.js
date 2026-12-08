// The disaster map: satellite imagery, hazard layers, drones and detected people.
import { icon } from './icons.js';

export const LEGEND = [
  { kind: 'hazard_zone', label: 'Hazard zone', swatch: '<span class="sw sw-hazard"></span>' },
  { kind: 'blocked_road', label: 'Blocked road', ico: 'blocked', color: '#e02424' },
  { kind: 'available_road', label: 'Available road', swatch: '<span class="sw sw-road"></span>' },
  { kind: 'person', label: 'Human detected', ico: 'person', color: '#e02424' },
  { kind: 'drone', label: 'Drone', ico: 'drone', color: '#1d4ed8' },
  { kind: 'rescue_team', label: 'Rescue team', ico: 'team', color: '#f97316' },
  { kind: 'shelter', label: 'Shelter', ico: 'shelter', color: '#1e293b' },
  { kind: 'fire', label: 'Fire (hotspot)', ico: 'fire', color: '#ef4444' },
  { kind: 'flooded_area', label: 'Flooded area', ico: 'flood', color: '#2563eb' },
  { kind: 'landslide_area', label: 'Landslide area', ico: 'landslide', color: '#7c4a1e' },
];

export function renderLegend(ul) {
  ul.innerHTML = LEGEND.map(l => `<li>${l.swatch || `<span class="lg-ico" style="color:${l.color}">${icon(l.ico)}</span>`}
    <span>${l.label}</span></li>`).join('');
}

function badge(name, color, extra = '') {
  return L.divIcon({
    className: 'map-badge-wrap',
    html: `<div class="map-badge ${extra}" style="--c:${color}">${icon(name)}</div>`,
    iconSize: [30, 30], iconAnchor: [15, 15],
  });
}

const POLY_STYLE = {
  hazard_zone: { color: '#dc2626', weight: 1.5, fillColor: '#ef4444', fillOpacity: 0.38 },
  flooded_area: { color: '#1d4ed8', weight: 1.5, fillColor: '#3b82f6', fillOpacity: 0.40 },
  landslide_area: { color: '#7c4a1e', weight: 1.5, fillColor: '#a16207', fillOpacity: 0.45 },
  blocked_road: { color: '#e02424', weight: 5, dashArray: '8 6' },
  available_road: { color: '#22c55e', weight: 4, opacity: 0.95 },
};
const POINT_ICON = {
  fire: ['fire', '#ef4444'], shelter: ['shelter', '#1e293b'], rescue_team: ['team', '#f97316'],
  flooded_area: ['flood', '#2563eb'], landslide_area: ['landslide', '#7c4a1e'], hazard_zone: ['hazard', '#dc2626'],
};

export class DisasterMap {
  constructor(el) {
    this.map = L.map(el, { zoomControl: true, attributionControl: true }).setView([30.3992, 78.0753], 14);
    const sat = L.tileLayer(
      'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
      { maxZoom: 19, attribution: 'Imagery © Esri, Maxar, Earthstar Geographics' });
    const streets = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',
      { maxZoom: 19, attribution: '© OpenStreetMap contributors' });
    sat.addTo(this.map);
    L.control.layers({ Satellite: sat, Streets: streets }, null, { position: 'topright' }).addTo(this.map);
    L.control.scale({ metric: true, imperial: false }).addTo(this.map);
    this.hazardLayer = L.layerGroup().addTo(this.map);
    this.peopleLayer = L.layerGroup().addTo(this.map);
    this.droneLayer = L.layerGroup().addTo(this.map);
    this.pathLayer = L.layerGroup().addTo(this.map);
    this.droneMarkers = {};
    this.fittedFor = null;
  }

  setHazards(fc) {
    this.hazardLayer.clearLayers();
    for (const f of fc.features) {
      const k = f.properties.kind;
      if (f.geometry.type === 'Point') {
        const [name, color] = POINT_ICON[k] || ['pin', '#334155'];
        L.marker([f.geometry.coordinates[1], f.geometry.coordinates[0]], { icon: badge(name, color) })
          .bindTooltip(f.properties.label || k).addTo(this.hazardLayer);
        continue;
      }
      const layer = L.geoJSON(f, { style: POLY_STYLE[k] || {} }).bindTooltip(f.properties.label || k);
      layer.addTo(this.hazardLayer);
      if (POINT_ICON[k] && f.geometry.type === 'Polygon') {           // icon in the middle of an area
        const c = layer.getBounds().getCenter();
        L.marker(c, { icon: badge(...POINT_ICON[k]), interactive: false }).addTo(this.hazardLayer);
      }
      if (k === 'blocked_road') {                                    // "no entry" signs at both ends
        const cs = f.geometry.coordinates;
        for (const p of [cs[0], cs[cs.length - 1]]) {
          L.marker([p[1], p[0]], { icon: badge('blocked', '#e02424', 'small'), interactive: false }).addTo(this.hazardLayer);
        }
      }
    }
  }

  setPeople(people, selectedDroneId) {
    this.peopleLayer.clearLayers();
    for (const p of people) {
      const mine = p.drone_id === selectedDroneId;
      const m = L.marker([p.lat, p.lon], { icon: badge('person', '#e02424', mine ? 'pulse' : 'dim') })
        .bindTooltip(`Human #${p.person_no} · Drone ${p.drone} · ${p.status}`)
        .addTo(this.peopleLayer);
      if (mine && p === people.find(q => q.drone_id === selectedDroneId)) {
        m.bindTooltip('Human detected', { permanent: true, direction: 'top', className: 'tip-human', offset: [0, -14] });
      }
    }
  }

  setDrones(drones, selectedId) {
    this.droneLayer.clearLayers();
    this.droneMarkers = {};
    for (const d of drones) {
      const pos = d.position || d.home;
      const m = L.marker(pos, { icon: badge('drone', d.id === selectedId ? '#1d4ed8' : '#64748b', 'drone'), zIndexOffset: 1000 })
        .bindTooltip(d.name).addTo(this.droneLayer);
      this.droneMarkers[d.id] = m;
    }
  }

  setFlightPath(telemetry) {
    this.pathLayer.clearLayers();
    if (!telemetry || telemetry.length < 2) return;
    L.polyline(telemetry.map(t => [t.lat, t.lon]), { color: '#ffffff', weight: 2, opacity: 0.8, dashArray: '4 6' })
      .addTo(this.pathLayer);
  }

  moveDrone(id, lat, lon) {
    const m = this.droneMarkers[id];
    if (m) m.setLatLng([lat, lon]);
  }

  focusDrone(drone, force = false) {
    if (!drone || (!force && this.fittedFor === drone.id)) return;
    this.fittedFor = drone.id;
    this.map.setView(drone.home, 16, { animate: true });
  }

  invalidate() { setTimeout(() => this.map.invalidateSize(), 50); }
}
