import {preparePreview, showProfile, holdReference, endCompare} from './viewfinder.js';

const menus = [
  {
    tab: '色彩', icon: 'color', title: '照片格调',
    items: [
      ['标准', '自然均衡的色彩'],
      ['CineLike A2', '柔和高光，温暖肤色'],
      ['ARRI LogC3', '低反差，适合后期调色'],
    ],
    help: '选择格调可立即试色。点取景框内的「对比」，拖动分界线比较格调。按住空格可查看参考画面。点直方图切换亮度与三色通道。',
    note: '画面为模拟调色，仅供比较。'
  },
  {
    tab: '录制', icon: 'film', title: '录制规格',
    items: [
      ['4K 59.94p', 'MP4 Lite · 50 Mbps'],
      ['3.8K 29.97p', 'MP4 Lite · 原厂规格'],
    ],
    help: 'MP4 Lite 4K60 适合记录快速运动。选择 3.8K 29.97p 可回到原厂规格。',
    note: '确认后，取景框左上角会显示所选规格。'
  },
  {
    tab: '画质', icon: 'layers', title: 'ISP Clean',
    items: [
      ['关闭', '使用原厂图像处理'],
      ['Safe B1', '减少降噪与锐化'],
      ['Max B1+B2', '进一步减少平滑处理'],
    ],
    help: 'Safe B1 减少时域降噪、亮度降噪、边缘平滑、彩噪抑制和锐化。Max B1+B2 还会改变空间降噪与肤色处理，属于实验预设。',
    note: '此处只预览预设选择，照片不模拟机身图像处理。'
  },
  {
    tab: '闪光', icon: 'bolt', title: 'Flash Fast',
    items: [
      ['原厂', '保持原厂闪光节奏'],
      ['闪光连拍提速', '缩短连拍间隔'],
    ],
    help: '在闪光灯连拍时选择原厂节奏或提速。图形表示两种连拍节奏的区别。',
    note: '实际间隔取决于拍摄条件与闪光灯回电速度。'
  },
  {
    tab: '快门声', icon: 'sound', title: 'Shutter Sound',
    items: [
      ['原厂快门声', '机内电子快门声'],
      ['SD 卡快门声', '自定义电子快门声'],
    ],
    help: '选择电子快门的声音来源。机身可从 SD 卡的 /LUMIX/SHUTTER/ 目录读取自定义快门声。',
    note: '试听使用浏览器合成的示例音。'
  },
  {
    tab: '系统', icon: 'system', title: '系统',
    items: [
      ['SD 卡插件', '查看已加载的插件', 'card'],
      ['受保护设置', '带卡开机自动恢复', 'protect'],
      ['恢复默认设置', '重置本地菜单选择', 'reset'],
    ],
    help: 'Lumen 从 SD 卡加载插件。受保护的自定义设置保存在卡上，关机时回退到原厂值。',
    note: '此原型只在当前浏览器保存选择，不会读取相机或存储卡。'
  }
];

const $ = id => document.getElementById(id);
const camera = $('camera');
const tabs = $('tabs');
const content = $('content');
const roller = document.querySelector('.roller');
const system = menus.length - 1;
const defaults = [1, 0, 0, 0, 0];
const storageKey = 'lumen.menu.v1';
const icon = name => `<svg aria-hidden="true"><use href="#${name}"/></svg>`;
const wrap = (n, count) => ((n % count) + count) % count;
const saved = readChoices();
let page = 0;
let cursor = saved[page];
let detail = '';
let clean = false;
let windowView = false;
let samples = [];
let noticeTimeout;

function readChoices() {
  let stored;
  try { stored = JSON.parse(localStorage.getItem(storageKey)); } catch { /* Volatile session */ }
  return defaults.map((value, i) => {
    const key = stored?.[i];
    return Number.isInteger(key) && menus[i].items[key] ? key : value;
  });
}

function notify(message, visible = true) {
  clearTimeout(noticeTimeout);
  $('notice').textContent = message;
  $('notice').classList.toggle('show', visible);
  if (visible) noticeTimeout = setTimeout(() => $('notice').classList.remove('show'), 1350);
}

function save(message, showMessage = false) {
  try {
    localStorage.setItem(storageKey, JSON.stringify(saved));
    notify(message, showMessage);
  } catch {
    notify('已应用，仅本次有效');
  }
}

