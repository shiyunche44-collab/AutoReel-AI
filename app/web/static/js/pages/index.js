/* 首页:项目列表筛选 / 搜索(只读;建项目、删项目在 Claude Code 里做)。 */
import { $, $$, relTime, debounce } from '../ui/dom.js';
import { initChrome } from '../ui/chrome.js';
import { matchProject } from '../ui/filters.js';

initChrome();

// ---------------------------------------------------------------------------
// 项目列表
// ---------------------------------------------------------------------------
const grid = $('#project-grid');
const cards = () => $$('.pcard', grid);
let group = 'all';
let query = '';

function applyFilters() {
  const list = cards();
  const counts = { all: 0, gate: 0, running: 0, done: 0, error: 0 };
  let visible = 0;
  for (const c of list) {
    const g = c.dataset.group;
    const hitQuery = !query || c.dataset.search.includes(query);
    if (hitQuery) {
      counts.all++;
      if (g in counts) counts[g]++;
    }
    const show = matchProject(g, c.dataset.search, group, query);
    c.classList.toggle('hidden', !show);
    if (show) visible++;
  }
  for (const [k, v] of Object.entries(counts)) {
    const el = $(`[data-count="${k}"]`);
    if (el) el.textContent = v;
  }
  $('#proj-count').textContent = list.length;
  const empty = $('#proj-empty');
  empty.classList.toggle('hidden', visible > 0);
  if (!visible) {
    const none = list.length === 0;
    $('#proj-empty-title').textContent = none ? '还没有项目' : '没有匹配的项目';
    $('#proj-empty-desc').textContent = none
      ? '在 Claude Code 里输入 /make-video 开一期,进度会出现在这里。'
      : '换个关键词或筛选条件试试。';
  }
}

function applySort(key) {
  const attr = { updated: 'updated', created: 'created', cost: 'cost' }[key] || 'updated';
  const sorted = cards().sort((a, b) => Number(b.dataset[attr]) - Number(a.dataset[attr]));
  grid.append(...sorted);
}

if (grid) {
  $$('.rel-time', grid).forEach((el) => {
    el.textContent = relTime(el.dataset.ts);
  });

  $$('#proj-filters .chip').forEach((chip) =>
    chip.addEventListener('click', () => {
      group = chip.dataset.group;
      $$('#proj-filters .chip').forEach((c) => c.setAttribute('aria-pressed', String(c === chip)));
      applyFilters();
    }),
  );

  const search = $('#proj-search');
  search.addEventListener(
    'input',
    debounce(() => {
      query = search.value.trim().toLowerCase();
      applyFilters();
    }, 120),
  );
  search.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      search.value = '';
      query = '';
      applyFilters();
      search.blur();
    }
  });

  $('#proj-sort').addEventListener('change', (e) => applySort(e.target.value));

  applyFilters();
}

// Ctrl/⌘ + K 聚焦搜索
document.addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
    const s = $('#proj-search');
    if (s) {
      e.preventDefault();
      s.focus();
      s.select();
    }
  }
});
