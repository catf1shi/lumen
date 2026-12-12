// Browser model of Lumen controls. Native photo styles and recording formats
// only appear as loadable modules here. They are selected by the camera.
import { sounds, isLocal } from './shutter.js';

export const tabs = { layers: '画质', shoot: '拍摄', display: '显示', extensions: '扩展' };
export const titles = {
  layers: 'ISP Clean', basic: '基础处理', extra: '进阶处理',
  shoot: '拍摄增强', flash: '闪光提速', display: '显示辅助', extensions: '扩展管理',
  mods: 'SD 插件管理', guard: '受保护设置', status: '运行状态与诊断',
};

const modules = {
  cine: 'CineLike A2', log: 'ARRI LogC3', video: 'MP4 Lite 4K60',
  layers: 'ISP Clean', flash: 'Flash Fast', sound: 'Shutter Sound',
};
const ids = Object.keys(modules);
const allEnabled = Object.fromEntries(ids.map(id => [id, true]));
const ispMasks = [0, 31, 1023];
const stock = {
  isp: { mask: 0, reassert: true },
  flash: { curtain: 0, fast: false, sync: 0, boost: 0, hud: false },
  file: 0, extended: false,
};
const storageKey = 'lumen.menu.v3';

export function readSettings() {
  const state = structuredClone(stock);
  state.dark = false; // Appearance survives resets of camera enhancements.
  state.isp.mask = ispMasks[1]; // First visit demonstrates Safe B1.
  state.plugins = { ...allEnabled };
  state.loaded = { ...allEnabled };
  let saved;
  try { saved = JSON.parse(localStorage.getItem(storageKey)); } catch { return state; }
  const limits = { mask: 1023, curtain: 1, sync: 1, boost: 2, file: sounds.length - 1 };
  function restore(target, source) {
    for (const [key, original] of Object.entries(target)) {
      const value = source?.[key];
      if (typeof original === 'object') restore(original, value);
      if (typeof original === 'boolean' && typeof value === 'boolean') target[key] = value;
      if (typeof original === 'number' && Number.isInteger(value) && value >= 0 && value <= limits[key]) {
        target[key] = value;
      }
    }
  }
  restore(state, saved);
  return state;
}

export function persist(state) {
  try {
    localStorage.setItem(storageKey, JSON.stringify(isLocal(state.file) ? { ...state, file: 0 } : state));
    return true;
  } catch { return false; }
}

// Resetting enhancements never changes which modules will run on restart.
export function reset(state, scope) {
  if (scope === 'layers') state.isp = { ...stock.isp };
  // Flash Fast stores the HUD setting, but it belongs to the Display page.
  if (scope === 'flash') state.flash = { ...stock.flash, hud: state.flash.hud };
  if (scope === 'extensions') Object.assign(state, structuredClone(stock));
}

const info = (icon, label, value) => ({ kind: 'info', icon, label, value });
const link = (icon, label, page, value) => ({ kind: 'link', icon, label, page, value });
const toggle = (icon, label, obj, key, value) => ({
  kind: 'toggle', icon, label, value, checked: obj[key], set: on => { obj[key] = on; },
});
const choice = (kind, icon, label, options, index, set) => ({
  kind, icon, label, options, index, set, value: options[index] ?? '自定义',
});
const unavailable = (icon, label) => ({ ...link(icon, label, null, '未启用'), disabled: true });
const count = mask => [1, 2, 4, 8, 16].filter(bit => bit & mask).length;
export const pending = state => ids.some(id => state.plugins[id] !== state.loaded[id]);

