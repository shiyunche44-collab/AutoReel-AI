/* 工作台:Tabs、门禁操作、脚本编辑、渲染看板、状态轮询。 */
import { $, $$, readJSON, debounce, h, icon } from '../ui/dom.js';
import { toast } from '../ui/toast.js';
import { openModal } from '../ui/modal.js';
import { initChrome, paintBadge, stateMeta } from '../ui/chrome.js';
import { matchShot, matchFact } from '../ui/filters.js';
import { countDirty, isDirty } from '../ui/dirty.js';
import { loadVideo, withFallback } from '../ui/media.js';
import { api } from '../api.js';
import { askClaude } from '../ui/ask-claude.js';
import { initConceptStyle } from './concept-style.js';
import { initLookPicker } from './look-pick.js';
import { initEditReview } from './edit-review.js';

initChrome();

// 门禁 A「先补素材」:在 Claude Code 里排一个素材池重建任务(worker 后台跑)
$('#rebuild-library')?.addEventListener('click', () =>
  askClaude(`python -m app.cli ops library-rebuild ${DATA.pid}`, '重建素材池'),
);

const DATA = readJSON('page-data', {});
const PID = DATA.pid;
const RESTORE_KEY = `AutoReel-AI.restore.${PID}`;
let lastState = DATA.state;
let lastSucceeded = DATA.succeeded || 0;
// 不调视频生成,一拍 = 一段旁白;门禁 B 整片一次审完
const UNIT = '拍';

// ---------------------------------------------------------------------------
// Tabs:hash 记住当前页,刷新后不丢
// ---------------------------------------------------------------------------
const content = $('#content');
const tabs = $$('.tab', content);
const panels = $$('.tab-panel', content);

function showTab(name, { push = true } = {}) {
  if (!tabs.some((t) => t.dataset.tab === name)) name = 'overview';
  for (const t of tabs) {
    const on = t.dataset.tab === name;
    t.setAttribute('aria-selected', String(on));
    t.tabIndex = on ? 0 : -1;
  }
  for (const p of panels) p.classList.toggle('is-active', p.dataset.panel === name);
  if (push) history.replaceState(null, '', `#${name}`);
  if (name === 'script') autosizeAll();
  if (name === 'board') observeVideos();
}

