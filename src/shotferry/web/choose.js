import { t } from './i18n.js';
import { $, h, swap, icon, api, bytes, num, date, thumb, errorText, fail, toast } from './util.js';
import { confirmDialog, previewDialog, pickFolder, joinPath, placeName, verifyBlock } from './dialogs.js';
import { app, saveSettings, show } from './app.js';
import * as copy from './copy.js';

const CATS = ['camera', 'screenshots', 'whatsapp', 'other'];
const KINDS = ['photo', 'video'];
let sel;          // what is chosen for this phone
let places = [];
let destInfo = null;
let plan = null;  // {data} | {error} | {loading}
let planSeq = 0;
let planTimer;
let dragging = false;
addEventListener('pointerup', () => { dragging = false; });

export function reset() {
  sel = { tab: 'overview', kinds: new Set(KINDS), cats: new Set(CATS), from: null, to: null, folders: new Set(), files: new Set(), mode: 'timeline', folder: '', bKind: 'all', dest: null };
  plan = null;
  destInfo = null;
}

const hasSelection = () => sel.folders.size + sel.files.size > 0;

export function render() {
  const view = $('#view-choose');
  const s = app.summary;
  const head = h('div', { class: 'phonebar' },
    h('button', { class: 'btn ghost', type: 'button', id: 'btn-change-phone', onclick: () => show('phone') }, icon('back', 18), t('change_phone')),
    h('h1', null, t('on_phone', { name: app.device.name })),
    s.oldest ? h('p', { class: 'muted' }, t('range', { from: date(s.oldest), to: date(s.newest) })) : null);
  if (!s.files) { view.replaceChildren(head, h('p', { class: 'card center' }, t('empty_phone'))); return; }
  const stat = (label, value, note) => h('div', { class: 'stat' }, h('dt', null, label), h('dd', null, value, note ? h('small', null, note) : null));
  view.replaceChildren(head,
    h('dl', { class: 'stats' }, stat(t('photos'), num(s.photos)), stat(t('videos'), num(s.videos), s.live_photos ? t('live_part', { n: s.live_photos }) : ''), stat(t('total_size'), bytes(s.bytes), s.others ? t('others_part', { n: s.others }) : '')),
    h('div', { class: 'cols' },
      h('div', { class: 'card main-col' },
        h('div', { class: 'tabs', role: 'tablist' }, ['overview', 'browse'].map((tab) => h('button', {
          type: 'button', role: 'tab', id: `tab-${tab}`, 'data-k': tab, 'aria-selected': String(sel.tab === tab), 'aria-controls': 'tabpanel',
          onclick: () => { sel.tab = tab; renderTab(); view.querySelectorAll('[role=tab]').forEach((b) => b.setAttribute('aria-selected', String(b.id === `tab-${tab}`))); },
        }, t(`tab_${tab}`)))),
        h('div', { id: 'tabpanel', role: 'tabpanel' })),
      h('aside', { class: 'card side' },
        h('h2', null, t('dest_title')), h('div', { id: 'dest' }), advanced())),
    h('div', { class: 'planbar', id: 'planbar' }));
  renderTab();
  renderPlan();
  loadPlaces();
}

function renderTab() {
  const panel = $('#tabpanel');
  observer?.disconnect();
  panel.replaceChildren(h('div', { id: 'selbar' }), ...(sel.tab === 'overview' ? overview() : browser()));
  renderSelbar();
}

/* ---- overview ---- */

function chips() {
  const s = app.summary;
  const box = h('div', { class: 'chips' });
  const chip = (set, key, label, detail) => h('button', {
    type: 'button', class: 'chip', 'data-k': key, 'aria-pressed': String(set.has(key)), disabled: hasSelection(),
    onclick: () => { if (set.has(key)) set.delete(key); else set.add(key); draw(); schedulePlan(); },
  }, h('span', { class: 'tick' }, icon('check', 14)), h('span', null, h('strong', null, label), h('small', null, detail)));
  const draw = () => swap(box,
    h('div', { class: 'chiprow' }, CATS.filter((c) => s.categories[c]?.files).map((c) => chip(sel.cats, c, t(`cat_${c}`), `${num(s.categories[c].files)} · ${bytes(s.categories[c].bytes)}`))),
    h('div', { class: 'chiprow' }, chip(sel.kinds, 'photo', t('kind_photo'), `${num(s.photos)} · ${bytes(s.photo_bytes)}`), chip(sel.kinds, 'video', t('kind_video'), `${num(s.videos)} · ${bytes(s.video_bytes)}`)));
  draw();
  return box;
}

