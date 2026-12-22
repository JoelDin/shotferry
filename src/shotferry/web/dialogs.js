import { t } from './i18n.js';
import { $, h, swap, icon, api, bytes, date, num, duration, fail, errorText } from './util.js';

function open(dlg, title, body, actions) {
  dlg.setAttribute('aria-label', title);
  dlg.replaceChildren(
    h('div', { class: 'dlg-head' }, h('h2', null, title),
      h('button', { class: 'iconbtn', type: 'button', 'aria-label': t('close'), title: t('close'), onclick: () => dlg.close() }, icon('close'))),
    h('div', { class: 'dlg-body' }, body),
    actions ? h('div', { class: 'dlg-foot' }, actions) : '',
  );
  if (!dlg.open) dlg.showModal();
}

export function confirmDialog({ title, body, yes, no }) {
  const dlg = $('#dlg');
  return new Promise((resolve) => {
    let answer = false;
    open(dlg, title, h('p', null, body), [
      h('button', { class: 'btn', type: 'button', autofocus: true, onclick: () => dlg.close() }, no),
      h('button', { class: 'btn danger', type: 'button', id: 'confirm-yes', onclick: () => { answer = true; dlg.close(); } }, yes),
    ]);
    dlg.addEventListener('close', () => resolve(answer), { once: true });
  });
}

export function previewDialog(file, thumbNode, selected, toggle) {
  const dlg = $('#dlg');
  const button = h('button', { class: 'btn primary', type: 'button' });
  const label = () => { button.textContent = t(selected() ? 'remove_selection' : 'add_selection'); };
  button.addEventListener('click', () => { toggle(); label(); });
  label();
  open(dlg, file.name, h('div', { class: 'preview' }, thumbNode,
    h('p', { class: 'muted' }, [file.date ? date(file.date, { dateStyle: 'long', timeStyle: 'short' }) : t('no_date'), bytes(file.size), file.folder].filter(Boolean).join(' · '))), button);
}

export async function historyDialog() {
  let imports;
  try { ({ imports } = await api('/api/history')); } catch (e) { return fail(e); }
  open($('#dlg'), t('history'), imports.length
    ? h('ul', { class: 'history' }, imports.map((i) => h('li', null,
      h('span', { class: 'badge' }, icon(i.device_kind === 'iphone' ? 'iphone' : i.device_kind === 'android' ? 'android' : i.device_kind === 'card' ? 'card' : 'folder')),
      h('div', { class: 'grow' },
        h('strong', null, i.device_name), h('span', { class: 'muted' }, ` · ${date(i.date, { dateStyle: 'medium', timeStyle: 'short' })}`),
        h('div', null, [t('n_files', { n: i.files }), bytes(i.bytes), duration(i.seconds), i.errors ? t('history_errors', { n: i.errors }) : ''].filter(Boolean).join(' · ')),
        h('div', { class: 'path muted' }, i.destination)),
      h('button', { class: 'iconbtn', type: 'button', title: t('open_folder'), 'aria-label': t('open_folder'), onclick: () => api('/api/reveal', { path: i.destination }).catch(fail) }, icon('open')))))
    : h('p', { class: 'muted' }, t('history_empty')));
}

export const placeName = (p) => (p.kind === 'drive' ? p.name : t(`place_${p.kind}`));

export function joinPath(base, name) {
  const sep = base.includes('\\') ? '\\' : '/';
  return base.endsWith(sep) ? base + name : base + sep + name;
}

