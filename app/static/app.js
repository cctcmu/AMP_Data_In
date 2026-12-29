/* ============================================================
   MIC BioActivity Intelligence — 前端邏輯
   純原生 JS + 自繪 SVG 圖表（零外部相依）
   ============================================================ */
'use strict';

/* ---------------- 基礎工具 ---------------- */
const $  = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

/**
 * 菌種正規化：sOrg 的 'ALL'、select 的 ''、後端回傳的空字串，
 * 三者都代表「全部菌種」；統一到 '' 再比較，避免型別不一致造成
 * 重複重載或漏重載。以函式宣告定義，供上方 switchSubtab 提前呼叫。
 */
function normOrg(k) { return (!k || k === 'ALL') ? '' : k; }

const esc = (v) => String(v ?? '').replace(/[&<>"']/g,
  c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const nf = (n) => (n ?? 0).toLocaleString('en-US');
const nf1 = (n) => (n == null ? '—' : Number(n).toLocaleString('en-US',
  { minimumFractionDigits: 0, maximumFractionDigits: 1 }));

const SUP_DIGIT = { '0': '⁰', '1': '¹', '2': '²', '3': '³', '4': '⁴',
  '5': '⁵', '6': '⁶', '7': '⁷', '8': '⁸', '9': '⁹', '-': '⁻' };

/** 科學記號轉上下標：1.814E6 → 1.814 × 10⁶（其他字串原樣回傳）。 */
function sciText(v) {
  if (v == null) return '';
  return String(v).replace(/^(-?\d+(?:\.\d+)?)[eE]\+?(-?\d+)$/, (_m, mant, exp) => {
    const sign = exp.charAt(0) === '-' ? '⁻' : '';
    const digits = exp.replace('-', '').split('').map((c) => SUP_DIGIT[c] || c).join('');
    return `${mant} × 10${sign}${digits}`;
  });
}

/** 原始檔若用科學記號，附註「原檔值 …（需換算）」，避免與顯示值混淆。 */
function rawNote(raw) {
  const s = String(raw == null ? '' : raw).trim();
  if (!/^-?\d+(\.\d+)?[eE]\+?-?\d+$/.test(s)) return '';
  return ` <span class="rawnote" title="${esc(t('val.rawnote.tip'))}">${esc(t('val.rawnote', { v: s }))}</span>`;
}

/** 活性值顯示：帶上比較符號與單位 */
function valCell(d) {
  const raw = d.value_display || d.value_text || d.concentration || '';
  if (raw === '' || raw == null) return '<span class="val" style="color:#5b6f8d">—</span>';
  const bound = /^[<>≤≥]/.test(raw.trim());
  const unit = d.unit ? ` <span class="u">${esc(d.unit)}</span>` : '';
  const tag = d.hc50_src ? ' ' + hcTag(d.hc50_src) : '';
  return `<span class="val${bound ? ' bound' : ''}">${esc(sciText(raw))}</span>${unit}${tag}`
    + rawNote(raw);
}

const ORG_COLOR = { EC: '#22d3ee', PA: '#a78bfa', SA: '#34d399', NTM: '#fbbf24', MTB: '#fb7185', HC: '#60a5fa' };
/* 跨菌種彙整表中固定保留的菌種欄位（即使無資料也顯示） */
const MX_ALWAYS = ['NTM', 'MTB'];
/** 菌種短標（雙語） */
const orgLabel = (k) => t('org.' + k) || k;

const FAM_PILL = (ind) => {
  const i = String(ind || '').toUpperCase();
  if (i === 'MBC') return 'mbc';
  if (i.startsWith('IC50')) return 'ic';
  if (i.includes('HEMOLYSIS') || i === 'HC50') return 'hem';
  return 'mic';
};

/* ── 非正式 HC50 標記（附加層；不改原值，只加標籤） ───────────── */
function hcTag(src) {
  if (!src) return '';
  if (src === 'nonformal' || src === 'both') {
    const tip = src === 'both' ? t('hc.badge.both.tip') : t('hc.badge.tip');
    const lb = src === 'both' ? t('hc.badge.both') : t('hc.badge');
    return `<span class="pill hcwarn" title="${esc(tip)}">${esc(lb)}</span>`;
  }
  if (src === 'formal') {
    return `<span class="pill hcformal" title="${esc(t('hc.badge.formal.tip'))}">${esc(t('hc.badge.formal'))}</span>`;
  }
  return '';
}

async function api(path, params) {
  const url = new URL(path, location.origin);
  if (params) for (const [k, v] of Object.entries(params)) {
    if (v !== '' && v != null) url.searchParams.set(k, v);
  }
  const r = await fetch(url, { headers: { Accept: 'application/json' } });
  if (!r.ok) {
    let m = `${r.status}`;
    try { m = (await r.json()).error || m; } catch (_) { }
    throw new Error(m);
  }
  return r.json();
}

function toast(msg, isErr) {
  const t = $('#toast');
  t.textContent = msg;
  t.className = 'toast' + (isErr ? ' err' : '');
  t.hidden = false;
  clearTimeout(t._t);
  t._t = setTimeout(() => { t.hidden = true; }, 3200);
}

/* ---------------- SVG 圖表 ---------------- */
const SVGNS = 'http://www.w3.org/2000/svg';
function svgEl(tag, attrs = {}) {
  const e = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v != null) e.setAttribute(k, v);
  }
  return e;
}

/** 直方圖（對數分箱） */
function drawHistogram(host, hist, opts = {}) {
  host.innerHTML = '';
  const buckets = hist.buckets || [];
  if (!buckets.length) { host.innerHTML = `<div class="empty">${esc(t('chart.empty'))}</div>`; return; }

  const W = Math.max(host.clientWidth || 720, 320);
  const H = opts.height || 260;
  const M = { t: 14, r: 14, b: opts.labelH || 56, l: 54 };
  const iw = W - M.l - M.r, ih = H - M.t - M.b;
  const maxN = Math.max(...buckets.map(b => b.n), 1);

  const svg = svgEl('svg', { viewBox: `0 0 ${W} ${H}`, height: H });
  const g = svgEl('g', { transform: `translate(${M.l},${M.t})` });
  svg.appendChild(g);

  // 水平格線 + y 軸刻度
  const ticks = 4;
  for (let i = 0; i <= ticks; i++) {
    const y = ih - (ih * i / ticks);
    g.appendChild(svgEl('line', { x1: 0, x2: iw, y1: y, y2: y, class: 'grid-line' }));
    const tx = svgEl('text', { x: -9, y: y + 3.5, 'text-anchor': 'end', class: 'axis-text' });
    tx.textContent = nf(Math.round(maxN * i / ticks));
    g.appendChild(tx);
  }
  g.appendChild(svgEl('line', { x1: 0, x2: 0, y1: 0, y2: ih, class: 'axis' }));

  const bw = iw / buckets.length;
  buckets.forEach((b, i) => {
    const h = maxN ? (b.n / maxN) * ih : 0;
    const x = i * bw;
    const rect = svgEl('rect', {
      x: x + 0.8, y: ih - h, width: Math.max(bw - 1.6, 1), height: Math.max(h, 0),
      rx: 1.6, fill: opts.color || '#22d3ee', 'fill-opacity': 0.78,
      stroke: opts.color || '#22d3ee', 'stroke-opacity': .35,
    });
    rect.appendChild(svgEl('title', {})).textContent =
      t('chart.hist.title', { label: b.label, n: nf(b.n) });
    g.appendChild(rect);
  });

  // x 軸標籤（避免過密）
  const labels = opts.labels || null;
  const step = Math.max(1, Math.ceil(buckets.length / (opts.maxTicks || 9)));
  buckets.forEach((b, i) => {
    if (i % step) return;
    const tx = svgEl('text', {
      x: i * bw + bw / 2, y: ih + 17, 'text-anchor': 'middle', class: 'axis-text',
    });
    tx.textContent = labels ? labels[i] : b.label.split('~')[0];
    g.appendChild(tx);
  });
  const xl = svgEl('text', { x: iw / 2, y: ih + 41, 'text-anchor': 'middle', class: 'axis-text' });
  xl.textContent = opts.xlabel || t('chart.x.all');
  g.appendChild(xl);

  host.appendChild(svg);
}

/** 橫向長條圖 */
function drawBars(host, items, opts = {}) {
  host.innerHTML = '';
  if (!items.length) { host.innerHTML = `<div class="empty">${esc(t('chart.empty'))}</div>`; return; }
  const W = Math.max(host.clientWidth || 380, 280);
  const rowH = opts.rowH || 30;
  const H = items.length * rowH + 16;
  const labelW = opts.labelW || 108;
  const valW = 58;
  const iw = W - labelW - valW - 8;
  const maxN = Math.max(...items.map(d => d.n), 1);

  const svg = svgEl('svg', { viewBox: `0 0 ${W} ${H}`, height: H });
  items.forEach((d, i) => {
    const y = i * rowH + 6;
    const w = (d.n / maxN) * iw;
    const c = d.color || opts.color || '#22d3ee';
    const lab = svgEl('text', { x: labelW - 9, y: y + rowH / 2 + 3, 'text-anchor': 'end', class: 'bar-lab' });
    lab.textContent = d.label;
    if (d.sub) { lab.setAttribute('fill', '#5f7595'); }
    svg.appendChild(lab);
    svg.appendChild(svgEl('rect', {
      x: labelW, y: y + 5, width: iw, height: rowH - 14, rx: 4,
      fill: 'rgba(255,255,255,.035)',
    }));
    const bar = svgEl('rect', {
      x: labelW, y: y + 5, width: Math.max(w, 2), height: rowH - 14, rx: 4,
      fill: c, 'fill-opacity': .82,
    });
    bar.appendChild(svgEl('title', {})).textContent = t('chart.bar.title', { label: d.label, n: nf(d.n) });
    svg.appendChild(bar);
    const v = svgEl('text', { x: labelW + w + 8, y: y + rowH / 2 + 3, class: 'bar-val' });
    v.textContent = nf(d.n);
    svg.appendChild(v);
  });
  host.appendChild(svg);
}

/** 環形圖 */
function drawDonut(host, items) {
  host.innerHTML = '';
  if (!items.length) { host.innerHTML = `<div class="empty">${esc(t('chart.empty'))}</div>`; return; }
  const W = Math.max(host.clientWidth || 340, 260);
  const H = 250, cx = W / 2, cy = 118, R = 86, r = 54;
  const total = items.reduce((s, d) => s + d.n, 0) || 1;
  const svg = svgEl('svg', { viewBox: `0 0 ${W} ${H}`, height: H });

  let a0 = -Math.PI / 2;
  items.forEach(d => {
    const a1 = a0 + (d.n / total) * Math.PI * 2;
    const large = (a1 - a0) > Math.PI ? 1 : 0;
    const p = (rad, ang) => `${cx + rad * Math.cos(ang)} ${cy + rad * Math.sin(ang)}`;
    const path = svgEl('path', {
      d: `M ${p(R, a0)} A ${R} ${R} 0 ${large} 1 ${p(R, a1)} L ${p(r, a1)} A ${r} ${r} 0 ${large} 0 ${p(r, a0)} Z`,
      fill: d.color, 'fill-opacity': .85, stroke: 'rgba(5,8,15,.85)', 'stroke-width': 1.5,
    });
    path.appendChild(svgEl('title', {})).textContent = t('chart.donut.title', {
      label: d.label, n: nf(d.n), p: (d.n / total * 100).toFixed(1),
    });
    svg.appendChild(path);
    a0 = a1;
  });

  const t1 = svgEl('text', { x: cx, y: cy - 4, 'text-anchor': 'middle',
    fill: '#dbe7f7', 'font-size': 22, 'font-family': 'var(--mono)', 'font-weight': 600 });
  t1.textContent = nf(total);
  svg.appendChild(t1);
  const t2 = svgEl('text', { x: cx, y: cy + 16, 'text-anchor': 'middle',
    fill: '#607593', 'font-size': 11 });
  t2.textContent = t('chart.total');
  svg.appendChild(t2);
  host.appendChild(svg);

  const lg = document.createElement('div');
  lg.className = 'legend';
  lg.style.justifyContent = 'center';
  lg.innerHTML = items.map(d =>
    `<span class="lg"><i style="background:${d.color}"></i>${esc(d.label)} ${nf(d.n)}</span>`).join('');
  host.appendChild(lg);
}

/** 跳到查詢分頁並以字串查詢（散佈圖點擊、比較面板共用）。 */
function jumpToSearch(q) {
  location.hash = '#search?q=' + encodeURIComponent(q);
}

/** MIC vs HC50 選擇性散佈圖（log–log；顏色依 SI 分級，點擊查詢該肽）。 */
function drawScatter(host, d) {
  host.innerHTML = '';
  const pts = (d && d.points) || [];
  if (!pts.length) { host.innerHTML = `<div class="empty">${esc(t('chart.empty'))}</div>`; return; }

  const W = Math.max(host.clientWidth || 720, 320);
  const H = 430;
  const M = { t: 18, r: 20, b: 52, l: 60 };
  const iw = W - M.l - M.r, ih = H - M.t - M.b;
  const LO = -4, HI = 4;                       // 兩軸固定 10^-4 ~ 10^4 µg/ml
  const X = (v) => (Math.log10(v) - LO) / (HI - LO) * iw;
  const Y = (v) => ih - (Math.log10(v) - LO) / (HI - LO) * ih;

  const svg = svgEl('svg', { viewBox: `0 0 ${W} ${H}`, height: H });
  const g = svgEl('g', { transform: `translate(${M.l},${M.t})` });
  svg.appendChild(g);

  // 網格與刻度（每 decade 一格）
  for (let e = LO; e <= HI; e++) {
    const gx = X(10 ** e), gy = Y(10 ** e);
    g.appendChild(svgEl('line', { x1: gx, x2: gx, y1: 0, y2: ih, class: 'grid-line' }));
    g.appendChild(svgEl('line', { x1: 0, x2: iw, y1: gy, y2: gy, class: 'grid-line' }));
    const tx = svgEl('text', { x: gx, y: ih + 17, 'text-anchor': 'middle', class: 'axis-text' });
    tx.textContent = compactNum(10 ** e);
    g.appendChild(tx);
    const ty = svgEl('text', { x: -9, y: gy + 3.5, 'text-anchor': 'end', class: 'axis-text' });
    ty.textContent = compactNum(10 ** e);
    g.appendChild(ty);
  }
  g.appendChild(svgEl('line', { x1: 0, x2: iw, y1: ih, y2: ih, class: 'axis' }));
  g.appendChild(svgEl('line', { x1: 0, x2: 0, y1: 0, y2: ih, class: 'axis' }));

  // SI 等值線：log(HC50) = log(MIC) + log(SI)
  for (const si of [1, 10, 100]) {
    const off = Math.log10(si) / (HI - LO);
    const u1 = Math.max(0, -off), u2 = Math.min(1, 1 - off);
    if (u1 >= u2) continue;
    g.appendChild(svgEl('line', {
      x1: u1 * iw, y1: ih - (u1 + off) * ih,
      x2: u2 * iw, y2: ih - (u2 + off) * ih,
      class: 'si-line', 'stroke-dasharray': '5 5',
    }));
    const lb = svgEl('text', {
      x: Math.min(u2 * iw + 3, iw - 3),
      y: Math.max(ih - (u2 + off) * ih - 6, 10),
      'text-anchor': 'end', class: 'axis-text',
    });
    lb.textContent = `SI=${si}`;
    g.appendChild(lb);
  }

  // 軸標題
  const xl = svgEl('text', { x: iw / 2, y: ih + 42, 'text-anchor': 'middle', class: 'axis-text' });
  xl.textContent = t('chart.scatter.xlabel');
  g.appendChild(xl);
  const yl = svgEl('text', {
    x: -ih / 2, y: -M.l + 14, transform: 'rotate(-90)',
    'text-anchor': 'middle', class: 'axis-text',
  });
  yl.textContent = t('chart.scatter.ylabel');
  g.appendChild(yl);

  // 資料點：顏色依 SI 分級
  const colOf = (si) => (si >= 100 ? '#34d399' : si >= 10 ? '#22d3ee' : '#94a3b8');
  for (const p of pts) {
    if (!(p.mic_ugml > 0) || !(p.hc50_ugml > 0)) continue;
    const c = svgEl('circle', {
      cx: X(p.mic_ugml), cy: Y(p.hc50_ugml), r: 2.6,
      fill: colOf(p.si), 'fill-opacity': 0.6, class: 'scat-pt',
    });
    c.appendChild(svgEl('title', {})).textContent = t('chart.scatter.tip', {
      name: flatName(p.name) || p.sequence,
      mic: sig4(p.mic_ugml), hc50: sig4(p.hc50_ugml), si: sig4(p.si), len: p.length ?? '?',
    });
    c.addEventListener('click', () => jumpToSearch(p.sequence));
    g.appendChild(c);
  }

  host.appendChild(svg);
  const lg = $('#scatter-legend');
  if (lg) {
    lg.innerHTML =
      `<span class="lg"><i style="background:#34d399"></i>${esc(t('chart.scatter.si100'))}</span>` +
      `<span class="lg"><i style="background:#22d3ee"></i>${esc(t('chart.scatter.si10'))}</span>` +
      `<span class="lg"><i style="background:#94a3b8"></i>${esc(t('chart.scatter.si0'))}</span>` +
      `<span class="lg">${esc(t('chart.scatter.total', { n: nf(d.total || pts.length) }))}</span>`;
  }
}

/* ---------------- 應用狀態 ---------------- */
const STATE = {
  meta: null, analytics: null, facets: null,
  rec: { page: 1, size: 50, sort: 'rid', order: 'asc', total: 0, totalPages: 1, loaded: false },
  si: null, siOrg: null, cmpdata: null, cmpOrg: null,
  histMode: 'mic',
  search: { hits: [], query: '', matchType: '' },
  scatter: null, compare: null, cmpView: 'table',
  hc50: null, hcLoaded: false,
};

/* ---------------- 分頁切換 ---------------- */
const TABS = ['overview', 'search', 'plan'];
const ML_BASE = 'http://127.0.0.1:8768';