function allMonths() {
  const months = app.summary.months || [];
  if (!months.length) return [];
  const by = new Map(months.map((m) => [m.month, m]));
  const keys = [...by.keys()].sort();
  const out = [];
  let [y, m] = keys[0].split('-').map(Number);
  const last = keys[keys.length - 1];
  for (let i = 0; i < 1200; i++) {
    const key = `${y}-${String(m).padStart(2, '0')}`;
    out.push(by.get(key) || { month: key, files: 0, bytes: 0 });
    if (key >= last) break;
    if (++m > 12) { m = 1; y++; }
  }
  return out;
}

const monthEnd = (key) => { const [y, m] = key.split('-').map(Number); return `${key}-${new Date(y, m, 0).getDate()}`; };

function chart() {
  const months = allMonths();
  const max = Math.max(1, ...months.map((m) => m.files));
  const tip = h('p', { class: 'chart-tip', 'aria-live': 'polite' });
  const bars = h('div', { class: 'bars' });
  const fromInput = h('input', { type: 'date', id: 'date-from' });
  const toInput = h('input', { type: 'date', id: 'date-to' });
  const clear = h('button', { class: 'btn small', type: 'button', onclick: () => setRange(null, null) }, t('all_dates'));
  let anchor = null;

  const describe = (m) => `${date(`${m.month}-01`, { month: 'long', year: 'numeric' })}: ${t('n_files', { n: m.files })}, ${bytes(m.bytes)}`;
  const restTip = () => { tip.textContent = t('chart_help'); };
  const paint = () => {
    bars.querySelectorAll('button').forEach((b) => {
      const key = b.dataset.k;
      const inside = (!sel.from || monthEnd(key) >= sel.from) && (!sel.to || `${key}-01` <= sel.to);
      b.classList.toggle('out', !inside);
      b.setAttribute('aria-pressed', String(Boolean(sel.from || sel.to) && inside));
    });
    fromInput.value = sel.from || '';
    toInput.value = sel.to || '';
    clear.disabled = !sel.from && !sel.to;
  };
  function setRange(from, to) {
    if (hasSelection()) return;
    sel.from = from;
    sel.to = to;
    paint();
    schedulePlan();
  }
  const span = (a, b) => { const [x, y] = [a, b].sort(); setRange(`${x}-01`, monthEnd(y)); };

  bars.append(...months.map((m, i) => {
    const year = m.month.slice(0, 4);
    const label = m.month.endsWith('-01') || (i === 0 && !months.slice(1, 4).some((x) => x.month.endsWith('-01'))) ? year : '';
    const bar = h('button', { type: 'button', class: 'bar', 'data-k': m.month, 'aria-label': describe(m) }, h('i'), h('span', { class: 'year' }, label));
    bar.firstChild.style.height = m.files ? `${Math.max(3, (m.files / max) * 100)}%` : '0';
    const hover = () => { tip.textContent = describe(m); };
    bar.addEventListener('focus', hover);
    bar.addEventListener('pointerenter', () => { hover(); if (dragging) span(anchor, m.month); });
    bar.addEventListener('pointerleave', restTip);
    bar.addEventListener('pointerdown', (e) => {
      if (e.button) return;
      dragging = true;
      if (!e.shiftKey || !anchor) anchor = m.month;
      if (bar.hasPointerCapture(e.pointerId)) bar.releasePointerCapture(e.pointerId);
      span(anchor, m.month);
    });
    bar.addEventListener('click', (e) => {
      if (e.detail !== 0) return; // pointer clicks are handled on pointerdown
      if (!e.shiftKey || !anchor) anchor = m.month;
      span(anchor, m.month);
    });
    return bar;
  }));
  fromInput.addEventListener('change', () => setRange(fromInput.value || null, sel.to));
  toInput.addEventListener('change', () => setRange(sel.from, toInput.value || null));
  fromInput.disabled = toInput.disabled = hasSelection();
  restTip();
  paint();
  requestAnimationFrame(() => { bars.scrollLeft = bars.scrollWidth; });
  return h('div', { class: 'chart' }, tip,
    h('div', { class: 'plot' }, h('span', { class: 'ymax' }, num(max)), bars),
    h('div', { class: 'row dates' }, h('label', null, t('from'), fromInput), h('label', null, t('to'), toInput), clear));
}

