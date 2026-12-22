import { t, locale } from './i18n.js';

export const $ = (s, root = document) => root.querySelector(s);

export function h(tag, props, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'class') el.className = v;
    else if (k === 'value') el.value = v;
    else if (k === 'checked') el.checked = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  el.append(...children.flat(3).filter((c) => c !== null && c !== undefined && c !== false));
  return el;
}

/* Replace the contents of a region without losing keyboard focus: nodes with the same data-k are refocused. */
export function swap(el, ...nodes) {
  const key = el.contains(document.activeElement) ? document.activeElement.dataset.k : null;
  el.replaceChildren(...nodes.flat(3).filter(Boolean));
  if (key) el.querySelector(`[data-k="${CSS.escape(key)}"]`)?.focus({ preventScroll: true });
}

const ICONS = {
  iphone: 'M8 2h8a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2z M10 5h4',
  android: 'M7 2h10a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2z M12 5.5h.01 M10 19h4',
  card: 'M9 2h8a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6z M9 6v3 M12 6v3 M15 6v3',
  folder: 'M3 6a2 2 0 0 1 2-2h4l2 3h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z',
  drive: 'M5 4h14l2 9v5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-5z M3 13h18 M7 16.5h.01 M11 16.5h.01',
  home: 'M3 11l9-7 9 7 M5 10v10h14V10 M10 20v-6h4v6',
  pictures: 'M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z M3 17l5-5 4 4 3-3 6 6 M15.5 9h.01',
  desktop: 'M4 4h16a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1z M9 21h6 M12 17v4',
  documents: 'M7 3h7l5 5v12a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z M14 3v5h5 M9 13h6 M9 17h6',
  check: 'M4 12.5l5 5L20 6.5',
  shield: 'M12 3l8 3v6c0 5-3.500 8-8 9-4.500-1-8-4-8-9V6z M8.500 12l2.500 2.500 4.500-5',
  alert: 'M12 3l10 18H2z M12 10v5 M12 18h.01',
  lock: 'M6 11h12a1 1 0 0 1 1 1v8a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1v-8a1 1 0 0 1 1-1z M8 11V7a4 4 0 0 1 8 0v4',
  history: 'M3 12a9 9 0 1 0 3-6.700L3 8 M3 3v5h5 M12 7v5l3 2',
  sun: 'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z M12 2v2 M12 20v2 M2 12h2 M20 12h2 M4.900 4.900l1.400 1.400 M17.700 17.700l1.400 1.400 M4.900 19.100l1.400-1.400 M17.700 6.300l1.400-1.400',
  moon: 'M20 14.500A8.500 8.500 0 0 1 9.500 4a8.500 8.500 0 1 0 10.500 10.500z',
  auto: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z M12 3v18 M12 8h6 M12 12h9 M12 16h6',
  power: 'M12 3v9 M6.300 7a8 8 0 1 0 11.400 0',
  back: 'M15 5l-7 7 7 7',
  chevron: 'M9 5l7 7-7 7',
  up: 'M12 19V5 M5 12l7-7 7 7',
  plus: 'M12 5v14 M5 12h14',
  close: 'M6 6l12 12 M18 6L6 18',
  video: 'M4 6h11a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1z M16 10l5-3v10l-5-3',
  file: 'M7 3h7l5 5v12a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z M14 3v5h5',
  pause: 'M8 5v14 M16 5v14',
  play: 'M7 4l13 8-13 8z',
  open: 'M14 4h6v6 M20 4l-9 9 M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5',
};

export function icon(name, size = 20) {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  for (const [k, v] of Object.entries({ viewBox: '0 0 24 24', width: size, height: size, class: 'ic', 'aria-hidden': 'true' }))
    svg.setAttribute(k, v);
  const path = document.createElementNS(ns, 'path');
  path.setAttribute('d', ICONS[name] || ICONS.file);
  svg.append(path);
  return svg;
}

export const num = (n) => new Intl.NumberFormat(locale(), { useGrouping: 'always' }).format(n || 0);

export function bytes(n) {
  const units = ['byte', 'kilobyte', 'megabyte', 'gigabyte', 'terabyte'];
  let i = 0;
  n = n || 0;
  while (n >= 999.5 && i < units.length - 1) { n /= 1000; i++; }
  return new Intl.NumberFormat(locale(), { style: 'unit', unit: units[i], unitDisplay: 'short', maximumFractionDigits: n < 10 && i > 1 ? 1 : 0 }).format(n);
}

export const date = (iso, opts = { dateStyle: 'medium' }) =>
  iso ? new Intl.DateTimeFormat(locale(), opts).format(new Date(iso.length === 10 ? `${iso}T00:00:00` : iso)) : '';

export function duration(seconds) {
  const s = Math.max(1, Math.round(seconds || 0));
  if (s < 60) return t('dur_s', { s });
  if (s < 3600) return t('dur_m', { m: Math.round(s / 60) });
  return t('dur_h', { h: Math.floor(s / 3600), m: Math.round((s % 3600) / 60) });
}

let token = sessionStorage.getItem('shotferry-token') || '';
const fromHash = new URLSearchParams(location.hash.slice(1)).get('token');
if (fromHash) {
  token = fromHash;
  sessionStorage.setItem('shotferry-token', token);
  history.replaceState(null, '', location.pathname);
}

export const thumbUrl = (id) => `/api/thumb/${encodeURIComponent(id)}?token=${encodeURIComponent(token)}`;

export const net = { onDown: () => {}, onUp: () => {} };
let failures = 0;

export async function api(path, body) {
  let res;
  try {
    res = await fetch(path, {
      method: body === undefined ? 'GET' : 'POST',
      headers: { 'X-Token': token, ...(body === undefined ? {} : { 'Content-Type': 'application/json' }) },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    if (++failures >= 2) net.onDown();
    else setTimeout(() => api('/api/scan').catch(() => {}), 1000);
    throw Object.assign(new Error('offline'), { code: 'offline' });
  }
  failures = 0;
  net.onUp();
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(data.detail || data.error || res.status), { code: data.error || 'http', detail: data.detail });
  return data;
}

let toastTimer;
export function toast(message) {
  const el = $('#toast');
  el.textContent = message;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 6000);
}

export function errorText(err) {
  const key = `err_${err?.code}`;
  const text = t(key);
  return text === key ? `${t('err_generic')} ${err?.detail || ''}`.trim() : text;
}

export const fail = (err) => { if (err?.code !== 'offline') toast(errorText(err)); };

export const announce = (message) => { $('#announce').textContent = message; };

export function thumb(file, cls = '') {
  const box = h('span', { class: `thumb ${cls}` }, icon(file.kind === 'video' ? 'video' : 'file', 28));
  if (file.kind !== 'other') {
    const img = h('img', { src: thumbUrl(file.id), alt: '', loading: 'lazy', decoding: 'async' });
    img.addEventListener('error', () => img.remove());
    box.append(img);
  }
  return box;
}