function readHash() {
  const raw = location.hash.replace(/^#/, '');
  const [tab, qs] = raw.split('?');
  // 舊版 hash 相容：#records → 全部資料子頁籤；#ml → search 的 ML 子頁籤
  let legacy = false;
  let name = tab;
  if (tab === 'records') { legacy = true; name = 'search'; }
  else if (tab === 'ml') { legacy = true; name = 'search'; }
  const params = new URLSearchParams(qs || '');
  let sub = params.get('sub');
  if (tab === 'ml') sub = 'ml';
  return { tab: name, legacy, q: params.get('q'), sub };
}

function writeHash(tab, q, sub) {
  const p = new URLSearchParams();
  if (q) p.set('q', q);
  if (sub && sub !== 'query') p.set('sub', sub);
  const extra = p.toString();
  history.replaceState(null, '', extra ? `#${tab}?${extra}` : `#${tab}`);
}

function activateTab(name, pushHash = true) {
  if (!TABS.includes(name)) name = 'overview';
  $$('.tab').forEach(b => b.classList.toggle('active', b.dataset.tab === name));
  $$('.panel').forEach(p => p.classList.toggle('active', p.id === 'tab-' + name));
  if (name === 'overview' && STATE.analytics) renderOverview();
  if (name === 'plan' && STATE.meta) renderFiles();
  if (name === 'search' && curSubtab() === 'query'
      && !sInput.value.trim() && !sOrg && STATE.facets) showOrgPrompt();
  if (pushHash) writeHash(name, name === 'search' ? (sInput.value.trim() || null) : null,
    name === 'search' ? (curSubtab() === 'query' ? null : curSubtab()) : null);
}

$$('.tab').forEach(btn => {
  btn.addEventListener('click', () => {
    activateTab(btn.dataset.tab);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  });
});

/* ── 02 頁子頁籤：查詢 / 全部資料 / SI 專區 / ML 預測與 XAI（多序列對比區塊嵌在查詢與 SI 下方） ── */
function curSubtab() {
  const on = $('#st-tabs .stab.on');
  return on ? on.dataset.subtab : 'query';
}

function switchSubtab(name, fromHash) {
  // v1.22：多序列對比不再是獨立子頁籤，直接顯示在「查詢」結果與「SI 專區」表格正下方；
  // 舊連結 #search?sub=cmp 仍相容（視同查詢子頁籤＋自動載入範例比對）。
  const legacyCmp = name === 'cmp';
  if (legacyCmp) name = 'query';
  const allowed = ['query', 'records', 'si', 'hc50', 'ml'];
  if (!allowed.includes(name)) name = 'query';
  $$('#st-tabs .stab').forEach(b => b.classList.toggle('on', b.dataset.subtab === name));
  $$('.stab-body').forEach(b => { b.hidden = b.dataset.subtab !== name; });
  placeCmpBlock(name);
  // 點頁籤即自動執行：SI 依目前菌種自動載入；ML 首次進入自動載入
  if (name === 'si') {
    if (SI_ORG == null) SI_ORG = normOrg(sOrg);   // 首次進入：預設跟隨上方步驟 1
    if (!STATE.si || STATE.siOrg !== SI_ORG) loadSi();
  }
  if (legacyCmp) autoSeqCompare();
  if (name === 'hc50' && !STATE.hcLoaded) { STATE.hcLoaded = true; loadHc50(); }
  if (name === 'ml' && !ML_LOADED) { ML_LOADED = true; loadMlRecommend(); mlGlobal(); }
  if (name === 'query' && !sInput.value.trim() && !sOrg && STATE.facets) showOrgPrompt();
  if (name === 'records' && !STATE.rec.loaded) { STATE.rec.loaded = true; loadRecords(); }
  const h = readHash();
  if (!fromHash) writeHash('search', sInput.value.trim() || null,
    (h.tab === 'search') ? (name === 'query' ? null : name) : name);
}

/** v1.22：把多序列對比區塊移到目前子頁籤的插槽（查詢結果下方／SI 表格下方）。同一份 DOM 搬移，不重複建立。 */
function placeCmpBlock(sub) {
  const blk = $('#cmp-block');
  if (!blk) return;
  const slot = $('#cmp-slot-' + (sub === 'si' ? 'si' : 'query'));
  if (slot && blk.parentElement !== slot) slot.appendChild(blk);
}

$$('#st-tabs .stab').forEach(b => b.addEventListener('click', () => switchSubtab(b.dataset.subtab)));

window.addEventListener('hashchange', () => {
  const h = readHash();
  activateTab(h.tab, false);
  if (h.tab === 'search') {
    // #ml 舊 link → ml 子頁籤；#records → 全部資料；其餘依 sub
    const sub = h.sub || 'query';
    if (h.q) { sInput.value = h.q; }
    // switchSubtab 內建「點下去自動執行」：si 自動載入、cmp 空輸入自動預填範例並比對、ml 首次自動載入
    switchSubtab(sub, true);
    if (sub === 'query' && h.q) doSearch();
  }
});

/* ---------------- 總覽 ---------------- */
async function loadOverview() {
  $('#chart-hist').innerHTML = `<div class="loading"><span class="spin"></span> ${esc(t('rec.loading2'))}</div>`;
  try {
    const [meta, an] = await Promise.all([api('/api/meta'), api('/api/analytics')]);
    STATE.meta = meta; STATE.analytics = an;
  applyVersion(meta && meta.version);
    renderTopMeta(meta.stats);
    renderOverview();
    loadFacets();
    // 散佈圖資料獨立抓取，失敗不影響總覽其他圖表
    api('/api/scatter').then((d) => {
      STATE.scatter = d;
      const host = $('#chart-scatter');
      if (host && d.points && d.points.length) drawScatter(host, d);
    }).catch(() => { });
  } catch (e) {
    $('#chart-hist').innerHTML = `<div class="empty">${esc(t('rec.loadfail', { e: e.message }))}</div>`;
  }
}

/** 頁首版本徽章：以伺服器讀到的 deploy/version.txt 為準。 */
function applyVersion(v) {
  if (!v) return;
  const el = document.querySelector('.brand-text .ver');
  if (el) el.textContent = 'v' + String(v).replace(/^v/i, '');
}

function renderTopMeta(st) {
  $('#tm-records').textContent = nf(st.total_records);
  $('#tm-peptides').textContent = nf(st.total_peptides);
  $('#tm-sources').textContent = Object.keys(st.sources || {}).length;
  $('#tm-built').textContent = st.built_at || '—';
}

function renderOverview() {
  const an = STATE.analytics, st = STATE.meta.stats;
  const fams = an.families || {};
  const micSum = an.mic_summary || {};

  const medians = Object.entries(micSum)
    .filter(([, v]) => v && v.median != null)
    .map(([, v]) => v.median);
  const medAll = medians.length ? medians.sort((a, b) => a - b)[Math.floor(medians.length / 2)] : null;

  const kpis = [
    { k: t('kpi.records'), v: nf(st.total_records), s: t('kpi.records.sub', { n: Object.keys(an.orgs || {}).length }), c: '#22d3ee' },
    { k: t('kpi.peptides'), v: nf(st.total_peptides), s: t('kpi.peptides.sub'), c: '#a78bfa' },
    { k: t('kpi.mic'), v: nf(fams.MIC || 0), s: t('kpi.mic.sub', { p: (((fams.MIC || 0) / st.total_records) * 100).toFixed(1) }), c: '#34d399' },
    { k: t('kpi.mbc'), v: nf(fams.MBC || 0), s: t('kpi.mbc.sub'), c: '#60a5fa' },
    { k: t('kpi.hem'), v: nf(fams.Hemolysis || 0), s: t('kpi.hem.sub'), c: '#fb7185' },
    { k: t('kpi.med'), v: medAll == null ? '—' : nf1(medAll), s: medAll == null ? '' : t('kpi.med.sub'), c: '#fbbf24' },
  ];
  $('#kpi-row').innerHTML = kpis.map(x => `
    <div class="kpi" style="--kc:${x.c}">
      <div class="kpi-k">${esc(x.k)}</div>
      <div class="kpi-v">${x.v}</div>
      <div class="kpi-s">${esc(x.s)}</div>
    </div>`).join('');

  // 直方圖
  const h = STATE.histMode === 'mic' ? an.mic_histogram : an.value_histogram;
  drawHistogram($('#chart-hist'), h, {
    color: STATE.histMode === 'mic' ? '#22d3ee' : '#a78bfa',
    xlabel: STATE.histMode === 'mic' ? t('chart.x.mic') : t('chart.x.all'),
    labels: h.buckets.map(b => compactNum(b.lo)),
  });
  $('#hist-legend').innerHTML = `<span class="lg">${esc(t('chart.hist.note', { n: nf(h.total || 0) }))}</span>`;

  // 菌種
  const orgItems = Object.values(an.orgs || {})
    .sort((a, b) => ORG_ORDER_IDX(a.key) - ORG_ORDER_IDX(b.key))
    .map(o => ({
      label: `${o.key} ${orgLabel(o.key)}`.trim(), n: o.n, color: ORG_COLOR[o.key] || '#22d3ee',
    }));
  drawBars($('#chart-orgs'), orgItems, { labelW: 132 });

  // 指標家族
  const famColors = { MIC: '#34d399', MBC: '#a78bfa', IC50: '#fbbf24', HC50: '#60a5fa', Hemolysis: '#fb7185', OTHER: '#64748b' };
  const famItems = Object.entries(fams)
    .sort((a, b) => b[1] - a[1])
    .map(([k, v]) => ({ label: famLabel(k), n: v, color: famColors[k] || '#64748b' }));
  drawDonut($('#chart-families'), famItems);

  // 來源
  const srcItems = Object.entries(an.sources || {})
    .sort((a, b) => b[1] - a[1])
    .map(([k, v]) => ({ label: k, n: v, color: '#22d3ee' }));
  drawBars($('#chart-sources'), srcItems, { labelW: 74, rowH: 28 });

  // MIC 分位摘要
  const msRows = Object.entries(micSummaryOrdered(micSum)).map(([k, v]) => `
    <tr>
      <td><span class="pill org">${esc(k)}</span> ${esc(orgLabel(k))}</td>
      <td class="num">${nf(v.n)}</td>
      <td class="num">${nf1(v.min)}</td>
      <td class="num">${nf1(v.p25)}</td>
      <td class="num" style="color:#22d3ee;font-weight:600">${nf1(v.median)}</td>
      <td class="num">${nf1(v.p75)}</td>
      <td class="num">${nf1(v.max)}</td>
    </tr>`).join('');
  $('#table-micsummary').innerHTML = `
    <table><thead><tr>
      <th>${esc(t('sum.org'))}</th><th class="num">${esc(t('sum.n'))}</th><th class="num">${esc(t('sum.min'))}</th>
      <th class="num">${esc(t('sum.p25'))}</th><th class="num">${esc(t('sum.median'))}</th><th class="num">${esc(t('sum.p75'))}</th><th class="num">${esc(t('sum.max'))}</th>
    </tr></thead><tbody>${msRows || `<tr><td colspan="7"><div class="empty">${esc(t('chart.empty'))}</div></td></tr>`}</tbody></table>`;

  // 序列長度
  const lh = an.length_histogram || { buckets: [] };
  drawHistogram($('#chart-length'),
    { buckets: lh.buckets.map(b => ({ label: `${b.lo}-${b.hi}`, n: b.n })) },
    {
      color: '#a78bfa',
      xlabel: t('chart.x.len', { n: lh.max_len || 0 }),
      height: 250,
      labels: lh.buckets.map(b => String(Math.round((b.lo + b.hi) / 2))),
    });

  // Top 肽
  $('#table-top').innerHTML = `
    <table><thead><tr><th>#</th><th>${esc(t('sum.seq'))}</th><th class="num">${esc(t('sum.len'))}</th>
      <th class="num">${esc(t('sum.recs'))}</th><th class="num">${esc(t('sum.norg'))}</th></tr></thead><tbody>
    ${(an.top_peptides || []).map((p, i) => `
      <tr>
        <td class="num">${i + 1}</td>
        <td class="seq">${esc(p.seq_display || '—')}</td>
        <td class="num">${p.length ?? '—'}</td>
        <td class="num">${nf(p.n_records)}</td>
        <td class="num">${p.n_org ?? '—'}</td>
      </tr>`).join('') || `<tr><td colspan="5"><div class="empty">${esc(t('chart.empty'))}</div></td></tr>`}
    </tbody></table>`;

  // 選擇性
  $('#table-selectivity').innerHTML = `
    <table><thead><tr><th>${esc(t('sum.seq'))}</th><th class="num">${esc(t('sum.len'))}</th>
      <th class="num">${esc(t('sum.micrecs'))}</th><th class="num">${esc(t('sum.hemrecs'))}</th></tr></thead><tbody>
    ${(an.selectivity || []).map(p => `
      <tr>
        <td class="seq">${esc(p.seq_display || '—')}</td>
        <td class="num">${p.length ?? '—'}</td>
        <td class="num">${nf(p.n_mic)}</td>
        <td class="num" style="color:${p.n_hc > 0 ? '#fb7185' : 'inherit'}">${nf(p.n_hc)}</td>
      </tr>`).join('') || `<tr><td colspan="4"><div class="empty">${esc(t('chart.empty'))}</div></td></tr>`}
    </tbody></table>`;

  // MIC vs HC50 選擇性散佈圖（語言切換／視窗改變時重繪）
  if (STATE.scatter && STATE.scatter.points && STATE.scatter.points.length) {
    const schost = $('#chart-scatter');
    if (schost) drawScatter(schost, STATE.scatter);
  }

  // v1.7 跨菌種熱圖
  loadHeatmap();
  // v1.7 統計分布
  loadStatsDist();
}

/* ================= v1.7 跨菌種熱圖 ================= */
// MIC 顏色分級（µg/ml，對數分箱）
function heatColor(val, isHc = false) {
  if (val == null || val <= 0) return null;
  const lv = Math.log10(Math.max(val, 1e-6));
  if (isHc) {
    // 溶血：數值越高越危險（顏色偏紅）
    if (lv < 1)  return '#fbbf24';  // <10  低風險
    if (lv < 2)  return '#fb7185';  // 10-100 中
    if (lv < 3)  return '#e11d48';  // 100-1000 高風險
    return '#7f1d1d';              // >1000 極高
  }
  // MIC/MBC：數值越低效力越強（顏色偏深）
  if (lv < 0)    return '#1d4ed8';  // <1  極強
  if (lv < 1)   return '#3b82f6';  // 1-10  強
  if (lv < 2)   return '#60a5fa';  // 10-100 中
  if (lv < 3)   return '#fbbf24';  // 100-1000 弱
  return '#94a3b8';               // >1000 很弱／無效
}

function heatCellLabel(cell) {
  if (!cell || cell.ugml == null) return '';
  const ugml = cell.ugml;
  if (ugml >= 100) return String(Math.round(ugml));
  if (ugml >= 10)  return ugml.toFixed(1);
  return ugml.toFixed(2);
}

async function loadHeatmap() {
  const host = $('#heatmap-table');
  if (!host) return;
  const org = ($('#hm-org') && $('#hm-org').value) || '';
  const limit = ($('#hm-limit') && $('#hm-limit').value) || '50';
  host.innerHTML = `<div class="loading"><span class="spinner"></span> ${esc(t('chart.loading'))}</div>`;
  try {
    const d = await api('/api/heatmap', { org, limit });
    const orgs = d.organisms || [];
    const labels = d.org_labels || {};
    const rows = (d.peptides || []).map(p => {
      const name = p.name || p.seq_display || p.seq_key || '—';
      const seq = p.seq_display || p.seq_key || '';
      const cells = p.cells || {};
      return {
        name, seq,
        row: orgs.map(k => {
          const c = cells[k];
          return c ? { val: c.ugml, cell: c } : null;
        })
      };
    });
    renderHeatmap(host, rows, orgs, labels, d.org);
  } catch (e) {
    host.innerHTML = `<div class="empty">${esc(e.message || t('chart.empty'))}</div>`;
  }
}

function renderHeatmap(host, rows, orgs, labels, filteredOrg) {
  if (!rows.length) {
    host.innerHTML = `<div class="empty">${esc(t('chart.empty'))}</div>`;
    return;
  }
  const orgKeys = filteredOrg && filteredOrg !== 'ALL' ? [filteredOrg] : orgs;
  const th = orgKeys.map(k => {
    const zh = (labels[k] && labels[k].zh) || k;
    return `<th class="hm-org" style="--oc:${ORG_COLOR[k] || '#94a3b8'}">${esc(k)} ${esc(zh)}</th>`;
  }).join('');
  const trs = rows.map((r, ri) => {
    const tds = orgKeys.map(k => {
      const cell = r.row.find(c => c && c.cell);
      // r.row is indexed by full orgs, need to map to orgKeys
      const cIdx = orgs.indexOf(k);
      const c = cIdx >= 0 ? r.row[cIdx] : null;
      if (!c || c.val == null) return `<td class="hm-cell hm-na">—</td>`;
      const isHc = k === 'HC';
      const bg = heatColor(c.val, isHc);
      const label = heatCellLabel({ ugml: c.val });
      const title = t('heat.title', {
        org: k, val: label,
        unit: t('heat.ugml'), metric: (c.cell && c.cell.metric) || 'MIC',
      });
      return `<td class="hm-cell" style="background:${bg};color:${isHc ? '#fff' : (c.val < 1 ? '#fff' : '#fff')};cursor:pointer"
        title="${esc(title)}" data-seq="${esc(r.seq)}">${esc(label)}</td>`;
    }).join('');
    return `<tr>
      <td class="hm-name seq">${esc(r.name)}</td>
      <td class="hm-seq">${esc(r.seq)}</td>
      ${tds}
    </tr>`;
  }).join('');
  host.innerHTML = `
    <div class="hm-scroll">
      <table class="hm-table">
        <thead><tr>
          <th class="hm-name-h">${esc(t('heat.peptide'))}</th>
          <th class="hm-seq-h">${esc(t('heat.seq'))}</th>
          ${th}
        </tr></thead>
        <tbody>${trs}</tbody>
      </table>
    </div>
    <div class="hm-legend">
      <span data-i18n="heat.legend.strong">強效（MIC &lt; 1 µg/ml）</span>
      <span data-i18n="heat.legend.mid">中等（1–100）</span>
      <span data-i18n="heat.legend.weak">弱效（&gt; 100）</span>
      <span data-i18n="heat.legend.hc">溶血（HC，越高越危險）</span>
      <span data-i18n="heat.legend.na">無資料</span>
    </div>`;
  // 點擊跳轉到查詢
  host.querySelectorAll('.hm-cell[data-seq]').forEach(td => {
    td.addEventListener('click', () => {
      const seq = td.dataset.seq;
      if (seq) jumpToSearch(seq);
    });
  });
}

/* ================= v1.7 統計分布 ================= */
async function loadStatsDist() {
  const host = $('#st-dist-table');
  if (!host) return;
  const metric = $('#st-metric').value;
  const group = $('#st-group').value;
  host.innerHTML = `<div class="loading"><span class="spinner"></span> ${esc(t('chart.loading'))}</div>`;
  try {
    const d = await api('/api/statistics', { metric, group_by: group });
    renderStatsDist(host, d, metric, group);
  } catch (e) {
    host.innerHTML = `<div class="empty">${esc(e.message || t('chart.empty'))}</div>`;
  }
}

function renderStatsDist(host, d, metric, group) {
  const dist = d.distribution || {};
  const groups = Object.entries(dist).sort((a, b) => {
    const oa = a[1].n || 0, ob = b[1].n || 0;
    return ob - oa;
  });
  const colLabel = {
    org_group: t('st.col.org'), ind_family: t('st.col.family'),
    source_folder: t('st.col.source'),
  }[group] || group;

  const rows = groups.map(([g, s]) => {
    if (!s || s.n === 0) return '';
    return `<tr>
      <td><span class="pill">${esc(g)}</span></td>
      <td class="num">${nf(s.n)}</td>
      <td class="num">${nf1(s.median)}</td>
      <td class="num">${nf1(s.p25)} – ${nf1(s.p75)}</td>
      <td class="num">${nf1(s.mean)}</td>
      <td class="num">${nf1(s.min)} – ${nf1(s.max)}</td>
      <td class="num">${nf1(s.sd)}</td>
    </tr>`;
  }).join('');

  host.innerHTML = `
    <table><thead><tr>
      <th>${esc(colLabel)}</th>
      <th class="num">${esc(t('st.n'))}</th>
      <th class="num">${esc(t('st.median'))}</th>
      <th class="num">${esc(t('st.iqr'))}</th>
      <th class="num">${esc(t('st.mean'))}</th>
      <th class="num">${esc(t('st.range'))}</th>
      <th class="num">${esc(t('st.sd'))}</th>
    </tr></thead><tbody>${rows || `<tr><td colspan="7"><div class="empty">${esc(t('chart.empty'))}</div></td></tr>`}</tbody></table>`;
}

async function loadStatsCompare() {
  const host = $('#st-compare-result');
  if (!host) return;
  const a = $('#st-a').value, b = $('#st-b').value;
  if (!a || !b || a === b) {
    host.innerHTML = `<div class="empty">${esc(t('st.same'))}</div>`;
    return;
  }
  const metric = $('#st-metric').value;
  host.innerHTML = `<div class="loading"><span class="spinner"></span> ${esc(t('chart.loading'))}</div>`;
  try {
    const d = await api('/api/statistics', {
      metric, org_a: a, org_b: b,
    });
    const cmp = d.comparison;
    if (cmp && cmp.error) {
      host.innerHTML = `<div class="empty">${esc(cmp.error)}</div>`;
      return;
    }
    if (!cmp) { host.innerHTML = ''; return; }
    const sig = cmp.significant_005;
    host.innerHTML = `
      <div class="cmp-banner ${sig ? 'cmp-sig' : 'cmp-ns'}">
        <span class="cmp-sig-label">${sig ? t('st.sig') : t('st.ns')}</span>
        <span class="cmp-detail">
          ${esc(a)} <b>${nf1(cmp.median_a)}</b> vs ${esc(b)} <b>${nf1(cmp.median_b)}</b>
          （µg/ml） · t=${nf1(cmp.t_stat)} (df=${cmp.df}) p=${fmtP(cmp.p_ttest)} ·
          U=${cmp.mann_whitney_U} p=${fmtP(cmp.p_mann_whitney)} ·
          d=${nf1(cmp.cohens_d)}
        </span>
      </div>
      <table><thead><tr>
        <th>${esc(a)}</th><th>${esc(b)}</th>
      </tr><tr>
        <td class="num">n=${nf(cmp.n_a)}</td>
        <td class="num">n=${nf(cmp.n_b)}</td>
      </tr><tr>
        <td class="num">${esc(t('st.median'))}: ${nf1(cmp.median_a)}</td>
        <td class="num">${esc(t('st.median'))}: ${nf1(cmp.median_b)}</td>
      </tr><tr>
        <td class="num">${esc(t('st.mean'))}: ${nf1(cmp.mean_a)} ± ${nf1(cmp.sd_a)}</td>
        <td class="num">${esc(t('st.mean'))}: ${nf1(cmp.mean_b)} ± ${nf1(cmp.sd_b)}</td>
      </tr></thead><tbody></tbody></table>`;
  } catch (e) {
    host.innerHTML = `<div class="empty">${esc(e.message || t('chart.empty'))}</div>`;
  }
}

function fmtP(p) {
  if (p == null) return '—';
  if (p < 0.0001) return '< 0.0001';
  return String(p);
}

/* ================= v1.7 資料溯源 ================= */
async function loadProvenance() {
  const host = $('#prov-result');
  if (!host) return;
  const q = ($('#prov-q') && $('#prov-q').value || '').trim();
  if (!q) { host.innerHTML = ''; return; }
  host.innerHTML = `<div class="loading"><span class="spinner"></span> ${esc(t('chart.loading'))}</div>`;
  try {
    // 先用 search 找到 rid，再查溯源
    const sd = await api('/api/search', { q, limit: 5 });
    const hits = (sd.hits || []);
    if (!hits.length) {
      host.innerHTML = `<div class="empty">${esc(t('prov.none', { q }))}</div>`;
      return;
    }
    // 取第一筆 hit 的 rid
    const rid = hits[0].rid;
    const pd = await api('/api/provenance', { rid });
    renderProvenance(host, pd, q);
  } catch (e) {
    host.innerHTML = `<div class="empty">${esc(e.message || t('chart.empty'))}</div>`;
  }
}

function renderProvenance(host, d, query) {
  if (d.error) { host.innerHTML = `<div class="empty">${esc(d.error)}</div>`; return; }
  const pe = d.peptide || {};
  const fields = [
    ['rid', d.rid], ['peptide', pe.seq_display || ''],
    ['length', pe.length], ['seq_key', d.seq_key || ''],
    ['reference', d.reference], ['url', d.url],
    ['source_folder', d.source_folder], ['source_file', d.source_file],
    ['src_tag', d.src_tag], ['dataset', d.dataset],
    ['medium', d.medium], ['ph', d.ph],
    ['salt_type', d.salt_type], ['ion_strength', d.ion_strength],
    ['cfu', d.cfu], ['assay_group', d.assay_group],
    ['notes', d.notes], ['dbaasp_id', d.dbaasp_id],
    ['synth_type', d.synth_type], ['complexity', d.complexity],
  ];
  const rows = fields
    .filter(([, v]) => v != null && v !== '')
    .map(([k, v]) => {
      const label = PROV_LABELS[k] || k;
      const cls = (k === 'url') ? 'prov-link' : (k === 'reference') ? 'prov-ref' : '';
      const val = (k === 'url') ? `<a href="${esc(String(v))}" target="_blank" rel="noopener">${esc(v)}</a>` : esc(String(v));
      return `<tr><td class="prov-k">${esc(label)}</td><td class="prov-v ${cls}">${val}</td></tr>`;
    }).join('');
  host.innerHTML = `
    <div class="prov-meta">
      <span class="prov-query">${esc(t('prov.matched', { q: query }))}</span>
      ${pe.pid ? `<span class="pill org">${esc(t('prov.pid'))} ${esc(pe.pid)}</span>` : ''}
    </div>
    <table class="prov-table"><tbody>${rows || `<tr><td colspan="2"><div class="empty">${esc(t('prov.empty'))}</div></td></tr>`}</tbody></table>`;
}

const PROV_LABELS = {
  rid: '紀錄 ID', peptide: '序列', length: '長度',
  seq_key: 'seq_key', reference: '參考文獻', url: '網址',
  source_folder: '資料來源夾', source_file: '原始檔案',
  src_tag: 'src_tag', dataset: '資料集',
  medium: '培養基', ph: 'pH', salt_type: '鹽類',
  ion_strength: '離子強度', cfu: 'CFU 基數',
  assay_group: '檢測分組', notes: '備註',
  dbaasp_id: 'DBAASPS ID', synth_type: '合成方式',
  complexity: '複雜度',
};


const ORG_ORDER_IDX = (k) => ['EC', 'PA', 'SA', 'NTM', 'MTB', 'HC'].indexOf(k);

/** 對數軸用的精簡數字標籤 */
function compactNum(v) {
  if (v == null) return '';
  const a = Math.abs(v);
  if (a === 0) return '0';
  if (a >= 1000) return v.toExponential(0).replace('e+', 'e');
  if (a >= 1) return String(Math.round(v * 100) / 100);
  if (a >= 0.01) return String(Math.round(v * 1000) / 1000);
  return v.toExponential(0).replace('e-', 'e−');
}

function micSummaryOrdered(ms) {
  return Object.fromEntries(Object.entries(ms).sort((a, b) => ORG_ORDER_IDX(a[0]) - ORG_ORDER_IDX(b[0])));
}

$$('#hist-toggle button').forEach(b => {
  b.addEventListener('click', () => {
    $$('#hist-toggle button').forEach(x => x.classList.toggle('on', x === b));
    STATE.histMode = b.dataset.h;
    if (STATE.analytics) renderOverview();
  });
});

/* ---------------- 篩選器選項 ---------------- */
/** 記住各 select 目前選取值（語言切換重建選項時要還原） */
const FACET_SELECTS = ['#f-org', '#f-family', '#f-indicator', '#f-source', '#f-unit', '#f-comparison'];

function facetState() {
  return {
    org: $('#f-org').value, family: $('#f-family').value,
    indicator: $('#f-indicator').value, source: $('#f-source').value,
    unit: $('#f-unit').value, comparison: $('#f-comparison').value,
  };
}

/**
 * 重新載入篩選器選項。
 *  - 依「目前菌種／指標家族」向後端要對應的選項（級聯連動）
 *  - 重建選項後還原原本選取值；若該值在新清單中不存在則退回 ALL
 *    這樣語言切換、菌種切換都不會把使用者已選的條件洗掉。
 *  - opts.reset=true 時不還原，全部回到 ALL（供「重設」使用）
 */
async function loadFacets(opts) {
  const reset = !!(opts && opts.reset);
  const cur = reset
    ? { org: 'ALL', family: 'ALL', indicator: 'ALL', source: 'ALL', unit: 'ALL', comparison: 'ALL' }
    : facetState();
  try {
    const q = {};
    if (cur.org && cur.org !== 'ALL') q.org = cur.org;
    if (cur.family && cur.family !== 'ALL') q.family = cur.family;
    const f = await api('/api/facets', q);
    STATE.facets = f;

    // 菌種清單永遠完整（菌種選擇器不能自我限縮）
    fillSelect('#f-org', [{ v: 'ALL', t: t('f.all.org') },
      ...f.orgs.map(o => ({ v: o.key, t: `${o.key} ${orgLabel(o.key)}（${nf(o.n)}）` }))], cur.org);

    // 以下清單依上方條件縮小；數量為 0 的項目不再列出，避免選了必然 0 筆
    fillSelect('#f-family', [{ v: 'ALL', t: t('f.all.family') },
      ...Object.entries(f.families).sort((a, b) => b[1] - a[1])
        .map(([k, v]) => ({ v: k, t: `${famLabel(k)}（${nf(v)}）` }))], cur.family);
    fillSelect('#f-indicator', [{ v: 'ALL', t: t('f.all.indicator') },
      ...Object.keys(f.indicators).sort().map(k => ({ v: k, t: k }))], cur.indicator);
    fillSelect('#f-source', [{ v: 'ALL', t: t('f.all.source') },
      ...Object.keys(f.sources).sort().map(k => ({ v: k, t: k }))], cur.source);
    fillSelect('#f-unit', [{ v: 'ALL', t: t('f.all.unit') },
      ...Object.keys(f.units).sort().map(k => ({ v: k, t: k }))], cur.unit);
    fillSelect('#f-comparison', [{ v: 'ALL', t: t('f.all') },
      ...Object.keys(f.comparisons).sort().map(k => ({ v: k, t: k }))], cur.comparison);

    renderOrgPicker();
  } catch (e) { console.warn('facets', e); }
}

const famLabel = (k) => t('fam.' + k) || k;

/**
 * 填入選項並盡量還原選值。
 * 原本的 innerHTML 重建會讓 select 退回第一項（ALL），
 * 造成「上方選了 SA，下方篩選卻顯示 ALL」的不一致。
 */
function fillSelect(sel, opts, keep) {
  const el = $(sel);
  if (!el) return;
  if (keep === undefined) keep = el.value;
  el.innerHTML = opts.map(o => `<option value="${esc(o.v)}">${esc(o.t)}</option>`).join('');
  if (keep != null && opts.some(o => o.v === keep)) el.value = keep;
  else el.value = opts.length ? opts[0].v : '';
}

/* ---------------- 全部資料 ---------------- */
const REC_COLS = [
  ['rid', 'rid'], ['series_id', '系列編號'], ['data_id', '資料ID'], ['name', '名稱'],
  ['sequence', '序列'], ['seq_len_text', '長度'], ['org_group', '菌種'], ['organism_norm', '菌種(正規化)'],
  ['indicator', '指標'], ['value_text', '活性值'], ['unit', '單位'], ['comparison', '比較'],
  ['concentration', '濃度'], ['target_raw', '目標/菌株'], ['medium', '培養基'], ['ph', 'pH'],
  ['cfu', 'CFU組'], ['source_folder', '來源資料夾'], ['src_tag', '來源CSV'], ['reference', '參考文獻'],
  ['url', '網址'], ['dbaasp_id', 'DBAASP_ID'], ['owner_peptide_id', 'owner_peptide_id'],
  ['record_key', 'record_key'], ['synth_type', '合成類型'], ['complexity', '複雜度'],
  ['peptide_class', '肽主名'], ['organism_type', '菌種類別'], ['target_class', '目標分類'],
  ['activity_function', '活性功能'], ['assay_group', '活性測量組'], ['salt_type', '鹽類型'],
  ['ion_strength', '離子強度'], ['value_num_text', '值數值'], ['value_min_text', '最小值'],
  ['value_max_text', '最大值'], ['seq_len', '實算長度'], ['ind_family', '指標家族'],
  ['cmp_norm', '比較(正規化)'], ['value_extra', '值附加'], ['hemolysis_pct', '溶血百分比'],
];

/** 欄位顯示名稱：優先取雙語字典，缺漏時回退到 REC_COLS 內的繁中標籤 */
const colLabel = (c) => {
  const k = 'col.' + c[0];
  const s = t(k);
  return (s === k) ? c[1] : s;
};

function recParams() {
  return {
    q: $('#f-q').value.trim(), org: $('#f-org').value, family: $('#f-family').value,
    indicator: $('#f-indicator').value, source: $('#f-source').value, unit: $('#f-unit').value,
    comparison: $('#f-comparison').value, min_value: $('#f-min').value, max_value: $('#f-max').value,
    page: STATE.rec.page, page_size: STATE.rec.size, sort: STATE.rec.sort, order: STATE.rec.order,
  };
}

async function loadRecords() {
  const host = $('#rec-table');
  host.innerHTML = `<div class="loading"><span class="spin"></span> ${esc(t('rec.loading'))}</div>`;
  try {
    const d = await api('/api/records', recParams());
    STATE.rec.total = d.total; STATE.rec.totalPages = d.total_pages;
    const allCols = $('#f-allcols').checked;
    const cols = allCols
      ? REC_COLS
      : REC_COLS.filter(c => ['rid', 'series_id', 'data_id', 'name', 'sequence', 'seq_len_text',
        'org_group', 'indicator', 'value_text', 'unit', 'comparison', 'target_raw',
        'medium', 'cfu', 'source_folder', 'reference'].includes(c[0]));

    $('#rec-summary').textContent = t('rec.summary', {
      n: nf(d.total),
      a: d.total ? (d.page - 1) * d.page_size + 1 : 0,
      b: Math.min(d.page * d.page_size, d.total),
    });

    if (!d.records.length) {
      host.innerHTML = `<div class="empty">${esc(t('rec.empty'))}</div>`;
      $('#rec-pager').innerHTML = '';
      return;
    }

    const head = cols.map(c => {
      const sp = SORTABLE.get(c[0]);
      const active = sp && STATE.rec.sort === sp ? ' ' + STATE.rec.order : '';
      return `<th class="${sp ? 'sortable' : ''}${active}" data-col="${c[0]}"
        ${sp ? `data-sort="${sp}"` : ''}>${esc(colLabel(c))}</th>`;
    }).join('');
    const body = d.records.map(r => '<tr>' + cols.map(c => {
      const k = c[0];
      if (k === 'sequence') {
        const s = r[k] || '';
        return `<td class="seq" title="${esc(s)}">${esc(s) || '—'}</td>`;
      }
      if (k === 'value_text') return `<td class="nowrap">${valCell(r)}</td>`;
      if (k === 'org_group') return `<td class="nowrap"><span class="pill org">${esc(r[k] || '')}</span></td>`;
      if (k === 'indicator') return `<td class="nowrap"><span class="pill ${FAM_PILL(r[k])}">${esc(r[k] || '')}</span></td>`;
      if (k === 'url') return r[k] ? `<td class="nowrap"><a class="link" href="${esc(r[k])}" target="_blank" rel="noopener">${esc(t('link.original'))}</a></td>` : '<td>—</td>';
      if (k === 'name') {
        const s = r[k] || '';
        return `<td class="wrap" title="${esc(s)}">${esc(s) || '—'}</td>`;
      }
      if (k === 'target_raw') {
        const s = r[k] || '';
        return `<td class="wrap" title="${esc(s)}">${esc(s) || '—'}</td>`;
      }
      const v = r[k];
      return `<td>${v === null || v === undefined || v === '' ? '—' : esc(v)}</td>`;
    }).join('') + '</tr>').join('');

    host.innerHTML = `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;

    $$('th.sortable', host).forEach(th => th.addEventListener('click', () => {
      const col = th.dataset.sort;
      if (!col) return;
      if (STATE.rec.sort === col) STATE.rec.order = STATE.rec.order === 'asc' ? 'desc' : 'asc';
      else { STATE.rec.sort = col; STATE.rec.order = 'asc'; }
      STATE.rec.page = 1;
      loadRecords();
    }));

    renderPager($('#rec-pager'), d, (p) => { STATE.rec.page = p; loadRecords(); });
  } catch (e) {
    host.innerHTML = `<div class="empty">${esc(t('rec.fail', { e: e.message }))}</div>`;
  }
}

/** 可排序欄位：前端欄位名 → 後端 sort 參數 */
const SORTABLE = new Map([
  ['rid', 'rid'], ['series_id', 'series_id'], ['data_id', 'data_id'],
  ['name', 'name'], ['seq_len_text', 'length'], ['org_group', 'organism'],
  ['indicator', 'indicator'], ['value_text', 'value'], ['unit', 'unit'],
  ['source_folder', 'source'], ['medium', 'medium'], ['cfu', 'cfu'],
]);

function renderPager(host, d, cb) {
  if (!d.total) { host.innerHTML = ''; return; }
  const cur = d.page, last = d.total_pages || Math.ceil((d.total || 0) / (d.page_size || 50)) || 1;
  const nums = [];
  const push = (n) => nums.push(n);
  if (last <= 9) { for (let i = 1; i <= last; i++) push(i); }
  else {
    push(1);
    if (cur > 3) push('…');
    for (let i = Math.max(2, cur - 2); i <= Math.min(last - 1, cur + 2); i++) push(i);
    if (cur < last - 2) push('…');
    push(last);
  }
  host.innerHTML = `
    <div class="pager-info">${esc(t('pager.info', { p: nf(d.page), t: nf(d.total_pages), s: d.page_size, n: nf(d.total) }))}</div>
    <div class="pager-btns">
      <button class="pg" data-p="1" ${cur === 1 ? 'disabled' : ''}>«</button>
      <button class="pg" data-p="${cur - 1}" ${cur === 1 ? 'disabled' : ''}>‹</button>
      ${nums.map(n => n === '…' ? '<span class="pg" style="border:0;background:none">…</span>'
        : `<button class="pg ${n === cur ? 'on' : ''}" data-p="${n}">${n}</button>`).join('')}
      <button class="pg" data-p="${cur + 1}" ${cur === last ? 'disabled' : ''}>›</button>
      <button class="pg" data-p="${last}" ${cur === last ? 'disabled' : ''}>»</button>
    </div>`;
  $$('.pg[data-p]', host).forEach(b => b.addEventListener('click', () => {
    const p = parseInt(b.dataset.p, 10);
    if (p >= 1 && p <= last && p !== cur) cb(p);
  }));
}

['#f-q', '#f-min', '#f-max'].forEach(s => {
  let t;
  $(s).addEventListener('input', () => {
    clearTimeout(t);
    t = setTimeout(() => { STATE.rec.page = 1; loadRecords(); }, 380);
  });
});
['#f-family', '#f-indicator', '#f-source', '#f-unit', '#f-comparison', '#f-size']
  .forEach(s => $(s).addEventListener('change', () => {
    if (s === '#f-size') STATE.rec.size = parseInt($('#f-size').value, 10);
    // 連動：指標家族變了，活性指標清單要跟著縮小（否則會列出別家族的值，選了 0 筆）
    if (s === '#f-family') refreshIndicatorOptions();
    STATE.rec.page = 1; loadRecords();
  }));

/**
 * 指標家族 → 活性指標 的級聯。
 * 只重建 #f-indicator，不動其他選單；若原本選的指標不在新清單內就退回 ALL。
 */
async function refreshIndicatorOptions() {
  const sel = $('#f-indicator');
  if (!sel) return;
  const keep = sel.value;
  const fam = $('#f-family').value;
  const org = $('#f-org').value;
  try {
    const q = {};
    if (org && org !== 'ALL') q.org = org;
    if (fam && fam !== 'ALL') q.family = fam;
    const f = await api('/api/facets', q);
    STATE.facets = Object.assign(STATE.facets || {}, { indicators: f.indicators });
    fillSelect('#f-indicator', [{ v: 'ALL', t: t('f.all.indicator') },
      ...Object.keys(f.indicators).sort().map(k => ({ v: k, t: k }))], keep);
  } catch (e) { console.warn('indicator facets', e); }
}
$('#f-org').addEventListener('change', () => {
  // 連動：把「全部資料」的菌種篩選同步回頂層菌種選擇，selectOrg 會依目前子頁籤重載
  selectOrg($('#f-org').value);
});
$('#f-allcols').addEventListener('change', loadRecords);
$('#btn-reset').addEventListener('click', () => {
  $('#f-q').value = ''; $('#f-min').value = ''; $('#f-max').value = '';
  $('#f-size').value = '50'; STATE.rec.size = 50;
  // 連動：重設時一併把頂層菌種選擇回到「全部菌種」，
  // 並讓 selectOrg 以 reset 模式重建所有篩選器（全部回到 ALL）。
  selectOrg('ALL', { reset: true });
});
/* 匯出目前篩選結果；overrides 可覆寫特定條件（例如指定菌種） */
function downloadExport(overrides, label) {
  const p = recParams();
  delete p.page; delete p.page_size; delete p.sort; delete p.order;
  Object.assign(p, overrides || {});
  const cols = $('#f-allcols').checked ? REC_COLS.map(c => c[0]) : undefined;
  const url = new URL('/api/records/export', location.origin);
  for (const [k, v] of Object.entries(p)) if (v !== '' && v != null) url.searchParams.set(k, v);
  if (cols) url.searchParams.set('columns', cols.join(','));
  toast(t('toast.export', { x: label || 'CSV' }));
  window.location.href = url.toString();
}
$('#btn-export').addEventListener('click', () => downloadExport());
$('#btn-export-ntm').addEventListener('click', () => downloadExport({ org: 'NTM' }, 'NTM'));
$('#btn-export-mtb').addEventListener('click', () => downloadExport({ org: 'MTB' }, 'TM'));

/* ---------------- 補充資料（DBASSP 為主去重） ---------------- */
let SUPP_TABLE = 'value_diff_pairs';
let SUPP_LOADED = false;

async function loadSupplement() {
  const host = $('#supp-table');
  const summary = $('#supp-summary');
  if (!host) return;
  const q = ($('#supp-q') && $('#supp-q').value || '').trim();
  host.innerHTML = `<div class="loading"><span class="spin"></span> ${esc(t('rec.loading'))}</div>`;
  try {
    const d = await api('/api/supplement', {
      table: SUPP_TABLE, q, limit: 50, offset: 0 });
    const card = $('#supp-card');
    if (card && d.summary) card.style.display = '';
    SUPP_LOADED = true;
    if (summary) {
      summary.innerHTML =
        `<span class="pill">supplement ${nf(d.summary.supplement || 0)}</span> ` +
        `<span class="pill">removed_records ${nf(d.summary.removed_records || 0)}</span> ` +
        `<span class="pill">${esc(SUPP_TABLE)} ${nf(d.total)}</span>`;
    }
    if (!d.items.length) {
      host.innerHTML = `<div class="empty">${esc(t('supp.none'))}</div>`;
      return;
    }
    let head, body;
    if (SUPP_TABLE === 'value_diff_pairs') {
      head = ['seq_key', 'org_group', 'ind_family',
        t('supp.cols.removed'), t('supp.cols.dbaasp'),
        t('supp.cols.src'), t('supp.cols.fam')].map(h =>
        `<th>${esc(h)}</th>`).join('');
      body = d.items.map(r => `<tr>
        <td class="seq mono">${esc(r.seq_key || '')}</td>
        <td><span class="pill org">${esc(r.org_group || '')}</span></td>
        <td><span class="pill ${FAM_PILL(r.ind_family)}">${esc(r.ind_family || '')}</span></td>
        <td class="mono">${esc(r.removed_value_num ?? r.removed_value_text ?? '—')}</td>
        <td class="mono" style="color:#22d3ee">${esc(r.dbaasp_value_num ?? r.dbaasp_value_text ?? '—')}</td>
        <td>${esc(r.removed_source_folder || '—')}</td>
        <td>${esc(r.dbaasp_data_id || '—')}</td>
      </tr>`).join('');
    } else {
      head = ['rid', 'seq_key', 'org_group', 'source_folder', 'value_num',
        'dbaasp_id', 'reference'].map(h => `<th>${esc(h)}</th>`).join('');
      body = d.items.map(r => `<tr>
        <td class="num">${esc(r.rid ?? '')}</td>
        <td class="seq mono">${esc(r.seq_key || '')}</td>
        <td><span class="pill org">${esc(r.org_group || '')}</span></td>
        <td>${esc(r.source_folder || '—')}</td>
        <td class="mono">${esc(r.value_num ?? '—')}</td>
        <td class="mono">${esc(r.dbaasp_id || '—')}</td>
        <td class="wrap">${esc((r.reference || '').slice(0, 80))}</td>
      </tr>`).join('');
    }
    host.innerHTML = `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>
      <p class="sub">${esc(t('supp.sub'))}</p>`;
  } catch (e) {
    host.innerHTML = `<div class="empty">${esc(e.message || t('rec.loadfail', { e: e.message }))}</div>`;
  }
}

if ($('#btn-supp-search')) {
  $('#supp-btn-diff').addEventListener('click', () => {
    SUPP_TABLE = 'value_diff_pairs';
    $('#supp-btn-diff').classList.add('on');
    $('#supp-btn-removed').classList.remove('on');
    loadSupplement();
  });
  $('#supp-btn-removed').addEventListener('click', () => {
    SUPP_TABLE = 'removed_records';
    $('#supp-btn-removed').classList.add('on');
    $('#supp-btn-diff').classList.remove('on');
    loadSupplement();
  });
  $('#btn-supp-search').addEventListener('click', loadSupplement);
  $('#supp-q').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') loadSupplement();
  });
  loadSupplement();
}

/* ---------------- 02 頁：SI 專區（MIC × HC50） ---------------- */
let SI_PAGE = 1;
let SI_SEQ = 0;   // 請求序號：快速切換菌種時只採用最後一次載入的回應
/** SI 專區自己的菌種篩選（'' = 全部）。null 表示尚未初始化，首載時跟隨上方步驟 1。 */
let SI_ORG = null;
/** 分析模式：single（單菌種排行）／multi（多菌種排行）／matrix（多菌種對照表） */
let SI_MODE = 'single';

/** 依目前模式切換控制項的可見性（單菌種才有菌種／每頁；對照表有自己的排序與菌種數篩選） */
function syncSiModeUI() {
  const mode = $('#si-mode') ? $('#si-mode').value : 'single';
  SI_MODE = mode;
  const show = (sel, on) => { const el = $(sel); if (el) el.hidden = !on; };
  show('#si-org-wrap', mode === 'single');
  show('#si-minsi-wrap', mode !== 'matrix');
  show('#si-size-wrap', mode === 'single');
  show('#si-msort-wrap', mode === 'matrix');
  show('#si-minorgs-wrap', mode === 'matrix');
  const pg = $('#si-pager'); if (pg) pg.hidden = (mode !== 'single');
}

/** 依 facets 順序＋後端回傳的 SI 可用數，組出 SI 卡片的菌種下拉選項。 */
function siOrgOptions() {
  const counts = (STATE.si && STATE.si.org_counts) || {};
  const f = STATE.facets;
  const order = (f && f.orgs && f.orgs.length) ? f.orgs.map(o => o.key)
                                               : ['EC', 'PA', 'SA', 'MTB', 'NTM', 'HC'];
  const items = [{ v: '', t: t('s.org.all') + (counts.ALL != null ? `（${nf(counts.ALL)}）` : '') }];
  order.forEach(k => {
    const n = counts[k];
    if (!n) return;   // 該菌種沒有同時具 MIC＋HC50 的序列（或無 MIC 資料，如 HC）時不列出
    items.push({ v: k, t: `${k} ${orgLabel(k)}${n != null ? `（${nf(n)}）` : ''}` });
  });
  return items;
}

function renderSiOrgSelect() {
  if (!$('#si-org')) return;
  const opts = siOrgOptions();
  const keep = (SI_ORG != null && opts.some(o => o.v === SI_ORG)) ? SI_ORG : '';
  fillSelect('#si-org', opts, keep);
}

async function loadSi() {
  const host = $('#si-table');
  if (!host) return;
  host.innerHTML = `<div class="loading"><span class="spin"></span> ${esc(t('rec.loading'))}</div>`;
  if (SI_ORG == null) SI_ORG = normOrg(sOrg);
  const org = SI_ORG;
  const mode = ($('#si-mode') ? $('#si-mode').value : 'single') || 'single';
  SI_MODE = mode;
  const seq = ++SI_SEQ;
  try {
    const d = await api('/api/si', {
      org: mode === 'single' ? org : '',
      mode,
      min_si: ($('#si-minsi') ? $('#si-minsi').value : ''),
      sort: ($('#si-sort') ? $('#si-sort').value : 'si'),
      page: SI_PAGE, page_size: $('#si-size') ? $('#si-size').value : 50,
    });
    if (seq !== SI_SEQ) return;   // 已有更新的請求（例：快速換菌種）→ 丟棄舊回應
    STATE.si = d;
    STATE.siOrg = org;
    renderSiOrgSelect();
    syncSiModeUI();
    if (mode === 'matrix') { renderSiMatrix(d); return; }
    if (mode === 'multi') { renderSiMulti(d); return; }
    const summ = $('#si-summary');
    if (summ) {
      const a = d.total ? (d.page - 1) * d.page_size + 1 : 0;
      const b = Math.min(d.page * d.page_size, d.total);
      summ.innerHTML = `<span class="pill">${esc(t('si.summary', { n: nf(d.total), a, b }))}</span>
        ${org && org !== 'ALL' ? `<span class="pill org">${esc(org)} ${esc(orgLabel(org))}</span>` : ''}`;
    }
    if (!d.items.length) {
      host.innerHTML = `<div class="empty">${esc(t('si.none'))}</div>`;
      $('#si-pager').innerHTML = '';
      return;
    }
    // 欄位與上方「菌種胜肽清單」一致：對比 # 胜肽名稱 序列 長度 最佳MIC HC50 分子量 淨電荷 pI SI 該菌種紀錄數 總紀錄數
    const base = (d.page - 1) * d.page_size;
    const head = siHead(true);
    const body = d.items.map((r, i) => siRow(r, base + i, false)).join('');
    host.innerHTML = siTable(head, body, d.note);
    renderPager($('#si-pager'), d, (p) => { SI_PAGE = p; loadSi(); });
    bindSiCmp();
  } catch (e) {
    if (seq !== SI_SEQ) return;
    host.innerHTML = `<div class="empty">${esc(e.message || t('rec.loadfail', { e: e.message }))}</div>`;
  }
}

const SI_ORG_ROW = ['EC', 'PA', 'SA', 'NTM', 'MTB'];

function siHead(withSel) {
  const cols = [
    withSel ? t('si.col.sel') : null, '#',
    t('s.org.col.name'), t('sum.seq'), t('sum.len'),
    t('s.org.col.mic'), t('si.col.hc50'), t('s.org.col.mw'),
    t('s.org.col.charge'), t('s.org.col.pi'), t('s.org.col.si'),
    t('s.org.col.org'), t('s.org.col.all'),
  ].filter(x => x != null);
  return cols.map(h => `<th class="num" style="white-space:normal">${esc(h)}</th>`).join('');
}

/** 單一 SI 列；withOrgCol=false 時省略「菌種」欄（多菌種分組已經有標題） */
function siRow(r, idx, withOrgCol = true) {
  const siCls = r.si >= 10 ? 'ok' : (r.si >= 1 ? '' : 'warn');
  const nm = flatName(r.name) || '—';
  return `<tr>
    <td class="num"><button type="button" class="btn ghost xs btn-sicmp" data-seq="${esc(r.seq_key || '')}" data-name="${esc(flatName(r.name) || '')}" title="${esc(t('scmp.add.short'))}">＋${esc(t('scmp.add.short'))}</button></td>
    <td class="num">${idx + 1}</td>
    <td class="pname" title="${esc(nm)}">${nm === '—' ? '<span class="dim">—</span>' : esc(nm)}</td>
    <td class="seq mono" title="${esc(r.seq_key)}">${esc(r.seq_display || '')}</td>
    <td class="num">${esc(r.length ?? '—')}</td>
    <td class="num eff">${r.mic_ugml != null ? `<span class="effv">${esc(sig4(r.mic_ugml))}</span><span class="effu">µg/ml</span>` : '<span class="dim">—</span>'}</td>
    <td class="num">${r.hc50_ugml != null ? sig4(r.hc50_ugml) + (r.hc50_source && r.hc50_source !== 'formal' ? ' ' + hcTag(r.hc50_source) : '') : '—'}</td>
    <td class="num">${pcN(r.mw, 1)}</td>
    <td class="num">${pcN(r.charge, 1)}</td>
    <td class="num">${pcN(r.pi, 2)}</td>
    <td class="num"><span class="pill ${siCls}"><b>${sig4(r.si)}</b></span></td>
    ${withOrgCol ? `<td class="num">${nf(r.n_org_records ?? r.n_mic)}</td>` : ''}
    <td class="num dim">${nf(r.n_records)}</td>
  </tr>`;
}

function siTable(head, body, note) {
  return `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>
    ${note ? `<p class="sub dim">${esc(note)}</p>` : ''}`;
}

function bindSiCmp() {
  $$('#si-table .btn-sicmp').forEach(b => b.addEventListener('click', () => {
    if (addCmpSeq(b.dataset.seq, b.dataset.name)) toast(t('scmp.added', { n: CMP_SEL.size }));
  }));
}

/** 模式 multi：每個菌種一段（各自排行），頂部有跳轉錨點 */
function renderSiMulti(d) {
  const host = $('#si-table');
  const groups = d.groups || {}, counts = d.counts || d.org_counts || {};
  const orgs = (d.orgs || SI_ORG_ROW).filter(g => (groups[g] || []).length);
  const total = d.total || orgs.reduce((n, g) => n + (groups[g] || []).length, 0);
  const summ = $('#si-summary');
  if (summ) {
    summ.innerHTML = `<span class="pill">${esc(t('si.multi.summary', { n: nf(total), k: orgs.length }))}</span>` +
      orgs.map(g => `<a class="pill org" href="#si-g-${esc(g)}">${esc(g)} ${esc(orgLabel(g))} <b>${nf(counts[g] || (groups[g] || []).length)}</b></a>`).join('');
  }
  if (!total) { host.innerHTML = `<div class="empty">${esc(t('si.none'))}</div>`; return; }
  const parts = orgs.map(g => {
    const rows = groups[g] || [];
    // 每菌種各自排序：多菌種模式後端已依 sort 排好，這裡不再重排
    return `<div class="si-group" id="si-g-${esc(g)}">
      <div class="si-group-head"><span class="pill org"><b>${esc(g)}</b> ${esc(orgLabel(g))}</span>
        <span class="sub dim">${esc(t('si.multi.count', { n: nf(rows.length) }))}</span></div>
      ${siTable(siHead(false), rows.map((r, i) => siRow(r, i, false)).join(''), '')}
    </div>`;
  }).join('');
  host.innerHTML = parts + `<p class="sub dim">${esc(d.note || '')}</p>`;
  bindSiCmp();
}

/** 模式 matrix：每條序列一列，EC/PA/SA/NTM/MTB 各一組 MIC＋SI 欄 */
function renderSiMatrix(d) {
  const host = $('#si-table');
  const rows = d.matrix || [];
  const orgs = d.orgs || SI_ORG_ROW;
  const min2 = $('#si-minorgs') && $('#si-minorgs').checked;
  const msort = ($('#si-msort') ? $('#si-msort').value : 'orgs');
  let list = rows.slice();
  if (min2) list = list.filter(r => r.n_orgs >= 2);
  const keyfn = { orgs: (a, b) => (b.n_orgs - a.n_orgs) || (b.si_min - a.si_min),
                  si: (a, b) => b.si_min - a.si_min,
                  hc50: (a, b) => a.hc50_ugml - b.hc50_ugml }[msort] || (() => 0);
  list.sort(keyfn);
  const summ = $('#si-summary');
  if (summ) {
    summ.innerHTML = `<span class="pill">${esc(t('si.matrix.summary', { n: nf(list.length), k: orgs.length }))}</span>`;
  }
  if (!list.length) { host.innerHTML = `<div class="empty">${esc(t('si.matrix.none'))}</div>`; return; }
  const head = [t('si.col.sel'), '#', t('s.org.col.name'), t('sum.seq'), t('sum.len'),
    t('si.col.hc50')].concat(orgs.flatMap(g => [`${g} MIC`, `${g} SI`]))
    .concat([t('si.col.hc50'), t('si.col.n')])
    .map(h => `<th class="num" style="white-space:normal">${esc(h)}</th>`).join('');
  const body = list.map((r, i) => {
    const nm = flatName(r.name) || '—';
    const cells = orgs.map(g => {
      const o = (r.orgs || {})[g];
      if (!o) return '<td class="num dim">—</td><td class="num dim">—</td>';
      const cls = o.si >= 10 ? 'ok' : (o.si >= 1 ? '' : 'warn');
      return `<td class="num">${sig4(o.mic)}</td><td class="num"><span class="pill ${cls}"><b>${sig4(o.si)}</b></span></td>`;
    }).join('');
    return `<tr>
      <td class="num"><button type="button" class="btn ghost xs btn-sicmp" data-seq="${esc(r.seq_key || '')}" data-name="${esc(flatName(r.name) || '')}" title="${esc(t('scmp.add.short'))}">＋${esc(t('scmp.add.short'))}</button></td>
      <td class="num">${i + 1}</td>
      <td class="pname" title="${esc(nm)}">${nm === '—' ? '<span class="dim">—</span>' : esc(nm)}</td>
      <td class="seq mono" title="${esc(r.seq_key)}">${esc(r.seq_display || '')}</td>
      <td class="num">${esc(r.length ?? '—')}</td>
      <td class="num">${r.hc50_ugml != null ? sig4(r.hc50_ugml) + (r.hc50_source && r.hc50_source !== 'formal' ? ' ' + hcTag(r.hc50_source) : '') : '—'}</td>
      ${cells}
      <td class="num"><span class="pill org">${nf(r.n_orgs)}</span></td>
      <td class="num dim">${nf(r.n_records)}</td>
    </tr>`;
  }).join('');
  host.innerHTML = siTable(head, body, d.note);
  bindSiCmp();
}

if ($('#btn-si-go')) {
  $('#btn-si-go').addEventListener('click', () => { SI_PAGE = 1; loadSi(); });
  if ($('#si-size')) $('#si-size').addEventListener('change', () => { SI_PAGE = 1; loadSi(); });
  if ($('#si-minsi')) $('#si-minsi').addEventListener('keydown', (e) => { if (e.key === 'Enter') { SI_PAGE = 1; loadSi(); } });
  if ($('#si-sort')) $('#si-sort').addEventListener('change', () => { SI_PAGE = 1; loadSi(); });
  const siOrgEl = $('#si-org');
  if (siOrgEl) siOrgEl.addEventListener('change', () => {
    SI_ORG = siOrgEl.value;
    SI_PAGE = 1;
    loadSi();
  });
  if ($('#si-mode')) $('#si-mode').addEventListener('change', () => {
    syncSiModeUI();
    SI_PAGE = 1;
    loadSi();
  });
  if ($('#si-msort')) $('#si-msort').addEventListener('change', () => renderSiMatrix(STATE.si || {}));
  if ($('#si-minorgs')) $('#si-minorgs').addEventListener('change', () => renderSiMatrix(STATE.si || {}));
}

/* ---------------- 02 頁：多序列對比 ---------------- */
/** 預填 3 條真實存在的序列（有 MIC／HC50 數據者）供示範 */
const SCMP_EXAMPLES = 'KKLLKLLKLLL, GLLKRIKTLL, ILPWKWPWWPWRR';

function renderCmpEmpty() {
  const host = $('#cmp-new-result');
  if (!host) return;
  host.innerHTML = `<div class="empty">${esc(t('scmp.empty'))}</div>`;
}

/** 「載入範例」／舊 #sub=cmp 連結用：已有選項（chips）就直接比對；全空則預填範例再比對 */
function autoSeqCompare() {
  const ta = $('#cmp-seqs');
  if (ta && !ta.value.trim() && !CMP_SEL.size) {
    // 範例以 chips 呈現，每條可個別 ✕ 移除
    SCMP_EXAMPLES.split(',').forEach(s => {
      const q = s.trim().toUpperCase();
      if (q) CMP_SEL.set(CMP_MANUAL + q, { name: '', seq: q });
    });
  }
  runSeqCompare();
}

async function runSeqCompare() {
  const host = $('#cmp-new-result');
  if (!host) return;
  syncCmpSel();
  const raw = ($('#cmp-seqs') || { value: '' }).value || '';
  const seqs = [...new Set(raw.split(/[\n,;]+/).map(s => s.trim()).filter(Boolean))].slice(0, 8);
  if (seqs.length < 2) {
    host.innerHTML = `<div class="empty">${esc(t('scmp.none'))}</div>`;
    return;
  }
  host.innerHTML = `<div class="card"><div class="loading"><span class="spin"></span> ${esc(t('rec.loading'))}</div></div>`;
  const org = normOrg(sOrg);
  try {
    const d = await api('/api/seqcompare', { org, seqs: seqs.join(',') });
    STATE.cmpdata = d;
    STATE.cmpOrg = org;
    renderSeqCompare(d);
  } catch (e) {
    host.innerHTML = `<div class="empty">${esc(e.message || t('rec.loadfail', { e: e.message }))}</div>`;
  }
}

function renderSeqCompare(d) {
  const host = $('#cmp-new-result');
  const peps = d.peptides || [];
  const diffs = d.diffs || {};
  const orgName = d.org && d.org !== 'ALL' ? `${d.org} ${orgLabel(d.org)}` : t('scmp.all');
  const headCols = [t('scmp.input'), t('scmp.name'), t('scmp.length'),
    t('scmp.mw'), t('scmp.charge'), t('scmp.pi'), t('scmp.gravy'), t('scmp.boman'),
    t('scmp.mic'), t('scmp.hc50'), t('scmp.si'), t('scmp.nrec')];
  const head = headCols.map(h => `<th>${esc(h)}</th>`).join('');
  const rows = peps.map(p => {
    const missing = p.found ? '' : `<span class="pill warn">${esc(t('scmp.notfound', { s: p.input }))}</span>`;
    const cells = [
      `<td class="mono" title="${esc(p.input)}">${esc(p.input)}</td>`,
      `<td class="seq mono">${missing ? '<div>' + missing + '</div>' : ''}${esc(flatName(p.name) || '—')}
        <small class="fk" style="display:block">${esc(p.seq_display || '')}</small></td>`,
      `<td class="num">${esc(p.length ?? '—')}</td>`,
      `<td class="num">${pcN(p.mw, 0)}</td>`,
      `<td class="num">${pcN(p.charge)}</td>`,
      `<td class="num">${pcN(p.pi)}</td>`,
      `<td class="num">${pcN(p.gravy, 2)}</td>`,
      `<td class="num">${pcN(p.boman, 2)}</td>`,
      `<td class="num">${p.mic_ugml != null ? sig4(p.mic_ugml) : '—'}</td>`,
      `<td class="num">${p.hc50_ugml != null ? sig4(p.hc50_ugml) + (p.hc50_source && p.hc50_source !== 'formal' ? ' ' + hcTag(p.hc50_source) : '') : '—'}</td>`,
      `<td class="num">${p.si != null ? `<span class="pill ${p.si >= 10 ? 'ok' : p.si >= 1 ? '' : 'warn'}"><b>${sig4(p.si)}</b></span>` : '—'}</td>`,
      `<td class="num dim">${nf(p.n_mic)}／${nf(p.n_hc)}</td>`,
    ].join('');
    return `<tr>${cells}</tr>`;
  }).join('');
  // 差異點摘要
  const diffNotes = [];
  if (diffs.missing && diffs.missing.length)
    diffs.missing.forEach(s => diffNotes.push(`<span class="pill warn">${esc(t('scmp.notfound', { s }))}</span>`));
  if (diffs.no_activity && diffs.no_activity.length)
    diffs.no_activity.forEach(s => diffNotes.push(`<span class="pill dim">${esc(t('scmp.noactivity', { s, org: orgName }))}</span>`));
  const spread = (k, label, fmtMin, fmtMax) => {
    const x = diffs[k];
    if (!x) return;
    diffNotes.push(`<li>${esc(label(fmtMin(x.min), fmtMax(x.max), x.fold))}</li>`);
  };
  spread('mic', v => t('scmp.diff.mic', { fold: v.fold, min: sig4(v.min), max: sig4(v.max) }),
    x => sig4(x), x => sig4(x));
  spread('si', v => t('scmp.diff.si', { min: sig4(v.min), max: sig4(v.max), fold: v.fold }),
    x => sig4(x), x => sig4(x));
  spread('mw', v => t('scmp.diff.mw', { min: nf(v.min), max: nf(v.max), fold: v.fold }),
    x => nf(x), x => nf(x));
  spread('charge', v => t('scmp.diff.charge', { min: v.min, max: v.max }), String, String);
  spread('pi', v => t('scmp.diff.pi', { min: sig4(v.min), max: sig4(v.max) }),
    x => sig4(x), x => sig4(x));
  spread('length', v => t('scmp.diff.length', { min: v.min, max: v.max }), String, String);
  const diffHtml = diffNotes.length
    ? `<div class="diffbox"><h4>${esc(t('scmp.diff.title'))}</h4>
       <ul>${diffNotes.map(n => `<li>${n}</li>`).join('')}</ul></div>`
    : `<div class="diffbox"><h4>${esc(t('scmp.diff.title'))}</h4>
       <div class="pill ok">${esc(t('scmp.diff.none'))}</div></div>`;
  host.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div><h2>${esc(t('scmp.org', { org: orgName }))}（${peps.length} ${esc(t('scmp.input'))}）</h2></div>
      </div>
      <div class="tablewrap"><table class="seqcmp"><thead><tr>${head}</tr></thead>
      <tbody>${rows}</tbody></table></div>
      ${diffHtml}
    </div>`;
}

if ($('#btn-cmp-go')) {
  $('#btn-cmp-go').addEventListener('click', runSeqCompare);
  $('#cmp-seqs').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) runSeqCompare();
  });
  // v1.22：嵌入查詢／SI 下方後補上「加入」與「載入範例」的動作（先前這兩個控制項沒有事件綁定）
  const addCmpFromInput = () => {
    const inp = $('#cmp-add-input');
    if (!inp) return;
    const parts = inp.value.split(/[\n,;]+/).map(x => x.trim()).filter(Boolean);
    if (!parts.length) return;
    let added = 0;
    parts.forEach(x => { if (addCmpSeq(x, '')) added++; });
    inp.value = '';
    if (added) toast(t('scmp.added', { n: CMP_SEL.size }));
  };
  if ($('#cmp-add-btn')) $('#cmp-add-btn').addEventListener('click', addCmpFromInput);
  if ($('#cmp-add-input')) $('#cmp-add-input').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); addCmpFromInput(); }
  });
  if ($('#cmp-load-examples')) $('#cmp-load-examples').addEventListener('click', autoSeqCompare);
}