function overview() {
  return [
    h('h3', null, t('by_month')), chart(),
    h('h3', null, t('what')), chips(),
  ];
}

/* ---- browse ---- */

let observer;

function renderSelbar() {
  const bar = $('#selbar');
  if (!bar) return;
  swap(bar, hasSelection() ? h('div', { class: 'note info selnote' },
    h('div', { class: 'grow' },
      h('strong', null, [sel.files.size ? t('selected_files', { n: sel.files.size }) : null, sel.folders.size ? t('selected_folders', { n: sel.folders.size }) : null].filter(Boolean).join(' · ')),
      h('p', null, t('only_selection'))),
    h('button', { class: 'btn small', type: 'button', 'data-k': 'clear', onclick: () => { sel.files.clear(); sel.folders.clear(); renderTab(); schedulePlan(); } }, t('clear_selection'))) : null);
}

function toggle(set, key) {
  const had = hasSelection();
  if (set.has(key)) set.delete(key); else set.add(key);
  if (had !== hasSelection() && sel.tab === 'overview') renderTab(); else renderSelbar();
  schedulePlan();
}

function browser() {
  const toolbar = h('div', { class: 'row toolbar' });
  const crumbs = h('div', { class: 'crumbs' });
  const folderBox = h('ul', { class: 'folders' });
  const grid = h('div', { class: 'grid-wrap' });
  const sentinel = h('div', { class: 'sentinel' });
  let offset = 0;
  let total = Infinity;
  let busy = false;
  let run = 0;
  let day = null;
  let list = null;

  const segmented = (value, options, set) => h('div', { class: 'seg' }, options.map(([v, label]) => h('button', { type: 'button', 'data-k': `seg-${v}`, 'aria-pressed': String(value === v), onclick: () => set(v) }, label)));

  function restart() {
    run++;
    offset = 0; total = Infinity; busy = false; day = null;
    grid.replaceChildren();
    folderBox.replaceChildren();
    swap(toolbar,
      segmented(sel.mode, [['timeline', t('timeline')], ['folders', t('folders')]], (v) => { sel.mode = v; sel.folder = ''; restart(); }),
      segmented(sel.bKind, [['all', t('all')], ['photo', t('photos')], ['video', t('videos')]], (v) => { sel.bKind = v; restart(); }));
    const parts = sel.folder ? sel.folder.split('/') : [];
    swap(crumbs, sel.mode === 'folders' ? [t('root'), ...parts].map((p, i) => h('button', { type: 'button', class: 'crumb', 'data-k': `b${i}`, onclick: () => { sel.folder = parts.slice(0, i).join('/'); restart(); } }, p)) : null);
    more();
  }

  function fileCell(f) {
    const box = h('input', { type: 'checkbox', checked: sel.files.has(f.id), 'aria-label': t('select_file', { name: f.name }) });
    const cell = h('li', { class: sel.files.has(f.id) ? 'cell on' : 'cell' });
    const flip = () => { toggle(sel.files, f.id); box.checked = sel.files.has(f.id); cell.classList.toggle('on', box.checked); };
    box.addEventListener('change', flip);
    cell.append(
      h('button', { type: 'button', class: 'open', title: f.name, 'aria-label': t('preview', { name: f.name }), onclick: () => previewDialog(f, thumb(f, 'large'), () => sel.files.has(f.id), flip) }, thumb(f)),
      box,
      f.kind === 'video' ? h('span', { class: 'tag' }, icon('video', 12), bytes(f.size)) : '');
    return cell;
  }

  function folderCard(f) {
    const box = h('input', { type: 'checkbox', checked: sel.folders.has(f.path), 'aria-label': t('select_folder', { name: f.name }) });
    box.addEventListener('change', () => toggle(sel.folders, f.path));
    return h('li', null, box, h('button', { type: 'button', 'aria-label': t('open_folder_named', { name: f.name }), onclick: () => { sel.folder = f.path; restart(); } },
      icon('folder', 26), h('span', null, h('strong', null, f.name), h('small', null, `${t('n_files', { n: f.files })} · ${bytes(f.bytes)}`)), icon('chevron', 16)));
  }

  async function more() {
    if (busy || offset >= total) return;
    busy = true;
    const mine = run;
    const q = new URLSearchParams({ folder: sel.folder, recursive: sel.mode === 'timeline' ? '1' : '0', kind: sel.bKind, offset, limit: 120 });
    let data;
    try { data = await api(`/api/files?${q}`); } catch (e) { fail(e); busy = false; return; }
    if (mine !== run) return;
    total = data.total;
    if (!offset && sel.mode === 'folders') folderBox.replaceChildren(...data.folders.map(folderCard));
    for (const f of data.files) {
      const key = f.date ? f.date.slice(0, 7) : '';
      if (key !== day) {
        day = key;
        list = h('ul', { class: 'thumbs' });
        grid.append(h('h4', null, key ? date(`${key}-01`, { month: 'long', year: 'numeric' }) : t('no_date')), list);
      }
      list.append(fileCell(f));
    }
    offset += data.files.length;
    if (!data.files.length) total = offset;
    if (!offset && !(sel.mode === 'folders' && data.folders.length)) grid.replaceChildren(h('p', { class: 'muted center' }, t('no_files')));
    busy = false;
    // The observer only fires on changes, so keep filling while the end is still in view.
    if (offset < total && sentinel.getBoundingClientRect().top < innerHeight + 300) more();
  }

  observer = new IntersectionObserver((entries) => { if (entries[0].isIntersecting) more(); }, { rootMargin: '300px' });
  observer.observe(sentinel);
  restart();
  return [toolbar, crumbs, folderBox, grid, sentinel];
}