tabs.forEach((t, i) => {
  t.addEventListener('click', () => showTab(t.dataset.tab));
  t.addEventListener('keydown', (e) => {
    if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
    const next = tabs[(i + (e.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length];
    next.focus();
    showTab(next.dataset.tab);
  });
});

function gotoTab(name) {
  showTab(name);
  content.scrollIntoView({ behavior: 'smooth', block: 'start' });
}
$$('[data-goto]').forEach((b) => b.addEventListener('click', () => gotoTab(b.dataset.goto)));
window.addEventListener('hashchange', () => showTab(location.hash.slice(1), { push: false }));

// 刷新后恢复滚动位置与 Tab(状态跃迁触发的自动刷新)
function restoreView() {
  let saved = null;
  try {
    saved = JSON.parse(sessionStorage.getItem(RESTORE_KEY) || 'null');
    sessionStorage.removeItem(RESTORE_KEY);
  } catch {
    /* 忽略 */
  }
  const fromHash = location.hash.slice(1);
  showTab(fromHash || (saved && saved.tab) || content.dataset.defaultTab, { push: !!fromHash });
  if (saved && typeof saved.y === 'number') requestAnimationFrame(() => window.scrollTo(0, saved.y));
}

function reloadPreserving() {
  const active = tabs.find((t) => t.getAttribute('aria-selected') === 'true');
  try {
    sessionStorage.setItem(RESTORE_KEY, JSON.stringify({ tab: active && active.dataset.tab, y: window.scrollY }));
  } catch {
    /* 忽略 */
  }
  location.reload();
}

// ---------------------------------------------------------------------------
// 推进 / 门禁:都在 Claude Code 会话里做,这里的按钮只复制一句话
// ---------------------------------------------------------------------------
$$('[data-ask]').forEach((btn) =>
  btn.addEventListener('click', () => askClaude(btn.dataset.ask || '', btn.dataset.askTitle || undefined)),
);

initLookPicker(PID);
initEditReview(PID);
initConceptStyle(PID);
const btnGateB = $('#btn-gate-b');

// ---------------------------------------------------------------------------
// 脚本编辑
// ---------------------------------------------------------------------------
const scriptRows = $$('.script-row');
const saveBtn = $('#btn-save-script');
const savebar = $('#savebar');
const original = new Map(scriptRows.map((r) => [r, r.querySelector('.script-text').value]));
const thesisInput = $('#thesis-input');
const originalThesis = thesisInput ? thesisInput.value : '';

function autosize(ta) {
  ta.style.height = 'auto';
  ta.style.height = `${ta.scrollHeight + 2}px`;
}
function autosizeAll() {
  scriptRows.forEach((r) => autosize(r.querySelector('.script-text')));
}

function updateCounts() {
  let total = 0;
  for (const r of scriptRows) {
    const n = r.querySelector('.script-text').value.trim().length;
    total += n;
    const c = r.querySelector('.script-count');
    c.textContent = `${n} 字`;
    // 口播约 4–5 字/秒,单段太长会压不进镜头时长
    c.classList.toggle('is-long', n > 60);
  }
  const t = $('#script-total');
  if (t) t.textContent = scriptRows.length ? `共 ${total} 字 · 约 ${Math.round(total / 4.5)} 秒口播` : '';
}

function scriptDirty() {
  return isDirty(dirtyFields());
}

/** 当前每一段的文字和当初载入时比,加上论点框。 */
function dirtyFields() {
  const fields = scriptRows.map((r) => ({ now: r.querySelector('.script-text').value, was: original.get(r) }));
  if (thesisInput) fields.push({ now: thesisInput.value, was: originalThesis });
  return fields;
}

function setStatus(text, iconName) {
  const s = $('#save-status');
  if (!s) return;
  s.replaceChildren(...(iconName ? [icon(iconName, 'i-sm')] : []), text);
}

function updateDirty() {
  for (const r of scriptRows) {
    r.classList.toggle('is-dirty', r.querySelector('.script-text').value !== original.get(r));
  }
  if (!savebar || !DATA.editable) return;
  const total = countDirty(dirtyFields());
  savebar.classList.toggle('is-dirty', total > 0);
  setStatus(total ? `${total} 处有未保存的修改` : '所有修改已保存', total ? null : 'check');
}

/** 改稿在 Claude Code 里落盘(重跑校验):把改了的段落整理成一段话复制出去。 */
function saveScript() {
  if (!saveBtn || saveBtn.disabled) return;
  const lines = scriptRows
    .filter((r) => r.querySelector('.script-text').value !== original.get(r))
    .map((r) => `第 ${r.dataset.idx} 段改成:${r.querySelector('.script-text').value.trim()}`);
  if (thesisInput && thesisInput.value !== originalThesis) lines.push(`论点改成:${thesisInput.value.trim()}`);
  if (!lines.length) {
    toast('没有改动', { type: 'brand', duration: 1800 });
    return;
  }
  askClaude(`项目 ${PID} 门禁 A 改稿:\n${lines.join('\n')}`, '改稿');
}

if (scriptRows.length) {
  scriptRows.forEach((r) => {
    const ta = r.querySelector('.script-text');
    ta.addEventListener('input', () => {
      autosize(ta);
      updateCounts();
      updateDirty();
    });
  });
  if (thesisInput) thesisInput.addEventListener('input', updateDirty);
  updateCounts();
  window.addEventListener('resize', debounce(autosizeAll, 150));
  if (saveBtn) saveBtn.addEventListener('click', saveScript);
  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's' && DATA.editable) {
      e.preventDefault();
      if (scriptDirty()) saveScript();
      else toast('没有需要保存的修改', { type: 'brand', duration: 1800 });
    }
  });
  window.addEventListener('beforeunload', (e) => {
    if (scriptDirty()) {
      e.preventDefault();
      e.returnValue = '';
    }
  });
}

// 点击脚本里的事实编号 → 跳到对应事实并高亮
document.addEventListener('click', (e) => {
  const from = /** @type {Element|null} */ (e.target);
  const ref = /** @type {HTMLElement|null} */ (from && from.closest('.js-fact-ref'));
  if (!ref) return;
  const target = document.getElementById(`fact-${ref.dataset.ref}`);
  if (!target) {
    toast(`找不到事实 ${ref.dataset.ref}`, { type: 'warning' });
    return;
  }
  resetFactFilters();
  showTab('facts');
  target.scrollIntoView({ behavior: 'smooth', block: 'center' });
  target.classList.remove('is-flash');
  void target.offsetWidth;
  target.classList.add('is-flash');
});