export function makeRows(page, state, synced) {
  const { isp, flash, plugins, loaded } = state;
  const running = ids.filter(id => loaded[id]).length + ' / 6';
  const syncStatus = synced ? '自动同步' : '仅本次';
  const manage = link('card', titles.mods, 'mods', pending(state) ? '待重启' : running);
  const flags = flash.curtain + 2 * Number(flash.fast) + 4 * flash.sync;
  const flashMode = choice('select', 'flash', '提速预设', ['原厂', 'SAFE'], [0, 7].indexOf(flags), i => {
    // SAFE only covers curtain, FastLane and burst handshake reuse.
    Object.assign(flash, { curtain: i, fast: !!i, sync: i });
  });

  function group(icon, id, bits) {
    return { ...link(icon, titles[id], id, count(bits) + ' / 5'), bits };
  }
  function switches(labels, offset) {
    return labels.map((label, i) => {
      const bit = 1 << (offset + i);
      return {
        kind: 'toggle', label, checked: Boolean(isp.mask & bit),
        set: on => { isp.mask = on ? isp.mask | bit : isp.mask & ~bit; },
      };
    });
  }

  switch (page) {
    case 'layers':
      if (!loaded.layers) return [info('power', modules.layers, '未启用'), manage];
      return [
        choice('segment', 'adjust', '处理预设', ['原厂', 'Safe B1', 'Max B1+B2'],
          ispMasks.indexOf(isp.mask), i => { isp.mask = ispMasks[i]; }),
        group('basic', 'basic', isp.mask),
        group('chip', 'extra', isp.mask >> 5),
        toggle('protect', '切换模式时保持设置', isp, 'reassert'),
      ];
    case 'basic':
      return switches(['关闭时域降噪', '关闭亮度降噪', '关闭边缘平滑', '关闭彩噪抑制', '关闭三频锐化'], 0);
    case 'extra':
      return switches(['关闭空间降噪', '关闭高光阴影彩噪抑制', '关闭肤色平滑', '关闭边缘点噪滤镜', '最大化 3DNR 权重'], 5);
    case 'shoot': {
      const rows = [
        loaded.flash ? link('flash', titles.flash, 'flash', flashMode.value) : unavailable('flash', titles.flash),
        loaded.sound
          ? { ...choice('select', 'sound', '自定义快门声', sounds, state.file, i => { state.file = i; }), audition: true }
          : unavailable('sound', '自定义快门声'),
        loaded.layers
          ? { ...toggle('timer', '解除 6K 录制时限', state, 'extended'), note: '5.9K / 6K  25p、30p' }
          : unavailable('timer', '解除 6K 录制时限'),
      ];
      if (rows.some(row => row.disabled)) rows.push(manage);
      return rows;
    }
    case 'flash':
      return [
        flashMode,
        choice('segment', 'timer', '帘幕下限', ['17 ms', '14 ms'], flash.curtain, i => { flash.curtain = i; }),
        toggle('speed', '连拍快通道', flash, 'fast'),
        choice('segment', 'link', '同步复用', ['关', '连拍'], flash.sync, i => { flash.sync = i; }),
        choice('select', 'display', '取景升频', ['关闭', 'LCD 120 Hz', 'LCD + EVF 120 Hz'],
          flash.boost, i => { flash.boost = i; }),
      ];
    case 'display': {
      const hud = toggle('burst', '连拍帧率显示', flash, 'hud');
      const theme = choice('segment', 'theme', '菜单主题', ['亮色', '深色'],
        Number(state.dark), i => { state.dark = i === 1; });
      if (loaded.flash) return [{ ...hud, note: '平均帧率与最近两张的间隔' }, theme];
      const note = plugins.flash ? '重启后启用 Flash Fast' : '需启用 Flash Fast';
      return [{ ...hud, disabled: true, checked: false, note }, theme, manage];
    }
    case 'extensions':
      return [
        manage,
        link('protect', titles.guard, 'guard', syncStatus),
        link('pulse', titles.status, 'status'),
        link('reset', '重置增强设置', 'reset'),
      ];
    case 'mods':
      return ids.map(id => toggle(id === 'cine' || id === 'log' ? 'color' : id, modules[id], plugins, id,
        loaded[id] === plugins[id] ? '' : plugins[id] ? '重启启用' : '重启关闭'));
    case 'guard':
      return [
        info('protect', '设置同步', syncStatus),
        info('card', '带卡开机', '恢复选择'),
        info('power', '关机前', '回退原厂值'),
        info('lock', '无卡改选', '保留新选择'),
      ];
    case 'status':
      return [
        info('display', '运行环境', '浏览器模拟'),
        info('chip', '核心接口', 'ABI v9'),
        info('extensions', '运行中的插件', running),
        info('power', '插件变更', pending(state) ? '待重启' : '已应用'),
        info('card', '设置存储', synced ? '本地存储' : '仅本次'),
      ];
  }
}
