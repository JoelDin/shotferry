import { t } from './i18n.js';
import { $, h, swap, icon, api, bytes, num, duration, thumbUrl, fail, errorText, announce } from './util.js';
import { confirmDialog, verifyBlock } from './dialogs.js';
import { app, show, renderSteps } from './app.js';
import * as choose from './choose.js';

let job = null;
let timer;
let arrivals = [];
let said = -1;
let shown = '';

const active = (j) => j && (j.state === 'running' || j.state === 'paused');

export function begin() {
  job = { state: 'running', phase: 'copy', files_done: 0, files_total: 0, bytes_done: 0, bytes_total: 0 };
  arrivals = [];
  said = -1;
  resume(job);
}

export function resume(first) {
  job = first;
  shown = '';
  app.copying = active(job);
  sessionStorage.setItem('shotferry-copy', '1');
  show('copy');
  poll();
}

async function poll() {
  clearTimeout(timer);
  try { job = await api('/api/import'); }
  catch (e) { if (app.view === 'copy') timer = setTimeout(poll, 1500); return; }
  const was = app.copying;
  app.copying = active(job);
  if (app.view !== 'copy') return;
  if (was !== app.copying) renderSteps();
  render();
  if (app.copying) timer = setTimeout(poll, 700);
}

const leave = (to) => { sessionStorage.removeItem('shotferry-copy'); clearTimeout(timer); to(); };

export function render() {
  if (!job) return;
  if (active(job) || job.state === 'idle') progress(); else result();
}

function progress() {
  const view = $('#view-copy');
  const key = `progress-${document.documentElement.lang}`;
  if (shown !== key) {
    shown = key;
    const stat = (id, label) => h('div', { class: 'stat' }, h('dt', null, label), h('dd', { id }));
    view.replaceChildren(h('div', { class: 'card crossing' },
      h('h1', { id: 'copy-title' }),
      h('p', { class: 'muted' }, t('copy_keep')),
      h('div', { class: 'sea', 'aria-hidden': 'true' },
        h('span', { class: 'shore left' }, icon('iphone', 40)),
        h('div', { class: 'lane' }, h('img', { src: 'ferry.svg', alt: '', class: 'ferry', id: 'ferry' })),
        h('span', { class: 'shore right' }, icon('folder', 40))),
      h('div', { class: 'progress', role: 'progressbar', 'aria-valuemin': '0', 'aria-valuemax': '100', 'aria-labelledby': 'copy-title', id: 'progress' }, h('i')),
      h('p', { class: 'percent', id: 'percent' }),
      h('dl', { class: 'stats' }, stat('s-files', t('files')), stat('s-bytes', t('data')), stat('s-speed', t('speed')), stat('s-eta', t('left'))),
      h('p', { class: 'current muted' }, h('span', null, `${t('current')}: `), h('span', { id: 's-current' })),
      h('ul', { class: 'arrivals', id: 'arrivals', 'aria-label': t('latest') }),
      h('div', { class: 'row center' }, h('button', { class: 'btn', type: 'button', id: 'btn-pause' }), h('button', { class: 'btn ghost', type: 'button', id: 'btn-cancel', onclick: cancel }, icon('close', 16), t('cancel_copy')))));
    $('#btn-pause').addEventListener('click', async () => {
      try { await api(`/api/import/${job.state === 'paused' ? 'resume' : 'pause'}`, {}); poll(); } catch (e) { fail(e); }
    });
    $('#arrivals').append(...arrivals.map(arrival));
  }
  const paused = job.state === 'paused';
  const ratio = job.bytes_total ? Math.min(1, job.bytes_done / job.bytes_total) : 0;
  const pct = Math.floor(ratio * 100);
  $('#copy-title').textContent = t(paused ? 'paused' : job.phase === 'finish' ? 'finishing' : 'copying');
  $('.crossing').classList.toggle('paused', paused);
  $('#progress').setAttribute('aria-valuenow', pct);
  $('#progress').firstChild.style.width = `${ratio * 100}%`;
  $('#ferry').style.left = `${ratio * 100}%`;
  $('#percent').textContent = `${pct} %`;
  $('#s-files').textContent = t('files_of', { done: num(job.files_done), total: num(job.files_total) }).replace(/ \S+$/, '');
  $('#s-bytes').textContent = t('bytes_of', { done: bytes(job.bytes_done), total: bytes(job.bytes_total) });
  $('#s-speed').textContent = paused || !job.speed ? '—' : `${bytes(job.speed)}/s`;
  $('#s-eta').textContent = paused ? '—' : job.eta === null || job.eta === undefined ? t('unknown_time') : duration(job.eta);
  $('#s-current').textContent = job.current || '—';
  const btn = $('#btn-pause');
  if (btn.dataset.state !== job.state) {
    btn.dataset.state = job.state;
    btn.replaceChildren(icon(paused ? 'play' : 'pause', 16), t(paused ? 'resume' : 'pause'));
  }
  const id = job.last_file_id;
  if (id !== null && id !== undefined && id !== '' && !arrivals.includes(id)) {
    arrivals = [...arrivals, id].slice(-8);
    const list = $('#arrivals');
    list.append(arrival(id));
    while (list.children.length > 8) list.firstChild.remove();
  }
  const step = paused ? -2 : Math.floor(pct / 10);
  if (step !== said) {
    said = step;
    announce(paused ? t('paused') : `${pct} %. ${t('files_of', { done: num(job.files_done), total: num(job.files_total) })}`);
  }
}