// ---------------------------------------------------------------------------
// 事实筛选
// ---------------------------------------------------------------------------
let factScope = 'all';
let factQuery = '';
function applyFactFilters() {
  let n = 0;
  for (const f of $$('#fact-list .fact')) {
    const show = matchFact(f.dataset.scope, f.dataset.text, factScope, factQuery);
    f.classList.toggle('hidden', !show);
    if (show) n++;
  }
  const empty = $('#fact-empty');
  if (empty) empty.classList.toggle('hidden', n > 0);
}
function resetFactFilters() {
  factScope = 'all';
  factQuery = '';
  const s = $('#fact-search');
  if (s) s.value = '';
  $$('#fact-filters .chip').forEach((c) => c.setAttribute('aria-pressed', String(c.dataset.scope === 'all')));
  applyFactFilters();
}
$$('#fact-filters .chip').forEach((chip) =>
  chip.addEventListener('click', () => {
    factScope = chip.dataset.scope;
    $$('#fact-filters .chip').forEach((c) => c.setAttribute('aria-pressed', String(c === chip)));
    applyFactFilters();
  }),
);
const factSearch = $('#fact-search');
if (factSearch)
  factSearch.addEventListener(
    'input',
    debounce(() => {
      factQuery = factSearch.value.trim().toLowerCase();
      applyFactFilters();
    }, 120),
  );

// ---------------------------------------------------------------------------
// 渲染看板
// ---------------------------------------------------------------------------
const shots = $$('#shot-grid .shot');
let shotFilter = 'all';

function shotMatches(s, f) {
  return matchShot(s.dataset.status, f);
}
function applyShotFilter() {
  let n = 0;
  for (const s of shots) {
    const show = shotMatches(s, shotFilter);
    s.classList.toggle('hidden', !show);
    if (show) n++;
  }
  const empty = $('#shot-empty');
  if (empty) empty.classList.toggle('hidden', n > 0);
}
function countShots() {
  for (const f of ['live', 'succeeded', 'failed', 'pending']) {
    const el = $(`[data-c="${f}"]`);
    if (el) el.textContent = shots.filter((s) => shotMatches(s, f)).length;
  }
}
$$('#shot-filters .chip').forEach((chip) =>
  chip.addEventListener('click', () => {
    shotFilter = chip.dataset.f;
    $$('#shot-filters .chip').forEach((c) => c.setAttribute('aria-pressed', String(c === chip)));
    applyShotFilter();
  }),
);
countShots();

// 视频只在进入视口时加载:40 个镜头同时 autoplay 会把浏览器拖垮。
// 能悬停的设备只显示首帧、悬停才播;触屏没有悬停,进入视口就播。
const canHover = matchMedia('(hover: hover)').matches;
let io = null;
function observeVideos() {
  if (io || !shots.length) return;
  const vids = /** @type {HTMLVideoElement[]} */ ($$('#shot-grid video[data-src]'));
  if (canHover) {
    for (const v of vids) {
      const shot = v.closest('.shot');
      const play = () => {
        loadVideo(v);
        shot.classList.add('is-playing');
        v.play().catch(() => {});
      };
      const stop = () => {
        shot.classList.remove('is-playing');
        v.pause();
      };
      shot.addEventListener('mouseenter', play);
      shot.addEventListener('mouseleave', stop);
      shot.addEventListener('focus', play);
      shot.addEventListener('blur', stop);
    }
  }
  if (!('IntersectionObserver' in window)) {
    vids.forEach((v) => {
      loadVideo(v);
      if (!canHover) v.play().catch(() => {});
    });
    return;
  }
  io = new IntersectionObserver(
    (entries) => {
      for (const en of entries) {
        const v = /** @type {HTMLVideoElement} */ (en.target);
        if (en.isIntersecting) {
          loadVideo(v);
          if (!canHover) v.play().catch(() => {});
        } else if (!v.paused) {
          v.pause();
        }
      }
    },
    { rootMargin: '120px' },
  );
  vids.forEach((v) => io.observe(v));
}