/* ---------------- 05 ML 預測與預選（v1.9） ---------------- */
let ML_LOADED = false;

async function mlApi(path, params) {
  const url = new URL(ML_BASE + path);
  for (const [k, v] of Object.entries(params || {}))
    if (v !== '' && v != null) url.searchParams.set(k, v);
  const r = await fetch(url, { headers: { Accept: 'application/json' } });
  if (!r.ok) {
    let m = `${r.status}`;
    try { m = (await r.json()).error || m; } catch (_) { }
    throw new Error(m);
  }
  return r.json();
}

function mlParams() {
  return {
    org: $('#ml-org').value, safety: $('#ml-safety').value.trim(),
    top_n: $('#ml-topn').value, sort: $('#ml-sort').value,
    q: $('#ml-q').value.trim(), active: $('#ml-active').value,
  };
}

async function loadMlRecommend() {
  const host = $('#ml-table');
  host.innerHTML = `<div class="loading"><span class="spin"></span> ${esc(t('rec.loading'))}</div>`;
  try {
    const d = await mlApi('/api/recommend', mlParams());
    $('#ml-summary').textContent = t('ml.summary', {
      org: d.org, total: nf(d.total_candidates), n: d.returned });
    if (!d.peptides.length) {
      host.innerHTML = `<div class="empty">${esc(t('supp.none'))}</div>`;
      return;
    }
    const head = [
      t('ml.col.rank'), t('ml.col.name'), t('ml.col.seq'), t('ml.col.pred'),
      t('ml.col.obs'), t('ml.col.hc50'), t('ml.col.si'), t('ml.col.recs'),
      t('ml.col.profile'),
    ].map(h => `<th>${esc(h)}</th>`).join('');
    const body = d.peptides.map((p, i) => `<tr data-seq="${esc(p.seq_key)}" data-idx="${i}">
      <td class="num">${i + 1}</td>
      <td class="wrap">${esc(p.name) || '<span class="dim">—</span>'}</td>
      <td class="seq"><a class="link" href="#" data-jumpseq="${esc(p.seq_key)}">${esc(p.seq_key)}</a>${p.value_conflict ? ` <span class="pill warn" title="${esc(t('supp.hint'))}">†</span>` : ''}</td>
      <td class="num effv">${sig4(p.pred_mic_ugml)} <span class="u">µg/ml</span></td>
      <td class="num">${sig4(p.obs_mic_ugml)}${p.obs_cmp ? `<span class="cmp">${esc(p.obs_cmp)}</span>` : ''}</td>
      <td class="num">${p.hc50_proxy != null ? sig4(p.hc50_proxy) : '—'}</td>
      <td class="num">${p.si != null ? sig4(p.si) : '—'}</td>
      <td class="num">${nf(p.n_records)}</td>
      <td class="num"><button class="btn ghost xs btn-profile" data-seq="${esc(p.seq_key)}">${esc(t('ml.profile.open'))}</button></td>
    </tr>`).join('');
    host.innerHTML = `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
    $$('#ml-table a[data-jumpseq]').forEach(a => a.addEventListener('click', (e) => {
      e.preventDefault();
      sInput.value = a.dataset.jumpseq;
      sOrg = d.org;
      activateTab('search');
      doSearch();
    }));
    $$('#ml-table .btn-profile').forEach(b => b.addEventListener('click', () => {
      toggleProfile(b.dataset.seq, b.closest('tr'));
    }));
    STATE.mlLast = d;
  } catch (e) {
    host.innerHTML = `<div class="empty">${esc(e.message === 'Failed to fetch' || /connect|fetch/i.test(e.message) ? t('ml.missing') : e.message)}</div>`;
  }
}

$('#btn-ml-run').addEventListener('click', loadMlRecommend);
$('#ml-q').addEventListener('keydown', (e) => { if (e.key === 'Enter') loadMlRecommend(); });

async function toggleProfile(seq, row) {
  const next = row.nextElementSibling;
  if (next && next.classList.contains('ml-profile-row')) {
    next.remove(); row.classList.remove('open'); return;
  }
  row.closest('tbody').querySelectorAll('tr.ml-profile-row').forEach(x => x.remove());
  row.classList.add('open');
  const pr = document.createElement('tr');
  pr.className = 'ml-profile-row';
  const td = document.createElement('td');
  td.colSpan = 9;
  pr.appendChild(td);
  row.parentNode.insertBefore(pr, row.nextSibling);
  td.innerHTML = `<div class="loading"><span class="spin"></span> ${esc(t('rec.loading'))}</div>`;
  try {
    const d = await mlApi('/api/profile', { seq });
    renderProfile(td, d);
  } catch (e) {
    td.innerHTML = `<div class="empty">${esc(e.message)}</div>`;
  }
}

function renderProfile(td, d) {
  const orgs = Object.keys(d.predictions || {});
  const predRow = orgs.map(o =>
    `<td class="num">${o}<br><span class="effv">${sig4(d.predictions[o].mic_ugml)}</span></td>`).join('');
  const cells = (d.cells || []).map(c =>
    `<tr><td><span class="pill org">${esc(c.org)}</span></td>
       <td><span class="pill">${esc(c.family)}</span></td>
       <td class="mono">${sig4(c.value_num)}${c.cmp ? esc(c.cmp) : ''} ${esc(c.unit || '')}</td>
       <td class="num">${nf(c.n)}</td></tr>`).join('');
  const confl = (d.value_conflicts || []).map(c =>
    `<tr><td><span class="pill org">${esc(c.org_group)}</span> ${esc(c.ind_family)}</td>
       <td class="mono">${sig4(c.removed_value_num) || esc(c.removed_value_text || '')} ${esc(c.removed_unit || '')}</td>
       <td class="mono" style="color:#22d3ee">${sig4(c.dbaasp_value_num) || esc(c.dbaasp_value_text || '')} ${esc(c.dbaasp_unit || '')}</td>
       <td>${esc(c.removed_source_folder || '')}</td>
       <td class="mono">${esc(c.removed_data_id || '')} ↔ ${esc(c.dbaasp_data_id || '')}</td></tr>`).join('');
  const refs = (d.references || []).map(r =>
    `<li>${r.url ? `<a class="link" href="${esc(r.url)}" target="_blank" rel="noopener">${esc((r.reference || '').slice(0, 80))} ↗</a>`
                : esc((r.reference || '').slice(0, 80))}
        <span class="dim">（${esc(r.source_folder || '')}${r.dbaasp_id ? ' · ' + esc(r.dbaasp_id) : ''}）</span></li>`).join('');
  td.innerHTML = `
    <div class="grid-2" style="gap:14px">
      <div>
        <h4 class="sub" style="margin:0 0 6px">${esc(t('ml.profile.pred'))}</h4>
        <div class="tablewrap"><table><thead><tr>${orgs.map(o => `<th class="colh">${esc(o)}</th>`).join('')}</tr></thead>
        <tbody><tr>${predRow}</tr></tbody></table></div>
        <h4 class="sub" style="margin:10px 0 6px">${esc(t('ml.profile.obs'))}（${nf(d.n_mic_cells)} MIC 格）</h4>
        <div class="tablewrap"><table><thead><tr><th>${esc(t('ml.col.org'))}</th><th>${esc(t('supp.cols.fam'))}</th><th>值</th><th class="num">n</th></tr></thead>
        <tbody>${cells || `<tr><td colspan=4><div class="empty">—</div></td></tr>`}</tbody></table></div>
      </div>
      <div>
        <h4 class="sub" style="margin:0 0 6px">${esc(t('ml.profile.conf'))}（${nf(d.n_conflicts)}）</h4>
        <div class="tablewrap"><table><thead><tr><th>菌種/指標</th><th>移除值</th><th>DBASSP 值</th><th>來源</th><th>對照 ID</th></tr></thead>
        <tbody>${confl || `<tr><td colspan=5><div class="empty">${esc(t('ml.profile.nocf'))}</div></td></tr>`}</tbody></table></div>
        <h4 class="sub" style="margin:10px 0 6px">${esc(t('ml.profile.refs'))}</h4>
        <ul class="reflist">${refs || `<li class="dim">${esc(t('ml.profile.noref'))}</li>`}</ul>
      </div>
    </div>`;
}

function downloadMlExport() {
  const p = mlParams();
  const url = new URL(ML_BASE + '/api/recommend/export');
  for (const [k, v] of Object.entries(p)) if (v !== '' && v != null) url.searchParams.set(k, v);
  toast(t('toast.export', { x: 'CSV' }));
  window.open(url.toString(), '_blank');
}
$('#btn-ml-export').addEventListener('click', downloadMlExport);
$('#btn-ml-fasta').addEventListener('click', () => {
  const p = mlParams();
  const url = new URL('/api/export/fasta', location.origin);
  url.searchParams.set('org', p.org);
  if (STATE.mlLast) url.searchParams.set('pid', '');
  toast(t('toast.export.fasta.browse', { org: p.org }));
  window.location.href = url.toString();
});

/* XAI */
async function runXai() {
  const seq = $('#xai-seq').value.trim().toUpperCase();
  const org = $('#xai-org').value;
  const pred = $('#xai-pred'), res = $('#xai-residues'), mut = $('#xai-mutate');
  if (seq.length < 3) return;
  pred.innerHTML = `<div class="loading"><span class="spin"></span> ${esc(t('rec.loading'))}</div>`;
  try {
    const [a, m, g] = await Promise.all([
      mlApi('/api/xai/attrib', { seq, org, top_k: 10 }),
      mlApi('/api/xai/mutate', { seq, org, depth: 3 }),
      mlApi('/api/xai/global', {}),
    ]);
    if (a.error) throw new Error(a.error);
    pred.innerHTML = `<b>${esc(a.seq_key)}</b> @ ${esc(org)}：
      預測 MIC <b class="effv">${sig4(a.mic_pred_ugml)}</b> µg/ml（log10 ${a.logmic_pred}）
      <span class="dim">· baseline log10 ${a.baseline_logmic ?? '—'}</span>`;
    res.innerHTML = seq.length >= 3 && seq.length <= 80
      ? residueStrip(seq, a.residues || [])
      : `<div class="empty">（序列過長，略繪）</div>`;
    // 突變（新版 steps 不含 base；每步含 strengthens/improvement_fold）
    const steps = m.steps || [];
    const mutBody = steps.length
      ? steps.map(s => `
        <div class="xkv">
          <span class="k">${esc(t('ml.mut.pos', { p: s.from_pos + 1, a: s.from, b: s.to }))}
            ${s.strengthens ? `<span class="pill ok">↑</span>` : ''}</span>
          <span class="v"><span class="mono">${esc(s.seq)}</span> ·
            ${esc(t('ml.mut.fold', { f: s.improvement_fold }))} · logMIC ${s.logmic}</span>
        </div>`).join('')
      : `<div class="empty">${esc(t('ml.mut.none'))}</div>`;
    const fin = (m.final_mic_ugml != null)
      ? `<p class="sub" style="margin-top:8px">${esc(t('ml.mut.final', {
          f: sig4(m.final_mic_ugml), s: esc(m.final_seq || '') }))}</p>` : '';
    mut.innerHTML = mutBody + fin;
    // 全局
    const top = (g.shap_top20 || []).slice(0, 8)
      .map(x => `<span class="pill">${esc(x[0])} ${esc(x[1])}</span>`).join(' ');
    $('#xai-global').innerHTML = top || '—';
  } catch (e) {
    pred.innerHTML = `<div class="empty">${esc(/connect|fetch/i.test(e.message) ? t('ml.missing') : e.message)}</div>`;
  }
}
function residueStrip(seq, residues) {
  // SHAP 負值＝提升活性（綠）；正值＝降低（紅）；中性（灰）
  const vals = residues.map(r => Math.abs(r[2]));
  const maxv = Math.max(0.0001, ...vals);
  const cells = [...seq].map((aa, i) => {
    const rv = residues.find(r => r[0] === i);
    const v = rv ? rv[2] : 0;
    const marked = rv ? 1 : 0;
    const op = Math.min(1, Math.abs(v) / maxv);
    const color = !marked ? '#2a3550'
      : v < 0 ? `rgba(52,211,153,${0.25 + 0.65 * op})`
      : `rgba(251,113,133,${0.15 + 0.5 * op})`;
    return `<td class="seq mono" style="background:${color};text-align:center"
      title="pos ${i + 1} ${aa} shap ${marked ? v.toFixed(4) : '0'}">${aa}</td>`;
  }).join('');
  return `<div class="tablewrap"><table class="xai-strip"><tr>${cells}</tr></table>
    <p class="sub" style="margin:4px 0 0">${esc(t('ml.xai.legend'))}</p></div>`;
}
$('#btn-xai').addEventListener('click', runXai);
$('#xai-seq').addEventListener('keydown', (e) => { if (e.key === 'Enter') runXai(); });

async function mlGlobal() {
  const host = $('#xai-global');
  if (!host || host.dataset.loaded) return;
  try {
    const g = await mlApi('/api/xai/global', {});
    host.dataset.loaded = '1';
    const top = (g.shap_top20 || []).slice(0, 8)
      .map(x => `<span class="pill">${esc(x[0])} ${esc(x[1])}</span>`).join(' ');
    const km = (g.shap_top_kmer || []).slice(0, 6)
      .map(x => `<span class="pill">${esc(String(x[0]).replace('km3_', '3mer:'))}</span>`).join(' ');
    host.innerHTML = `<div style="display:flex;flex-direction:column;gap:6px">
      <div>${top}</div><div>${km}</div></div>`;
  } catch (e) {
    host.innerHTML = `<div class="empty">${esc(t('ml.missing'))}</div>`;
  }
}
if ($('#ml-model-pill')) mlApi('/api/ml/status', {})
  .then(s => { if ($('#ml-model-pill')) $('#ml-model-pill').textContent =
      `model ${esc(s.model || '')} · ${nf(s.n_pairs)} pairs · ${s.n_features} feat`; })
  .catch(() => { if ($('#ml-model-pill')) $('#ml-model-pill').textContent = t('ml.missing'); });

/* ---------------- MIC 深度模型預測（/api/mic/status、/api/mic/predict） ---------------- */
const MIC_SPECIES = [
  ['NTM', 'µg/ml'], ['MTB', 'µg/ml'], ['EC', 'µM'], ['SA', 'µM'], ['PA', 'µM'],
];
let MIC_LAST = null;

function micEsc(s) { return esc(String(s == null ? '' : s)); }

async function micPost(payload) {
  const r = await fetch(ML_BASE + '/api/mic/predict', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify(payload),
  });
  let d = null;
  try { d = await r.json(); } catch (_) { }
  if (!r.ok || !d || d.error) {
    throw new Error((d && d.error) || `HTTP ${r.status}`);
  }
  return d;
}

function renderMicResult() {
  const host = $('#mic-result');
  if (!host) return;
  const d = MIC_LAST;
  if (!d) return;
  const keys = d.species.map(x => x.key);
  const head = [`<th>#</th>`, `<th>${micEsc(t('mic.col.seq'))}</th>`, `<th>${micEsc(t('mic.col.len'))}</th>`]
    .concat(keys.map(k => `<th>${micEsc(t('org.' + k) || k)} <span class="u">${micEsc((d.species.find(x => x.key === k) || {}).unit || '')}</span></th>`))
    .join('');
  const body = d.rows.map((r, i) => {
    const tds = keys.map(k => {
      const p = (r.preds || {})[k] || {};
      if (!p.available) return `<td class="num dim">—</td>`;
      const ab = p.action && p.action !== 'ok'
        ? ` <span class="pill warn" title="${micEsc(p.action)}">† ${micEsc(t('mic.abstain'))}</span>` : '';
      const wm = (p.method || '').indexOf('window_mean') === 0
        ? ` <span class="pill dim" title="${micEsc(p.method)}">${micEsc(t('mic.windowed', { n: (p.method.split('_n')[1] || '?') }))}</span>` : '';
      const v = Number(p.value);
      const txt = (Number.isFinite(v) ? sig4(v) : '—');
      return `<td class="num effv">${txt} <span class="u">${micEsc(p.unit || '')}</span>${ab}${wm}</td>`;
    }).join('');
    return `<tr><td class="num">${i + 1}</td><td class="seq">${micEsc(r.sequence)}</td>` +
      `<td class="num">${r.length}</td>${tds}</tr>`;
  }).join('');
  const warn = (d.warnings || []).map(w => `<div class="card warn" style="margin:8px 0"><p style="margin:0">${micEsc(w)}</p></div>`).join('');
  host.innerHTML = `<div class="sub" style="margin-bottom:6px">${micEsc(t('mic.done', { n: d.rows.length, sec: d.elapsed_sec }))}</div>`
    + warn
    + `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`
    + micExecInfo(d)
    + `<p class="sub" style="margin-top:6px">${micEsc(d.note || '')} ${micEsc(t('mic.abstain.note'))}</p>`;
}

/* 執行資訊：模型包、裝置、載入／推論時間、每菌種模型與切片統計（用 div，避免和結果表 tr 混數） */
function micExecInfo(d) {
  const tm = d.timing || {}, mt = d.meta || {};
  const sp = d.species || [];
  const row = (k, v) => `<div class="mi-row"><span class="mi-k">${micEsc(k)}</span><span class="mi-v">${micEsc(v)}</span></div>`;
  const kv = [
    [t('mic.info.bundle'), mt.bundle || '—'],
    [t('mic.info.manual'), mt.manual_version || '—'],
    [t('mic.info.device'), mt.device || tm.device || '—'],
    [t('mic.info.load'), tm.load_sec != null ? tm.load_sec + ' s' : '—'],
    [t('mic.info.infer'), tm.infer_sec != null ? tm.infer_sec + ' s' : '—'],
    [t('mic.info.total'), tm.total_sec != null ? tm.total_sec + ' s' : '—'],
    [t('mic.info.feed'), `${mt.input_rows != null ? mt.input_rows : '—'} / ${tm.feed_rows != null ? tm.feed_rows : '—'}${tm.window_rows ? ` (+${tm.window_rows} ${t('mic.info.windows')})` : ''}`],
  ];
  const spRows = sp.map(x => {
    const ls = (mt.legacy_summary || {})[x.key] || {};
    const ac = (mt.action_counts || {})[x.key] || {};
    const acTxt = Object.entries(ac).map(([a, n]) => `${a}:${n}`).join('、') || '—';
    const extra = ls.windowed != null ? ` · ${t('mic.info.windowed', { n: ls.windowed })}` : '';
    return `<div class="mi-row"><b>${micEsc(t('org.' + x.key) || x.key)}</b>`
      + `<span>${micEsc(x.model || x.family || '—')}${micEsc(extra)}</span>`
      + `<span>${micEsc(x.method || '—')}</span><span>${micEsc(acTxt)}</span></div>`;
  }).join('');
  return `<details class="mic-info" style="margin:10px 0 6px">`
    + `<summary style="cursor:pointer;font-weight:600">${micEsc(t('mic.info.title'))}</summary>`
    + `<div class="mi-box">${kv.map(([k, v]) => row(k, v)).join('')}</div>`
    + `<div class="mi-box" style="margin-top:6px"><div class="mi-head"><span>${micEsc(t('mic.info.species'))} · ${micEsc(t('mic.info.model'))} · ${micEsc(t('mic.info.method'))} · ${micEsc(t('mic.info.actions'))}</span></div>${spRows}</div>`
    + `</details>`;
}

function initMicCard() {
  const host = $('#mic-species');
  if (!host || host.dataset.ready) return;
  host.dataset.ready = '1';
  host.innerHTML = MIC_SPECIES.map(([k]) =>
    `<label class="chk" style="display:inline-flex;align-items:center;gap:4px;margin-right:12px">` +
    `<input type="checkbox" value="${k}" checked><span data-i18n="org.${k}">${micEsc(t('org.' + k) || k)}</span></label>`).join('');
  $('#btn-mic-run').addEventListener('click', runMicPredict);
  document.addEventListener('langchange', () => { if (MIC_LAST) renderMicResult(); });
  micRefreshStatus();
}

async function micRefreshStatus() {
  const pill = $('#mic-status-pill');
  if (!pill) return;
  try {
    const s = await mlApi('/api/mic/status', {});
    if (!s.ok) {
      pill.textContent = s.hint || s.error || t('mic.unavailable');
      pill.className = 'pill warn';
      return;
    }
    const sp = s.species || [];
    const av = sp.filter(x => x.available).length;
    pill.textContent = `MIC models ${av}/${sp.length}`;
    pill.className = av ? 'pill org' : 'pill warn';
    pill.title = (s.models_dir || '');
  } catch (_) {
    pill.textContent = t('mic.unavailable');
    pill.className = 'pill warn';
  }
}

async function runMicPredict() {
  const host = $('#mic-result');
  const raw = ($('#mic-seqs').value || '').split(/[\s,;|]+/).map(x => x.trim().toUpperCase()).filter(Boolean);
  const species = $$('#mic-species input:checked').map(x => x.value);
  if (!raw.length) { host.innerHTML = `<div class="empty">${micEsc(t('mic.needseq'))}</div>`; return; }
  if (!species.length) { host.innerHTML = `<div class="empty">${micEsc(t('mic.needspecies'))}</div>`; return; }
  const bad = raw.filter(x => !/^[A-Z]+$/.test(x));
  if (bad.length) { host.innerHTML = `<div class="empty">${micEsc(t('mic.badseq', { seq: bad[0].slice(0, 30) }))}</div>`; return; }
  if (raw.length > 50) { host.innerHTML = `<div class="empty">${micEsc(t('mic.toomany'))}</div>`; return; }
  const btn = $('#btn-mic-run');
  btn.disabled = true;
  host.innerHTML = `<div class="loading"><span class="spin"></span> ${micEsc(t('mic.running'))}</div>`;
  try {
    const d = await micPost({ sequences: raw, species: species, names: raw.map((_, i) => `seq${i + 1}`) });
    MIC_LAST = d;
    renderMicResult();
  } catch (e) {
    const msg = /Failed to fetch|NetworkError|connect/i.test(String(e.message))
      ? t('mic.unavailable') : (e.message || String(e));
    host.innerHTML = `<div class="empty">${micEsc(msg)}</div>`;
  } finally {
    btn.disabled = false;
  }
}

initMicCard();

/* 05 全覽查詢獨立卡片（v1.11）＋03 頁 † 跳轉 */
async function loadProfileCard(seqOverride) {
  const host = $('#mlp-result');
  if (!host) return;
  const seq = (seqOverride || $('#mlp-seq').value || '').trim().toUpperCase();
  if (seq) $('#mlp-seq').value = seq;
  if (seq.length < 3) {
    host.innerHTML = `<div class="empty">${esc(t('ml.profilecard.short'))}</div>`;
    return;
  }
  host.innerHTML = `<div class="loading"><span class="spin"></span> ${esc(t('rec.loading'))}</div>`;
  const cross = $('#mlp-cross'), sim = $('#mlp-similar'), pk = $('#mlp-pk'),
        synth = $('#mlp-synth'), meta = $('#mlp-meta');
  const empt = t('ml.pk.empty');
  if (cross) cross.innerHTML = `<div class="empty">${esc(t('ml.cross.empty'))}</div>`;
  if (sim) sim.innerHTML = `<div class="empty">${esc(t('ml.similar.empty'))}</div>`;
  if (pk) pk.innerHTML = `<div class="empty">${esc(empt)}</div>`;
  if (synth) synth.innerHTML = `<div class="empty">${esc(empt)}</div>`;
  if (meta) meta.innerHTML = `<div class="empty">${esc(empt)}</div>`;
  try {
    const [d, cv, sm, pkr, sf, ma] = await Promise.all([
      mlApi('/api/profile', { seq }),
      mlApi('/api/crossvalues', { seq }),
      mlApi('/api/similar', { seq, limit: 10 }),
      mlApi('/api/pk_placeholders', { seq }),
      mlApi('/api/synthfeas', { seq }),
      mlApi('/api/meta_analysis', { seq }),
    ]);
    if (d.error) throw new Error(d.error);
    renderProfileInto(host, d);
    renderCrossValues(cross, cv);
    renderSimilar(sim, sm);
    renderPk(pk, pkr);
    renderSynth(synth, sf);
    renderMeta(meta, ma);
  } catch (e) {
    host.innerHTML = `<div class="empty">${esc(/connect|fetch/i.test(e.message) ? t('ml.missing') : e.message)}</div>`;
  }
}
function renderProfileInto(host, d) {
  const orgs = Object.keys(d.predictions || {});
  const predCells = orgs.map(o =>
    `<td class="num">${o}<br><b class="effv">${sig4(d.predictions[o].mic_ugml)}</b> µg/ml</td>`).join('');
  const cells = (d.cells || []).map(c =>
    `<tr><td><span class="pill org">${esc(c.org)}</span></td>
     <td><span class="pill">${esc(c.family)}</span></td>
     <td class="mono">${sig4(c.value_num)}${c.cmp ? esc(c.cmp) : ''} ${esc(c.unit || '')}</td>
     <td class="num">${nf(c.n)}</td></tr>`).join('');
  const confl = (d.value_conflicts || []).map(c =>
    `<tr><td><span class="pill org">${esc(c.org_group)}</span> ${esc(c.ind_family)}</td>
     <td class="mono">${sig4(c.removed_value_num) || esc(c.removed_value_text || '')} ${esc(c.removed_unit || '')}</td>
     <td class="mono" style="color:#22d3ee">${sig4(c.dbaasp_value_num) || esc(c.dbaasp_value_text || '')} ${esc(c.dbaasp_unit || '')}</td>
     <td>${esc(c.removed_source_folder || '')}</td>
     <td class="mono">${esc(c.removed_data_id || '')} ↔ ${esc(c.dbaasp_data_id || '')}</td></tr>`).join('');
  const refs = (d.references || []).map(r =>
    `<li>${r.url ? `<a class="link" href="${esc(r.url)}" target="_blank" rel="noopener">${esc((r.reference || '').slice(0, 80))} ↗</a>`
                : esc((r.reference || '').slice(0, 80))}
     <span class="dim">（${esc(r.source_folder || '')}${r.dbaasp_id ? ' · ' + esc(r.dbaasp_id) : ''}）</span></li>`).join('');
  host.innerHTML = `
    <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:8px">
      <span class="seq mono">${esc(d.seq_key)}</span>
      ${(d.name || []).slice(0, 2).map(n => `<span class="pill">${esc(n)}</span>`).join('')}
      <span class="pill">${esc(t('ml.col.recs'))} ${nf(d.n_records)} · ${esc(t('ml.col.org'))} ${nf(d.n_orgs)}</span>
    </div>
    <div class="grid-2" style="gap:14px">
      <div>
        <h4 class="sub" style="margin:0 0 6px">${esc(t('ml.profile.pred'))}</h4>
        <div class="tablewrap"><table><thead><tr>${orgs.map(o => `<th class="colh">${esc(o)}</th>`).join('')}</tr></thead>
        <tbody><tr>${predCells}</tr></tbody></table></div>
        <h4 class="sub" style="margin:10px 0 6px">${esc(t('ml.profile.obs'))}</h4>
        <div class="tablewrap"><table><thead><tr><th>${esc(t('ml.col.org'))}</th><th>${esc(t('supp.cols.fam'))}</th><th></th><th class="num">n</th></tr></thead>
        <tbody>${cells || `<tr><td colspan=4><div class="empty">—</div></td></tr>`}</tbody></table></div>
      </div>
      <div>
        <h4 class="sub" style="margin:0 0 6px">${esc(t('ml.profile.conf'))}（${nf(d.n_conflicts)}）</h4>
        <div class="tablewrap"><table><thead><tr><th></th><th>${esc(t('supp.cols.removed'))}</th><th>${esc(t('supp.cols.dbaasp'))}</th><th>${esc(t('supp.cols.src'))}</th><th></th></tr></thead>
        <tbody>${confl || `<tr><td colspan=5><div class="empty">${esc(t('ml.profile.nocf'))}</div></td></tr>`}</tbody></table></div>
        <h4 class="sub" style="margin:10px 0 6px">${esc(t('ml.profile.refs'))}</h4>
        <ul class="reflist">${refs || `<li class="dim">${esc(t('ml.profile.noref'))}</li>`}</ul>
      </div>
    </div>`;
}

function heatCell(v) {
  // log MIC：越低越強（綠→黃→紅），µg/ml
  if (v == null) return `<td class="heatcell none">—</td>`;
  const lv = Math.log10(Math.max(0.1, v));
  const t01 = Math.min(1, Math.max(0, (2 - lv) / 6));
  const alpha = (0.12 + 0.78 * t01).toFixed(2);
  return `<td class="heatcell" style="background:rgba(34,211,238,${alpha})"
    title="${sig4(v)} µg/ml">${sig4(v)}</td>`;
}

function renderCrossValues(host, d) {
  if (!host) return;
  if (!d || !d.rows || !d.rows.length) {
    host.innerHTML = `<div class="empty">${esc(t('ml.cross.novalue'))}</div>`;
    return;
  }
  const fams = d.families || [], orgs = d.orgs || [];
  const head = `<tr><th class="rowh"></th>${fams.map(f =>
    `<th class="colh"><span>${esc(f)}</span></th>`).join('')}</tr>`;
  const body = orgs.map(o => {
    const row = fams.map(f => {
      const items = d.rows.filter(r => r.org === o && r.family === f && r.value != null);
      if (!items.length) return `<td class="heatcell none">—</td>`;
      // 同格多來源：列出各值，不同值加 †
      const vals = items.map(r => `${r.source}=${sig4(r.value)}`).join(' · ');
      const distinct = new Set(items.map(r => r.value));
      const conflict = distinct.size > 1;
      const rep = Math.min(...items.map(r => r.value));
      const alpha = (0.15 + 0.6 * Math.min(1, Math.max(0, (2 - Math.log10(rep)) / 6))).toFixed(2);
      const kept = items.some(r => r.status === 'kept');
      return `<td class="heatcell${conflict ? ' conflict' : ''}"
        ${conflict ? 'title="† ' + esc(vals) + '"' : ''}
        style="background:rgba(34,211,238,${alpha})">
        ${sig4(rep)}${conflict ? '<sup>†</sup>' : ''}
        <small class="dim">${kept ? 'K' : 'R'}</small></td>`;
    }).join('');
    return `<tr><th class="rowh"><span class="pill org">${esc(o)}</span></th>${row}</tr>`;
  }).join('');
  const legend = `<div class="heatlegend" style="margin-top:6px">
    <span class="lg">${esc(t('ml.cross.kept'))}=<b>K</b> · ${esc(t('ml.cross.removed'))}=<b>R</b></span>
    <span class="lg"><sup>†</sup> = 同格跨來源數值不一致</span></div>`;
  host.innerHTML = `<div class="tablewrap"><table class="cmp heat">${head}<tbody>${body}</tbody></table></div>
    ${legend}<p class="sub">${esc(d.n_kept)} ${esc(t('ml.cross.kept'))} · ${esc(d.n_removed)} ${esc(t('ml.cross.removed'))}</p>`;
}

function renderSimilar(host, d) {
  if (!host) return;
  const c = (d && d.candidates) || [];
  if (!c.length) {
    host.innerHTML = `<div class="empty">${esc(t('ml.similar.none'))}</div>`;
    return;
  }
  host.innerHTML = `<table><thead><tr><th>${esc('序')}</th><th>${esc(t('ml.col.seq'))}</th>
    <th>${esc(t('ml.similar.shared'))}</th><th>${esc(t('ml.col.recs'))}</th></tr></thead>
    <tbody>${c.map((x, i) => `<tr>
      <td class="num">${i + 1}</td>
      <td class="seq"><a class="link" href="#" data-jumpseq="${esc(x.seq_key)}">${esc(x.seq_display || x.seq_key)}</a></td>
      <td class="num">${esc(t('ml.similar.shared', { n: x.shared_5mer }))}</td>
      <td class="num">${nf(x.n_records)}</td>
    </tr>`).join('')}</tbody></table>`;
  $$('#mlp-similar a[data-jumpseq]').forEach(a => a.addEventListener('click', (e) => {
    e.preventDefault();
    $('#mlp-seq').value = a.dataset.jumpseq;
    loadProfileCard(a.dataset.jumpseq);
  }));
}

function renderPk(host, d) {
  if (!host) return;
  const fields = (d && d.fields) || [];
  host.innerHTML = `<p class="sub">${esc(t('ml.pk.note'))}</p>
    <table><tbody>${fields.map(f => `<tr>
      <td><b>${esc(f.zh)}</b> <span class="dim">${esc(f.en)}</span></td>
      <td><span class="pill dim">${esc(t('ml.pk.unassessed'))}</span></td>
    </tr>`).join('')}</tbody></table>`;
}
function renderSynth(host, d) {
  if (!host) return;
  if (!d || d.__err) { host.innerHTML = `<div class="empty">${esc(t('ml.missing'))}</div>`; return; }
  const f = d.feasibility || '';
  const cls = f === 'low' ? 'ok' : (f === 'high' ? 'warn' : '');
  host.innerHTML = `
    <table><tbody>
      <tr><td>${esc(t('ml.synth.grade'))}</td>
        <td><span class="pill ${cls}">${esc(d.feasibility_label || f || '—')}</span></td></tr>
      <tr><td>${esc(t('ml.synth.type'))}</td><td>${esc(d.synth_type || '—')} · ${esc(d.complexity || '—')}</td></tr>
      <tr><td>Cys／${esc(t('ml.synth.modified'))}</td><td class="mono">${d.n_cys != null ? d.n_cys : 0} Cys · ${d.n_modified_flag ? esc(t('ml.synth.hasmod')) : esc(t('ml.synth.nomod'))}</td></tr>
      <tr><td colspan="2" class="dim">${esc(d.note || '')}</td></tr>
    </tbody></table>
    <p class="sub dim">${esc(d.assay || '')}</p>`;
}
function renderMeta(host, d) {
  if (!host) return;
  if (d && d.__err) { host.innerHTML = `<div class="empty">${esc(t('ml.missing'))}</div>`; return; }
  const p = d.peptide;
  const byMed = (d.by_medium || []).slice(0, 6).map(m =>
    `<tr><td>${esc(m.medium)}</td><td class="num">${nf(m.n_records)}</td>
     <td class="num">${m.pooled_median_mic != null ? sig4(m.pooled_median_mic) : '—'}</td></tr>`).join('');
  const pBlock = p ? `
    <div class="tablewrap"><table><thead><tr><th>${esc(t('ml.meta.medium'))}</th>
    <th>${esc(t('ml.col.recs'))}</th><th>${esc(t('ml.meta.pooled'))}</th></tr></thead>
    <tbody>${byMed || '<tr><td colspan=3><div class="empty">—</div></td></tr>'}</tbody></table></div>
    <p class="sub"><b>${esc(p.seq_key)}</b>：${esc(t('ml.meta.pooled'))} <b class="effv">${sig4(p.pooled_median_mic)}</b> µg/ml
    · ${esc(t('ml.meta.iqr'))} [${(p.iqr || []).map(v => sig4(v)).join(', ')}]
    · ${esc(t('ml.meta.cv'))} ${sig4(p.cv_log10)}（${esc(p.consistency || '')}）
    · ${esc(t('ml.meta.nsrc'))} ${nf(p.n_sources)}</p>`
    : '<div class="empty">—</div>';
  host.innerHTML = pBlock;
}
if ($('#btn-mlp-run')) {
  $('#btn-mlp-run').addEventListener('click', () => loadProfileCard());
  $('#mlp-seq').addEventListener('keydown', (e) => { if (e.key === 'Enter') loadProfileCard(); });
  // 03 頁 † 標記 / 全覽跳轉：跳 02 頁 ML 子頁籤
  window.addEventListener('ml-profile-jump', (e) => {
    if (e.detail && e.detail.seq) {
      switchSubtab('ml');
      loadProfileCard(e.detail.seq);
    }
  });
}

async function loadModelReport() {
  const host = $('#mlp-model');
  if (!host) return;
  host.innerHTML = `<div class="loading"><span class="spin"></span> ${esc(t('rec.loading'))}</div>`;
  try {
    const d = await mlApi('/api/model/report', {});
    if (d.__err) throw new Error(d.__err);
    const top = (d.top15 || []).slice(0, 10).map(f => {
      const stable = Math.abs(f.rank_shift) <= 2;
      return `<tr><td class="mono">${esc(f.feat)}</td>
        <td class="num">${sig4(f.shap_hold)}</td>
        <td class="num">${f.rank_holdout} → ${f.rank_train}</td>
        <td class="num">${f.rank_shift > 0 ? '+' : ''}${f.rank_shift}</td>
        <td>${stable ? `<span class="pill ok">${esc(t('ml.model.stable'))}</span>`
                      : `<span class="pill warn">${esc(t('ml.model.drift'))}</span>`}</td></tr>`;
    }).join('');
    host.innerHTML = `
      <div class="mlp-metrics">
        <span class="pill"><b>${esc(t('ml.model.rho'))}</b> ${d.spearman_rho}（${esc(d.rho_interpret || '')}）</span>
        <span class="pill"><b>${esc(t('ml.model.r2'))}</b> ${d.r2_holdout}</span>
        <span class="pill"><b>${esc(t('ml.model.rmse'))}</b> ${d.rmse_fold_x}×</span>
        <span class="pill">${d.n_holdout} NTM/MTB</span>
      </div>
      <div class="tablewrap" style="margin-top:8px"><table><thead>
        <tr><th>${esc(t('ml.model.top'))}</th><th>SHAP</th><th>排名 h→t</th><th>Δ</th><th></th></tr>
      </thead><tbody>${top || '<tr><td colspan=5><div class="empty">—</div></td></tr>'}</tbody></table></div>
      <p class="sub dim">${esc(d.note || '')}</p>`;
  } catch (e) {
    host.innerHTML = `<div class="empty">${esc(/connect|fetch/i.test(e.message) ? t('ml.missing') : e.message)}</div>`;
  }
}
if ($('#btn-model-load')) {
  $('#btn-model-load').addEventListener('click', loadModelReport);
}

/* ---------------- 查詢 ---------------- */
const sInput = $('#s-q');
let sTimer = null, sItems = [], sIdx = -1;
/** 查詢頁目前選取的菌種群組（'' = 尚未選擇；'ALL' = 全部菌種） */
let sOrg = '';
/** 菌種胜肽清單的分頁／排序／清內篩選狀態 */
let sBrowsePage = 1, sBrowseSort = 'potency', sBrowseQ = '';
let sBrowsePC = {};
const S_BROWSE_SIZE = 50;
/** 比較模式：已選胜肽（pid 字串 → {name, seq}）；跨分頁保留，切換菌種不清除。
 *  v1.17 起是多序列對比子頁籤的唯一選擇來源：org browse 勾選、SI 表「+對比」、
 *  建議加入與 chips 增刪都寫回這份 Map，再由 syncCmpSel() 同步 chips 與隱藏 textarea。 */
const CMP_SEL = new Map();
const CMP_MAX = 8;
/** CMP_SEL 無 pid 來源（手動加入）時的合成鍵前置。 */
const CMP_MANUAL = 'manual:';

sInput.addEventListener('input', () => {
  clearTimeout(sTimer);
  const v = sInput.value.trim();
  if (v.length < 2) { $('#s-suggest').hidden = true; return; }
  sTimer = setTimeout(async () => {
    try {
      sItems = await api('/api/suggest', { q: v, limit: 10 });
      sIdx = -1;
      const box = $('#s-suggest');
      if (!sItems.length) { box.hidden = true; return; }
      box.innerHTML = sItems.map((x, i) =>
        `<div class="sg-item" data-i="${i}"><span class="sg-type">${esc(x.type)}</span>
         <span class="sg-val">${esc(x.value)}</span></div>`).join('');
      box.hidden = false;
      $$('.sg-item', box).forEach(el => el.addEventListener('mousedown', (e) => {
        e.preventDefault();
        sInput.value = sItems[+el.dataset.i].value;
        box.hidden = true; doSearch();
      }));
    } catch (_) { }
  }, 220);
});
sInput.addEventListener('keydown', (e) => {
  const box = $('#s-suggest');
  if (box.hidden || !sItems.length) return;
  if (e.key === 'ArrowDown') { e.preventDefault(); sIdx = Math.min(sIdx + 1, sItems.length - 1); }
  else if (e.key === 'ArrowUp') { e.preventDefault(); sIdx = Math.max(sIdx - 1, -1); }
  else if (e.key === 'Enter' && sIdx >= 0) {
    e.preventDefault(); sInput.value = sItems[sIdx].value; box.hidden = true; doSearch(); return;
  } else return;
  $$('.sg-item', box).forEach((el, i) => el.classList.toggle('hi', i === sIdx));
});
document.addEventListener('click', (e) => {
  if (!e.target.closest('.searchbox')) $('#s-suggest').hidden = true;
});
$('#s-clear').addEventListener('click', () => {
  sInput.value = ''; $('#s-suggest').hidden = true;
  sBrowseQ = ''; sBrowsePage = 1;
  if (sOrg) renderOrgBrowse(); else showOrgPrompt();
  sInput.focus();
});
$('#s-go').addEventListener('click', doSearch);
sInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') doSearch(); });
$('#s-mi').addEventListener('input', (e) => { $('#s-mi-val').textContent = e.target.value; });
$$('.chip').forEach(c => c.addEventListener('click', () => {
  sInput.value = c.dataset.q; doSearch();
}));

/* ---------------- 菌種挑選器 ---------------- */
/** 切換菌種（最上級條件）：選完立刻重繪下方資料。 */
async function selectOrg(key, opts) {
  const reset = !!(opts && opts.reset);
  sOrg = key || '';
  sBrowsePage = 1; sBrowseQ = '';
  renderOrgPicker();
  // 連動：把頂層菌種選擇同步到「全部資料」的菌種篩選，保持兩處一致
  const fOrg = $('#f-org');
  if (fOrg && fOrg.value !== sOrg) fOrg.value = sOrg;
  // 連動：菌種變了就重載篩選器選項（指標／單位／來源只留該菌種真的有的），
  // 否則會列出別菌種的指標，選了必定 0 筆。
  // 必須 await：loadRecords() 會讀取這些 select 的值，先更新才不會送出過期條件。
  await loadFacets({ reset });
  // 標記「全部資料」表需依新菌種重新載入（若不在 records 子頁籤，切回時再重載）
  STATE.rec.loaded = false;
  // 切換菌種時，依目前子頁籤同步刷新依賴菌種的視圖
  const sub = curSubtab();
  const curCmpOrg = normOrg(sOrg);
  if (sub === 'records') {
    STATE.rec.page = 1; STATE.rec.loaded = true; loadRecords();
  } else if (sub === 'si') {
    // 上方步驟 1 切換菌種時，SI 專區的菌種下拉同步跟隨（使用者仍可再改下拉）
    SI_ORG = curCmpOrg;
    if (STATE.siOrg !== curCmpOrg) { SI_PAGE = 1; STATE.si = null; loadSi(); }
  }
  // v1.22：對比區塊同時出現在查詢與 SI 下方，兩邊都要跟隨上方菌種重算（不可放在 else-if 裡，否則 SI 子頁籤永遠不重算）
  if ((sub === 'query' || sub === 'si') && STATE.cmpdata && STATE.cmpOrg !== curCmpOrg) {
    STATE.cmpdata = null; runSeqCompare();
  }
  if (sub === 'query') {
    if (sInput.value.trim()) doSearch();
    else renderOrgBrowse();
  }
}

/** 依 facets 資料繪製菌種選擇列（先決定菌種再挑胜肽）。 */
function renderOrgPicker() {
  const host = $('#s-orgs');
  if (!host) return;
  const f = STATE.facets;
  if (!f) return;
  const total = (f.orgs || []).reduce((a, o) => a + (o.n || 0), 0);
  const items = [{ key: 'ALL', code: 'ALL', name: t('s.org.all'), n: total }]
    .concat(f.orgs.map(o => ({ key: o.key, code: o.key, name: orgLabel(o.key), n: o.n })));
  host.innerHTML = items.map(o => `
    <button type="button" class="orgbtn${o.key === sOrg ? ' on' : ''}" data-org="${esc(o.key)}">
      <b>${esc(o.code)}</b>
      <span>${esc(o.name)}</span>
      ${o.n != null ? `<small>${esc(nf(o.n))}</small>` : ''}
    </button>`).join('');
  $$('.orgbtn', host).forEach(b => b.addEventListener('click', () => selectOrg(b.dataset.org)));
}

/** 尚未選擇菌種時的引導（菌種是最上級，選完下方才跳出資料）。 */
function showOrgPrompt() {
  const host = $('#search-results');
  const f = STATE.facets;
  const tags = f
    ? [{ key: 'ALL', code: 'ALL', name: t('s.org.all') }]
      .concat(f.orgs.map(o => ({ key: o.key, code: o.key, name: orgLabel(o.key) })))
    : [];
  host.innerHTML = `<div class="card needorg">
    <div class="needorg-head">
      <span class="stepno">1</span>
      <div>
        <h2>${esc(t('s.org.need'))}</h2>
        <p class="sub">${esc(t('s.org.need.hint'))}</p>
      </div>
    </div>
    <div class="needorg-tags">${tags.map(o => `
      <button type="button" class="orgbtn mini" data-org="${esc(o.key)}">
        <b>${esc(o.code)}</b><span>${esc(o.name)}</span>
      </button>`).join('')}</div>
  </div>`;
  $$('#search-results .orgbtn').forEach(b =>
    b.addEventListener('click', () => selectOrg(b.dataset.org)));
}

/** 有效位數 4 位（與 CSV 輸出格式一致）。 */
function sig4(v) {
  if (v == null || !isFinite(v)) return '';
  if (v === 0) return '0';
  const e = Math.floor(Math.log10(Math.abs(v)));
  const dec = Math.max(0, 3 - e);
  return String(parseFloat(v.toFixed(dec)));
}

/** 來源資料的名稱偶含換行，壓成單行以免破壞表格。 */
const flatName = (s) => String(s || '').replace(/\s+/g, ' ').trim();

/** 理化值格式化：null → '—'，其餘四捨五入到指定小數位。 */
const pcN = (v, d = 1) => (v == null || !isFinite(v) ? '—' : Number(v).toFixed(d));
const siN = (v) => (v == null ? '—' : sig4(v));

/**
 * 效力儲存格：依菌種指標語意。
 *  - mic  ：最低 MIC，越低代表抗菌效力越強
 *  - hc50 ：50% 溶血濃度，越高代表越不溶血（選擇性越好）
 */
/** 活性值備註（例如區間下界為 0 時取上界）。 */
function noteIcon(note) {
  const key = { range_lower_zero: 's.org.note.range0',
                upper_only: 's.org.note.upper',
                mw_partial: 's.org.note.mwpartial',
                unit_unknown: 's.org.note.unit' }[note];
  if (!key) return '';
  return `<span class="effnote" title="${esc(t(key))}">*</span>`;
}

function effCell(p, metric) {
  if (metric === 'hc50') {
    if (p.best_hc50_ugml != null) {
      const tag = p.hc50_source && p.hc50_source !== 'formal' ? ' ' + hcTag(p.hc50_source) : '';
      return `<span class="effv">${esc(sig4(p.best_hc50_ugml))}</span>` +
        `<span class="effu">µg/ml</span>${tag}` +
        `<span class="effn">${esc(t('s.org.nmeas', { n: p.n_hc50_records || 0 }))}</span>`;
    }
    return '<span class="dim">—</span>';
  }
  if (p.best_mic_ugml != null) {
    const c = p.best_mic_comparison ? `<span class="cmp">${esc(p.best_mic_comparison)}</span>` : '';
    return `<span class="effv">${esc(sig4(p.best_mic_ugml))}</span>` +
      `<span class="effu">µg/ml</span>${c}${noteIcon(p.best_mic_note)}` +
      `<span class="effn">${esc(t('s.org.nmeas', { n: p.n_mic_records || 0 }))}</span>`;
  }
  return '<span class="dim">—</span>';
}

/** 已選菌種但尚未輸入查詢字串時，列出該菌種的胜肽清單（依該菌處理）。 */
async function renderOrgBrowse() {
  const host = $('#search-results');
  if (!sOrg) { showOrgPrompt(); return; }
  host.innerHTML = `<div class="card"><div class="loading"><span class="spin"></span> ${esc(t('r.loading'))}</div></div>`;
  try {
    const d = await api('/api/peptides', {
      org: sOrg, page: sBrowsePage, page_size: S_BROWSE_SIZE,
      sort: sBrowseSort, q: sBrowseQ, ...sBrowsePC,
    });
    const isAll = sOrg === 'ALL';
    const metric = d.metric || 'mic';
    const orgName = isAll ? t('s.org.all') : `${sOrg} ${orgLabel(sOrg)}`;
    const title = isAll ? t('s.org.browse.all') : t('s.org.browse');
    const effHead = metric === 'hc50' ? t('s.org.col.hc50') : t('s.org.col.mic');
    const rows = (d.peptides || []).map((p, i) => {
      const pn = flatName(p.name);
      return `
      <tr>
        <td class="ck"><input type="checkbox" class="cmpck" data-pid="${p.pid}" aria-label="${esc(t('cmp.col.title'))}"${CMP_SEL.has(String(p.pid)) ? ' checked' : ''}></td>
        <td class="num">${(d.page - 1) * d.page_size + i + 1}</td>
        <td class="pname" title="${esc(pn)}">${pn
          ? `<a class="link" href="#" data-q="${esc(pn)}">${esc(pn)}</a>`
          : '<span class="dim">—</span>'}</td>
        <td class="seq"><a class="link" href="#" data-seq="${esc(p.seq_display)}">${esc(p.seq_display)}</a></td>
        <td class="num">${p.length ?? '—'}</td>
        <td class="num eff">${effCell(p, metric)}</td>
        <td class="num">${pcN(p.mw, 1)}</td>
        <td class="num">${pcN(p.charge, 1)}</td>
        <td class="num">${pcN(p.pi, 2)}</td>
        <td class="num">${siN(p.si)}</td>
        <td class="num">${nf(p.n_org_records ?? p.n_records)}</td>
        <td class="num dim">${nf(p.n_records)}</td>
        <td class="num"><button type="button" class="btn ghost xs btn-sicmp" data-seq="${esc(p.seq_display || '')}" data-name="${esc(pn || '')}" title="${esc(t('scmp.add.short'))}">＋${esc(t('scmp.add.short'))}</button></td>
      </tr>`;
    }).join('');
    host.innerHTML = `
      <div class="card">
        <div class="card-head">
          <div><h2>${esc(title)} — ${esc(orgName)}</h2>
            <p class="sub">${esc(t('s.org.browse.hint', { n: nf(d.total || 0) }))}</p></div>
          <div class="row-actions">
            <button class="btn" id="btn-export-fasta"
              title="${esc(t('s.org.export.fasta.title'))}">${esc(t('s.org.export.fasta'))}</button>
            <button class="btn" id="btn-export-peptides"
              title="${esc(t('s.org.export.title'))}">${esc(t('s.org.export'))}</button>
          </div>
        </div>
      </div>
      <div class="card orgtools">
        <div class="toolrow">
          <span class="toolabel">${esc(t('s.org.sort'))}</span>
          <div class="sortbar" id="s-sortbar">
            <button class="sortbtn${sBrowseSort === 'potency' ? ' on' : ''}" data-sort="potency">${esc(t('s.org.sort.potency'))}</button>
            <button class="sortbtn${sBrowseSort === 'org' ? ' on' : ''}" data-sort="org">${esc(t('s.org.sort.org'))}</button>
            <button class="sortbtn${sBrowseSort === 'all' ? ' on' : ''}" data-sort="all">${esc(t('s.org.sort.all'))}</button>
            <button class="sortbtn${sBrowseSort === 'charge' ? ' on' : ''}" data-sort="charge">${esc(t('s.org.sort.charge'))}</button>
            <button class="sortbtn${sBrowseSort === 'mw' ? ' on' : ''}" data-sort="mw">${esc(t('s.org.sort.mw'))}</button>
            <button class="sortbtn${sBrowseSort === 'pi' ? ' on' : ''}" data-sort="pi">${esc(t('s.org.sort.pi'))}</button>
            <button class="sortbtn${sBrowseSort === 'gravy' ? ' on' : ''}" data-sort="gravy">${esc(t('s.org.sort.gravy'))}</button>
            <button class="sortbtn${sBrowseSort === 'boman' ? ' on' : ''}" data-sort="boman">${esc(t('s.org.sort.boman'))}</button>
            <button class="sortbtn${sBrowseSort === 'hphob' ? ' on' : ''}" data-sort="hphob">${esc(t('s.org.sort.hphob'))}</button>
            <button class="sortbtn${sBrowseSort === 'si' ? ' on' : ''}" data-sort="si">${esc(t('s.org.sort.si'))}</button>
          </div>
        </div>
        <div class="toolrow">
          <span class="toolabel">${esc(t('s.org.physchem'))}</span>
          <div class="pcgrid">
            <label>${esc(t('s.org.pc.len'))} ${esc(t('s.org.pc.min'))}<input type="number" id="pc-min-len" value="${esc(sBrowsePC.min_len ?? '')}" placeholder="—"></label>
            <label>${esc(t('s.org.pc.max'))}<input type="number" id="pc-max-len" value="${esc(sBrowsePC.max_len ?? '')}" placeholder="—"></label>
            <label>${esc(t('s.org.pc.charge'))} ${esc(t('s.org.pc.min'))}<input type="number" step="0.5" id="pc-min-charge" value="${esc(sBrowsePC.min_charge ?? '')}" placeholder="—"></label>
            <label>${esc(t('s.org.pc.max'))}<input type="number" step="0.5" id="pc-max-charge" value="${esc(sBrowsePC.max_charge ?? '')}" placeholder="—"></label>
            <label>${esc(t('s.org.pc.mw'))} ${esc(t('s.org.pc.min'))}<input type="number" id="pc-min-mw" value="${esc(sBrowsePC.min_mw ?? '')}" placeholder="—"></label>
            <label>${esc(t('s.org.pc.max'))}<input type="number" id="pc-max-mw" value="${esc(sBrowsePC.max_mw ?? '')}" placeholder="—"></label>
            <label>${esc(t('s.org.pc.pi'))} ${esc(t('s.org.pc.min'))}<input type="number" step="0.1" id="pc-min-pi" value="${esc(sBrowsePC.min_pi ?? '')}" placeholder="—"></label>
            <label>${esc(t('s.org.pc.max'))}<input type="number" step="0.1" id="pc-max-pi" value="${esc(sBrowsePC.max_pi ?? '')}" placeholder="—"></label>
          </div>
          <button class="btn" id="pc-clear">${esc(t('s.org.filter.clear'))}</button>
        </div>
        <div class="toolrow">
          <span class="toolabel">${esc(t('s.org.filter'))}</span>
          <input type="search" id="s-browse-q" class="browse-input"
                 value="${esc(sBrowseQ)}" placeholder="${esc(t('s.org.filter.ph'))}">
        </div>
        <div class="cmpbar" id="cmp-bar"${CMP_SEL.size ? '' : ' hidden'}>
          <span class="cbsel">${esc(t('cmp.selected', { n: CMP_SEL.size }))}</span>
          <button class="btn xs" id="btn-cmp-open" title="${esc(t('cmp.col.title'))}">${esc(t('cmp.open'))}</button>
          <button class="btn ghost xs" id="btn-cmp-heat" title="${esc(t('heat.click'))}">${esc(t('cmp.heat'))}</button>
          <button class="btn ghost xs" id="btn-cmp-clear">${esc(t('cmp.clear'))}</button>
        </div>
        <p class="sub orgnote">${esc(metric === 'hc50' ? t('s.org.note.hc50') : t('s.org.note.mic'))}</p>
      </div>
      <div class="card">
        <div class="tablewrap">
          <table>
            <thead><tr>
              <th class="num ck" title="${esc(t('cmp.col.title'))}">${esc(t('cmp.col'))}</th>
              <th class="num">#</th>
              <th>${esc(t('s.org.col.name'))}</th>
              <th>${esc(t('sum.seq'))}</th>
              <th class="num">${esc(t('sum.len'))}</th>
              <th class="num">${esc(effHead)}</th>
              <th class="num">${esc(t('s.org.col.mw'))}</th>
              <th class="num">${esc(t('s.org.col.charge'))}</th>
              <th class="num">${esc(t('s.org.col.pi'))}</th>
              <th class="num">${esc(t('s.org.col.si'))}</th>
              <th class="num">${esc(t('s.org.col.org'))}</th>
              <th class="num">${esc(t('s.org.col.all'))}</th>
            </tr></thead>
            <tbody>${rows || `<tr><td colspan="12"><div class="empty">${esc(t('s.org.nohit'))}</div></td></tr>`}</tbody>
          </table>
        </div>
        <div class="pager" id="s-browse-pager"></div>
      </div>`;
    $$('#search-results a[data-seq], #search-results a[data-q]').forEach(a =>
      a.addEventListener('click', (e) => {
        e.preventDefault();
        sInput.value = a.dataset.seq || a.dataset.q;
        doSearch();
      }));
    $$('#s-sortbar .sortbtn').forEach(b => b.addEventListener('click', () => {
      sBrowseSort = b.dataset.sort; sBrowsePage = 1; renderOrgBrowse();
    }));
    const pcFields = [
      ['pc-min-len', 'min_len'], ['pc-max-len', 'max_len'],
      ['pc-min-charge', 'min_charge'], ['pc-max-charge', 'max_charge'],
      ['pc-min-mw', 'min_mw'], ['pc-max-mw', 'max_mw'],
      ['pc-min-pi', 'min_pi'], ['pc-max-pi', 'max_pi'],
    ];
    for (const [id, key] of pcFields) {
      const el = $('#' + id, host);
      if (!el) continue;
      el.addEventListener('change', () => {
        const v = el.value.trim();
        if (v === '') delete sBrowsePC[key]; else sBrowsePC[key] = v;
        sBrowsePage = 1; renderOrgBrowse();
      });
    }
    const pcClear = $('#pc-clear', host);
    if (pcClear) pcClear.addEventListener('click', () => {
      sBrowsePC = {}; sBrowsePage = 1; renderOrgBrowse();
    });
    const fq = $('#s-browse-q');
    if (fq) {
      let tm = null;
      fq.addEventListener('input', () => {
        clearTimeout(tm);
        const val = fq.value;
        tm = setTimeout(async () => {
          sBrowseQ = val.trim();
          sBrowsePage = 1;
          await renderOrgBrowse();
          const nq = $('#s-browse-q');
          if (nq) { nq.focus(); nq.setSelectionRange(val.length, val.length); }
        }, 320);
      });
    }
    const expFasta = $('#btn-export-fasta', host);
    if (expFasta) expFasta.addEventListener('click', () => downloadFasta({
      org: sOrg || 'ALL',
      q: sBrowseQ,
      ...sBrowsePC,
    }, expFasta, 'browse'));
    const expPep = $('#btn-export-peptides', host);
    if (expPep) expPep.addEventListener('click', () => downloadPeptides(sOrg, expPep));
    renderPager($('#s-browse-pager'), d, (pg) => { sBrowsePage = pg; renderOrgBrowse(); });
    // 比較模式（v1.6）：勾選 → 已選清單 → 開啟比較視窗
    $$('#search-results input.cmpck').forEach(ck => ck.addEventListener('change', () => {
      const pid = String(ck.dataset.pid);
      if (ck.checked) {
        if (CMP_SEL.size >= CMP_MAX) {
          ck.checked = false;
          toast(t('cmp.max', { n: CMP_MAX }), true);
          return;
        }
        const tr = ck.closest('tr');
        const name = tr ? (((tr.querySelector('td.pname') || {}).textContent) || '').trim() : '';
        const seq = tr ? (((tr.querySelector('td.seq') || {}).textContent) || '').trim() : '';
        CMP_SEL.set(pid, { name: name === '—' ? '' : name, seq });
      } else {
        CMP_SEL.delete(pid);
      }
      updateCmpBar();
    }));
    const cbOpen = $('#btn-cmp-open', host);
    if (cbOpen) cbOpen.addEventListener('click', () => openCompare('table'));
    const cbHeat = $('#btn-cmp-heat', host);
    if (cbHeat) cbHeat.addEventListener('click', () => openCompare('heat'));
    const cbClear = $('#btn-cmp-clear', host);
    if (cbClear) cbClear.addEventListener('click', () => { CMP_SEL.clear(); updateCmpBar(); });
    updateCmpBar();
  } catch (e) {
    host.innerHTML = `<div class="card"><div class="empty">${esc(t('r.fail', { e: e.message }))}</div></div>`;
  }
}

const matchLabel = (k) => t('match.' + k) || k;
const queryTypeLabel = (k) => t('qt.' + k) || k;

/** 取得檔案並以 Blob 觸發下載（不離開目前頁面）；回傳 {fname, size}。 */
async function fetchDownloadBlob(url, accept = '*/*') {
  const res = await fetch(url, { headers: { 'Accept': accept } });
  if (!res.ok) {
    let msg = 'HTTP ' + res.status;
    try { const j = await res.json(); if (j && j.error) msg = j.error; } catch (_) { /* 非 JSON 回應 */ }
    throw new Error(msg);
  }
  const cd = res.headers.get('Content-Disposition') || '';
  const m = /filename\*?=(?:UTF-8''|")?([^";]+)/i.exec(cd);
  const fname = m ? decodeURIComponent(m[1].trim().replace(/^"|"$/g, '')) : '';
  const blob = await res.blob();
  const href = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = href;
  a.download = fname;
  a.style.display = 'none';
  document.body.appendChild(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(href); a.remove(); }, 4000);
  return { fname, size: blob.size };
}

