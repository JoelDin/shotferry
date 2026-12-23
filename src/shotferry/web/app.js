import { t, setLanguage } from './i18n.js';
import { $, h, swap, icon, api, net, fail, errorText, announce } from './util.js';
import { confirmDialog, historyDialog, pickFolder } from './dialogs.js';
import * as choose from './choose.js';
import * as copy from './copy.js';

export const app = { settings: {}, platform: '', view: 'phone', device: null, summary: null, devices: null, hints: [], scan: null, copying: false };

export async function saveSettings(patch) {
  Object.assign(app.settings, patch);
  try { await api('/api/settings', patch); } catch (e) { fail(e); }
}

export function show(view) {
  app.view = view;
  for (const v of ['phone', 'choose', 'copy']) $(`#view-${v}`).hidden = v !== view;
  renderSteps();
  render();
  window.scrollTo(0, 0);
}

function render() {
  if (app.view === 'phone') renderPhone();
  else if (app.view === 'choose') choose.render();
  else copy.render();
}

export function renderSteps() {
  const nav = $('#steps');
  nav.setAttribute('aria-label', t('steps_label'));
  const order = ['phone', 'choose', 'copy'];
  const at = order.indexOf(app.view);
  swap(nav, h('ol', null, order.map((step, i) => {
    const reachable = i < at && !app.copying;
    return h('li', { class: i === at ? 'on' : i < at ? 'past' : '' },
      h('button', { type: 'button', 'data-k': step, disabled: !reachable && i !== at, 'aria-current': i === at ? 'step' : null, onclick: () => reachable && show(step) },
        h('span', { class: 'dot' }, i < at ? icon('check', 14) : String(i + 1)), h('span', { class: 'label' }, t(`step_${step}`))));
  })));
}

function renderChrome() {
  const theme = app.settings.theme || 'auto';
  document.documentElement.dataset.theme = theme;
  for (const [id, name, label] of [['#btn-history', 'history', t('history')], ['#btn-theme', theme === 'light' ? 'sun' : theme === 'dark' ? 'moon' : 'auto', t(`theme_${theme}`)], ['#btn-quit', 'power', t('quit')]]) {
    const b = $(id);
    b.replaceChildren(icon(name));
    b.title = label;
    b.setAttribute('aria-label', label);
  }
  $('#sel-lang').value = document.documentElement.lang;
  $('#sel-lang').setAttribute('aria-label', t('language'));
  renderSteps();
}

const deviceIcon = (d) => (d.kind === 'card' ? 'card' : d.kind === 'folder' ? 'folder' : d.kind === 'android' || /^(adb|mtp|demo:android)/.test(d.id) ? 'android' : 'iphone');

function deviceCard(d) {
  const ready = d.status === 'ready';
  return h('li', { class: `device ${ready ? 'ready' : 'waiting'}` },
    h('span', { class: 'badge big' }, icon(deviceIcon(d), 34)),
    h('div', { class: 'grow' },
      h('h2', null, d.name),
      h('p', { class: 'muted' }, [d.id.startsWith('demo:') ? t('demo') : null, d.detail].filter(Boolean).join(' · ')),
      h('p', { class: `status ${ready ? 'good' : 'warnish'}` }, icon(ready ? 'check' : 'lock', 16), t(`st_${d.status}`)),
      ready ? null : h('p', { class: 'fix' }, t(`fix_${d.status}`))),
    ready ? h('button', { class: 'btn primary', type: 'button', 'data-k': d.id, onclick: () => startScan(d) }, t('choose_device')) : null);
}

function guide(kind) {
  return h('section', { class: 'card guide' },
    h('h3', null, icon(kind), kind === 'iphone' ? 'iPhone' : 'Android'),
    h('ol', null, t(`how_${kind}`).map((line) => h('li', null, line))));
}

function renderPhone() {
  const view = $('#view-phone');
  if (app.scan) {
    swap(view, h('div', { class: 'scanning card' },
      h('div', { class: 'radar' }, icon(deviceIcon(app.device), 48)),
      h('h1', null, t('scanning', { name: app.device.name })),
      h('p', { class: 'count', id: 'scan-count' }, t('scan_found', { n: app.scan.found })),
      h('div', { class: 'wave' }),
      h('p', { class: 'muted' }, t('scan_keep')),
      h('button', { class: 'btn', type: 'button', 'data-k': 'stop', onclick: stopScan }, t('stop'))));
    return;
  }
  const none = app.devices && !app.devices.length;
  swap(view,
    h('div', { class: 'hero' }, h('h1', null, t('phone_title')), h('p', { class: 'lead' }, t('phone_sub'))),
    app.scanError ? h('div', { class: 'note bad' }, icon('alert', 24), h('p', null, errorText(app.scanError))) : null,
    app.hints.map((code) => h('div', { class: 'note info' }, icon('alert', 22), h('p', null, t(`hint_${code}`)))),
    !app.devices ? h('p', { class: 'muted center' }, t('looking')) : null,
    app.devices?.length ? h('ul', { class: 'devices', id: 'devices' }, app.devices.map(deviceCard)) : null,
    none ? h('div', { class: 'none' },
      h('div', { class: 'harbour', 'aria-hidden': 'true' }, h('img', { src: 'icon.svg', alt: '', width: 96, height: 96 })),
      h('h2', null, t('none_title')), h('p', { class: 'muted' }, t('none_sub')),
      h('div', { class: 'guides' }, guide('iphone'), guide('android'))) : null,
    h('p', { class: 'center' }, h('button', { class: 'btn ghost', type: 'button', id: 'btn-use-folder', 'data-k': 'folder', onclick: useFolder }, icon('folder', 18), t('use_folder'))));
}

