import { tabs, titles, makeRows, readSettings, persist, reset, pending } from './menu.js';
import { playSound, readSound } from './shutter.js';
import { lettering } from './assets/lettering.js';

const $ = id => document.getElementById(id);
const camera = $('camera');
const nav = $('categories');
const panel = $('panel');
const dialog = $('confirm');
const state = readSettings();
let synced = persist(state);
let page = 'layers';
let cursor = 0;
let rows = [];
let picker;
const stack = [];
const icon = id => id ? `<svg class="icon" aria-hidden="true"><use href="#${id}"/></svg>` : '';

function word(text) {
  if (!text) return '';
  // Firmware-shaped UI runs, plus FDL advances for variable 8.3 names.
  const parts = Object.hasOwn(lettering, text) ? [text] : [...text];
  let width = 0;
  const paths = parts.map(part => {
    if (!Object.hasOwn(lettering, part)) throw new Error(`Missing FDL label: ${text}`);
    const [advance, d] = lettering[part];
    const shape = `<path transform="translate(${width} 0)" d="${d}"/>`;
    width += advance;
    return shape;
  });
  const size = parts.length > 1 && width > 6900 ? ' long-name' : '';
  return `<span class="word${size}"><span class="copy">${text}</span><svg aria-hidden="true" viewBox="0 0 ${width} 1000">${paths.join('')}</svg></span>`;
}

$('wordmark').innerHTML = word('Lumen');
$('restore').innerHTML = icon('reset') + word('重置');
$('restart').innerHTML = icon('power') + word('重启应用');
nav.innerHTML = Object.entries(tabs).map(([id, label]) =>
  `<button data-page="${id}">${icon(id)}${word(label)}</button>`).join('');
const navButtons = [...nav.children];

let noticeTimer;
function dismissNotice() {
  clearTimeout(noticeTimer);
  $('notice').classList.remove('show');
}
function notify(message) {
  $('notice').innerHTML = word(message);
  $('notice').classList.add('show');
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(dismissNotice, 1200);
}
function applyTheme() {
  const root = document.documentElement;
  const theme = state.dark ? 'dark' : 'light';
  if (root.dataset.theme === theme) return;
  root.dataset.theme = theme;
  document.querySelector('meta[name="theme-color"]').content = getComputedStyle(root).getPropertyValue('--canvas').trim();
  // Match the new surface on the first frame, keeping the selector slide.
  for (const animation of camera.getAnimations({ subtree: true })) {
    if (animation.transitionProperty?.endsWith('color')) animation.finish();
  }
}
function store(message) {
  applyTheme();
  synced = persist(state);
  if (!synced) notify('仅本次有效');
  else if (message) notify(message);
}

function showPage(id, subpage = false) {
  const usingKeys = document.activeElement.matches(':focus-visible');
  if (subpage) stack.push({ page, cursor });
  else stack.length = 0;
  page = id;
  cursor = 0;
  picker = null;
  render(true);
  if (subpage && usingKeys) point(cursor);
}

function back() {
  if (dialog.open) return dialog.close('cancel');
  if (picker) picker = null;
  else if (stack.length) ({ page, cursor } = stack.pop());
  else return focusRail();
  render(true);
  point(cursor);
}

function ask(message, detail, accept, done) {
  dismissNotice();
  $('prompt').innerHTML = word(message);
  $('explain').innerHTML = word(detail);
  dialog.querySelector('[value=cancel]').innerHTML = word('取消');
  dialog.querySelector('[value=ok]').innerHTML = word(accept);
  // Esc closes the dialog without a submit event. Only this explicit
  // confirmation can apply a change, even after a previous successful dialog.
  dialog.onsubmit = event => {
    event.preventDefault();
    dialog.close();
    if (event.submitter?.value === 'ok') done();
  };
  dialog.showModal();
}

function restore() {
  const prompts = {
    layers: ['重置画质处理？', '恢复原厂处理，保留录制时限设置'],
    flash: ['重置闪光提速？', '取景升频也将关闭'],
    extensions: ['重置全部增强设置？', '保留插件启停选择'],
  };
  ask(...prompts[page], '重置', () => {
    reset(state, page);
    render();
    store('已重置');
  });
}