// Small graphics use the same visual language as a camera's timing display.
function graphic(row) {
  if (page === 0) return `<img alt="" src="${samples[row] || $('source').getAttribute('src')}">`;
  if (page === system) return icon(menus[page].items[row][2]).replace('<svg ', '<svg class="system-icon" ');
  const repeat = (count, draw) => Array.from({length: count}, (_, i) => draw(i)).join('');
  let drawing;
  if (page === 1) {
    drawing = repeat(row ? 2 : 4, i => `<path d="M${8 + 6*i} ${43 - 5*i}V${8 - 1.6*i}h${48 - 3*i}" opacity="${.28 + .13*i}"/>`);
    drawing += '<rect x="22" y="17" width="50" height="32" rx="3"/><path d="m42 27 10 6-10 6Z" fill="currentColor"/>';
  } else if (page === 2) {
    drawing = repeat(6, y => repeat(10, x => {
      const r = [1.25, 1.9, 2.6][row] * (.68 + Math.sin(x * .51 + y * .45) * .33);
      return `<circle cx="${x*7 + 8}" cy="${y*7+9}" r="${r}" stroke="none" fill="currentColor"/>`;
    }));
  } else if (page === 3) {
    drawing = '<path d="M4 45h72" opacity=".5"/>' + repeat(row ? 5 : 3, i => {
      const x = 7 + (row ? 15 : 30) * i;
      return `<path d="M${x} 40v-8l3-24 3 24v8"/>`;
    });
  } else {
    drawing = repeat(25, i => {
      const h = 1 + (Math.sin(i*2.2)**2 * 18 + 3) * Math.exp(-(((i - (row ? 12 : 7)) / (row ? 5 : 10))**2));
      return `<path d="M${4 + i*3} ${27-h}v${2*h}"/>`;
    });
  }
  return `<svg viewBox="0 0 80 54" aria-hidden="true">${drawing}</svg>`;
}

function renderList() {
  const menu = menus[page];
  content.innerHTML = `<div class="options" role="listbox" tabindex="0" aria-labelledby="heading" style="--count:${menu.items.length}">
    ${menu.items.map(([name, description], i) => `
      <div class="option" role="option" id="item-${i}" data-index="${i}">
        <span class="sample">${graphic(i)}</span>
        <span class="option-copy"><span class="option-name">${name}</span>
        <span class="description">${description}</span></span>
        <span class="marker"></span>
      </div>`).join('')}
  </div>`;
  refresh();
}

function refresh() {
  const menu = menus[page];
  const hasChoice = page !== system;
  const previewing = hasChoice && cursor !== saved[page];
  $('accept').classList.toggle('ready', previewing);
  const list = content.querySelector('.options');
  list.setAttribute('aria-activedescendant', 'item-' + cursor);
  Array.from(list.children).forEach((element, i) => {
    const current = cursor === i;
    const checked = saved[page] === i;
    element.classList.toggle('current', current);
    element.setAttribute('aria-selected', String(hasChoice ? checked : current));
    const marker = element.querySelector('.marker');
    marker.classList.toggle('action', previewing && current);
    if (!hasChoice) marker.innerHTML = icon('right');
    else if (checked) marker.innerHTML = icon('check');
    else marker.textContent = current ? '确认' : '';
    element.setAttribute('aria-label', menu.items[i][0] + (checked ? '，已确认' : current && hasChoice ? '，预览中' : ''));
  });
  roller.setAttribute('aria-valuemax', String(menu.items.length));
  roller.setAttribute('aria-valuenow', String(cursor + 1));
  roller.setAttribute('aria-valuetext', menu.items[cursor][0]);
  showProfile(page === 0 ? cursor : saved[0]);
  $('format').querySelector('span').textContent = menus[1].items[page === 1 ? cursor : saved[1]][0];
}

function panel() {
  $('panel').setAttribute('aria-labelledby', 'tab-' + page);
  camera.dataset.menu = menus[page].icon;
  $('heading').textContent = menus[page].title;
  $('goBack').hidden = !detail;
  $('dial').hidden = $('about').hidden = !!detail;
  $('audition').hidden = page !== 4 || !!detail;
  $('accept').hidden = !!detail;
  content.scrollTop = 0;
  if (detail) renderDetail();
  else renderList();
  updatePager();
  content.classList.remove('reveal');
  void content.offsetWidth;
  content.classList.add('reveal');
}

function openPage(index, subpage = '') {
  if (clean) return;
  page = wrap(index, menus.length);
  cursor = saved[page] ?? 0;
  detail = subpage;
  for (const [i, tab] of Array.from(tabs.children).entries()) {
    tab.setAttribute('aria-selected', String(page === i));
    tab.tabIndex = page === i ? 0 : -1;
  }
  panel();
  if (subpage) {
    showProfile(saved[0]);
    $('format').querySelector('span').textContent = menus[1].items[saved[1]][0];
  }
}