/** 下載跨菌種活性彙整矩陣 CSV（指標 × 菌種 交叉表）。 */
async function downloadMatrix(pids, btn) {
  const list = [...new Set((pids || []).filter(x => x != null && x !== ''))];
  if (!list.length) { toast(t('r.export.none'), true); return; }
  const url = new URL('/api/export/matrix', location.origin);
  url.searchParams.set('pid', list.join(','));
  toast(t('toast.export.matrix', { n: list.length }));
  const old = btn ? btn.textContent : '';
  if (btn) { btn.disabled = true; btn.textContent = t('r.exporting'); }
  try {
    const r = await fetchDownloadBlob(url.toString(), 'text/csv');
    toast(t('toast.export.matrix.done', { n: list.length, file: r.fname }));
  } catch (e) {
    toast(t('toast.export.matrix.err', { e: e.message || String(e) }), true);
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = old; }
  }
}

/** 下載完整胜肽清單 CSV（序列／長度／紀錄數／效力，依最低 MIC 排序）。 */
async function downloadPeptides(org, btn) {
  const key = org || 'ALL';
  const url = new URL('/api/export/peptides', location.origin);
  url.searchParams.set('org', key);
  toast(t('toast.export.peptides', { org: key === 'ALL' ? t('s.org.all') : orgLabel(key) }));
  const old = btn ? btn.textContent : '';
  if (btn) { btn.disabled = true; btn.textContent = t('r.exporting'); }
  try {
    const r = await fetchDownloadBlob(url.toString(), 'text/csv');
    toast(t('toast.export.peptides.done', { file: r.fname }));
  } catch (e) {
    toast(t('toast.export.peptides.err', { e: e.message || String(e) }), true);
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = old; }
  }
}