async function useFolder() {
  const path = await pickFolder('source');
  if (!path) return;
  startScan({ id: `folder:${path}`, kind: 'folder', name: path.split(/[\\/]/).filter(Boolean).pop() || path, detail: path, status: 'ready' });
}

let lastDevices = '';
async function pollDevices() {
  try {
    const data = await api('/api/devices');
    const sig = JSON.stringify(data);
    if (sig !== lastDevices) {
      lastDevices = sig;
      app.devices = data.devices;
      app.hints = data.hints || [];
      if (app.view === 'phone' && !app.scan) renderPhone();
    }
  } catch (e) { fail(e); }
}

async function startScan(device) {
  app.device = device;
  app.scanError = null;
  try { await api('/api/scan', { device_id: device.id }); } catch (e) { app.scanError = e; renderPhone(); return; }
  sessionStorage.setItem('shotferry-device', JSON.stringify(device));
  app.scan = { found: 0 };
  renderPhone();
  watchScan();
}

async function watchScan() {
  if (!app.scan) return;
  let s;
  try { s = await api('/api/scan'); } catch (e) { setTimeout(watchScan, 1500); return; }
  if (!app.scan) return;
  if (s.state === 'running') {
    app.scan.found = s.found;
    const el = $('#scan-count');
    if (el) el.textContent = t('scan_found', { n: s.found });
    setTimeout(watchScan, 500);
    return;
  }
  app.scan = null;
  if (s.state === 'done') {
    app.summary = s.summary;
    announce(t('scan_found', { n: s.summary.files }));
    choose.reset();
    show('choose');
  } else {
    if (s.state === 'error') app.scanError = { code: s.error, detail: s.error };
    renderPhone();
  }
}

async function stopScan() {
  app.scan = null;
  renderPhone();
  try { await api('/api/scan/cancel', {}); } catch (e) { fail(e); }
}

/* Device polling while choosing a phone; otherwise a slow request that tells the server the page is alive. */
let beat = 0;
setInterval(() => {
  if (quitting) return;
  beat++;
  if (app.view === 'phone' && !app.scan) { if (beat % 3 === 0) pollDevices(); if (beat % 15 === 0) api('/api/scan').catch(() => {}); }
  else if (beat % 15 === 0) api(app.view === 'copy' ? '/api/import' : '/api/scan').catch(() => {});
}, 1000);

let quitting = false;
function showStopped() {
  const el = $('#stopped');
  if (!el.hidden) return;
  el.replaceChildren(h('div', { class: 'card' },
    h('h2', { id: 'stopped-title' }, t(quitting ? 'closed_title' : 'stopped_title')), h('p', null, t(quitting ? 'closed_sub' : 'stopped_sub')),
    quitting ? null : h('button', { class: 'btn', type: 'button', onclick: () => api('/api/state').catch(() => {}) }, t('retry'))));
  el.hidden = false;
}
net.onDown = showStopped;
net.onUp = () => { if (!quitting) $('#stopped').hidden = true; };

$('#btn-history').addEventListener('click', historyDialog);
$('#btn-theme').addEventListener('click', () => {
  const order = ['auto', 'light', 'dark'];
  saveSettings({ theme: order[(order.indexOf(app.settings.theme || 'auto') + 1) % 3] });
  renderChrome();
});
$('#sel-lang').addEventListener('change', (e) => {
  saveSettings({ language: e.target.value });
  setLanguage(e.target.value);
  renderChrome();
  render();
});
$('#btn-quit').addEventListener('click', async () => {
  if (!(await confirmDialog({ title: t('quit_q'), body: t('quit_body'), yes: t('quit'), no: t('cancel') }))) return;
  try { await api('/api/quit', {}); } catch (e) { if (e.code !== 'offline') { fail(e); return; } }
  quitting = true;
  window.close();
  setTimeout(showStopped, 300); // a tab in the user's own browser may refuse to close
});

async function boot() {
  setLanguage('auto');
  try {
    const state = await api('/api/state');
    app.settings = state.settings || {};
    app.platform = state.platform;
  } catch (e) { showStopped(); return; }
  setLanguage(app.settings.language);
  renderChrome();
  try {
    const [job, scan] = await Promise.all([api('/api/import'), api('/api/scan')]);
    app.device = JSON.parse(sessionStorage.getItem('shotferry-device') || 'null');
    if (scan.device_id && app.device?.id !== scan.device_id) app.device = { id: scan.device_id, name: scan.device_id.split(':')[0], kind: '', status: 'ready' };
    if (scan.state === 'done') app.summary = scan.summary;
    const active = job.state === 'running' || job.state === 'paused';
    if (active || (job.state !== 'idle' && sessionStorage.getItem('shotferry-copy'))) { if (app.summary) choose.reset(); copy.resume(job); return; }
    if (scan.state === 'running' && app.device) { app.scan = { found: scan.found }; show('phone'); watchScan(); pollDevices(); return; }
    if (app.summary && app.device) { choose.reset(); show('choose'); return; }
  } catch (e) { fail(e); }
  show('phone');
  pollDevices();
}
boot();