function renderDetail() {
  const pairs = rows => `<dl>${rows.map(([k,v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join('')}</dl>`;
  const menu = menus[page];
  let body;
  if (detail === 'info') {
    $('heading').textContent = menu.title;
    body = `<p>${menu.help}</p><p>${menu.note}</p>
      <h2>操作</h2><p>左右滑动切换菜单，上下滑动或转动拨轮选择。点选可预览，再点一次确认。返回可取消预览。</p>
      <p>按 Q 切换取景，F 切换全屏，Esc 返回。</p>`;
  } else if (detail === 'card') {
    $('heading').textContent = 'SD 卡插件';
    body = `<p>卡槽 1 已加载照片格调服务及以下功能插件。</p>${pairs([
      ['照片格调', 'CineLike A2'], ['照片格调', 'ARRI LogC3'], ['录制规格', 'MP4 Lite 4K60'],
      ['画质', 'ISP Clean'], ['闪光', 'Flash Fast'], ['快门声', 'Shutter Sound']
    ])}`;
  } else if (detail === 'protect') {
    $('heading').textContent = '受保护设置';
    body = `<p>带卡开机时，恢复上一次确认的选择。无卡开机时，机身使用原厂设置。</p>${pairs([
      ['照片格调', menus[0].items[saved[0]][0]],
      ['录制规格', menus[1].items[saved[1]][0]],
    ])}<h2>无卡期间</h2><p>如果你在无卡期间更改了设置，插回卡后会保留新的选择。</p>`;
  } else {
    $('heading').textContent = '恢复默认设置';
    body = '<p>重置此浏览器中的五项选择？照片格调将恢复为 CineLike A2，录制规格将恢复为 4K 59.94p。</p><button id="resetLocal">确认重置</button><button id="keepLocal">保留设置</button>';
  }
  content.innerHTML = `<div class="detail">${body}</div>`;
  if (detail === 'reset') {
    $('keepLocal').onclick = back;
    $('resetLocal').onclick = () => {
      saved.splice(0, saved.length, ...defaults);
      save('已恢复默认设置', true);
      openPage(0);
    };
  }
}

// Compact landscape displays may need a second page. Keep touch scrolling
// native and provide a page key for a single tap or a hardware-style click.
function updatePager() {
  const more = $('more');
  more.hidden = !detail || content.scrollHeight <= content.clientHeight + 1;
  if (more.hidden) return;
  const atEnd = content.scrollHeight - content.scrollTop <= content.clientHeight + 1;
  more.classList.toggle('at-end', atEnd);
  more.setAttribute('aria-label', atEnd ? '返回顶部' : '向下翻页');
}
new ResizeObserver(updatePager).observe(content);
content.addEventListener('scroll', updatePager, {passive: true});
$('more').onclick = () => {
  if ($('more').classList.contains('at-end')) content.scrollTop = 0;
  else content.scrollTop += content.clientHeight - 32;
};

function showDetail(key) {
  detail = key;
  panel();
  $('goBack').focus({preventScroll: true});
}

function confirm() {
  if (clean || detail) return;
  if (page === system) return showDetail(menus[page].items[cursor][2]);
  saved[page] = cursor;
  save('已应用 ' + menus[page].items[cursor][0]);
  refresh();
}

function select(index) {
  if (clean || detail) return;
  cursor = wrap(index, menus[page].items.length);
  refresh();
}

function back() {
  if (clean) toggleView();
  else if (detail) {
    detail = '';
    panel();
    $('panel').focus({preventScroll: true});
  } else if (endCompare()) {
    $('compareButton').focus({preventScroll: true});
  } else if (page !== system && cursor !== saved[page]) select(saved[page]);
  else toggleView();
}

tabs.innerHTML = menus.map(({tab, icon: glyph}, i) =>
  `<button type="button" role="tab" id="tab-${i}" aria-controls="panel">${icon(glyph)}${tab}</button>`
).join('');
tabs.addEventListener('click', event => {
  const tab = event.target.closest('[role=tab]');
  if (tab) openPage(Array.from(tabs.children).indexOf(tab));
});
content.addEventListener('click', event => {
  const row = event.target.closest('.option');
  if (!row) return;
  const index = Number(row.dataset.index);
  if (page === system || index === cursor) {
    cursor = index;
    confirm();
  } else {
    select(index);
  }
});
$('about').onclick = () => showDetail('info');
$('goBack').onclick = back;
$('sd').onclick = () => openPage(system, 'card');
$('format').onclick = () => openPage(1);
$('accept').onclick = confirm;
$('cancel').onclick = back;