/** 下載 FASTA；可依 pid 清單或目前菌種清單篩選條件輸出。 */
async function downloadFasta(params, btn, kind = 'hits') {
  const url = new URL('/api/export/fasta', location.origin);
  for (const [k, v] of Object.entries(params || {})) {
    if (v != null && v !== '') url.searchParams.set(k, v);
  }
  const old = btn ? btn.textContent : '';
  if (btn) { btn.disabled = true; btn.textContent = t('r.exporting'); }
  try {
    if (params && params.pid) {
      const n = String(params.pid).split(',').filter(Boolean).length;
      toast(t(kind === 'single' ? 'toast.export.fasta.one' : 'toast.export.fasta.hits', { n }));
    } else {
      toast(t('toast.export.fasta.browse', {
        org: (!params || !params.org || params.org === 'ALL') ? t('s.org.all') : orgLabel(params.org)
      }));
    }
    const r = await fetchDownloadBlob(url.toString(), 'text/plain');
    if (params && params.pid) {
      const n = String(params.pid).split(',').filter(Boolean).length;
      toast(t('toast.export.fasta.done', { n, file: r.fname }));
    } else {
      toast(t('toast.export.fasta.browse.done', { file: r.fname }));
    }
  } catch (e) {
    toast(t('toast.export.fasta.err', { e: e.message || String(e) }), true);
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = old; }
  }
}