function restart() {
  ask('应用插件更改并重启？', '仅重启模拟菜单', '重启', () => {
    state.loaded = { ...state.plugins };
    showPage('layers');
    store('已重启');
  });
}

const disabled = row => row.disabled || row.kind === 'info';
const current = () => picker ? picker.index : cursor;
const canRestart = () => page === 'mods' && pending(state);
const rowCount = () => rows.length + Number(canRestart());

function segments(row) {
  const options = row.options.map((name, i) =>
    `<button role="radio" data-option="${i}">${word(name)}</button>`).join('');
  return `<div class="row segment">
    <span class="label">${icon(row.icon)}${word(row.label)}</span>
    <span class="custom"></span>
    <div class="track" role="radiogroup" aria-label="${row.label}" style="--count:${row.options.length}">
      <i class="selection"></i>${options}
    </div>
  </div>`;
}

function value(row) {
  const arrow = row.kind === 'select' ? 'down' : row.kind === 'link' && !row.disabled ? 'right' : '';
  const meter = row.bits == null ? '' : `<span class="meter" aria-hidden="true">${[1, 2, 4, 8, 16]
    .map(bit => `<i class="${row.bits & bit ? 'on' : ''}"></i>`).join('')}</span>`;
  return `<span class="value">${meter}${word(row.value)}${icon(arrow)}</span>`;
}

function markup(row) {
  const name = icon(row.icon) + word(row.label);
  switch (row.kind) {
    case 'segment': return segments(row);
    case 'info': return `<div class="row info">${name}${value(row)}</div>`;
    case 'toggle': return `<button class="row" role="switch" aria-label="${row.label}"
      ${row.note ? `aria-description="${row.note}"` : ''} ${row.disabled ? 'disabled' : ''}>
      ${icon(row.icon)}<span class="caption">${word(row.label)}${row.note ? word(row.note) : ''}</span>
      <span class="value"></span><i class="toggle"></i></button>`;
    case 'choice': {
      const label = name + (row.selected ? icon('check') : '');
      if (picker.row.audition) {
        return `<div class="row sound-choice">
          <button class="choice" role="radio" aria-checked="${row.selected}">${label}</button>
          <button class="listen" aria-label="试听 ${row.label}">${icon('play')}${word('试听')}</button>
        </div>`;
      }
      return `<button class="row choice" role="option" aria-selected="${row.selected}">${label}</button>`;
    }
    default: return `<button class="row ${row.kind}" ${row.disabled ? 'disabled' : ''}>${name}${value(row)}</button>`;
  }
}

function render(transition = false) {
  dismissNotice();
  const root = stack[0]?.page || page;
  for (const button of navButtons) {
    if (button.dataset.page === root) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  }
  $('return').hidden = !picker && !stack.length;
  $('restore').hidden = !!picker || !(page === 'flash' || (page === 'layers' && state.loaded.layers));
  $('restart').hidden = !canRestart();
  $('heading').innerHTML = word(picker?.row.label ?? titles[page]);
  panel.dataset.view = picker ? 'options' : page;
  panel.setAttribute('role', !picker ? 'region' : picker.row.audition ? 'group' : 'listbox');
  rows = picker
    ? picker.row.options.map((label, i) => ({ kind: 'choice', label, selected: i === picker.row.index }))
    : makeRows(page, state, synced);
  if (picker?.row.audition) {
    rows.push({ kind: 'link', page: 'raw', icon: 'card', label: '选取 RAW 文件' });
  }
  if (!picker && (!rows[cursor] || disabled(rows[cursor]))) {
    cursor = Math.max(0, rows.findIndex(r => !disabled(r)));
  }
  panel.style.setProperty('--rows', Math.max(3, rows.length));
  panel.innerHTML = rows.map(markup).join('');
  rows.forEach((row, i) => {
    const el = panel.children[i];
    el.dataset.index = i;
    if (row.kind === 'segment' || row.kind === 'toggle') updateControl(el, row);
  });
  if (transition) {
    panel.classList.remove('enter');
    void panel.offsetWidth;
    panel.classList.add('enter');
  }
}