// 门禁 B 逐拍标记:勾「不满意」存到服务端,「重拍所选」只重渲这几拍
const flagBoxes = /** @type {HTMLInputElement[]} */ ($$('#shot-grid .js-flag'));
const rerenderBtn = /** @type {HTMLButtonElement|null} */ ($('#btn-rerender-flagged'));
function paintFlags(flagged) {
  const set = new Set(flagged.map(String));
  for (const box of flagBoxes) {
    box.checked = set.has(box.dataset.idx);
    box.closest('.shot').classList.toggle('is-flagged', box.checked);
  }
  if (rerenderBtn) {
    rerenderBtn.disabled = set.size === 0;
    $('#flagged-count').textContent = String(set.size);
  }
  if (btnGateB) btnGateB.disabled = set.size > 0;
}
function flaggedIdxs() {
  return flagBoxes.filter((b) => b.checked).map((b) => Number(b.dataset.idx));
}
if (flagBoxes.length) {
  api.get(`/api/projects/${PID}/review`).then((r) => paintFlags(r.flagged || [])).catch(() => {});
  for (const box of flagBoxes) {
    // 勾选框在可点开详情的卡片里:不能让点击冒泡成"打开详情"
    box.addEventListener('click', (e) => e.stopPropagation());
    box.addEventListener('keydown', (e) => e.stopPropagation());
    box.addEventListener('change', () => paintFlags(flaggedIdxs()));
  }
}
if (rerenderBtn) {
  rerenderBtn.addEventListener('click', () => {
    const idxs = flaggedIdxs();
    if (idxs.length) askClaude(`项目 ${PID} 门禁 B:第 ${idxs.join('、')} 拍换一组背景重拍`, '重拍所选');
  });
}

let lightboxOpen = false;
function openShot(idx) {
  const visible = shots.filter((s) => !s.classList.contains('hidden'));
  let pos = visible.findIndex((s) => s.dataset.idx === String(idx));
  if (pos < 0) return;
  lightboxOpen = true;

  const media = h('div', { class: 'lb-media' });
  const side = h('div', { class: 'lb-body' });
  const prev = h(
    'button',
    { class: 'btn btn-ghost btn-icon btn-sm', type: 'button', 'aria-label': '上一个镜头' },
    icon('chevron-left'),
  );
  const next = h(
    'button',
    { class: 'btn btn-ghost btn-icon btn-sm', type: 'button', 'aria-label': '下一个镜头' },
    icon('chevron-right'),
  );
  const closeBtn = h(
    'button',
    { class: 'btn btn-ghost btn-icon btn-sm', type: 'button', 'aria-label': '关闭' },
    icon('x'),
  );
  const counter = h('span', { class: 'subtle small num' });
  const wrap = h(
    'div',
    { class: 'lightbox' },
    media,
    h(
      'div',
      { class: 'lb-side' },
      h('div', { class: 'modal-head' }, counter, h('div', { class: 'lb-nav' }, prev, next, closeBtn)),
      side,
    ),
  );

  function render() {
    const card = visible[pos];
    const v = card.querySelector('video[data-src]');
    media.replaceChildren(
      v
        ? withFallback(
            h('video', {
              src: v.dataset.src,
              'data-fallback': v.dataset.fallback || '',
              'data-src': v.dataset.src,
              controls: true,
              autoplay: true,
              muted: true,
              loop: true,
              playsinline: true,
            }),
          )
        : card.querySelector('.shot-ph').cloneNode(true),
    );
    side.replaceChildren(card.querySelector('template.shot-detail').content.cloneNode(true));
    counter.textContent = `${pos + 1} / ${visible.length}`;
    prev.disabled = pos === 0;
    next.disabled = pos === visible.length - 1;
  }
  function move(d) {
    const np = pos + d;
    if (np < 0 || np >= visible.length) return;
    pos = np;
    render();
  }
  function onKey(e) {
    if (e.key === 'ArrowLeft') move(-1);
    if (e.key === 'ArrowRight') move(1);
  }

  const { el, close } = openModal(wrap, {
    size: 'modal-lg',
    label: '镜头详情',
    onClose: () => {
      lightboxOpen = false;
      document.removeEventListener('keydown', onKey);
    },
  });
  prev.addEventListener('click', () => move(-1));
  next.addEventListener('click', () => move(1));
  closeBtn.addEventListener('click', () => close());
  document.addEventListener('keydown', onKey);
  el.addEventListener('click', (e) => {
    const btn = /** @type {Element|null} */ (e.target).closest('.js-retry');
    if (btn) retryShot(btn);
  });
  render();
}

shots.forEach((s) => {
  s.addEventListener('click', () => openShot(s.dataset.idx));
  s.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      openShot(s.dataset.idx);
    }
  });
});

/** @param {Element} btn */
function retryShot(btn) {
  const idx = /** @type {HTMLElement} */ (btn).dataset.idx;
  askClaude(`项目 ${PID} 门禁 B:第 ${idx} 拍换一组背景重拍`, '重拍');
}