async function doSearch() {
  const q = sInput.value.trim();
  if (!q) {
    if (sOrg) { renderOrgBrowse(); return; }
    showOrgPrompt(); return;
  }
  writeHash('search', q);
  const host = $('#search-results');
  host.innerHTML = `<div class="card"><div class="loading"><span class="spin"></span> ${esc(t('r.loading'))}</div></div>`;
  try {
    const d = await api('/api/search', {
      q, mode: $('#s-mode').value, limit: $('#s-limit').value,
      min_identity: $('#s-mi').value, similar: $('#s-similar').checked ? 1 : 0,
      segments: $('#s-segments').checked ? 1 : 0,
      org: sOrg,
    });
    STATE.search = d;
    renderSearch(d);
  } catch (e) {
    host.innerHTML = `<div class="card"><div class="empty">${esc(t('r.fail', { e: e.message }))}</div></div>`;
  }
}

function renderSearch(d) {
  const host = $('#search-results');
  const orgName = (k) => esc(`${k} ${orgLabel(k)}`);
  const notes = [];
  if (d.org_notice) {
    notes.push({
      cls: 'note-i',
      html: t('r.nodata.org', { q: esc(d.org_notice.q), org: orgName(d.org_notice.org) }),
    });
  }
  (d.notes || []).forEach(n => notes.push(engineNote(n)));

  if (d.not_found || !d.hits.length) {
    const msg = d.org_notice
      ? t('r.nodata.org', { q: esc(d.org_notice.q), org: orgName(d.org_notice.org) })
      : t('r.nodata', { q: esc(d.query) });
    host.innerHTML = `<div class="card"><div class="empty">${msg}</div></div>`;
    return;
  }
  const vars = {
    q: esc(d.query),
    type: esc(queryTypeLabel(d.query_type)),
    match: esc(matchLabel(d.match_type)),
    n: d.total_peptides,
  };
  const info = d.org_filter
    ? t('r.hitinfo.org', Object.assign(vars, { org: orgName(d.org_filter) }))
    : t('r.hitinfo', vars);
  const header = `
    <div class="card">
      <div class="card-head">
        <div><h2>${esc(t('r.title'))}</h2>
        <p class="sub">${info}</p></div>
        <div class="row-actions">
          <button class="btn" id="btn-export-hits-fasta" title="${esc(t('r.export.all.fasta.title'))}"
            >${esc(t('r.export.all.fasta'))}</button>
          <button class="btn" id="btn-export-hits" title="${esc(t('r.export.all.title'))}"
            >${esc(t('r.export.all'))}</button>
        </div>
      </div>
      ${notes.length ? `<div class="notes">${notes.map(n =>
        `<div class="${n.cls}">${n.html}</div>`).join('')}</div>` : ''}
    </div>`;

  host.innerHTML = header + d.hits.map((h, i) => hitCard(h, i)).join('');
  // 每張卡片以 data-idx 對應 d.hits，避免子頁籤切換時取不到該卡片的命中資料
  $$('.hit', host).forEach(card => {
    const h = d.hits[Number(card.dataset.idx)];
    if (!h) return;
    $$('.subtab', card).forEach(t => t.addEventListener('click', () => {
      $$('.subtab', card).forEach(x => x.classList.toggle('on', x === t));
      const which = t.dataset.sub;
      $('.subbody', card).innerHTML = which === 'matrix' ? matrixHtml(h) : recordsHtml(h);
    }));
    // 事件委派：矩陣儲存格／原始紀錄列 → 展開該格的實際量測值
    card.addEventListener('click', (e) => {
      const badge = e.target.closest('.conflict-badge');
      if (badge) {
        e.preventDefault();
        window.dispatchEvent(new CustomEvent('ml-profile-jump',
          { detail: { seq: badge.dataset.jumpseq } }));
        return;
      }
      const cell = e.target.closest('td[data-cell]');
      if (cell) {
        e.preventDefault();
        const [row, org] = cell.dataset.cell.split('||');
        toggleDetail(cell.closest('tr'), cellDetailHtml(h, row, org), cell);
        return;
      }
      const rec = e.target.closest('tr[data-rid]');
      if (rec) {
        e.preventDefault();
        const r = (h.records || []).find(x => String(x.rid) === rec.dataset.rid);
        toggleDetail(rec, r ? recordDetailHtml(r) : `<div class="empty">${esc(t('r.rec.norec'))}</div>`, rec);
      }
    });
  });
  // 跨菌種彙整輸出：單一胜肽（每張卡片）＋ 整批命中（結果標題列）
  $$('[data-exp-pid]', host).forEach(b => b.addEventListener('click', (e) => {
    e.preventDefault();
    downloadMatrix([b.dataset.expPid], b);
  }));
  $$('[data-exp-fasta-pid]', host).forEach(b => b.addEventListener('click', (e) => {
    e.preventDefault();
    downloadFasta({ pid: b.dataset.expFastaPid }, b, 'single');
  }));
  const expAll = $('#btn-export-hits', host);
  if (expAll) expAll.addEventListener('click', () => {
    downloadMatrix((d.hits || []).map(h => h.pid), expAll);
  });
  const expAllFasta = $('#btn-export-hits-fasta', host);
  if (expAllFasta) expAllFasta.addEventListener('click', () => {
    downloadFasta({ pid: (d.hits || []).map(h => h.pid).join(',') }, expAllFasta, 'hits');
  });
}