// A pointer click should not leave Enter bound to the last arrow or tab.
// Keyboard-initiated clicks retain their focus for ordinary Tab navigation.
camera.addEventListener('click', event => {
  const control = event.target.closest('button');
  if (event.detail && !detail && !clean && control === document.activeElement) {
    $('panel').focus({preventScroll: true});
  }
});

function toggleView() {
  endCompare();
  clean = !clean;
  camera.classList.toggle('clean', clean);
  const label = clean ? '返回菜单' : '纯净取景';
  $('view').title = label + ' (Q)';
  $('view').querySelector('span').textContent = label;
  $('view').querySelector('use').setAttribute('href', clean ? '#back' : '#finder');
  if (!clean) {
    windowView = false;
    syncFullscreen();
    $('panel').focus({preventScroll: true});
  }
}
$('view').onclick = $('mobileView').onclick = toggleView;
$('monitor').addEventListener('click', () => { if (clean) toggleView(); });

function syncFullscreen() {
  const full = windowView || !!(document.fullscreenElement || document.webkitFullscreenElement);
  const label = windowView ? '退出全窗取景' : full ? '退出全屏' : '进入全屏';
  camera.classList.toggle('window-view', windowView);
  $('full').setAttribute('aria-label', label);
  $('full').title = label + ' (F)';
  $('full').querySelector('use').setAttribute('href', full ? '#shrink' : '#expand');
}
async function toggleFullscreen() {
  if (windowView) return toggleView();
  const root = document.documentElement;
  try {
    if (document.fullscreenElement || document.webkitFullscreenElement) {
      await (document.exitFullscreen || document.webkitExitFullscreen).call(document);
    } else {
      await (root.requestFullscreen || root.webkitRequestFullscreen).call(root);
    }
  } catch {
    // In embedded and restricted browsers the window is the largest surface.
    if (!clean) toggleView();
    windowView = true;
    syncFullscreen();
  }
}
$('full').onclick = toggleFullscreen;
document.addEventListener('fullscreenchange', syncFullscreen);
document.addEventListener('webkitfullscreenchange', syncFullscreen);

// A detent advances exactly one option, regardless of the input device.
const wheel = roller.querySelector('.wheel');
const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
function step(amount) {
  if (detail || clean) return;
  select(cursor + amount);
  if (!reduced.matches) {
    wheel.animate([{transform: `translateX(${Math.sign(amount)*48}px)`}, {transform: 'translateX(0)'}],
      {duration: 180, easing: 'cubic-bezier(.22,1,.36,1)'});
  }
}
$('prev').onclick = () => step(-1);
$('next').onclick = () => step(1);
let drag;
roller.addEventListener('pointerdown', event => {
  if (event.button !== 0 || !event.isPrimary) return;
  roller.setPointerCapture(event.pointerId);
  drag = {origin: event.clientX, x: event.clientX, moved: false};
});
roller.addEventListener('pointermove', event => {
  if (!drag || !event.isPrimary) return;
  const dx = event.clientX - drag.x;
  if (Math.abs(event.clientX - drag.origin) > 4) drag.moved = true;
  const detents = Math.trunc(dx / 48);
  if (detents) {
    drag.x += 48 * detents;
    select(cursor + detents);
  }
  wheel.style.transform = `translateX(${event.clientX - drag.x}px)`;
});
roller.addEventListener('pointerup', event => {
  if (!drag || !event.isPrimary) return;
  const rect = roller.getBoundingClientRect();
  if (!drag.moved) step(event.clientX < rect.left + rect.width / 2 ? -1 : 1);
  else if (Math.abs(event.clientX - drag.x) > 24) step(Math.sign(event.clientX - drag.x));
});
roller.addEventListener('lostpointercapture', () => {
  wheel.style.transform = '';
  drag = undefined;
});

let wheelTime = 0;
let wheelDelta = 0;
camera.addEventListener('wheel', event => {
  if (clean || event.ctrlKey) return;
  const horizontal = Math.abs(event.deltaX) > Math.abs(event.deltaY);
  const switchMenu = horizontal || event.shiftKey || tabs.contains(event.target);
  if (detail && !switchMenu) {
    if (!content.contains(event.target)) content.scrollTop += event.deltaY;
    return;
  }
  event.preventDefault();
  const now = performance.now();
  if (now - wheelTime < 110) return;
  wheelDelta += (horizontal ? event.deltaX : event.deltaY) * (event.deltaMode ? 30 : 1);
  if (Math.abs(wheelDelta) < 22) return;
  const direction = Math.sign(wheelDelta);
  if (switchMenu) openPage(page + direction);
  else step(direction);
  wheelDelta = 0;
  wheelTime = now;
}, {passive: false});

