// Run against the static site with Playwright available in the Node environment.
const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const fs = require('node:fs');
const path = require('node:path');

const url = 'http://127.0.0.1:4173/';
const out = process.env.LUMEN_SCREENSHOTS;
if (out) fs.mkdirSync(out, { recursive: true });

// The renderer estimates Latin advances in 78 units/em. Compare against finished
// FDL output before rounding, also validating every path with the browser.
async function checkLettering(page) {
  const header = fs.readFileSync(path.resolve(__dirname, '../../mods/sd_loader/s5m2_ui_render.h'), 'utf8');
  const em = Number(header.match(/UI_FDL_EM = (\d+)/)[1]);
  const ascii = header.match(/u8 ascii\[\] = \{([\s\S]*?)\};/)[1]
    .replace(/\/\*.*?\*\//g, '').match(/\d+/g).map(Number);
  assert.equal(ascii.length, 95);
  const widths = await page.evaluate(async () => {
    const { lettering } = await import('./assets/lettering.js');
    return Object.entries(lettering).map(([label, [width, d]]) => {
      const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      path.setAttribute('d', d);
      if (!d.startsWith('M') || !path.getTotalLength()) throw new Error(label);
      return [label, width];
    });
  });
  for (const label of ['菜单主题', '亮色', '深色']) {
    assert(widths.some(([name]) => name === label), 'missing FDL run ' + label);
  }
  for (const [label, width] of widths) {
    const units = [...label].reduce((sum, ch) => sum + (ascii[ch.charCodeAt(0) - 32] ?? em), 0);
    const deviation = Math.abs(width / 1000 - units / em);
    assert(deviation <= label.length / em, label);
    if (/^[\u4e00-\u9fff]+$/.test(label)) assert.equal(width, 1000 * label.length);
  }
  console.log('FDL labels', widths.length);
}

async function test(browser, width, height, mobile, theme) {
  const page = await browser.newPage({
    viewport: { width, height }, isMobile: mobile, hasTouch: mobile,
    colorScheme: theme === 'light' ? 'dark' : 'light',
    reducedMotion: mobile ? 'reduce' : 'no-preference',
    locale: 'zh-CN', deviceScaleFactor: 1,
  });
  await page.addInitScript(() => {
    requestAnimationFrame(() => { window.initialScheme = getComputedStyle(document.documentElement).colorScheme; });
    // Verify that audition plays non-silent audio without selecting the file.
    const start = AudioBufferSourceNode.prototype.start;
    window.played = [];
    AudioBufferSourceNode.prototype.start = function (...args) {
      const samples = this.buffer.getChannelData(0);
      if (samples.some(v => Math.abs(v) > .01)) {
        window.played.push(this.context.state);
        if (this.buffer.numberOfChannels === 2) {
          window.pcm = [this.buffer.sampleRate, samples[0], this.buffer.getChannelData(1)[0]];
        }
      }
      return start.apply(this, args);
    };
  });
  const errors = [];
  page.setDefaultTimeout(3000);
  page.on('pageerror', e => errors.push(String(e)));
  page.on('request', r => {
    if (!r.url().startsWith(url) || r.resourceType() === 'font') errors.push(r.url());
  });
  page.on('response', r => { if (r.status() >= 400) errors.push(r.url()); });
  const $ = selector => page.locator(selector);
  const role = (role, name) => page.getByRole(role, { name, exact: true });
  const press = key => page.keyboard.press(key);
  const hit = target => mobile ? target.tap() : target.click();
  const tap = selector => hit($(selector));
  const category = name => tap(`[data-page="${name}"]`);
  const item = name => hit($('#panel > button').filter({ hasText: name }));
  const checked = async (target, value) => assert.equal(await target.getAttribute('aria-checked'), String(value));
  const shot = async name => {
    const file = `${width}x${height}-${theme}-${name}.png`;
    const png = await page.screenshot({ path: out && path.join(out, file) });
    // Check the actual composite, including the external iris, line art,
    // translucent shadows, outlines, gradients and the dialog backdrop.
    const tinted = await page.evaluate(async data => {
      const image = await createImageBitmap(new Blob([Uint8Array.fromBase64(data)], { type: 'image/png' }));
      const { width, height } = image;
      const ctx = new OffscreenCanvas(width, height).getContext('2d');
      ctx.drawImage(image, 0, 0);
      image.close();
      const pixels = ctx.getImageData(0, 0, width, height).data;
      for (let i = 0; i < pixels.length; i += 4) {
        if (pixels[i] !== pixels[i+1] || pixels[i] !== pixels[i+2]) {
          return { x: i / 4 % width, y: Math.floor(i / 4 / width), rgb: [...pixels.slice(i, i+3)] };
        }
      }
      return null;
    }, png.toString('base64'));
    assert.equal(tinted, null, file + ' tinted pixel ' + JSON.stringify(tinted));
  };
  const settle = () => page.evaluate(() => Promise.all(document.getAnimations().map(a => a.finished.catch(() => {}))));
  let minContrast = Infinity, minGraphic = Infinity;
  async function layout(view, keepPointer = false) {
    if (!mobile && !keepPointer) await page.mouse.move(1, 1);
    await settle();
    const box = await $('#screen').boundingBox();
    assert(Math.abs(box.width - 1.5 * box.height) < .05, JSON.stringify(box));
    assert(Math.abs(box.x + box.width / 2 - width / 2) < .1, 'horizontal centering');
    assert(Math.abs(box.y + box.height / 2 - height / 2) < .1, 'vertical centering');
    assert(box.x >= -.1 && box.y >= -.1 && box.x + box.width <= width + .1 && box.y + box.height <= height + .1);
    const { problems, contrast, graphic } = await page.evaluate(async theme => {
      const { lettering } = await import('./assets/lettering.js');
      const errors = [];
      const background = (el, pseudo) => getComputedStyle(el, pseudo).backgroundColor;
      const lcd = document.querySelector('#screen');
      const style = getComputedStyle(lcd);
      const swatch = document.createElement('span').style;
      const color = name => {
        swatch.color = style.getPropertyValue('--' + name).trim();
        return swatch.color;
      };
      const ink = color('ink'), panelColor = color('panel'), active = color('active'), raised = color('raised');
      if (style.colorScheme !== theme || style.backgroundColor !== panelColor || style.color !== ink ||
          background(document.body) !== color('canvas') ||
          document.querySelector('meta[name="theme-color"]').content !== style.getPropertyValue('--canvas').trim()) {
        errors.push('theme ' + theme);
      }
      if (theme === 'light' && (panelColor !== 'rgb(255, 255, 255)' || ink !== 'rgb(18, 18, 18)' ||
          raised !== panelColor || active !== ink || color('off') !== 'rgb(130, 130, 130)')) errors.push('light palette');
      if (theme === 'dark' && !(luminance(color('canvas')) < luminance(color('rail')) &&
          luminance(color('rail')) < luminance(panelColor) && luminance(panelColor) < .1 &&
          luminance(panelColor) < luminance(raised) && luminance(raised) < luminance(ink))) errors.push('dark surfaces');
      // Compare the FDL path fill with the rendered surface under each label.
      // The raised buttons and the recessed track use pseudo-elements.
      function surface(el) {
        const face = el.closest('.primary, #categories [aria-current]');
        if (face) return background(face, '::before');
        const track = el.closest('.track');
        if (track) {
          if (el.closest('[aria-checked=true]')) return background(track.querySelector('.selection'));
          const hover = background(el.closest('button'), '::before');
          return hover === 'rgba(0, 0, 0, 0)' ? background(track, '::before') : hover;
        }
        const row = el.closest('.row:not(.segment)');
        if (row && background(row, '::before') !== 'rgba(0, 0, 0, 0)') return background(row, '::before');
        return background(el.closest('header, nav, dialog, #screen'));
      }
      function luminance(rgb) {
        const [r, g, b] = rgb.match(/\d+/g).map(channel => {
          const s = Number(channel) / 255;
          return s <= .04045 ? s / 12.92 : ((s + .055) / 1.055) ** 2.4;
        });
        return .2126 * r + .7152 * g + .0722 * b;
      }
      function ratio(fg, bg) {
        const a = luminance(fg), b = luminance(bg);
        return (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
      }
      let contrast = Infinity, graphic = Infinity;
      function checkGraphic(fg, bg, label) {
        const value = ratio(fg, bg);
        if (!(value >= 3)) errors.push(label + ' contrast ' + value);
        graphic = Math.min(graphic, value);
      }
      for (const name of ['panel', 'rail', 'control', 'focus', 'raised', 'hover', 'off']) {
        checkGraphic(active, color(name), 'active on ' + name);
      }
      for (const name of ['panel', 'focus', 'hover']) checkGraphic(color('off'), color(name), 'off on ' + name);
      for (const name of ['rail', 'control', 'raised']) checkGraphic(color('edge'), color(name), 'edge on ' + name);
      const doc = document.documentElement;
      if (doc.scrollWidth > innerWidth || doc.scrollHeight > innerHeight) errors.push('page overflow');
      const screen = document.querySelector('#screen').getBoundingClientRect();
      const header = document.querySelector('header').getBoundingClientRect();
      if (header.height < 26 || header.height > Math.max(26, screen.height * .12) + .1) errors.push('header height');
      const panel = document.querySelector('#panel').getBoundingClientRect();
      if (Math.abs(panel.top - header.bottom) > .1 || Math.abs(panel.bottom - screen.bottom) > .1) errors.push('panel gap');
      for (const el of document.querySelectorAll('header button, header img, header .word, header .icon')) {
        const r = el.getBoundingClientRect();
        if (!r.height) continue;
        if (Math.abs(r.top + r.height / 2 - header.top - header.height / 2) > .5) errors.push('header alignment ' + el.outerHTML.slice(0, 50));
        if (el.matches('button') && (r.width < 38 || r.height < header.height - .1)) errors.push('hit area ' + el.id);
      }
      const rail = document.querySelectorAll('#categories button');
      if (rail.length !== 4) errors.push('rail count');
      if (document.querySelectorAll('#categories [aria-current="page"]').length !== 1) errors.push('rail selection');
      for (const button of rail) {
        if (Math.abs(button.getBoundingClientRect().height - panel.height / 4) > .1) errors.push('rail target');
        const marker = getComputedStyle(button, '::before');
        const selected = button.hasAttribute('aria-current');
        if (selected && (marker.opacity !== '1' || marker.backgroundColor !== raised || getComputedStyle(button).color !== ink)) {
          errors.push('rail indicator ' + button.textContent);
        }
        if (selected && (marker.outlineStyle !== 'solid' || marker.outlineColor !==
            (button.matches(':focus-visible') ? active : color('edge')))) errors.push('rail outline');
      }
      for (const track of document.querySelectorAll('.track')) {
        const selected = track.querySelector('[aria-checked=true]');
        const face = track.querySelector('.selection');
        if (!selected) {
          if (getComputedStyle(face).opacity !== '0') errors.push('custom preset highlight');
          continue;
        }
        const tile = face.getBoundingClientRect();
        const target = selected.getBoundingClientRect();
        if (getComputedStyle(face).outlineColor !== color('edge') || getComputedStyle(face).outlineStyle !== 'solid')
          errors.push('segment outline');
        if (background(face) !== raised || luminance(background(track, '::before')) >= luminance(raised) ||
            Math.abs(tile.x - target.x) > .1 || Math.abs(tile.width - target.width) > .1 ||
            tile.top <= target.top || tile.bottom >= target.bottom) errors.push('segment ' + selected.textContent);
      }
      for (const toggle of document.querySelectorAll('.toggle')) {
        const on = toggle.closest('[role=switch]').getAttribute('aria-checked') === 'true';
        const thumb = getComputedStyle(toggle, '::before');
        checkGraphic(thumb.backgroundColor, background(toggle), 'switch thumb');
        if (background(toggle) !== (on ? active : color('off')) || thumb.backgroundColor !== (on ? panelColor : color('thumb')) ||
            (new DOMMatrix(thumb.transform).m41 > 0) !== on) errors.push('switch ' + toggle.parentElement.textContent);
      }
      for (const el of document.querySelectorAll('#panel .row')) {
        const r = el.getBoundingClientRect();
        if (r.height < 28 || r.bottom > panel.bottom + .1 || r.top < panel.top - .1) errors.push('row ' + el.textContent);
      }
      for (const icon of document.querySelectorAll('.icon')) {
        if (icon.getBoundingClientRect().height)
          checkGraphic(getComputedStyle(icon).stroke, surface(icon), icon.querySelector('use').getAttribute('href'));
      }
      const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      while (walker.nextNode()) {
        const text = walker.currentNode;
        if (text.data.trim() && !text.parentElement.matches('.copy')) errors.push('non-FDL text ' + text.data);
      }
      const sizes = new Set();
      const boxes = [];
      for (const el of document.querySelectorAll('.word')) {
        const r = el.getBoundingClientRect();
        const text = el.textContent;
        const parts = lettering[text] ? [text] : [...text];
        const paths = el.querySelectorAll('svg path');
        const width = parts.reduce((sum, part) => sum + lettering[part][0], 0);
        if (paths.length !== parts.length || parts.some((p, i) => paths[i].getAttribute('d') !== lettering[p][1]) ||
            el.querySelector('svg')?.viewBox.baseVal.width !== width) errors.push('FDL ' + text);
        if (!r.height || el.closest('#notice:not(.show)')) continue;
        const fg = getComputedStyle(el.querySelector('svg')).fill;
        const bg = surface(el);
        const value = ratio(fg, bg);
        if (value < 4.5) errors.push('contrast ' + text + ' ' + value);
        contrast = Math.min(contrast, value);
        const primary = el.closest('.primary');
        if (primary && (fg !== panelColor || bg !== (primary.matches(':hover') && matchMedia('(hover: hover)').matches
            ? color('primary-hover') : active))) errors.push('primary ' + text);
        if (el.closest('#notice')) continue;
        if (r.height < 12.99) errors.push('small ' + el.textContent);
        if (!el.closest('.brand')) sizes.add(r.height);
        if (!el.querySelector('svg path')?.getTotalLength()) errors.push('empty ' + el.textContent);
        if (r.left < screen.left - 1 || r.top < screen.top - 1 ||
            r.right > screen.right + 1 || r.bottom > screen.bottom + 1) errors.push('clipped ' + el.textContent);
        if (!el.closest('dialog')) {
          for (const [box, name] of boxes) {
            if (Math.min(box.right, r.right) - Math.max(box.left, r.left) > .5 &&
                Math.min(box.bottom, r.bottom) - Math.max(box.top, r.top) > .5) {
              errors.push(name + ' overlaps ' + el.textContent);
            }
          }
          boxes.push([r, el.textContent]);
        }
      }
      if (sizes.size > 3) errors.push([...sizes]);
      return { problems: errors, contrast, graphic };
    }, theme);
    assert.deepEqual(problems, [], theme + ' ' + view);
    minContrast = Math.min(minContrast, contrast);
    minGraphic = Math.min(minGraphic, graphic);
    assert.deepEqual(errors, []);
    await shot(view);
    return box;
  }
  const wheel = async (target, delta) => {
    await target.hover();
    await page.waitForTimeout(100);
    await page.mouse.wheel(0, delta);
    await page.waitForTimeout(65);
  };
  await page.goto(url);
  if (width === 1440 && theme === 'light') await checkLettering(page);
  const sw = name => role('switch', name);
  const radio = name => role('radio', name);
  const selected = name => checked(radio(name), true);
  const themeName = theme === 'light' ? '亮色' : '深色';
  const opposite = theme === 'light' ? '深色' : '亮色';
  const checkTheme = async name => {
    await selected(name);
    const dark = name === '深色';
    assert.equal(await $('html').getAttribute('data-theme'), dark ? 'dark' : 'light');
    assert.equal(await page.evaluate(() => JSON.parse(localStorage.getItem('lumen.menu.v3')).dark), dark);
  };
  const label = () => $('#panel').textContent();
  const accept = async () => {
    await tap('#confirm [value=ok]');
    await $('#confirm').waitFor({ state: 'hidden' });
  };
  const cancel = async () => {
    await tap('#confirm [value=cancel]');
    await $('#confirm').waitFor({ state: 'hidden' });
  };

  // Open a fresh profile in the opposite OS scheme. Exercise the real controls
  // to establish a saved dark preference before testing the entire menu.
  assert.equal(await $('html').getAttribute('data-theme'), 'light');
  if (theme === 'dark') {
    await category('display');
    await checkTheme('亮色');
    await hit(radio('深色'));
    await checkTheme('深色');
    await page.reload();
  }
  await selected('Safe B1');
  const box = await layout('quality');
  assert.equal(await page.evaluate(() => window.initialScheme), theme, 'theme before first paint');
  assert.deepEqual(await $('#categories button').allTextContents(), ['画质', '拍摄', '显示', '扩展']);
  assert.equal(await $('#camera > :not(#screen):not([hidden])').count(), 0);
  assert.equal(await $('#settings').count(), 0);
  assert.equal(await page.evaluate(() => document.fonts.size), 0);
  if (mobile) assert.equal(await page.evaluate(() => document.getAnimations().length), 0);
  if (width === 1440) {
    assert.deepEqual([box.width, box.height], [960, 640]);
    assert.equal((await $('header').boundingBox()).height, 64);
    assert.equal((await $('#categories button').first().boundingBox()).height, 144);
  }
  assert.match(await label(), /基础处理5 \/ 5进阶处理0 \/ 5/);
  if (!mobile) {
    await radio('Max B1+B2').hover();
    await layout('segment-hover', true);
    await sw('切换模式时保持设置').hover();
    await layout('switch-hover', true);
  }
  await hit(radio('Max B1+B2'));
  assert.equal(await $('.meter .on').count(), 10);
  await press('ArrowLeft');
  await selected('Safe B1');
  await layout('segment-focus');
  await press('Enter');
  await press('ArrowDown');
  await layout('option-focus');
  await press('Escape');
  await selected('Safe B1');
  await item('基础处理');
  await layout('basic');
  assert.equal(await $('[role=switch][aria-checked=true]').count(), 5);
  await hit(sw('关闭亮度降噪'));
  await tap('#return');
  assert.equal(await $('.meter .on').count(), 4);
  assert.equal(await $('.custom:visible').textContent(), '自定义');
  await layout('custom');
  await item('进阶处理');
  await layout('extra');
  await hit(sw('最大化 3DNR 权重'));
  await press('Escape');
  assert.match(await label(), /基础处理4 \/ 5进阶处理1 \/ 5/);
  await hit(radio('Safe B1'));
  const reassert = sw('切换模式时保持设置');
  await hit(reassert);
  await checked(reassert, false);
  await press('ArrowRight');
  await checked(reassert, true);
  await tap('#restore');
  await layout('reset-quality');
  await press('ArrowRight');
  await layout('confirm-focus');
  if (!mobile) {
    await $('#confirm [value=ok]').hover();
    await page.mouse.down();
    await layout('confirm-pressed', true);
    await page.mouse.move(1, 1);
    await page.mouse.up();
  }
  await cancel();
  await selected('Safe B1');
  await press('Escape');
  await press('ArrowDown');
  assert.equal(await $('#heading').textContent(), '拍摄增强');
  await layout('rail-focus');
  await press('ArrowRight');
  await layout('shoot');
  assert(await $('#restore').isHidden());
  await hit(sw('解除 6K 录制时限'));
  await item('闪光提速');
  assert.deepEqual(await $('#panel > .row').evaluateAll(rows => rows.map(row => row.querySelector('.word').textContent)),
    ['提速预设', '帘幕下限', '连拍快通道', '同步复用', '取景升频']);
  await item('提速预设');
  await wheel($('#panel'), 120);
  await layout('presets');
  await press('Enter');
  await selected('14 ms');
  await selected('连拍');
  await checked(sw('连拍快通道'), true);
  await item('取景升频');
  assert.deepEqual(await $('[role=option]').allTextContents(), ['关闭', 'LCD 120 Hz', 'LCD + EVF 120 Hz']);
  await hit(role('option', 'LCD 120 Hz'));
  await item('取景升频');
  await layout('boost');
  await hit(role('option', 'LCD + EVF 120 Hz'));
  await category('display');
  const hud = sw('连拍帧率显示');
  assert.equal(await $('#heading').textContent(), '显示辅助');
  assert.equal(await $('#panel > .row').count(), 2);
  assert.deepEqual(await role('radiogroup', '菜单主题').getByRole('radio').allTextContents(), ['亮色', '深色']);
  await checkTheme(themeName);
  assert(await $('#restore').isHidden());
  await checked(hud, false);
  await layout('display-off');
  await hit(hud);
  await checked(hud, true);
  await layout('display');
  await press('ArrowDown');
  await press(theme === 'light' ? 'ArrowRight' : 'ArrowLeft');
  await checkTheme(opposite);
  await checked(hud, true);
  await press('Enter');
  assert.deepEqual(await $('[role=option]').allTextContents(), ['亮色', '深色']);
  await press('Escape');
  await checkTheme(opposite);
  await press('Enter');
  await hit(role('option', themeName));
  await checkTheme(themeName);
  await page.reload();
  await category('display');
  await checkTheme(themeName);
  await checked(hud, true);
  await category('shoot');
  await item('闪光提速');
  await hit(radio('17 ms'));
  assert.match(await label(), /自定义/);
  await hit(radio('14 ms'));
  await hit(radio('关'));
  await hit(sw('连拍快通道'));
  await item('提速预设');
  await hit(role('option', '原厂'));
  assert.match(await label(), /LCD \+ EVF 120 Hz/);
  await item('提速预设');
  await hit(role('option', 'SAFE'));
  await layout('flash');
  await tap('#restore');
  await layout('reset-flash');
  await accept();
  await selected('17 ms');
  assert.match(await label(), /取景升频关闭/);
  await category('display');
  await checked(hud, true);
  await category('shoot');
  await item('闪光提速');
  await item('提速预设');
  await hit(role('option', 'SAFE'));
  await tap('#return');
  await item('自定义快门声');
  await layout('sounds');
  await hit(role('button', '试听 SOFT.RAW'));
  await page.waitForFunction(() => window.played.length === 1);
  assert.deepEqual(await page.evaluate(() => window.played), ['running']);
  await selected('原厂默认');
  await tap('#return');
  assert.match(await label(), /原厂默认/);
  await item('自定义快门声');
  await press('ArrowDown');
  await press('Enter');
  assert.match(await label(), /CLICK\.RAW/);
  await item('自定义快门声');
  const pickFile = async (name, buffer) => {
    const chooser = page.waitForEvent('filechooser');
    await item('选取 RAW 文件');
    await (await chooser).setFiles({ name, buffer, mimeType: 'application/octet-stream' });
  };
  await pickFile('WAV.RAW', Buffer.from('RIFFtest'));
  await page.waitForFunction(() => document.querySelector('#notice').textContent === '请选择无文件头的 PCM');
  await selected('CLICK.RAW');
  const samples = Buffer.alloc(4800);
  samples.writeInt16LE(16384, 0);
  samples.writeInt16LE(-8192, 2);
  await pickFile('wwwwwwww.raw', samples);
  await radio('WWWWWWWW.RAW').waitFor();
  await hit(role('button', '试听 WWWWWWWW.RAW'));
  await page.waitForFunction(() => !!window.pcm);
  assert.deepEqual(await page.evaluate(() => window.pcm), [48000, .5, -.25]);
  await selected('CLICK.RAW');
  await layout('raw');
  await hit(radio('WWWWWWWW.RAW'));
  await layout('raw-selected');
  await page.reload();
  await category('shoot');
  assert.match(await label(), /原厂默认/);
  await item('自定义快门声');
  await hit(radio('CLICK.RAW'));
  await page.reload();
  await category('shoot');
  await checked(sw('解除 6K 录制时限'), true);
  assert.match(await label(), /SAFE.*CLICK\.RAW/);
  await category('layers');
  await tap('#restore');
  await accept();
  await selected('原厂');
  await category('shoot');
  await checked(sw('解除 6K 录制时限'), true);
  await category('extensions');
  await layout('extensions');
  for (const [name, view] of [['受保护设置', 'guard'], ['运行状态与诊断', 'status']]) {
    await item(name);
    await layout(view);
    assert.equal(await $('#panel button').count(), 0);
    await tap('#return');
  }

  await item('SD 插件管理');
  const modules = ['CineLike A2', 'ARRI LogC3', 'MP4 Lite 4K60', 'ISP Clean', 'Flash Fast', 'Shutter Sound'];
  await layout('plugins');
  assert(await $('#restart').isHidden());
  for (const name of modules) {
    await hit(sw(name));
    await checked(sw(name), false);
    assert.match(await sw(name).textContent(), /重启关闭/);
  }
  await layout('pending');
  await tap('#restart');
  await layout('restart');
  await cancel();
  await page.reload();
  // A browser reload alone must not apply pending changes.
  await selected('原厂');
  await category('display');
  assert(await hud.isEnabled());
  await checked(hud, true);
  await category('extensions');
  assert.match(await label(), /待重启/);
  await item('运行状态与诊断');
  assert.match(await label(), /6 \/ 6.*待重启/);
  await tap('#return');
  await item('SD 插件管理');
  await tap('#restart');
  await accept();
  await layout('inactive');
  assert.match(await label(), /ISP Clean未启用/);
  await category('shoot');
  await layout('inactive-shoot');
  assert.equal(await $('#panel button:disabled').count(), 3);
  await category('display');
  await layout('inactive-display');
  assert(await hud.isDisabled());
  await checked(hud, false);
  assert.match(await hud.textContent(), /需启用 Flash Fast/);
  await press('ArrowRight');
  assert.equal(await $('#panel :focus').textContent(), themeName);
  await hit(radio(opposite));
  await checkTheme(opposite);
  await hit(radio(themeName));
  await checkTheme(themeName);
  await press('ArrowDown');
  assert.match(await $('#panel :focus').textContent(), /SD 插件管理/);
  await item('SD 插件管理');
  await hit(sw('Flash Fast'));
  await tap('#return');
  await layout('pending-display');
  assert(await hud.isDisabled());
  assert.match(await hud.textContent(), /重启后启用 Flash Fast/);
  await item('SD 插件管理');
  for (const name of modules) {
    if (name !== 'Flash Fast') await hit(sw(name));
    assert.match(await sw(name).textContent(), /重启启用/);
  }
  await layout('enable');
  await press('ArrowDown');
  assert.equal(await page.evaluate(() => document.activeElement.id), 'restart');
  await press('Enter');
  await accept();
  await category('display');
  assert(await hud.isEnabled());
  await checked(hud, true);
  await category('shoot');
  assert.match(await label(), /SAFE.*CLICK\.RAW/);
  await category('extensions');
  await item('SD 插件管理');
  await hit(sw('MP4 Lite 4K60'));
  await tap('#return');
  await item('重置增强设置');
  await layout('reset-all');
  await press('Escape');
  await category('shoot');
  assert.match(await label(), /SAFE.*CLICK\.RAW/);
  await category('extensions');
  await item('重置增强设置');
  await accept();
  await item('SD 插件管理');
  await checked(sw('MP4 Lite 4K60'), false);
  assert.match(await label(), /重启关闭/);
  await hit(sw('MP4 Lite 4K60'));
  assert(await $('#restart').isHidden());
  await category('shoot');
  await checked(sw('解除 6K 录制时限'), false);
  assert.match(await label(), /闪光提速原厂.*原厂默认/);
  await category('layers');
  await selected('原厂');
  await press('Escape');
  await press('ArrowDown');
  await press('ArrowDown');
  assert.equal(await $('#categories [aria-current]').textContent(), '显示');
  await press('ArrowRight');
  await checkTheme(themeName);
  await checked(hud, false);
  await press('Enter');
  await checked(hud, true);
  await press('ArrowLeft');
  await checked(hud, false);
  await wheel($('#categories'), 120);
  assert.equal(await $('#categories [aria-current]').textContent(), '扩展');
  await category('layers');
  if (mobile) await tap('#full');
  else await press('f');
  await $('#camera.maximized').waitFor();
  await layout('fullscreen');
  await tap('#full');
  await $('#camera.maximized').waitFor({ state: 'detached' });
  const restored = await $('#screen').boundingBox();
  assert.equal(restored.width, box.width);
  assert.equal(restored.height, box.height);
  assert.deepEqual(errors, []);
  console.log('PASS', theme, width, height, 'LCD', box.width, box.height, 'R=G=B',
    'min text', minContrast.toFixed(2), 'min graphic', minGraphic.toFixed(2));
  await page.close();
}

async function checkThemeStorage(browser) {
  const page = await browser.newPage({ colorScheme: 'dark' });
  // An existing profile has camera settings but no theme preference.
  await page.addInitScript(() => {
    localStorage.setItem('lumen.menu.v3', JSON.stringify({ flash: { hud: true }, isp: { mask: 1023 } }));
  });
  await page.goto(url);
  assert.equal(await page.locator('html').getAttribute('data-theme'), 'light');
  await page.locator('[data-page=display]').click();
  await page.getByRole('radio', { name: '深色' }).click();
  const saved = await page.evaluate(() => JSON.parse(localStorage.getItem('lumen.menu.v3')));
  assert.deepEqual([saved.dark, saved.flash.hud, saved.isp.mask], [true, true, 1023]);
  await page.close();

  const temporary = await browser.newPage();
  await temporary.addInitScript(() => {
    Object.defineProperty(window, 'localStorage', { get() { throw new DOMException('Storage blocked', 'SecurityError'); } });
  });
  await temporary.goto(url);
  await temporary.locator('[data-page=display]').click();
  await temporary.getByRole('radio', { name: '深色' }).click();
  assert.equal(await temporary.locator('#notice.show').textContent(), '仅本次有效');
  await temporary.locator('[data-page=layers]').click();
  assert.equal(await temporary.locator('html').getAttribute('data-theme'), 'dark');
  await temporary.reload();
  assert.equal(await temporary.locator('html').getAttribute('data-theme'), 'light');
  await temporary.close();
  console.log('PASS theme storage migration and session fallback');
}

(async () => {
  const option = process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {};
  const browser = await chromium.launch({ headless: true, ...option });
  try {
    console.log('Chromium', browser.version());
    await checkThemeStorage(browser);
    for (const config of [[1440, 900, false], [390, 844, true], [320, 568, true], [844, 390, true]]) {
      for (const theme of ['light', 'dark']) await test(browser, ...config, theme);
    }
  } finally { await browser.close(); }
})();