function hitCard(h, i) {
  const m = h.match || {};
  const isSim = m.type === 'similar';
  const names = (h.names || []).slice(0, 4);
  const sum = h.summary || {};
  return `
  <div class="hit" data-idx="${i}">
    <div class="hit-head">
      <div class="hit-title">
        <div class="hit-name">${esc(h.name || t('r.unnamed'))}</div>
        <div class="hit-meta">
          <span class="mono seq">${esc(h.sequence || '—')}</span>
          <span>${esc(t('r.length'))} <b class="mono">${h.length ?? '—'}</b> ${esc(t('r.aa'))}</span>
          <span>${esc(t('r.nrecords'))} <b class="mono">${nf(h.n_records)}</b></span>
          <span class="pill org">${esc((sum.orgs_present || []).join(' / '))}</span>
          ${h.best_hc50_ugml != null ? `<span>HC50 <b class="mono">${sig4(h.best_hc50_ugml)}</b>
            <span class="u">µg/ml</span> ${hcTag(h.hc50_source)}</span>` : ''}
          ${(h.sources || []).map(s => `<span class="pill">${esc(s)}</span>`).join('')}
          ${h.value_conflicts ? `<span class="pill warn conflict-badge" data-jumpseq="${esc(h.seq_key)}" title="${esc(t('supp.hint'))}">
            ${esc(t('conflict.badge', { n: h.value_conflicts.count }))}</span>` : ''}
        </div>
        ${names.length > 1 ? `<div class="hit-meta" style="opacity:.75">${esc(t('r.alias'))}: ${names.map(esc).join('、')}</div>` : ''}
      </div>
      <div style="display:flex;flex-direction:column;gap:7px;align-items:flex-end">
        <span class="matchbox ${isSim ? 'sim' : ''}">${esc(matchLabel(m.type))}</span>
        ${isSim ? `<span class="mono" style="font-size:11px;color:#8fa5c4">
          ${esc(t('r.align'))} ${m.score} · identity ${m.identity}% · coverage ${m.coverage}%</span>` : ''}
        ${(h.dbaasp_ids || []).slice(0, 3).map(id => {
          const url = (h.urls || []).find(u => u.includes(encodeURIComponent(id)) || u.includes(id));
          return url ? `<a class="link" href="${esc(url)}" target="_blank" rel="noopener"
            style="font-size:11.5px">${esc(id)} ↗</a>` : `<span class="mono" style="font-size:11.5px">${esc(id)}</span>`;
        }).join('')}
        <button class="btn ghost xs" data-exp-fasta-pid="${esc(h.pid)}"
          title="${esc(t('r.export.one.fasta.title'))}">${esc(t('r.export.one.fasta'))}</button>
        <button class="btn ghost xs" data-exp-pid="${esc(h.pid)}"
          title="${esc(t('r.export.one.title'))}">${esc(t('r.export.one'))}</button>
      </div>
    </div>
    <div class="subtabs">
      <button class="subtab on" data-sub="matrix">${esc(t('r.subtab.matrix'))}</button>
      <button class="subtab" data-sub="records">${esc(t('r.subtab.records', { n: (h.records || []).length }))}</button>
    </div>
    <div class="subbody">${matrixHtml(h)}</div>
  </div>`;
}

/** 指標(列) × 菌種(欄) 矩陣 */
function matrixHtml(h) {
  const sum = h.summary || {};
  const mx = sum.matrix || { rows: [], cols: [], cells: {}, col_labels: {} };
  if (!mx.rows.length) return `<div class="empty">${esc(t('r.matrix.empty'))}</div>`;

  // NTM（非結核分枝桿菌）與 TM/MTBC（結核分枝桿菌群）固定保留欄位，
  // 即使此肽沒有對應資料也顯示空欄，方便跨菌種欄位對齊比較。
  const cols = ['EC', 'PA', 'SA', 'NTM', 'MTB', 'HC']
    .filter(c => MX_ALWAYS.includes(c) || mx.cols.includes(c));

  const head = cols.map(c => {
    const lb = mx.col_labels[c] || {};
    const name = orgLabel(c) || lb.zh || lb.label || c;
    return `<th class="colh">${esc(name)}<br>
      <span style="color:${ORG_COLOR[c] || '#8fa5c4'};font-size:10px">${esc(c)}</span></th>`;
  }).join('');

  const rows = mx.rows.map(r => {
    const tds = cols.map(c => {
      const cell = mx.cells[`${r}||${c}`];
      if (!cell) return '<td class="none">—</td>';
      const raw = cell.value_display || '';
      const bound = /^[<>≤≥]/.test(String(raw).trim());
      const cls = bound ? 'warm' : 'hot';
      const extra = (cell.extra_indicators || []).length
        ? `<small>${esc(t('r.matrix.extra', { n: cell.extra_indicators.length }))}</small>` : '';
      const strains = (cell.strains || [])[0];
      const tip = t('r.matrix.cell.hint') + (strains ? '｜' + strains.slice(0, 40) : '');
      return `<td class="${cls} cellclick" data-cell="${esc(`${r}||${c}`)}" title="${esc(tip)}">
        ${esc(raw)}${cell.unit ? `<span class="u"> ${esc(cell.unit)}</span>` : ''}
        <small>n=${cell.n}${strains ? ' · ' + esc(strains.slice(0, 26)) : ''}</small>${extra}</td>`;
    }).join('');
    return `<tr><th class="rowh">${esc(matrixRowLabel(r))}</th>${tds}</tr>`;
  }).join('');

  const fams = (sum.families || []).map(famLabel).join('、');
  return `<table class="matrix"><thead><tr><th class="rowh"></th>${head}</tr></thead>
    <tbody>${rows}</tbody></table>
    <p class="sub" style="margin-top:10px">${esc(t('r.matrix.fam'))}：${esc(fams)}　·
    ${esc(t('r.matrix.total'))} ${nf(sum.total_measurements || 0)}　·
    ${esc(t('r.matrix.click'))}　·
    ${esc(t('r.matrix.legend'))}</p>`;
}

/* 引擎固定的溶血列標籤前綴（矩陣資料本身語言中立，僅此列標籤含中文） */
const HEMOLYSIS_ROW = '溶血 (';
/** 引擎產生的列標籤轉為雙語（溶血列在英文版改用 Hemolysis） */
function matrixRowLabel(r) {
  const s = String(r || '');
  if (s.startsWith(HEMOLYSIS_ROW)) return t('fam.Hemolysis') + s.slice(2);
  return s;
}

/**
 * 矩陣儲存格（列標籤 × 菌種）所對應的指標家族清單。
 * 引擎 _matrix() 的列標籤規則：Hemolysis 家族固定為「溶血 (50% Hemolysis)」，
 * 其餘家族取該格彙整 cell 的 indicator；此處完全比照引擎，不修改引擎本體。
 */
function cellFamilies(h, rowLabel, org) {
  const cells = (h.summary || {}).cells || [];
  const fams = [];
  for (const c of cells) {
    if (c.org_group !== org) continue;
    const hit = (c.family === 'Hemolysis')
      ? String(rowLabel).startsWith(HEMOLYSIS_ROW)
      : c.indicator === rowLabel;
    if (hit && fams.indexOf(c.family) < 0) fams.push(c.family);
  }
  return fams;
}

/** 該儲存格在資料庫中的實際原始紀錄（筆數與引擎彙整的 n 一致）。 */
function cellRecords(h, rowLabel, org) {
  const fams = cellFamilies(h, rowLabel, org);
  if (!fams.length) return [];
  return (h.records || []).filter(r =>
    r.org_group === org && fams.indexOf(r.ind_family || 'OTHER') >= 0);
}

/** 矩陣儲存格展開內容：該格在資料庫中的所有實際量測值。 */
function cellDetailHtml(h, rowLabel, org) {
  const fams = cellFamilies(h, rowLabel, org);
  if (!fams.length) return `<div class="empty">${esc(t('r.cell.nomap'))}</div>`;
  const recs = cellRecords(h, rowLabel, org);
  if (!recs.length) return `<div class="empty">${esc(t('r.cell.norec'))}</div>`;
  const head = [t('rh.no'), t('rh.indicator'), t('rh.value'), t('rh.unit'), t('rh.cmp'),
    t('rh.conc'), t('rh.target'), t('rh.medium'), t('rh.ph'), t('rh.cfu'),
    t('rh.source'), t('rh.ref'), t('rh.dataid')];
  const rows = recs.map((r, i) => `<tr>
    <td class="num">${i + 1}</td>
    <td><span class="pill ${FAM_PILL(r.indicator)}">${esc(r.indicator || '—')}</span></td>
    <td class="mono">${esc(sciText(r.value_text || r.value_display || '—'))}${rawNote(r.value_text)}</td>
    <td>${esc(r.unit || '—')}</td>
    <td class="mono">${esc(r.comparison || '—')}</td>
    <td class="mono">${esc(r.concentration || '—')}</td>
    <td>${esc(r.target_raw || r.organism_norm || '—')}</td>
    <td>${esc(r.medium || '—')}</td>
    <td class="mono">${esc(r.ph == null ? '—' : r.ph)}</td>
    <td class="mono">${esc(r.cfu || '—')}</td>
    <td class="mono">${esc(r.src_tag || '—')}</td>
    <td class="mono">${esc(r.reference || '—')}</td>
    <td class="mono">${esc(r.data_id || '—')}</td>
  </tr>`).join('');
  const famTxt = fams.map(famLabel).join('、');
  return `<div class="xwrap">
    <div class="xhead">${esc(t('r.cell.title', {
    fam: famTxt, org: `${org} ${orgLabel(org)}`, n: recs.length }))}</div>
    <div class="xnote">${esc(t('r.cell.note'))}</div>
    <div class="tablewrap xtable"><table><thead><tr>${head.map(x => `<th>${esc(x)}</th>`).join('')}</tr></thead>
    <tbody>${rows}</tbody></table></div></div>`;
}

/** 原始紀錄列展開內容：該筆紀錄在資料庫中的完整實際欄位。 */
function recordDetailHtml(r) {
  const meta = STATE.meta || {};
  const labels = meta.field_labels || {};
  const fields = (meta.record_fields || []).slice();
  Object.keys(r).forEach(k => { if (fields.indexOf(k) < 0) fields.push(k); });
  const items = fields.map(k => {
    const v = r[k];
    const val = (v === null || v === undefined || v === '') ? '—' : String(v);
    const lb = (LANG === 'en') ? k : (labels[k] || k);
    const sub = (LANG === 'en') ? '' : `<small class="fk">${esc(k)}</small>`;
    return `<div class="xkv"><span class="k">${esc(lb)}${sub}</span><span class="v">${esc(val)}</span></div>`;
  }).join('');
  return `<div class="xwrap">
    <div class="xhead">${esc(t('r.rec.title', { id: r.data_id || r.series_id || r.rid }))}</div>
    <div class="xnote">${esc(t('r.rec.note'))}</div>
    <div class="xgrid">${items}</div></div>`;
}

/** 展開／收合某一列下方的詳細資料列（同一次只保留一個展開）。 */
function toggleDetail(tr, html, target) {
  const parent = tr.parentElement;
  if (!parent) return;
  const next = tr.nextElementSibling;
  if (next && next.classList.contains('xrow')) {
    next.remove();
    tr.classList.remove('open');
    if (target) target.classList.remove('open');
    return;
  }
  parent.querySelectorAll('tr.xrow').forEach(x => x.remove());
  parent.querySelectorAll('tr.open').forEach(x => x.classList.remove('open'));
  parent.querySelectorAll('td.open').forEach(x => x.classList.remove('open'));
  const row = document.createElement('tr');
  row.className = 'xrow';
  const td = document.createElement('td');
  td.colSpan = tr.children.length;
  td.innerHTML = html;
  row.appendChild(td);
  tr.parentNode.insertBefore(row, tr.nextSibling);
  tr.classList.add('open');
  if (target) target.classList.add('open');
}

function recordsHtml(h) {
  const recs = h.records || [];
  if (!recs.length) return `<div class="empty">${esc(t('r.records.empty'))}</div>`;
  const head = [t('rh.series'), t('rh.dataid'), t('rh.name'), t('rh.org'), t('rh.target'),
    t('rh.indicator'), t('rh.value'), t('rh.unit'), t('rh.cmp'), t('rh.medium'),
    t('rh.cfu'), t('rh.source'), t('rh.ref')];
  const rows = recs.map(r => `<tr class="recclick" data-rid="${esc(r.rid)}">
    <td class="mono">${esc(r.series_id || '—')}</td>
    <td class="mono">${esc(r.data_id || '—')}</td>
    <td>${esc(r.name || '—')}</td>
    <td><span class="pill org">${esc(r.org_group || '')}</span></td>
    <td>${esc(r.target_raw || r.organism_norm || '—')}</td>
    <td><span class="pill ${FAM_PILL(r.indicator)}">${esc(r.indicator || '—')}</span></td>
    <td>${valCell(r)}</td>
    <td>${esc(r.unit || '—')}</td>
    <td class="mono">${esc(r.comparison || '—')}</td>
    <td>${esc(r.medium || '—')}</td>
    <td class="mono">${esc(r.cfu || '—')}</td>
    <td>${esc(r.source_folder || '—')}</td>
    <td class="mono">${esc(r.reference || '—')}</td>
  </tr>`).join('');
  return `<p class="sub" style="margin:0 0 8px">${esc(t('r.records.click'))}</p>
    <div class="tablewrap"><table><thead><tr>${head.map(h2 => `<th>${h2}</th>`).join('')}</tr></thead>
    <tbody>${rows}</tbody></table></div>`;
}

/* ---------------- 計畫頁：來源檔案 ---------------- */
function renderFiles() {
  const files = (STATE.meta && STATE.meta.files) || [];
  const total = files.reduce((s, f) => s + (f.n_rows || 0), 0);
  $('#files-sub').textContent = t('plan.files.sub', { n: files.length, m: nf(total) });
  $('#files-table').innerHTML = `
    <table><thead><tr><th>${esc(t('plan.files.head.1'))}</th><th>${esc(t('plan.files.head.2'))}</th>
      <th>${esc(t('plan.files.head.3'))}</th><th>${esc(t('plan.files.head.4'))}</th>
      <th class="num">${esc(t('plan.files.head.5'))}</th></tr></thead><tbody>
    ${files.map(f => `<tr>
      <td class="mono">${esc(f.src_tag)}</td>
      <td><span class="pill org">${esc(f.org_group || '')}</span></td>
      <td>${esc(f.org_label || '')}</td>
      <td>${esc(f.org_zh || '')}</td>
      <td class="num">${nf(f.n_rows || 0)}</td>
    </tr>`).join('')}
    </tbody></table>`;
}

/* ---------------- 比較模式（v1.6） ---------------- */
const clamp01 = (v) => Math.max(0, Math.min(1, v));

/** 取出 CMP_SEL 內所有序列（依加入順序、去空值），供 syncCmpSel() 寫回隱藏 textarea。 */
function cmpSelSeqs() {
  return [...CMP_SEL.values()].map(it => String(it.seq || '').trim()).filter(Boolean);
}