function updateControl(el, row) {
  if (row.kind === 'segment') {
    el.querySelector('.custom').innerHTML = row.index < 0 ? word(row.value) : '';
    const group = el.querySelector('.track');
    group.style.setProperty('--selected', Math.max(row.index, 0));
    group.classList.toggle('manual', row.index < 0);
    group.querySelectorAll('button').forEach((button, i) => {
      button.setAttribute('aria-checked', i === row.index);
      button.tabIndex = i === Math.max(0, row.index) ? 0 : -1;
    });
  } else if (row.kind === 'toggle') {
    el.setAttribute('aria-checked', row.checked);
    el.querySelector('.value').innerHTML = word(row.value);
    el.classList.toggle('pending', Boolean(row.value));
  } else {
    el.querySelector('.value').outerHTML = value(row);
  }
}

// A preset can update several controls at once. Keep their focus and animations.
function change(i, next) {
  const previous = rows;
  rows[i].set(next);
  store();
  rows = makeRows(page, state, synced);
  rows.forEach((row, k) => {
    const old = previous[k];
    if (row.index !== old.index || row.value !== old.value || row.checked !== old.checked) {
      updateControl(panel.children[k], row);
    }
  });
  $('restart').hidden = !canRestart();
}

function activate(i) {
  if (canRestart() && i === rows.length) return restart();
  const row = rows[i];
  if (!row || disabled(row)) return;
  if (row.page === 'raw') return $('raw').click();
  if (picker) {
    picker.row.set(i);
    back();
    store();
    return;
  }
  cursor = i;
  if (row.kind === 'select' || row.kind === 'segment') {
    picker = { row, index: Math.max(0, row.index) };
    render(true);
    point(picker.index);
  } else if (row.kind === 'toggle') change(i, !row.checked);
  else if (row.page === 'reset') restore();
  else if (row.page) showPage(row.page, true);
}

function indexOf(el) {
  const box = el.closest('[data-index]');
  return box ? Number(box.dataset.index) : -1;
}

panel.addEventListener('click', e => {
  const i = indexOf(e.target);
  if (i < 0) return;
  const button = e.target.closest('button');
  if (button?.matches('.listen')) return audition(i);
  if (button?.hasAttribute('data-option')) change(i, Number(button.dataset.option));
  else activate(i);
});
nav.addEventListener('click', e => {
  const btn = e.target.closest('button');
  if (btn) showPage(btn.dataset.page);
});
$('restore').onclick = restore;
$('restart').onclick = restart;
$('return').onclick = back;

function point(i) {
  if (picker) picker.index = i;
  else cursor = i;
  const el = panel.children[i];
  if (!el && canRestart()) $('restart').focus({ preventScroll: true });
  else if (el) {
    const focus = el.matches('button') ? el : el.querySelector('.choice, [tabindex="0"]');
    focus?.focus({ preventScroll: true });
  }
  mark(i);
}
function mark(i) {
  for (const el of panel.children) el.classList.toggle('pointed', Number(el.dataset.index) === i);
  $('restart').classList.toggle('pointed', canRestart() && i === rows.length);
}
panel.addEventListener('focusin', e => {
  const i = indexOf(e.target);
  if (i < 0) return;
  if (picker) picker.index = i;
  else cursor = i;
});
camera.addEventListener('pointerdown', () => {
  if (!picker) mark(-1);
});
document.addEventListener('focusin', e => {
  if (panel.contains(e.target) && e.target.matches(':focus-visible')) mark(current());
  else if (!panel.contains(e.target) && !picker) mark(-1);
});