/* mode: "source" | "dest". Resolves to the chosen path, or null. */
export async function pickFolder(mode, start) {
  const dlg = $('#dlg-picker');
  let places = [];
  try { ({ places } = await api('/api/places')); } catch (e) { fail(e); return null; }
  let here = null;
  let chosen = null;

  const side = h('nav', { class: 'picker-side', 'aria-label': t('places') });
  const crumbs = h('div', { class: 'crumbs' });
  const list = h('ul', { class: 'picker-list' });
  const error = h('p', { class: 'warn', role: 'alert' });
  const pathInput = h('input', { type: 'text', id: 'picker-path', 'aria-label': t('path'), spellcheck: 'false' });
  const nameInput = h('input', { type: 'text', 'aria-label': t('folder_name'), placeholder: t('folder_name') });
  const use = h('button', { class: 'btn primary', type: 'button', id: 'picker-use', onclick: () => { chosen = here.path; dlg.close(); } }, t('use_this'));
  const newForm = h('form', { class: 'row', hidden: true }, nameInput, h('button', { class: 'btn', type: 'submit' }, t('create')));
  const newButton = h('button', { class: 'btn', type: 'button', hidden: mode === 'source', onclick: () => { newForm.hidden = !newForm.hidden; if (!newForm.hidden) nameInput.focus(); } }, icon('plus', 16), t('new_folder'));
  const pathForm = h('form', { class: 'row' }, pathInput, h('button', { class: 'btn', type: 'submit' }, t('go')));

  async function go(path) {
    error.textContent = '';
    try { here = await api(`/api/browse?path=${encodeURIComponent(path)}`); } catch (e) { error.textContent = errorText(e); return; }
    pathInput.value = here.path;
    use.disabled = mode === 'dest' && !here.writable;
    const parts = here.path.split(/[\\/]/).filter(Boolean);
    const sep = here.path.includes('\\') ? '\\' : '/';
    const prefix = here.path.startsWith('/') ? '/' : '';
    swap(crumbs,
      h('button', { class: 'iconbtn', type: 'button', disabled: !here.parent || here.parent === here.path, title: t('up'), 'aria-label': t('up'), 'data-k': 'up', onclick: () => go(here.parent) }, icon('up', 18)),
      parts.map((part, i) => h('button', { class: 'crumb', type: 'button', 'data-k': `c${i}`, onclick: () => go(prefix + parts.slice(0, i + 1).join(sep) + (i === 0 && !prefix ? sep : '')) }, part)));
    swap(list, here.folders.length
      ? here.folders.map((f) => h('li', null, h('button', { type: 'button', 'data-k': f.path, onclick: () => go(f.path) }, icon('folder'), h('span', null, f.name), icon('chevron', 16))))
      : h('li', { class: 'muted empty-line' }, t('no_folders')));
    side.querySelectorAll('button').forEach((b) => b.classList.toggle('on', b.dataset.path === here.path));
  }

  side.append(...places.map((p) => h('button', { type: 'button', 'data-path': p.path, onclick: () => go(p.path) }, icon(p.kind, 18), h('span', null, placeName(p)))));
  pathForm.addEventListener('submit', (e) => { e.preventDefault(); go(pathInput.value.trim()); });
  newForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    const name = nameInput.value.trim();
    if (!name || !here) return;
    try {
      const { path } = await api('/api/mkdir', { parent: here.path, name });
      nameInput.value = '';
      newForm.hidden = true;
      go(path);
    } catch (err) { error.textContent = errorText(err); }
  });

  open(dlg, t(mode === 'source' ? 'picker_source' : 'picker_dest'),
    h('div', { class: 'picker-grid' }, side, h('div', { class: 'picker-main' }, crumbs, list, newForm, error, pathForm)),
    [newButton, h('span', { class: 'grow' }), h('button', { class: 'btn', type: 'button', onclick: () => dlg.close() }, t('cancel')), use]);
  const first = places.find((p) => p.kind === (mode === 'source' ? 'drive' : 'pictures')) || places[0];
  await go(start || first?.path || '/');
  return new Promise((resolve) => dlg.addEventListener('close', () => resolve(chosen), { once: true }));
}

export function verifyBlock(destination) {
  const out = h('div', { class: 'verify', 'aria-live': 'polite' });
  const button = h('button', { class: 'btn', type: 'button', id: 'btn-verify' }, icon('shield', 18), t('check'));
  button.addEventListener('click', async () => {
    button.disabled = true;
    out.replaceChildren(h('p', { class: 'muted' }, t('checking')));
    try {
      const v = await api('/api/verify', { destination: destination() });
      const ok = !v.missing && !v.damaged;
      out.replaceChildren(h('div', { class: `note ${ok ? 'good' : 'bad'}` }, icon(ok ? 'shield' : 'alert', 28), h('div', null,
        h('strong', null, ok ? t('verify_ok', { n: v.on_device }) : t('verify_bad', { safe: num(v.safe), total: num(v.on_device) })),
        v.missing ? h('p', null, t('verify_missing', { n: v.missing, size: bytes(v.missing_bytes) })) : null,
        v.damaged ? h('p', null, t('verify_damaged', { n: v.damaged })) : null,
        v.missing_examples?.length ? h('ul', { class: 'paths' }, v.missing_examples.map((p) => h('li', null, p))) : null)));
    } catch (e) { out.replaceChildren(h('p', { class: 'warn' }, errorText(e))); }
    button.disabled = false;
  });
  return { button, out };
}