let swipe;
camera.addEventListener('pointerdown', event => {
  if (event.pointerType === 'mouse' || !event.isPrimary || clean || detail ||
      event.target.closest('button, input, .roller')) return;
  swipe = {x: event.clientX, y: event.clientY};
});
camera.addEventListener('pointercancel', () => { swipe = undefined; });
camera.addEventListener('pointerup', event => {
  if (!swipe || !event.isPrimary) return;
  const dx = event.clientX - swipe.x;
  const dy = event.clientY - swipe.y;
  swipe = undefined;
  if (Math.max(Math.abs(dx), Math.abs(dy)) < 36) return;
  if (Math.abs(dx) > Math.abs(dy)) openPage(page - Math.sign(dx));
  else step(-Math.sign(dy));
  // Browsers can synthesize a click after a drag on the same row.
  const suppress = e => { e.preventDefault(); e.stopImmediatePropagation(); };
  camera.addEventListener('click', suppress, {capture: true, once: true});
  setTimeout(() => camera.removeEventListener('click', suppress, true), 160);
});

document.addEventListener('keydown', event => {
  if (event.altKey || event.ctrlKey || event.metaKey) return;
  const key = event.key;
  if (key.toLowerCase() === 'f') {
    if (!event.repeat) toggleFullscreen();
    return;
  }
  if (key.toLowerCase() === 'q') {
    if (!event.repeat) toggleView();
    return;
  }
  if (key === 'Escape' || key === 'Backspace') {
    event.preventDefault();
    if (!event.repeat) back();
    return;
  }
  if (clean) return;
  if (event.target === $('split') && key.startsWith('Arrow')) return;
  if (key === 'ArrowLeft' || key === 'ArrowRight') {
    event.preventDefault();
    const direction = key === 'ArrowRight' ? 1 : -1;
    if (event.target === roller) step(direction);
    else {
      openPage(page + direction);
      if (tabs.contains(event.target)) tabs.children[page].focus();
    }
  } else if (key.toLowerCase() === 'i') {
    if (detail) back();
    else showDetail('info');
  } else if (detail) {
    if (key === 'ArrowUp' || key === 'ArrowDown') {
      event.preventDefault();
      content.scrollBy({top: key === 'ArrowUp' ? -72 : 72});
    }
  } else if (key === 'ArrowUp' || key === 'ArrowDown') {
    event.preventDefault();
    step(key === 'ArrowUp' ? -1 : 1);
    $('panel').focus({preventScroll: true});
  } else if ((key === 'Enter' || key === ' ') && event.target.matches('button:focus-visible')) {
    return;
  } else if (key === 'Enter') {
    event.preventDefault();
    if (!event.repeat) confirm();
  } else if (key === ' ') {
    event.preventDefault();
    if (!event.repeat) holdReference(true);
  }
});
document.addEventListener('keyup', event => { if (event.key === ' ') holdReference(false); });
window.addEventListener('blur', () => holdReference(false));

let audio;
$('audition').onclick = async () => {
  try {
    audio ??= new (window.AudioContext || window.webkitAudioContext)();
    await audio.resume();
    const custom = cursor === 1;
    const length = Math.round(audio.sampleRate * .16);
    const buffer = audio.createBuffer(1, length, audio.sampleRate);
    const samples = buffer.getChannelData(0);
    const clicks = custom ? [0,.045] : [0,.018,.074];
    for (const start of clicks) {
      for (let i = Math.ceil(start * audio.sampleRate); i < length; i++) {
        const t = i / audio.sampleRate - start;
        const envelope = Math.exp(-t * (custom ? 130 : 190));
        const mechanical = Math.sin(2 * Math.PI * (custom ? 480 : 1220) * t);
        samples[i] += envelope * (.16 * mechanical + (Math.random() - .5) * (custom ? .24 : .52));
      }
    }
    const source = audio.createBufferSource();
    source.buffer = buffer;
    source.connect(audio.destination);
    source.start();
  } catch { notify('浏览器无法播放声音'); }
};

openPage(0);
preparePreview(menus[0].items.map(item => item[0])).then(images => {
  samples = images;
  if (page === 0 && !detail) {
    content.querySelectorAll('.sample img').forEach((image,i) => { image.src = images[i]; });
  }
}).catch(() => notify('无法载入色彩预览'));