function move(direction) {
  let i = current();
  const n = rowCount();
  for (let step = 0; step < n; ++step) {
    i += direction;
    if (picker && (i < 0 || i >= n)) return;
    i = (i + n) % n;
    if (i === rows.length || !disabled(rows[i])) return point(i);
  }
}
function focusRail() {
  navButtons.find(b => b.dataset.page === page).focus();
}
function category(direction) {
  const index = navButtons.findIndex(b => b.hasAttribute('aria-current'));
  const selected = navButtons[(index + direction + navButtons.length) % navButtons.length];
  showPage(selected.dataset.page);
  focusRail();
}
function adjust(i, direction) {
  const row = rows[i];
  if (!row || disabled(row)) return;
  if (row.kind === 'segment') {
    const next = row.index + direction;
    if (next < 0) return back();
    if (next < row.options.length) change(i, next);
  } else if (row.kind === 'toggle') change(i, direction > 0);
  else if (direction > 0) return activate(i);
  else return back();
  point(i);
}

document.addEventListener('keydown', e => {
  if (e.metaKey || e.altKey || e.ctrlKey) return;
  const { key, target } = e;
  const vertical = key === 'ArrowUp' || key === 'ArrowDown';
  const horizontal = key === 'ArrowLeft' || key === 'ArrowRight';
  const direction = ['ArrowUp', 'ArrowLeft'].includes(key) ? -1 : 1;
  if (dialog.open) {
    if (horizontal) dialog.querySelector(direction < 0 ? '[value=cancel]' : '[value=ok]').focus();
    return;
  }
  if (vertical || horizontal) {
    e.preventDefault();
    if (picker) move(direction);
    else if (nav.contains(target)) {
      if (vertical) category(direction);
      else if (direction > 0) point(cursor);
    } else if (vertical) move(direction);
    else if (target === document.body || target.closest('header')) {
      if (direction > 0) point(cursor);
      else back();
    } else adjust(cursor, direction);
  } else if (key === 'Escape' || key === 'Backspace') {
    e.preventDefault();
    if (key === 'Escape' && !document.fullscreenElement && camera.classList.contains('maximized')) setSize(false);
    else back();
  } else if (key === 'Enter' || key === ' ') {
    if (target.closest('header, .listen')) return;
    e.preventDefault();
    if (nav.contains(target)) {
      if (page !== target.dataset.page) showPage(target.dataset.page);
      point(cursor);
    } else if (key === ' ' && picker?.row.audition) audition(current());
    else activate(current());
  } else if (key.toLowerCase() === 'f') fullscreen();
});

let wheelTime = -Infinity;
camera.addEventListener('wheel', e => {
  if (dialog.open || e.ctrlKey || e.metaKey) return;
  e.preventDefault();
  if (performance.now() - wheelTime < 85) return;
  wheelTime = performance.now();
  const dir = Math.sign(Math.abs(e.deltaY) > Math.abs(e.deltaX) ? e.deltaY : e.deltaX);
  if (!dir) return;
  if (picker) move(dir);
  else if (nav.contains(e.target)) category(dir);
  else move(dir);
}, { passive: false });

function setSize(large) {
  dismissNotice();
  camera.classList.toggle('maximized', large);
  $('full').innerHTML = icon(large ? 'shrink' : 'expand');
  $('full').setAttribute('aria-label', large ? '退出全屏' : '进入全屏');
}
async function fullscreen() {
  if (document.fullscreenElement) await document.exitFullscreen();
  else if (camera.classList.contains('maximized')) setSize(false);
  else {
    try { await camera.requestFullscreen(); } catch { setSize(true); }
  }
}
document.addEventListener('fullscreenchange', () => setSize(!!document.fullscreenElement));
$('full').onclick = fullscreen;

$('raw').onchange = async () => {
  const file = $('raw').files[0];
  $('raw').value = '';
  if (!file) return;
  const target = picker;
  try {
    const i = await readSound(file, state.file);
    if (picker !== target) return;
    render();
    point(i);
  } catch (error) {
    notify(Object.hasOwn(lettering, error.message) ? error.message : '读取失败');
  }
};

async function audition(i) {
  if (rows[i].kind !== 'choice') return;
  try {
    await playSound(i);
    if (picker?.row.audition) notify('正在试听');
  } catch { if (picker?.row.audition) notify('无法播放'); }
}

applyTheme();
setSize(false);
render();
