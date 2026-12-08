import { API_BASE } from './config.js';

const KEY = 'dm_session';

export function session() {
  try { return JSON.parse(localStorage.getItem(KEY) || 'null'); } catch { return null; }
}
export function saveSession(s) {
  try { localStorage.setItem(KEY, JSON.stringify(s)); } catch { /* private mode: session lasts this tab */ }
  window.__dmSession = s;
}
export function clearSession() {
  try { localStorage.removeItem(KEY); } catch { /* ignore */ }
  window.__dmSession = null;
}
function token() { return (session() || window.__dmSession || {}).token; }

export async function api(path, { method = 'GET', body, auth = true } = {}) {
  const headers = { 'Content-Type': 'application/json' };
  if (auth && token()) headers.Authorization = `Bearer ${token()}`;
  let res;
  try {
    res = await fetch(API_BASE + path, { method, headers, body: body ? JSON.stringify(body) : undefined });
  } catch {
    throw new Error('Cannot reach the server. If it was asleep, wait a minute and try again.');
  }
  if (res.status === 401 && auth) {
    clearSession();
    location.href = 'index.html';
    throw new Error('Please sign in');
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `Server error (${res.status})`);
  return data;
}

// Upload a file straight to Cloudflare R2 with a signed link, reporting progress 0..1.
export function putFile(url, blob, contentType, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('PUT', url);
    xhr.setRequestHeader('Content-Type', contentType);
    xhr.upload.onprogress = e => e.lengthComputable && onProgress && onProgress(e.loaded / e.total);
    xhr.onload = () => (xhr.status >= 200 && xhr.status < 300) ? resolve()
      : reject(new Error(`Upload failed (${xhr.status}). Check the R2 CORS settings.`));
    xhr.onerror = () => reject(new Error('Upload failed. Check your connection and the R2 CORS settings.'));
    xhr.send(blob);
  });
}
