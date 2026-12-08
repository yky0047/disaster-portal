// Inline SVG icons (24x24, drawn for this project). icon('fire') returns markup.
const S = 'fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round"';
const W = 'fill="#fff"';

const PATHS = {
  home: '<path d="M3 11 12 3l9 8v10h-6v-6H9v6H3z"/>',
  chart: '<rect x="4" y="12" width="4" height="8"/><rect x="10" y="5" width="4" height="15"/><rect x="16" y="9" width="4" height="11"/>',
  gear: `<circle cx="12" cy="12" r="5.6" ${S} stroke-width="3.2"/>` +
    [0, 45, 90, 135, 180, 225, 270, 315].map(a => `<rect x="10.4" y="1.6" width="3.2" height="4.4" rx="1" transform="rotate(${a} 12 12)"/>`).join(''),
  drone: `<path d="M6 7l12 10M18 7 6 17" ${S} stroke-width="2"/><rect x="8.5" y="9" width="7" height="6" rx="2"/>` +
    [[5, 6], [19, 6], [5, 18], [19, 18]].map(([x, y]) => `<circle cx="${x}" cy="${y}" r="3" ${S} stroke-width="1.7"/>`).join(''),
  person: '<circle cx="12" cy="5" r="3"/><path d="M7 9.5h10v7.5h-2.4v5H9.4v-5H7z"/>',
  team: '<circle cx="12" cy="7" r="3.2"/><path d="M6.3 20v-3.5a5.7 5.7 0 0 1 11.4 0V20z"/><circle cx="4.6" cy="9.4" r="2.3"/><circle cx="19.4" cy="9.4" r="2.3"/><path d="M.6 19v-2.6a4 4 0 0 1 5-3.9 7.4 7.4 0 0 0-1.1 3.9V19zM23.4 19v-2.6a4 4 0 0 0-5-3.9 7.4 7.4 0 0 1 1.1 3.9V19z"/>',
  shelter: '<path d="M12 3 2 12h3v9h5v-6h4v6h5v-9h3z"/>',
  fire: '<path d="M12.5 2c.8 4 4.5 6 4.5 11a5 5 0 0 1-10 0c0-2 1-3.6 2.2-4.6 0 2 .8 3 1.8 3 0-3-.5-5.400 1.500-9.400z"/>',
  flood: [8, 13, 18].map(y => `<path d="M2 ${y}c2-2 4-2 6 0s4 2 6 0 4-2 6 0" ${S} stroke-width="2.2"/>`).join(''),
  landslide: '<path d="M2 20 9 8l4 6 3-4 6 10z"/><circle cx="17.500" cy="5.500" r="1.700"/>',
  blocked: `<circle cx="12" cy="12" r="10"/><rect x="5" y="10" width="14" height="4" ${W}/>`,
  hazard: `<path d="M12 2 1 21h22z"/><rect x="11" y="9" width="2" height="6" ${W}/><rect x="11" y="16.500" width="2" height="2" ${W}/>`,
  pin: '<path fill-rule="evenodd" d="M12 2a7 7 0 0 0-7 7c0 5 7 13 7 13s7-8 7-13a7 7 0 0 0-7-7zm0 9.500a2.500 2.500 0 1 1 0-5 2.500 2.500 0 0 1 0 5z"/>',
  coins: '<ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 9.500c0 1.700 3.600 3 8 3s8-1.300 8-3V12c0 1.700-3.600 3-8 3s-8-1.300-8-3zM4 15c0 1.700 3.600 3 8 3s8-1.300 8-3v2.500c0 1.700-3.600 3-8 3s-8-1.300-8-3z"/>',
  deceased: `<path d="M12 2 4 5v7c0 5 3.500 8.500 8 10 4.500-1.500 8-5 8-10V5z"/><path d="M11 7h2v3h3v2h-3v5h-2v-5H8v-2h3z" ${W}/>`,
  hospital: `<rect x="3" y="3" width="18" height="18" rx="3"/><path d="M10.500 7h3v3.500H17v3h-3.500V17h-3v-3.500H7v-3h3.500z" ${W}/>`,
  missing: `<circle cx="12" cy="12" r="10"/><text x="12" y="17" text-anchor="middle" font-size="14" font-weight="700" font-family="sans-serif" ${W}>?</text>`,
  medic: `<rect x="3" y="7" width="18" height="14" rx="2"/><path d="M9 7V5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2h-2V5h-2v2z"/><path d="M11 10h2v3h3v2h-3v3h-2v-3H8v-2h3z" ${W}/>`,
  food: '<path d="M6 2v7a2 2 0 0 0 1.500 1.900V22h2V10.900A2 2 0 0 0 11 9V2H9.700v6H9V2H8v6h-.700V2zM15.500 2C13.800 3 13 5.500 13 8v5h2v9h2V2z"/>',
  water: '<path d="M12 2s7 8 7 13a7 7 0 0 1-14 0c0-5 7-13 7-13z"/>',
  pill: `<g transform="rotate(-45 12 12)"><rect x="2" y="8" width="20" height="8" rx="4"/><rect x="12" y="9.500" width="8.500" height="5" rx="2.500" ${W} opacity=".6"/></g>`,
  building: '<path fill-rule="evenodd" d="M3 21V9h7V3h11v18zM5.500 12v2h2v-2zm0 4v2h2v-2zM13 6v2h2V6zm4 0v2h2V6zm-4 4v2h2v-2zm4 0v2h2v-2zm-4 4v2h2v-2zm4 0v2h2v-2z"/>',
  bolt: '<path d="M13 2 4 14h6l-1 8 9-12h-6z"/>',
  bridge: '<path d="M2 16h20v2.200H2zM4 16V7h2v9zm14 0V7h2v9zM6 8c2 4 10 4 12 0v2.400c-2 3.600-10 3.600-12 0z"/>',
  road: `<path d="M8 3h8l5 18H3z"/><path d="M11.300 5h1.400v3h-1.400zm0 5h1.400v3h-1.400zm0 5h1.400v4h-1.400z" ${W}/>`,
  altitude: '<path d="M1 20 7 9l3 5 2-3 5 9z"/><path d="M18.200 13V6.300l-1.700 1.700-1.200-1.200L19 3l3.700 3.800-1.200 1.200-1.700-1.700V13z"/>',
  scan: '<path d="M3 3h6v2H5v4H3zm12 0h6v6h-2V5h-4zM3 15h2v4h4v2H3zm16 0h2v6h-6v-2h4z"/><rect x="8" y="8" width="8" height="8" rx="1"/>',
  gps: '<path d="M21 3 3 10.500l7 2.500 2.500 7z"/>',
  wifi: `<path d="M2 9a14 14 0 0 1 20 0M5.500 12.500a9 9 0 0 1 13 0M9 16a4.200 4.200 0 0 1 6 0" ${S} stroke-width="2.200"/><circle cx="12" cy="19.500" r="1.600"/>`,
  battery: `<rect x="2" y="7" width="18" height="10" rx="2" ${S} stroke-width="2"/><rect x="21" y="10" width="2" height="4"/><rect x="5" y="10" width="9" height="4"/>`,
  boat: '<path d="M3 15h18l-3 5H6zM11 4v9H5zM13 6l5 7h-5z"/>',
  clock: `<circle cx="12" cy="12" r="10"/><path d="M11 6h2v5.600l4 2.500-1 1.700-5-3.100z" ${W}/>`,
  check: '<circle cx="12" cy="12" r="10"/><path d="m7 12.200 3.500 3.500L17 9" fill="none" stroke="#fff" stroke-width="2.400" stroke-linecap="round" stroke-linejoin="round"/>',
  progress: '<path d="M12 4a8 8 0 1 0 7.700 10.200h-2.600A5.500 5.500 0 1 1 12 6.500c1.500 0 2.900.600 3.900 1.600L13 11h8V3l-3.300 3.300A8 8 0 0 0 12 4z"/>',
  dismiss: `<circle cx="12" cy="12" r="10"/><path d="m8 8 8 8M16 8l-8 8" fill="none" stroke="#fff" stroke-width="2.400" stroke-linecap="round"/>`,
  expand: '<path d="M3 3h6v2H5v4H3zm12 0h6v6h-2V5h-4zM3 15h2v4h4v2H3zm16 0h2v6h-6v-2h4z"/>',
  camera: '<path d="M3 7h12v10H3zM16 10l5-3v10l-5-3z"/>',
  thermo: '<path fill-rule="evenodd" d="M10 3a2 2 0 0 1 4 0v10.300a4.500 4.500 0 1 1-4 0zm1.300 3v8.300a3 3 0 1 0 1.400 0V6z"/>',
  globe: `<circle cx="12" cy="12" r="10"/><path d="M5 8c2-1 3 1 5 0s2-3 4-3 2 2 4 2M4 15c2 0 3-2 5-1s1 4 3 4 2-3 4-3 2 1 4 0" fill="none" stroke="#fff" stroke-width="1.600" stroke-linecap="round"/>`,
  pencil: '<path d="M3 17.200V21h3.800L18 9.800 14.200 6zM20.700 7a1 1 0 0 0 0-1.400l-2.300-2.300a1 1 0 0 0-1.400 0L15.200 5 19 8.800z"/>',
};

export function icon(name, cls = '') {
  return `<svg class="icon ${cls}" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" focusable="false">${PATHS[name] || ''}</svg>`;
}

// Fill every <i data-icon="name"> placeholder in the static HTML.
export function hydrateIcons(root = document) {
  root.querySelectorAll('[data-icon]').forEach(el => {
    el.innerHTML = icon(el.dataset.icon);
  });
}