/* ---- destination and options ---- */

const safeName = (name) => name.replace(/[<>:"/\\|?*\u0000-\u001f]/g, ' ').replace(/[. ]+$/, '').trim() || 'Phone';

async function loadPlaces() {
  try { ({ places } = await api('/api/places')); } catch (e) { return fail(e); }
  if (!sel.dest) {
    const base = places.find((p) => p.kind === 'pictures') || places[0];
    sel.dest = app.settings.last_destination || (base ? joinPath(base.path, safeName(app.device.name)) : null);
  }
  setDestination(sel.dest);
}

async function setDestination(path) {
  sel.dest = path;
  destInfo = null;
  renderDest();
  schedulePlan();
  if (!path) return;
  try {
    const info = await api(`/api/destination?path=${encodeURIComponent(path)}`);
    if (sel.dest === path) { destInfo = info; renderDest(); }
  } catch (e) { fail(e); }
}

function space(free, total) {
  if (!total) return null;
  const bar = h('span', { class: 'space' }, h('i'));
  bar.firstChild.style.width = `${Math.min(100, ((total - free) / total) * 100)}%`;
  return [bar, h('small', null, t('free_of', { free: bytes(free), total: bytes(total) }))];
}

function renderDest() {
  const box = $('#dest');
  if (!box) return;
  const name = safeName(app.device.name);
  const card = (key, path, iconName, title, extra) => h('li', null, h('button', { type: 'button', class: 'place', 'data-k': key, 'aria-pressed': String(path === sel.dest), title: path, onclick: () => setDestination(path) },
    icon(iconName, 22), h('span', null, h('strong', null, title), extra)));
  const info = destInfo;
  const note = !info ? '' : !info.writable ? t('dest_ro') : info.managed ? t('dest_managed') : !info.exists ? t('dest_new') : info.empty ? t('dest_empty') : t('dest_has', { n: info.files });
  const recent = [...new Set(app.settings.recent_destinations || [])].slice(0, 3);
  swap(box,
    sel.dest ? h('div', { class: `chosen ${info && !info.writable ? 'bad' : ''}` }, icon('folder', 26), h('div', { class: 'grow' },
      h('strong', null, sel.dest.split(/[\\/]/).filter(Boolean).pop() || sel.dest), h('p', { class: 'path', id: 'dest-path' }, sel.dest), h('p', { class: 'small' }, note),
      info ? space(info.free, info.total) : null)) : null,
    info?.undoable ? h('button', { class: 'btn ghost small', type: 'button', id: 'btn-undo', 'data-k': 'undo', onclick: () => organize('undo', info.undoable) }, t('undo')) : null,
    info?.redoable ? h('button', { class: 'btn ghost small', type: 'button', id: 'btn-redo', 'data-k': 'redo', onclick: () => organize('redo', info.redoable) }, t('redo')) : null,
    h('button', { class: 'btn wide', type: 'button', id: 'btn-pick-dest', 'data-k': 'pick', onclick: async () => { const p = await pickFolder('dest'); if (p) setDestination(p); } }, icon('plus', 16), t('dest_other')),
    recent.length ? [h('h3', null, t('dest_recent')), h('ul', { class: 'places' }, recent.map((p, i) => card(`r${i}`, p, 'history', p.split(/[\\/]/).filter(Boolean).pop() || p, h('small', { class: 'path' }, p))))] : null,
    h('h3', null, t('dest_places')),
    h('ul', { class: 'places' }, places.map((p, i) => card(`p${i}`, joinPath(p.path, name), p.kind, `${placeName(p)} › ${name}`, p.kind === 'drive' || p.kind === 'pictures' ? space(p.free, p.total) : null))));
}

async function organize(action, n) {
  const destination = sel.dest;
  if (!(await confirmDialog({ title: t(`${action}_q`), body: t(`${action}_body`, { n }), yes: t(`${action}_yes`), no: t('cancel') }))) return;
  toast(t('organizing'));
  try {
    const done = await api('/api/organize', { destination, action });
    toast([t('organized', { n: done.moved }), done.missing ? t('organize_missing', { n: done.missing }) : ''].join(' ').trim());
  } catch (e) { fail(e); }
  if (sel.dest === destination) setDestination(destination);
}

const EXAMPLES = { month: '2024/2024-07/', day: '2024/2024-07-15/', year: '2024/', flat: '', original: 'DCIM/100APPLE/' };

function options() {
  const layout = app.settings.layout || 'month';
  return { layout, rename: layout !== 'original' && app.settings.rename !== false, language: document.documentElement.lang };
}

function examplePath() {
  const o = options();
  return plan?.data?.examples?.[0]?.to || `${EXAMPLES[o.layout]}${o.rename ? '2024-07-15 18.32.10 ' : ''}IMG_1234.HEIC`;
}

function advanced() {
  const o = options();
  const select = h('select', { id: 'sel-layout' }, Object.keys(EXAMPLES).map((k) => h('option', { value: k }, t(`layout_${k}`))));
  select.value = o.layout;
  const rename = h('input', { type: 'checkbox', role: 'switch', id: 'chk-rename', checked: o.rename, disabled: o.layout === 'original' });
  const why = h('p', { class: 'small muted', hidden: o.layout !== 'original' }, t('rename_off'));
  const change = (patch) => {
    saveSettings(patch);
    const next = options();
    rename.checked = next.rename;
    rename.disabled = next.layout === 'original';
    why.hidden = next.layout !== 'original';
    schedulePlan();
  };
  select.addEventListener('change', () => change({ layout: select.value }));
  rename.addEventListener('change', () => change({ rename: rename.checked }));
  return h('details', { class: 'advanced' }, h('summary', null, t('advanced')),
    h('label', { class: 'field' }, t('layout'), select),
    h('label', { class: 'switch' }, rename, h('span', null, t('rename'))), why,
    h('p', { class: 'small muted' }, t('example')), h('code', { id: 'example' }, examplePath()));
}

/* ---- plan ---- */

function schedulePlan() {
  clearTimeout(planTimer);
  planSeq++;
  plan = sel.dest ? { loading: true, data: plan?.data } : null;
  renderPlan();
  if (sel.dest) planTimer = setTimeout(makePlan, 350);
}

async function filesUnder(folder) {
  const ids = [];
  for (let offset = 0; ; ) {
    const data = await api(`/api/files?${new URLSearchParams({ folder, recursive: '1', offset, limit: 1000 })}`);
    ids.push(...data.files.map((f) => f.id));
    offset += data.files.length;
    if (!data.files.length || offset >= data.total) return ids;
  }
}

/* A hand-picked selection ignores the overview filters. Folders and single files together are sent as
   file ids, so the result is their union. */
async function filters() {
  if (!hasSelection()) return { kinds: [...sel.kinds], categories: [...sel.cats], from: sel.from, to: sel.to, folders: null, file_ids: null };
  const base = { kinds: KINDS, categories: CATS, from: null, to: null, folders: null, file_ids: null };
  if (!sel.files.size) return { ...base, folders: [...sel.folders] };
  const ids = new Set(sel.files);
  for (const folder of sel.folders) for (const id of await filesUnder(folder)) ids.add(id);
  return { ...base, file_ids: [...ids] };
}

async function makePlan() {
  const seq = planSeq;
  let next;
  try { next = { data: await api('/api/plan', { destination: sel.dest, filters: await filters(), options: options() }) }; }
  catch (e) { next = { error: errorText(e) }; }
  if (seq !== planSeq) return;
  plan = next;
  renderPlan();
  const ex = $('#example');
  if (ex) ex.textContent = examplePath();
}

function renderPlan() {
  const bar = $('#planbar');
  if (!bar) return;
  const d = plan?.data;
  const loading = plan?.loading;
  let body;
  let button = null;
  if (plan?.error) body = h('div', { class: 'grow' }, h('p', { class: 'warn' }, plan.error), h('button', { class: 'btn small', type: 'button', onclick: schedulePlan }, t('retry')));
  else if (!d) body = h('p', { class: 'grow muted' }, t(plan ? 'planning' : 'pick_dest'));
  else {
    const safe = !d.new && d.existing;
    const conflicts = d.conflicts_total ? h('details', { class: 'conflicts' }, h('summary', null, t('conflicts', { n: d.conflicts_total })),
      h('ul', { class: 'paths' }, d.conflicts.map((c) => h('li', null, t('conflict_line', { path: c.path, device: bytes(c.device_size), copied: bytes(c.copied_size) }))))) : null;
    const summary = safe
      ? h('div', { class: 'safe' }, icon('shield', 36), h('div', null, h('strong', null, t('safe_title')), h('p', null, t('safe_sub'))))
      : h('div', null,
        h('p', { class: 'plan-line', id: 'plan-line' }, d.new || d.existing
          ? [h('strong', null, t('plan_new', { n: d.new })), d.new ? ` · ${bytes(d.new_bytes)}` : '', d.existing ? h('span', { class: 'muted' }, ` · ${t('plan_existing', { n: d.existing })}`) : null]
          : t('nothing_match')),
        d.new ? h('p', { class: d.fits ? 'small muted' : 'warn' }, d.fits ? t('fits', { free: bytes(d.free) }) : t('no_fit', { need: bytes(d.new_bytes), free: bytes(d.free) })) : null);
    body = h('div', { class: 'grow' }, summary, conflicts);
    if (safe) {
      const v = verifyBlock(() => sel.dest);
      button = v.button;
      body.append(v.out);
    } else if (d.new) {
      button = h('button', { class: 'btn primary big', type: 'button', id: 'btn-copy', 'data-k': 'copy', disabled: loading || !d.fits || (destInfo && !destInfo.writable), onclick: start }, t('copy_n', { n: d.new }));
    }
  }
  bar.classList.toggle('loading', Boolean(loading));
  swap(bar, body, button);
}

async function start() {
  const btn = $('#btn-copy');
  btn.disabled = true;
  try { await api('/api/import', { plan_id: plan.data.plan_id }); }
  catch (e) { fail(e); btn.disabled = false; return; }
  const recent = [sel.dest, ...(app.settings.recent_destinations || []).filter((p) => p !== sel.dest)].slice(0, 5);
  saveSettings({ last_destination: sel.dest, recent_destinations: recent });
  copy.begin();
}

/* After a copy the plan is stale. */
export function refresh() { if (sel) { plan = null; show('choose'); schedulePlan(); } }