/** 把 CMP_SEL 同步到多序列對比 UI：chips、子頁籤徽章、隱藏 textarea（runSeqCompare 資料源不變）。 */
function syncCmpSel() {
  const ta = $('#cmp-seqs');
  if (ta) ta.value = cmpSelSeqs().join(', ');
  const chips = $('#cmp-chips');
  if (chips) {
    if (!CMP_SEL.size) {
      chips.innerHTML = `<span class="chips-empty">${esc(t('scmp.chips.empty'))}</span>`;
    } else {
      chips.innerHTML = [...CMP_SEL.entries()].map(([pid, it]) =>
        `<span class="chip" data-pid="${esc(pid)}" title="${esc(it.seq || '')}">`
        + `<b class="cname">${esc(it.name || it.seq || pid)}</b>`
        + (it.seq && it.seq !== (it.name || '') ? `<small class="cseq mono">${esc(it.seq)}</small>` : '')
        + `<button type="button" class="chip-x" data-x="${esc(pid)}" aria-label="${esc(t('scmp.remove'))}" title="${esc(t('scmp.remove'))}">✕</button></span>`
      ).join('');
      $$('#cmp-chips .chip-x').forEach(b => b.addEventListener('click', () => {
        CMP_SEL.delete(b.dataset.x);
        syncCmpSel();
      }));
    }
  }
  const badge = $('#cmp-badge');
  if (badge) {
    badge.hidden = !CMP_SEL.size;
    badge.textContent = CMP_SEL.size ? String(CMP_SEL.size) : '';
  }
  const bar = $('#cmp-bar');
  if (bar) {
    bar.hidden = !CMP_SEL.size;
    const el = bar.querySelector('.cbsel');
    if (el) el.textContent = t('cmp.selected', { n: CMP_SEL.size });
  }
}

/** 手動把一條序列加入對比（去重、上限檢查），成功回 true。 */
function addCmpSeq(seq, name) {
  const s = String(seq || '').trim().toUpperCase().replace(/[^ARNDCQEGHILKMFPSTWYV]/g, '');
  if (!s) return false;
  if ([...CMP_SEL.values()].some(it => (it.seq || '').toUpperCase() === s)) {
    toast(t('scmp.dup'), true);
    return false;
  }
  if (CMP_SEL.size >= CMP_MAX) {
    toast(t('scmp.full', { n: CMP_MAX }), true);
    return false;
  }
  const pid = CMP_MANUAL + s;
  CMP_SEL.set(pid, { name: (name || '').trim(), seq: s });
  syncCmpSel();
  return true;
}

/** 更新比較工具列（已選數與顯示狀態）；清單每次重繪後都要重新呼叫。 */
function updateCmpBar() {
  syncCmpSel();
}

/** 開啟比較視窗：先抓 /api/compare，再依檢視模式渲染。 */
function openCompare(view) {
  if (!CMP_SEL.size) { toast(t('cmp.none'), true); return; }
  const modal = $('#cmp-modal');
  modal.hidden = false;
  $('#cmp-title').textContent = t('cmp.title', { n: CMP_SEL.size });
  $$('#cmp-viewtoggle button').forEach(b => b.classList.toggle('on', b.dataset.v === view));
  STATE.cmpView = view;
  $('#cmp-body').innerHTML = `<div class="loading"><span class="spin"></span> ${esc(t('r.loading'))}</div>`;
  const pids = [...CMP_SEL.keys()].join(',');
  api('/api/compare', { pids }).then((d) => {
    STATE.compare = d;
    renderCompare();
  }).catch((e) => {
    $('#cmp-body').innerHTML = `<div class="empty">${esc(t('r.fail', { e: e.message }))}</div>`;
  });
}

function closeCompare() { $('#cmp-modal').hidden = true; }

function renderCompare() {
  const d = STATE.compare;
  const body = $('#cmp-body');
  if (!d || !(d.peptides || []).length) {
    body.innerHTML = `<div class="empty">${esc(t('cmp.empty'))}</div>`;
    return;
  }
  body.innerHTML = STATE.cmpView === 'heat' ? compareHeatHtml(d) : compareTableHtml(d);
  $$('#cmp-body a[data-jumpseq]').forEach(a => a.addEventListener('click', (e) => {
    e.preventDefault();
    closeCompare();
    jumpToSearch(a.dataset.jumpseq);
  }));
  $$('#cmp-body td.heatcell[data-jumpseq]').forEach(td =>
    td.addEventListener('click', () => { closeCompare(); jumpToSearch(td.dataset.jumpseq); }));
  $$('#cmp-body button[data-remove]').forEach(b => b.addEventListener('click', () => {
    CMP_SEL.delete(b.dataset.remove);
    if (!CMP_SEL.size) { closeCompare(); return; }
    openCompare(STATE.cmpView);
  }));
}

/** 同一列中是否存在可比較的多筆數值；回傳最佳值（無則 null）。 */
function cmpBest(peps, key, dir) {
  const vs = peps.map(p => p[key]).filter(v => v != null && isFinite(v));
  if (vs.length < 2) return null;
  return dir === 'max' ? Math.max(...vs) : Math.min(...vs);
}

/** 並排比較表：屬性（列）× 胜肽（欄），每列最佳值加亮。 */
function compareTableHtml(d) {
  const peps = d.peptides || [];
  const head = `<tr><th class="rowh">${esc(t('cmp.attr'))}</th>${peps.map(p => `
    <th class="colh cmpcol">
      <div class="cmpname" title="${esc(flatName(p.name))}">${esc(flatName(p.name) || t('r.unnamed'))}</div>
      <div class="cmpseq mono" title="${esc(p.sequence)}">${esc(p.sequence)}</div>
      <div class="cmpacts">
        <a class="link" href="#" data-jumpseq="${esc(p.sequence)}">${esc(t('cmp.query'))}</a>
        <button class="btn ghost xs" data-remove="${p.pid}" title="${esc(t('cmp.remove'))}">✕</button>
      </div>
    </th>`).join('')}</tr>`;

  const numTd = (p, key, dgt, dir) => {
    const best = dir ? cmpBest(peps, key, dir) : null;
    const on = best != null && p[key] === best;
    const v = p[key];
    return `<td class="num${on ? ' best' : ''}">${v == null || !isFinite(v)
      ? '<span class="dim">—</span>' : Number(v).toFixed(dgt)}</td>`;
  };
  const valTd = (p, key, dir) => {
    const best = dir ? cmpBest(peps, key, dir) : null;
    const on = best != null && p[key] === best;
    const v = p[key];
    const cmp = key === 'mic_ugml' ? p.mic_comparison : p.hc50_comparison;
    const tag = (key === 'hc50_ugml' && p.hc50_source && p.hc50_source !== 'formal')
      ? ' ' + hcTag(p.hc50_source) : '';
    return `<td class="num${on ? ' best' : ''}">${v != null
      ? `${esc(sig4(v))}<span class="u"> µg/ml</span>${cmp ? `<span class="cmp"> ${esc(cmp)}</span>` : ''}${tag}`
      : '<span class="dim">—</span>'}</td>`;
  };
  const R = (label, cells) => `<tr><th class="rowh">${label}</th>${cells}</tr>`;

  const orgRows = (d.org_order || ['EC', 'PA', 'SA', 'NTM', 'MTB', 'HC']).map(org => {
    const cells = peps.map(p => {
      const c = (p.org_cells || {})[org];
      if (!c) return '<td class="none">—</td>';
      return `<td class="num">${esc(sig4(c.ugml))}<span class="u"> µg/ml</span>` +
        `${c.comparison ? `<span class="cmp"> ${esc(c.comparison)}</span>` : ''}` +
        `<small>${esc(c.metric === 'hc50' ? 'HC50' : 'MIC')}</small>` +
        (c.metric === 'hc50' && c.source && c.source !== 'formal' ? ' ' + hcTag(c.source) : '') + `</td>`;
    }).join('');
    return R(`${esc(org)} ${esc(orgLabel(org))}`, cells);
  }).join('');

  const rowsHtml = [
    R(esc(t('sum.seq')), peps.map(p => `<td class="seq mono">${esc(p.sequence)}</td>`).join('')),
    R(esc(t('sum.len')), peps.map(p => `<td class="num">${p.length ?? '—'}</td>`).join('')),
    R(esc(t('cmp.row.charge')), peps.map(p => numTd(p, 'charge', 2)).join('')),
    R(esc(t('cmp.row.mw')), peps.map(p => numTd(p, 'mw', 1)).join('')),
    R(esc(t('cmp.row.pi')), peps.map(p => numTd(p, 'pi', 2)).join('')),
    R(esc(t('cmp.row.gravy')), peps.map(p => numTd(p, 'gravy', 3)).join('')),
    R(esc(t('cmp.row.boman')), peps.map(p => numTd(p, 'boman', 2)).join('')),
    R(esc(t('cmp.row.hphob')), peps.map(p => numTd(p, 'hphob', 3)).join('')),
    R(esc(t('cmp.row.mic')), peps.map(p => valTd(p, 'mic_ugml', 'min')).join('')),
    R(esc(t('cmp.row.hc50')), peps.map(p => valTd(p, 'hc50_ugml', 'max')).join('')),
    R(esc(t('cmp.row.si')), peps.map(p => numTd(p, 'si', 4)).join('')),
    R(esc(t('sum.recs')), peps.map(p => `<td class="num">${nf(p.n_records)}</td>`).join('')),
    R(esc(t('cmp.row.orgs')), peps.map(p => `<td>${(p.orgs_present || [])
      .map(o => `<span class="pill org">${esc(o)}</span>`).join(' ') || '<span class="dim">—</span>'}</td>`).join('')),
    orgRows,
  ].join('');

  return `<div class="tablewrap cmpwrap"><table class="cmp"><thead>${head}</thead>
    <tbody>${rowsHtml}</tbody></table></div>
    <p class="sub" style="margin-top:10px">${esc(t('cmp.bestnote'))}</p>`;
}

/** 活性熱力圖：胜肽（列）× 菌種（欄），顏色依對數濃度；點擊查詢該肽。 */
function compareHeatHtml(d) {
  const peps = d.peptides || [];
  const orgs = d.org_order || ['EC', 'PA', 'SA', 'NTM', 'MTB', 'HC'];
  const head = `<tr><th class="rowh">${esc(t('cmp.attr'))}</th>${orgs.map(o =>
    `<th class="colh"><span>${esc(orgLabel(o))}</span><br>
     <span style="color:${ORG_COLOR[o] || '#8fa5c4'};font-size:10px">${esc(o)}</span></th>`).join('')}</tr>`;
  const body = peps.map(p => {
    const cells = orgs.map(o => {
      const c = (p.org_cells || {})[o];
      if (!c || !(c.ugml > 0)) return '<td class="none">—</td>';
      const lv = Math.log10(c.ugml);
      const hue = c.metric === 'hc50' ? '96,165,250' : '34,211,238';
      const t01 = c.metric === 'hc50' ? clamp01(lv / 4) : clamp01((2 - lv) / 6);
      const alpha = (0.12 + 0.78 * t01).toFixed(2);
      const tip = `${o} ${orgLabel(o)} · ${c.indicator || ''} ${c.comparison || ''}${sig4(c.ugml)} µg/ml`;
      return `<td class="heatcell" data-jumpseq="${esc(p.sequence)}"
        style="background:rgba(${hue},${alpha})"
        title="${esc(tip)}">${esc(sig4(c.ugml))}<span class="u"> µg/ml</span></td>`;
    }).join('');
    const nm = flatName(p.name) || t('r.unnamed');
    const sq = String(p.sequence || '');
    return `<tr><th class="rowh heatrow">
      <span class="heatname" title="${esc(nm)}">${esc(nm)}</span>
      <span class="mono dim heatsq">${esc(sq.slice(0, 18))}${sq.length > 18 ? '…' : ''}</span></th>${cells}</tr>`;
  }).join('');
  return `<div class="tablewrap cmpwrap"><table class="cmp heat"><thead>${head}</thead>
    <tbody>${body}</tbody></table></div>
    <div class="heatlegend">
      <span class="lg"><i style="background:rgba(34,211,238,.9)"></i>${esc(t('heat.mic.strong'))}</span>
      <span class="lg"><i style="background:rgba(34,211,238,.15)"></i>${esc(t('heat.mic.weak'))}</span>
      <span class="lg"><i style="background:rgba(96,165,250,.9)"></i>${esc(t('heat.hc.safe'))}</span>
      <span class="lg"><i style="background:rgba(96,165,250,.15)"></i>${esc(t('heat.hc.risk'))}</span>
      <span class="lg">${esc(t('heat.click'))}</span>
    </div>`;
}

/* 比較視窗事件（腳本在 body 尾端載入，DOM 已就緒） */
$('#cmp-close').addEventListener('click', closeCompare);
$('#cmp-modal').addEventListener('click', (e) => {
  if (e.target.id === 'cmp-modal') closeCompare();
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && !$('#cmp-modal').hidden) closeCompare();
});
$$('#cmp-viewtoggle button').forEach(b => b.addEventListener('click', () => {
  STATE.cmpView = b.dataset.v;
  $$('#cmp-viewtoggle button').forEach(x => x.classList.toggle('on', x === b));
  if (STATE.compare) renderCompare();
}));

/* v1.7 熱圖控制列 */
(function initHeatmapControls() {
  const orgSel = $('#hm-org');
  if (!orgSel) return;
  // 由 facets 填入菌種選項
  const timer = setInterval(() => {
    if (STATE.facets) {
      clearInterval(timer);
      const orgs = STATE.facets.orgs || [];
      orgSel.innerHTML = `<option value="">全部</option>` +
        orgs.map(o => `<option value="${esc(o.key)}">${esc(o.key)} ${esc(o.zh || '')}</option>`).join('');
      bindHeatmapRefresh();
    }
  }, 200);
  setTimeout(() => clearInterval(timer), 10000);
})();

function bindHeatmapRefresh() {
  const btn = $('#btn-hm-refresh');
  if (btn) btn.addEventListener('click', () => loadHeatmap());
  const orgSel = $('#hm-org');
  const limSel = $('#hm-limit');
  if (orgSel) orgSel.addEventListener('change', () => loadHeatmap());
  if (limSel) limSel.addEventListener('change', () => loadHeatmap());
}

/* v1.7 統計控制列 */
(function initStatsControls() {
  const btnDist = $('#btn-st-refresh');
  if (btnDist) btnDist.addEventListener('click', () => loadStatsDist());
  const btnCmp = $('#btn-st-compare');
  if (btnCmp) btnCmp.addEventListener('click', () => loadStatsCompare());
})();

/* v1.7 溯源控制列 */
(function initProvControls() {
  const btn = $('#btn-prov');
  if (btn) btn.addEventListener('click', () => loadProvenance());
  const inp = $('#prov-q');
  if (inp) inp.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') loadProvenance();
  });
})();

/* ---------------- 語言切換 ---------------- */
/** 引擎（amp_search.py）產生的固定備註 → 雙語字典（不修改引擎本體） */
const ENGINE_NOTE_I18N = [
  { re: /^查詢字串為空$/, key: 'note.emptyq' },
  { re: /^未找到完全相符資料，已改以近似序列比對/, key: 'note.similar' },
  { re: /^查無符合資料。/, key: 'note.nofound' },
];

/** 把引擎備註轉為可翻譯的節點；無法對應者保留原文。 */
function engineNote(n) {
  for (const m of ENGINE_NOTE_I18N) {
    if (m.re.test(n)) {
      const pct = (n.match(/門檻\s*([\d.]+)%/) || [])[1] || '';
      return { cls: 'note-i', html: esc(t(m.key, { pct: pct })) };
    }
  }
  return { cls: 'note-i info', html: esc(n) };
}

function syncLangButtons() {
  $$('#langsw button').forEach(b =>
    b.classList.toggle('on', b.dataset.lang === LANG));
}

let LANG_READY = false;

$$('#langsw button').forEach(b => {
  b.addEventListener('click', () => {
    if (b.dataset.lang === LANG) return;
    setLang(b.dataset.lang);
  });
});

document.addEventListener('langchange', () => {
  syncLangButtons();
  if (!LANG_READY) return;          // 初始語言由後續資料載入直接套用
  if (STATE.analytics) renderOverview();
  if (STATE.meta) renderFiles();
  if (STATE.si) { renderSiOrgSelect(); loadSi(); }   // SI 菌種下拉與摘要依新語言重繪
  // 連動：先重建篩選器（保留已選值），再重載資料表，
  // 順序顛倒會讓表格用舊選項值查詢、出現「數字與下拉不一致」。
  loadFacets().then(() => loadRecords());
  // 搜尋結果區依「目前輸入框」決定要重繪什麼，避免清除字串後又冒出舊結果
  const s = STATE.search;
  if (sInput.value.trim() && s && s.hits && s.hits.length) renderSearch(s);
  else if (sOrg) renderOrgBrowse();
  else showOrgPrompt();
  // 比較視窗開啟中 → 標題與內容依新語言重繪（v1.6）
  const cm = $('#cmp-modal');
  if (cm && !cm.hidden) {
    $('#cmp-title').textContent = t('cmp.title', { n: CMP_SEL.size });
    if (STATE.compare) renderCompare();
  }
});

/* ---------------- HC50 曲線挖掘（非正式推定值；附加標示層，不改原資料） ---------------- */
const HC_GRADE_CLS = { A: 'ok', B: 'org', C: 'warn', D: 'dim' };
const HC_VERDICT_KEY = { confirmed: 'hc.verdict.confirmed', tentative: 'hc.verdict.tentative', review: 'hc.verdict.review' };
const HC_VERDICT_CLS = { confirmed: 'ok', tentative: 'warn', review: 'danger' };

function hcRound(v, n) {
  if (v == null || v === '' || Number.isNaN(Number(v))) return '—';
  return (+v).toFixed(n);
}

async function loadHc50() {
  const host = $('#hc-table');
  if (!host) return;
  host.innerHTML = '<div class="empty">載入中…</div>';
  try {
    STATE.hc50 = await api('/api/hc50');
  } catch (e) {
    host.innerHTML = `<div class="empty">${esc(e.message || e)}</div>`;
    return;
  }
  renderHc50();
}

function bindHc50() {
  ['#hc-grade', '#hc-verdict'].forEach(sel => {
    const el = $(sel);
    if (el && !el._hcbound) { el._hcbound = true; el.addEventListener('change', renderHc50); }
  });
}

function renderHc50() {
  bindHc50();
  const d = STATE.hc50;
  if (!d || !$('#hc-table')) return;
  const curves = d.curves || [];
  const web = d.web || {};
  const near = Object.values(web).filter(x => x.kind === 'near')
    .sort((a, b) => (b.max_hemo || 0) - (a.max_hemo || 0));
  const gsel = ($('#hc-grade') || {}).value || 'ALL';
  const vsel = ($('#hc-verdict') || {}).value || 'ALL';
  const rows = curves
    .filter(c => (gsel === 'ALL' || c.grade === gsel) &&
                 (vsel === 'ALL' || c.verdict === vsel))
    .sort((a, b) => (a.grade < b.grade ? -1 : a.grade > b.grade ? 1
      : (a.verdict < b.verdict ? -1 : a.verdict > b.verdict ? 1
        : (a.seq_key < b.seq_key ? -1 : 1))));

  // 統計卡
  const nReview = curves.filter(c => c.verdict === 'review').length;
  const stats = [
    { k: t('hc.stat.interp'), v: nf(curves.length), c: '#22d3ee', s: '' },
    { k: t('hc.stat.confirmed'), v: nf(d.n_confirmed || 0), c: '#34d399', s: '' },
    { k: t('hc.stat.tentative'), v: nf(d.n_tentative || 0), c: '#fbbf24', s: '' },
    { k: t('hc.stat.review'), v: nf(nReview), c: '#fb7185', s: '' },
    { k: t('hc.stat.near'), v: nf(near.length), c: '#a78bfa', s: '' },
  ];
  const st = $('#hc-stats');
  if (st) {
    st.innerHTML = stats.map(x => `<div class="kpi" style="--kc:${x.c}">
      <div class="kpi-k">${esc(x.k)}</div>
      <div class="kpi-v">${esc(String(x.v))}</div>
      <div class="kpi-s">${esc(x.s || '')}</div></div>`).join('');
  }

  // 主表（推定曲線）
  const head = ['hc.col.seq', 'hc.col.grade', 'hc.col.verdict',
    'hc.col.n', 'hc.col.range', 'hc.col.hc50', 'hc.col.hc504pl', 'hc.col.r2',
    'hc.col.agree', 'hc.col.mono', 'hc.col.curve'].map(k => `<th>${esc(t(k))}</th>`).join('');
  const body = rows.map(c => {
    const vk = HC_VERDICT_KEY[c.verdict] || 'hc.verdict.tentative';
    const vc = HC_VERDICT_CLS[c.verdict] || 'warn';
    const gc = HC_GRADE_CLS[c.grade] || 'dim';
    const pts = String(c.points || '').split(';').filter(Boolean)
      .map(p => p.replace(':', '→')).join('  ');
    const pv = String(c.points || '').split(';').filter(Boolean).map(x => parseFloat(x.split(':')[0]))
      .filter(x => !Number.isNaN(x));
    const range = pv.length ? `${hcRound(Math.min(...pv), 1)}–${hcRound(Math.max(...pv), 1)}` : '—';
    return `<tr>
      <td class="seq mono" title="${esc(pts)}">${esc(c.seq_key)}</td>
      <td class="num"><span class="pill ${gc}">${esc(c.grade)}</span></td>
      <td><span class="pill ${vc}" title="${esc(c.flags || '')}">${esc(t(vk))}</span></td>
      <td class="num">${esc(c.n_points)}</td>
      <td class="num dim">${range}</td>
      <td class="num"><b>${hcRound(c.hc50_interp, 1)}</b></td>
      <td class="num dim">${hcRound(c.hc50_4pl, 1)}</td>
      <td class="num dim">${hcRound(c.r2, 3)}</td>
      <td class="num dim">${hcRound(c.agree_log10, 2)}</td>
      <td class="num dim">${hcRound(c.monotonicity, 2)}</td>
      <td class="hcspark">${c.spark || ''}</td>
    </tr>`;
  }).join('');
  $('#hc-table').innerHTML = rows.length
    ? `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`
    : `<div class="empty">${esc(t('hc.empty'))}</div>`;
  if ($('#hc-near-wrap')) $('#hc-near-wrap').hidden = !near.length;

  // 近邊界清單（未跨過 50%）
  const nearHost = $('#hc-near');
  if (nearHost && near.length) {
    const nh = ['hc.col.seq', 'hc.col.n', 'hc.col.note']
      .map(k => `<th>${esc(t(k))}</th>`).join('');
    nearHost.innerHTML = `<table><thead><tr>${nh}</tr></thead><tbody>${near.map(x => `<tr>
      <td class="seq mono">${esc(x.seq_key)}</td>
      <td class="num">${esc(x.n_points)}</td>
      <td class="dim">${esc(x.reason || '')}（最高溶血率 ${hcRound(x.max_hemo, 1)}%，最高濃度 ${hcRound(x.conc_max, 1)} µg/ml）</td>
    </tr>`).join('')}</tbody></table>`;
    if ($('#hc-near-sum')) {
      $('#hc-near-sum').textContent = `${t('hc.stat.near')}（${near.length}）`;
    }
  }
}

/* ---------------- 啟動 ---------------- */
(function init() {
  const h = readHash();
  initLang();                 // 讀取偏好語言並套用靜態文案
  loadOverview();
  STATE.rec.loaded = true; loadRecords();
  renderFilesSoon();
  if (TABS.includes(h.tab)) activateTab(h.tab, false);
  if (h.tab === 'search') {
    // readHash 已把舊 #records/#ml link 的 sub 設好；#search?sub=… 依 sub
    const sub = h.sub || 'query';
    if (sub !== 'query') switchSubtab(sub, true);
    if (h.q) { sInput.value = h.q; }
    if (sub === 'query') {
      if (h.q) {
        setTimeout(() => doSearch(), 400);
      } else {
        // 菌種是最上級條件：尚未選菌種時先顯示引導，選完下方才跳出資料
        const w = setInterval(() => {
          if (STATE.facets) { clearInterval(w); if (curSubtab() === 'query') showOrgPrompt(); }
        }, 120);
        setTimeout(() => clearInterval(w), 8000);
      }
    }
  }
  LANG_READY = true;
})();

function renderFilesSoon() {
  const t = setInterval(() => {
    if (STATE.meta) { clearInterval(t); renderFiles(); }
  }, 300);
  setTimeout(() => clearInterval(t), 15000);
}

window.addEventListener('resize', () => {
  clearTimeout(window._rt);
  window._rt = setTimeout(() => { if (STATE.analytics) renderOverview(); }, 260);
});