function arrival(id) {
  const img = h('img', { src: thumbUrl(id), alt: '' });
  const li = h('li', null, img);
  img.addEventListener('error', () => li.remove());
  return li;
}

async function cancel() {
  if (!(await confirmDialog({ title: t('cancel_q'), body: t('cancel_body'), yes: t('yes_stop'), no: t('keep_going') }))) return;
  try { await api('/api/import/cancel', {}); poll(); } catch (e) { fail(e); }
}

function result() {
  const key = `${job.state}-${document.documentElement.lang}`;
  if (shown === key) return;
  shown = key;
  const errors = job.errors || [];
  const nErrors = job.errors_total || errors.length;
  const title = job.state === 'cancelled' ? 'cancelled_title' : job.state === 'error' ? 'error_title' : nErrors ? 'done_errors_title' : 'done_title';
  const good = job.state === 'done' && !nErrors;
  const verify = verifyBlock(() => job.destination);
  announce(t(title));
  swap($('#view-copy'), h('div', { class: 'card result' },
    h('span', { class: `seal ${good ? 'good' : 'bad'}` }, icon(good ? 'check' : job.state === 'cancelled' ? 'pause' : 'alert', 44)),
    h('h1', null, t(title)),
    job.state === 'error' ? h('p', { class: 'warn' }, errorText({ code: job.error, detail: job.error })) : null,
    job.state === 'cancelled' ? h('p', null, t('cancelled_sub')) : null,
    h('p', { class: 'lead', id: 'done-summary' }, t('done_sum', { n: job.copied || 0, size: bytes(job.copied_bytes), time: duration(job.seconds) })),
    job.destination ? h('p', { class: 'muted' }, `${t('saved_in')} `, h('span', { class: 'path' }, job.destination)) : null,
    nErrors ? h('div', { class: 'note bad left' }, icon('alert', 22), h('div', null, h('strong', null, t('problems', { n: nErrors })),
      h('ul', { class: 'paths' }, errors.map((e) => h('li', null, `${e.path}: ${errorText(e)}`))))) : null,
    h('div', { class: 'row center' },
      h('button', { class: `btn ${job.state === 'done' ? 'primary' : ''}`, type: 'button', id: 'btn-open', onclick: () => api('/api/reveal', { path: job.destination }).catch(fail) }, icon('open', 18), t('open_folder')),
      app.summary ? verify.button : null),
    verify.out,
    h('div', { class: 'row center' },
      app.summary ? h('button', { class: `btn ${job.state === 'done' ? 'ghost' : 'primary'}`, type: 'button', id: 'btn-again', onclick: () => leave(choose.refresh) }, t(job.state === 'done' ? 'again' : 'try_again')) : null,
      h('button', { class: 'btn ghost', type: 'button', onclick: () => leave(() => show('phone')) }, t('new_phone')))));
}