// ---------------------------------------------------------------------------
// 成片
// ---------------------------------------------------------------------------
const copyBtn = $('#btn-copy-link');
if (copyBtn) {
  copyBtn.addEventListener('click', async () => {
    const url = `${location.origin}/api/projects/${PID}/download`;
    try {
      await navigator.clipboard.writeText(url);
      toast('下载链接已复制');
    } catch {
      toast(url, { type: 'brand', title: '复制失败,请手动复制', duration: 0 });
    }
  });
}

// ---------------------------------------------------------------------------
// 发布:选标题封面、发到哪些账号,都在 Claude Code 对话里定(发布前要你点头)
// ---------------------------------------------------------------------------
function openPublish() {
  askClaude(`项目 ${PID} 发布:先看包装(标题 / 封面),再定发到哪些账号`, '发布');
}
$('#btn-publish')?.addEventListener('click', openPublish);
$('#btn-publish-out')?.addEventListener('click', openPublish);

// ---------------------------------------------------------------------------
// 状态轮询:就地刷新徽标、用量、进度;状态跃迁时才整页刷新
// ---------------------------------------------------------------------------
const POLL_MS = 5000;
let pollTimer = null;
let pendingReload = false;

async function refreshStatus() {
  try {
    const s = await api.get(`/api/projects/${PID}/status`);

    paintBadge($('#state-badge'), s.state);

    const spent = $('#spent');
    if (spent && typeof s.spent_cost === 'number') spent.textContent = s.spent_cost.toFixed(2);
    const bar = $('#usage-bar');
    if (bar && s.quota_budget) {
      const r = s.spent_cost / s.quota_budget;
      bar.firstElementChild.style.width = `${Math.min(100, r * 100)}%`;
      bar.classList.remove('tone-brand', 'tone-warning', 'tone-danger');
      bar.classList.add(r >= 1 ? 'tone-danger' : r >= 0.8 ? 'tone-warning' : 'tone-brand');
    }

    const c = s.counts || {};
    const done = c.succeeded || 0;
    const summary = $('#gen-summary');
    if (summary && s.total) {
      const parts = [`${done} / ${s.total} ${UNIT}完成`];
      const live = (c.submitted || 0) + (c.queued || 0) + (c.running || 0);
      if (live) parts.push(`${live} 个渲染中`);
      if (c.failed) parts.push(`${c.failed} 个失败`);
      summary.textContent = parts.join(' · ');
      const prog = $('#gen-progress');
      if (prog) prog.firstElementChild.style.width = `${(100 * done) / s.total}%`;
    }

    const hint = $('#gate-hint');
    // 门禁 B 的说明是分批进度,比 state_reason 更有用,不覆盖;Claude 项目的「去 Claude Code 继续」也不覆盖
    if (hint && s.state_reason && s.state === lastState && !btnGateB && !hint.dataset.claude)
      hint.textContent = s.state_reason;

    if (s.state !== lastState) {
      onStateChanged(s.state);
    } else if (done > lastSucceeded) {
      // 有新镜头出片:不打断用户,给个可点的提示
      const n = done - lastSucceeded;
      lastSucceeded = done;
      toast(`${n} 个${UNIT}已渲染完成`, { type: 'brand', action: { label: '刷新查看', onClick: reloadPreserving } });
    }
  } catch {
    /* 轮询失败静默重试 */
  }
}

function onStateChanged(state) {
  lastState = state;
  if (pendingReload) return;
  pendingReload = true;
  const label = stateMeta(state).label;
  // 正在编辑脚本或看镜头时不强制刷新,免得丢东西
  if (scriptDirty() || lightboxOpen) {
    toast(`项目状态已更新为「${label}」`, {
      type: 'brand',
      duration: 0,
      action: { label: '刷新页面', onClick: reloadPreserving },
    });
    return;
  }
  toast(`项目状态已更新为「${label}」`, { type: 'brand' });
  setTimeout(reloadPreserving, 1200);
}

function startPolling() {
  if (pollTimer) return;
  pollTimer = setInterval(refreshStatus, POLL_MS);
}
function stopPolling() {
  clearInterval(pollTimer);
  pollTimer = null;
}
// 页面切到后台就停,回来立刻补一次
document.addEventListener('visibilitychange', () => {
  if (document.hidden) stopPolling();
  else {
    refreshStatus();
    startPolling();
  }
});

restoreView();
applyShotFilter();
startPolling();
