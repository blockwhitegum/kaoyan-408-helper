/* ============ 考研备考助手（408 + 数学二）· 前端逻辑 ============ */
'use strict';

/* ---------------- 小工具 ---------------- */
const $ = s => document.querySelector(s);
const $$ = s => Array.from(document.querySelectorAll(s));
const esc = s => String(s == null ? '' : s)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;').replace(/'/g, '&#39;');

/* 题目内容渲染：含 $...$ 公式的走 KaTeX + 精简 Markdown；
   纯文本仍走转义 + CSS pre-wrap，保证 408 题目里的代码缩进不被破坏。 */
function isRich(s) { return !!window.MathMD && /\$/.test(String(s == null ? '' : s)); }
function qBody(s) {
  if (isRich(s)) return '<div class="rich">' + MathMD.render(s) + '</div>';
  return esc(s);
}
function qInline(s) {
  if (isRich(s)) return MathMD.renderInline(s);
  return esc(s);
}
/* 列表/搜索用的纯文本（公式还原为可读近似文本） */
function qPlain(s) {
  if (window.MathMD && /\$/.test(String(s == null ? '' : s))) return MathMD.toPlain(s);
  return String(s == null ? '' : s);
}

let toastTimer = null;
function toast(msg, ms) {
  const t = $('#toast');
  t.textContent = msg;
  t.classList.remove('hidden');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.add('hidden'), ms || 2400);
}

async function api(path, method, body) {
  const opt = { method: method || 'GET', headers: {} };
  if (body !== undefined && !(body instanceof FormData)) {
    opt.headers['Content-Type'] = 'application/json';
    opt.body = JSON.stringify(body);
  } else if (body instanceof FormData) {
    opt.body = body;
  }
  const res = await fetch(path, opt);
  let data = null;
  try { data = await res.json(); } catch (e) { /* 非 JSON */ }
  if (!res.ok) {
    const msg = (data && data.error) ? data.error : ('请求失败 (' + res.status + ')');
    throw new Error(msg);
  }
  return data;
}

/* ---------------- 全局状态 ---------------- */
let S = null;                 // 服务端数据 {settings, progress, weak, records, questions}
let ocrStatus = null;

const TOPIC_INDEX = {};       // tid -> {t, ch, subj}
const CH_INDEX = {};          // chid -> {ch, subj}
SYLLABUS.forEach(subj => {
  subj.chapters.forEach(ch => {
    CH_INDEX[ch.id] = { ch, subj };
    ch.topics.forEach(t => { TOPIC_INDEX[t.id] = { t, ch, subj }; });
  });
});
const TOTAL_TOPICS = Object.keys(TOPIC_INDEX).length;

function curRound() { return String((S && S.settings.round) || 1); }
function curExam() { return (S && S.settings.exam) || '408'; }
function bucket() { return S.progress[curRound()] || {}; }
function rec(qid) {
  return (S.records && S.records[qid]) || { attempts: 0, correct: 0, wrong: false, fav: false };
}
function chName(chid) { const e = CH_INDEX[chid]; return e ? e.ch.name : (chid || '未指定'); }
function subjName(sid) { return SUBJ_META[sid] ? SUBJ_META[sid].name : sid; }

/* ---------------- 统计聚合 ---------------- */
function chapterStats(ch, b) {
  let done = 0;
  ch.topics.forEach(t => { if (b[t.id]) done++; });
  return { done, total: ch.topics.length };
}
function subjectStats(subj, b) {
  let done = 0, total = 0;
  subj.chapters.forEach(ch => { ch.topics.forEach(t => { total++; if (b[t.id]) done++; }); });
  return { done, total };
}
function overallStats(b, examId) {
  const subjects = examId ? examSubjects(examId) : SYLLABUS;
  let done = 0, total = 0, weighted = 0;
  subjects.forEach(subj => {
    const st = subjectStats(subj, b);
    done += st.done;
    total += st.total;
    weighted += subj.score * (st.total ? st.done / st.total : 0);
  });
  return { done, total, weighted };
}

/* 按考试分组的科目下拉选项 */
function subjOptionsGrouped(selected) {
  return EXAM_ORDER.map(ex =>
    '<optgroup label="' + esc(EXAM_META[ex].name) + '">' +
    examSubjects(ex).map(s =>
      '<option value="' + s.id + '"' + (s.id === selected ? ' selected' : '') + '>' + esc(s.name) + '</option>'
    ).join('') + '</optgroup>').join('');
}
const TYPE_NAME = { single: '单选', fill: '填空', comp: '综合/解答' };
function typeOptions(selected) {
  return ['single', 'fill', 'comp'].map(t =>
    '<option value="' + t + '"' + (t === selected ? ' selected' : '') + '>' +
    ({ single: '单项选择题', fill: '填空题', comp: '综合/解答题' })[t] + '</option>').join('');
}
function defaultSubj() { return examSubjects(curExam())[0].id; }

/* ---------------- 顶部 ---------------- */
function renderHeader() {
  // 倒计时
  const d = S.settings.examDate || '2026-12-19';
  const days = Math.ceil((new Date(d + 'T00:00:00') - new Date()) / 86400000);
  $('#cd-days').textContent = isNaN(days) ? '—' : Math.max(days, 0);
  // 轮次 / 考试切换
  $$('#round-seg button').forEach(btn => {
    btn.classList.toggle('on', btn.dataset.round === curRound());
  });
  $$('#exam-seg button').forEach(btn => {
    btn.classList.toggle('on', btn.dataset.exam === curExam());
  });
  // 总进度（当前考试）
  const st = overallStats(bucket(), curExam());
  const pct = st.total ? Math.round(st.done / st.total * 100) : 0;
  $('#overall-fill').style.width = pct + '%';
  $('#overall-fill').style.background = 'var(--accent)';
  $('#overall-text').textContent =
    EXAM_META[curExam()].name + ' · 第' + '一二三'[+curRound() - 1] + '轮 ' + pct + '% · ' + st.done + '/' + st.total + ' 考点';
}

/* ---------------- 进度页 ---------------- */
const ui = {
  view: 'progress',
  filter: 'all',
  search: '',
  openSubj: new Set(SUBJ_ORDER),
  openCh: new Set(),
};

function topicVisible(t) {
  const b = bucket();
  if (ui.filter === 'todo' && b[t.id]) return false;
  if (ui.filter === 'weak' && !S.weak[t.id]) return false;
  if (ui.filter === 'hot' && !t.hot) return false;
  if (ui.search && t.name.toLowerCase().indexOf(ui.search) < 0) return false;
  return true;
}

function renderProgress() {
  const b = bucket();
  const ov = overallStats(b, curExam());
  $('#coverage-note').innerHTML =
    '按各科分值折算，' + esc(EXAM_META[curExam()].name) + ' 本轮已覆盖约 <b>' + ov.weighted.toFixed(1) + '</b> / ' + EXAM_META[curExam()].full + ' 分' +
    '　<span class="hint">（勾选 = 该考点本轮已学完；⚠ = 标记薄弱，二三轮重点补；右上角可切换 408 / 数学二）</span>';

  const filtering = ui.filter !== 'all' || !!ui.search;
  const wrap = $('#subjects');
  wrap.innerHTML = examSubjects(curExam()).map(subj => {
    const sst = subjectStats(subj, b);
    const spct = sst.total ? Math.round(sst.done / sst.total * 100) : 0;
    const open = filtering || ui.openSubj.has(subj.id);

    const chaptersHtml = subj.chapters.map(ch => {
      const visTopics = ch.topics.filter(topicVisible);
      if (filtering && visTopics.length === 0) return '';
      const cst = chapterStats(ch, b);
      const cOpen = filtering || ui.openCh.has(ch.id);
      const allDone = cst.done === cst.total;
      const topicsHtml = (cOpen ? visTopics : []).map(t => {
        const done = !!b[t.id];
        const weak = !!S.weak[t.id];
        return '<div class="topic' + (done ? ' done' : '') + '">' +
          '<input type="checkbox" data-tid="' + t.id + '"' + (done ? ' checked' : '') + '>' +
          '<span class="t-name" data-tid="' + t.id + '">' + esc(t.name) + '</span>' +
          (t.hot ? '<span class="badge-hot">★ 高频</span>' : '') +
          '<button class="weak-btn' + (weak ? ' on' : '') + '" data-weak="' + t.id + '" ' +
          'title="标记/取消薄弱考点" aria-label="薄弱标记">⚠' + (weak ? ' 薄弱' : '') + '</button>' +
          '</div>';
      }).join('');
      return '<div class="chapter' + (cOpen ? ' open' : '') + '" data-ch="' + ch.id + '">' +
        '<div class="chapter-head" data-chtoggle="' + ch.id + '">' +
        '<span class="caret">▶</span>' +
        '<span class="chapter-name">' + esc(ch.name) + '</span>' +
        '<div class="bar thin"><div class="fill" style="width:' + (cst.total ? cst.done / cst.total * 100 : 0) + '%;background:var(--c-' + subj.id + ')"></div></div>' +
        '<span class="nums">' + cst.done + '/' + cst.total + '</span>' +
        '<button class="btn small ghost" data-chall="' + ch.id + '">' + (allDone ? '取消全选' : '本章全选') + '</button>' +
        '</div><div class="topics">' + topicsHtml + '</div></div>';
    }).join('');

    return '<div class="subject-card' + (open ? ' open' : '') + '" data-subj="' + subj.id + '">' +
      '<div class="subject-head" data-stoggle="' + subj.id + '">' +
      '<span class="caret">▶</span>' +
      '<span class="subj-dot" style="background:var(--c-' + subj.id + ')"></span>' +
      '<span class="subject-name">' + esc(subj.name) + '</span>' +
      '<span class="subj-score">' + subj.score + '分</span>' +
      '<div class="bar"><div class="fill" style="width:' + spct + '%;background:var(--c-' + subj.id + ')"></div></div>' +
      '<span class="nums">' + sst.done + '/' + sst.total + ' · ' + spct + '%</span>' +
      '</div><div class="chapters">' + chaptersHtml + '</div></div>';
  }).join('');
}

async function toggleTopic(tid, done) {
  const b = bucket();
  if (done) b[tid] = Math.floor(Date.now() / 1000); else delete b[tid];
  renderProgress(); renderHeader();
  try { await api('/api/progress', 'POST', { round: +curRound(), topicId: tid, done }); }
  catch (e) { toast('保存失败：' + e.message); }
}

async function toggleWeak(tid) {
  const on = !S.weak[tid];
  if (on) S.weak[tid] = 1; else delete S.weak[tid];
  renderProgress();
  try { await api('/api/weak', 'POST', { topicId: tid, weak: on }); }
  catch (e) { toast('保存失败：' + e.message); }
}

async function chapterCheckAll(chid) {
  const entry = CH_INDEX[chid];
  if (!entry) return;
  const b = bucket();
  const st = chapterStats(entry.ch, b);
  const done = st.done !== st.total;   // 未全完成 -> 全选; 已全完成 -> 取消
  const ids = entry.ch.topics.map(t => t.id);
  const now = Math.floor(Date.now() / 1000);
  ids.forEach(id => { if (done) b[id] = now; else delete b[id]; });
  renderProgress(); renderHeader();
  try { await api('/api/progress/batch', 'POST', { round: +curRound(), topicIds: ids, done }); }
  catch (e) { toast('保存失败：' + e.message); }
}

function bindProgress() {
  $('#subjects').addEventListener('click', ev => {
    const el = ev.target;
    const chall = el.closest('[data-chall]');
    if (chall) { ev.stopPropagation(); chapterCheckAll(chall.dataset.chall); return; }
    const weakBtn = el.closest('[data-weak]');
    if (weakBtn) { toggleWeak(weakBtn.dataset.weak); return; }
    if (el.matches('input[type="checkbox"][data-tid]')) return; // change 事件处理
    const tname = el.closest('.t-name');
    if (tname) {
      const tid = tname.dataset.tid;
      toggleTopic(tid, !bucket()[tid]);
      return;
    }
    const chHead = el.closest('[data-chtoggle]');
    if (chHead) {
      const id = chHead.dataset.chtoggle;
      if (ui.openCh.has(id)) ui.openCh.delete(id); else ui.openCh.add(id);
      renderProgress(); return;
    }
    const sHead = el.closest('[data-stoggle]');
    if (sHead) {
      const id = sHead.dataset.stoggle;
      if (ui.openSubj.has(id)) ui.openSubj.delete(id); else ui.openSubj.add(id);
      renderProgress(); return;
    }
  });
  $('#subjects').addEventListener('change', ev => {
    if (ev.target.matches('input[type="checkbox"][data-tid]')) {
      toggleTopic(ev.target.dataset.tid, ev.target.checked);
    }
  });
  let searchTimer = null;
  $('#topic-search').addEventListener('input', ev => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      ui.search = ev.target.value.trim().toLowerCase();
      renderProgress();
    }, 200);
  });
  $('#topic-filter').addEventListener('click', ev => {
    const b = ev.target.closest('button'); if (!b) return;
    ui.filter = b.dataset.f;
    $$('#topic-filter button').forEach(x => x.classList.toggle('on', x === b));
    renderProgress();
  });
  $('#btn-expand').addEventListener('click', () => {
    SUBJ_ORDER.forEach(s => ui.openSubj.add(s));
    Object.keys(CH_INDEX).forEach(c => ui.openCh.add(c));
    renderProgress();
  });
  $('#btn-collapse').addEventListener('click', () => {
    ui.openCh.clear();
    renderProgress();
  });
}

/* ---------------- 刷题 ---------------- */
const practice = { session: null, criteria: null };

/* subj 取 'all' 时只在当前考试范围内（避免在数一页面刷到 408 的题）；
   取 'any' 时才跨全部考试。 */
function subjInScope(qSubj, sel) {
  if (sel === 'any') return true;
  if (sel === 'all') return examOfSubj(qSubj) === curExam();
  return qSubj === sel;
}

function questionPool(c) {
  return S.questions.filter(q => {
    if (!subjInScope(q.subj, c.subj)) return false;
    if (c.ch !== 'all' && q.ch !== c.ch) return false;
    if (c.type !== 'all' && q.type !== c.type) return false;
    const r = rec(q.id);
    if (c.scope === 'undone' && r.attempts > 0) return false;
    if (c.scope === 'wrong' && !r.wrong) return false;
    if (c.scope === 'fav' && !r.fav) return false;
    if (c.scope === 'core' && !q.core) return false;
    if (c.scope === 'notmastered' && (r.mastery || 0) === 3) return false;
    return true;
  });
}

function chapterOptions(subjId, withAll) {
  let opts = withAll ? '<option value="all">全部章节</option>' : '';
  const list = (subjId === 'all' || subjId === 'any')
    ? [] : (SYLLABUS.find(s => s.id === subjId) || { chapters: [] }).chapters;
  list.forEach(ch => { opts += '<option value="' + ch.id + '">' + esc(ch.name) + '</option>'; });
  return opts;
}

function renderPracticeSetup() {
  const box = $('#practice-setup');
  const c = practice.criteria || { subj: 'all', ch: 'all', type: 'all', scope: 'all', order: 'rand', count: '10' };
  practice.criteria = c;
  box.innerHTML =
    '<h3 class="card-title">✏️ 开始刷题</h3>' +
    '<div class="p-setup-grid">' +
    '<div class="p-field"><label>科目</label><select id="p-subj" class="input">' +
    '<option value="all">' + esc(EXAM_META[curExam()].name) + ' · 全部科目</option>' +
    '<option value="any">🌐 全部考试</option>' + subjOptionsGrouped() +
    '</select></div>' +
    '<div class="p-field"><label>章节</label><select id="p-ch" class="input">' + chapterOptions(c.subj, true) + '</select></div>' +
    '<div class="p-field"><label>题型</label><select id="p-type" class="input">' +
    '<option value="all">全部题型</option>' + typeOptions('') + '</select></div>' +
    '<div class="p-field"><label>范围</label><select id="p-scope" class="input">' +
    '<option value="all">全部题目</option><option value="undone">只刷没做过的</option>' +
    '<option value="wrong">只刷错题本</option><option value="notmastered">只刷未掌握的</option>' +
    '<option value="fav">只刷收藏</option><option value="core">⭐ 只刷核心题</option></select></div>' +
    '<div class="p-field"><label>出题顺序</label><select id="p-order" class="input">' +
    '<option value="rand">随机</option><option value="seq">按题库顺序</option></select></div>' +
    '<div class="p-field"><label>数量</label><select id="p-count" class="input">' +
    '<option value="10">10 题</option><option value="20">20 题</option><option value="50">50 题</option><option value="0">全部</option></select></div>' +
    '</div>' +
    '<div class="row"><button class="btn primary" id="p-start">开始刷题</button>' +
    '<span class="hint" id="p-pool-count"></span></div>';

  ['p-subj', 'p-ch', 'p-type', 'p-scope', 'p-order', 'p-count'].forEach(id => {
    const el = $('#' + id);
    const key = { 'p-subj': 'subj', 'p-ch': 'ch', 'p-type': 'type', 'p-scope': 'scope', 'p-order': 'order', 'p-count': 'count' }[id];
    el.value = c[key];
    if (el.value !== c[key]) { c[key] = el.value; }
    el.addEventListener('change', () => {
      c[key] = el.value;
      if (id === 'p-subj') { c.ch = 'all'; $('#p-ch').innerHTML = chapterOptions(c.subj, true); $('#p-ch').value = 'all'; }
      updatePoolCount();
    });
  });
  $('#p-start').addEventListener('click', startSession);
  updatePoolCount();
}

function updatePoolCount() {
  const n = questionPool(practice.criteria).length;
  $('#p-pool-count').textContent = '符合条件的题目：' + n + ' 道';
  $('#p-start').disabled = n === 0;
}

function shuffle(arr) {
  for (let i = arr.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    const t = arr[i]; arr[i] = arr[j]; arr[j] = t;
  }
  return arr;
}

function startSession(listOverride) {
  const c = practice.criteria;
  let list = Array.isArray(listOverride) ? listOverride.slice() : questionPool(c);
  if (!Array.isArray(listOverride)) {
    if (c.order === 'rand') shuffle(list);
    const n = parseInt(c.count, 10);
    if (n > 0) list = list.slice(0, n);
  }
  if (!list.length) { toast('没有符合条件的题目'); return; }
  practice.session = { list, idx: 0, results: [] };
  $('#practice-setup').classList.add('hidden');
  $('#practice-session').classList.remove('hidden');
  renderQuestion();
}

function qMetaChips(q) {
  return '<span class="chip subj">' + esc(subjName(q.subj)) + ' · ' + esc(chName(q.ch)) + '</span>' +
    '<span class="chip">' + (TYPE_NAME[q.type] || q.type) + '</span>' +
    '<span class="chip">' + esc(q.src || '') + '</span>' +
    (q.diff ? '<span class="chip">难度 ' + '★★★'.slice(0, q.diff) + '</span>' : '');
}

function renderQuestion() {
  const ss = practice.session;
  const q = ss.list[ss.idx];
  const r = rec(q.id);
  const box = $('#practice-session');
  let optsHtml = '';
  if (q.type === 'single') {
    optsHtml = '<div class="opts">' + q.opts.map((o, i) => {
      const L = 'ABCD'[i];
      return '<button class="opt" data-pick="' + L + '"><span class="letter">' + L + '.</span><span>' + qInline(o) + '</span></button>';
    }).join('') + '</div>';
    if (!q.ans) {
      optsHtml += '<p class="hint">⚠ 本题未录入标准答案（可在题库中编辑补充）。作答后请自行判断对错。</p>';
    }
  } else {
    optsHtml = '<div class="row"><button class="btn primary" id="q-reveal">' +
      (q.type === 'fill' ? '查看答案' : '查看参考解答') + '</button>' +
      '<span class="hint">建议先在草稿纸上完整作答，再对照' + (q.type === 'fill' ? '答案' : '解答') + '自评</span></div>';
  }
  box.innerHTML =
    '<div class="q-card">' +
    '<div class="q-top"><span class="q-pos">第 ' + (ss.idx + 1) + ' / ' + ss.list.length + ' 题</span>' + qMetaChips(q) +
    '<span class="spacer"></span>' +
    '<button class="fav-btn' + (r.fav ? ' on' : '') + '" id="q-fav">' + (r.fav ? '★ 已收藏' : '☆ 收藏') + '</button></div>' +
    '<div class="q-stem' + (isRich(q.stem) ? ' is-rich' : '') + '">' + qBody(q.stem) + '</div>' +
    (q.img ? '<img class="q-img" src="/images/' + esc(q.img) + '" alt="题目附图">' : '') +
    optsHtml +
    '<div id="q-after"></div>' +
    '<div id="q-note-row"></div>' +
    '<div class="q-actions">' +
    '<button class="btn ghost" id="q-quit">结束本组</button>' +
    '<button class="btn ghost" id="q-note">📝 笔记</button>' +
    '<span class="spacer"></span>' +
    '<span class="self-group hidden" id="q-self">' +
    '<span class="hint">自评掌握度：</span>' +
    '<button class="btn m-bad" data-m="1">完全不会</button>' +
    '<button class="btn m-mid" data-m="2">不熟练</button>' +
    '<button class="btn m-good" data-m="3">已掌握</button>' +
    '</span>' +
    '<button class="btn primary hidden" id="q-next">下一题 →</button>' +
    '</div></div>';
  renderNoteRow();

  $('#q-note').addEventListener('click', () => openNote(q));
  $('#q-fav').addEventListener('click', async () => {
    const nr = rec(q.id); const on = !nr.fav;
    S.records[q.id] = Object.assign({}, nr, { fav: on });
    $('#q-fav').classList.toggle('on', on);
    $('#q-fav').textContent = on ? '★ 已收藏' : '☆ 收藏';
    try { await api('/api/fav', 'POST', { qid: q.id, fav: on }); } catch (e) { toast(e.message); }
  });
  $('#q-quit').addEventListener('click', endSession);
  $('#q-next').addEventListener('click', nextQuestion);

  if (q.type === 'single') {
    $$('#practice-session .opt').forEach(btn => btn.addEventListener('click', () => answerSingle(q, btn)));
  } else {
    $('#q-reveal').addEventListener('click', () => {
      $('#q-after').innerHTML = explBox(q, null);
      $('#q-reveal').disabled = true;
      showSelfAssess(q, '');
    });
  }
}

/* 三档自评（借鉴在线题库：数学主观题按掌握程度记比单纯对错更准） */
function showSelfAssess(q, pick) {
  const g = $('#q-self');
  g.classList.remove('hidden');
  $$('#q-self button').forEach(b => {
    b.onclick = () => selfJudge(q, +b.dataset.m, pick);
  });
}

function renderNoteRow() {
  const row = $('#q-note-row');
  if (!row) return;
  const ss = practice.session;
  if (!ss) { row.innerHTML = ''; return; }
  const r = rec(ss.list[ss.idx].id);
  row.innerHTML = r.note ? '<div class="q-note">📝 ' + esc(r.note) + '</div>' : '';
}

function explBox(q, verdictHtml) {
  let inner = verdictHtml || '';
  const rich = isRich(q.expl) || isRich(q.ansText);
  const cls = 'expl-box' + (rich ? ' is-rich' : '');
  const sec = (title, body, fallback) =>
    '<b>' + title + '</b>' + (rich ? '' : '\n') + qBody(body || fallback);
  // 答案附图（图片题的解答扫描/截图）
  const ansImg = q.ansImg
    ? '<img class="ans-img" src="/images/' + esc(q.ansImg) + '" alt="参考解答">' : '';
  if (q.type === 'single' && q.ans) {
    inner += '<div class="' + cls + '">' + sec('正确答案：' + q.ans, q.expl, '（无解析）') + ansImg + '</div>';
  } else if (q.type === 'single') {
    inner += '<div class="' + cls + '">' + qBody(q.expl || (ansImg ? '' : '（未录入答案与解析）')) + ansImg + '</div>';
  } else {
    const label = q.type === 'fill' ? '【参考答案】' : '【参考解答】';
    const miss = ansImg ? '' : (q.type === 'fill' ? '（未录入答案，可在题库中编辑补充）' : '（未录入参考解答，可在题库中编辑补充）');
    inner += '<div class="' + cls + '">' +
      (q.ansText || miss ? sec(label, q.ansText, miss) : '<b>' + label + '</b>') + ansImg +
      (q.expl ? (rich ? '' : '\n\n') + sec('【点评】', q.expl, '') : '') + '</div>';
  }
  return inner;
}

async function recordAnswer(q, correct, answer, mastery) {
  const m = mastery || (correct ? 3 : 1);
  const r = rec(q.id);
  const nr = Object.assign({}, r);
  nr.attempts++;
  if (correct) nr.correct++;
  nr.mastery = m;
  nr.wrong = m < 3;                       // 未掌握的留在错题本
  S.records[q.id] = nr;
  if (practice.session) practice.session.results.push({ qid: q.id, correct, mastery: m });
  try { await api('/api/record', 'POST', { qid: q.id, correct, answer: answer || '', mastery: m }); }
  catch (e) { toast('记录保存失败：' + e.message); }
}

function answerSingle(q, btn) {
  const pick = btn.dataset.pick;
  $$('#practice-session .opt').forEach(b => { b.disabled = true; b.classList.add('dim'); });
  let correct;
  if (q.ans) {
    correct = pick === q.ans;
    $$('#practice-session .opt').forEach(b => {
      if (b.dataset.pick === q.ans) { b.classList.remove('dim'); b.classList.add('correct'); }
      if (b === btn && !correct) { b.classList.remove('dim'); b.classList.add('wrong'); }
    });
    const v = correct
      ? '<div class="verdict ok">✓ 回答正确</div>'
      : '<div class="verdict no">✗ 回答错误（你选了 ' + pick + '）· 已加入错题本</div>';
    $('#q-after').innerHTML = v + explBox(q, null);
    recordAnswer(q, correct, pick);
    $('#q-next').classList.remove('hidden');
  } else {
    btn.classList.remove('dim');
    $('#q-after').innerHTML = explBox(q, null);
    showSelfAssess(q, pick);
  }
}

function selfJudge(q, mastery, pick) {
  $('#q-self').classList.add('hidden');
  const correct = mastery === 3;
  const v = correct
    ? '<div class="verdict ok">✓ 已记为「已掌握」</div>'
    : '<div class="verdict no">' + (mastery === 1 ? '✗ 已记为「完全不会」' : '△ 已记为「不熟练」') + ' · 留在错题本</div>';
  $('#q-after').insertAdjacentHTML('afterbegin', v);
  recordAnswer(q, correct, pick || '', mastery);
  $('#q-next').classList.remove('hidden');
}

function nextQuestion() {
  const ss = practice.session;
  if (ss.idx + 1 < ss.list.length) { ss.idx++; renderQuestion(); }
  else endSession();
}

function endSession() {
  const ss = practice.session;
  if (!ss) return;
  const n = ss.results.length;
  const ok = ss.results.filter(r => r.correct).length;
  const wrongIds = ss.results.filter(r => !r.correct).map(r => r.qid);
  const pct = n ? Math.round(ok / n * 100) : 0;
  $('#practice-session').innerHTML =
    '<div class="q-card p-summary">' +
    '<div class="big">' + ok + ' / ' + n + '</div>' +
    '<p>本组正确率 ' + pct + '%' + (wrongIds.length ? '，' + wrongIds.length + ' 道错题已加入错题本' : '，全对，漂亮！') + '</p>' +
    '<div class="row" style="justify-content:center">' +
    '<button class="btn primary" id="ps-again">再来一组</button>' +
    (wrongIds.length ? '<button class="btn" id="ps-redo">重刷本组错题</button>' : '') +
    '</div></div>';
  $('#ps-again').addEventListener('click', () => { practice.session = null; showPracticeSetup(); });
  const redo = $('#ps-redo');
  if (redo) redo.addEventListener('click', () => {
    const list = wrongIds.map(id => S.questions.find(q => q.id === id)).filter(Boolean);
    startSession(list);
  });
  practice.session = null;
}

function showPracticeSetup() {
  $('#practice-session').classList.add('hidden');
  $('#practice-setup').classList.remove('hidden');
  renderPracticeSetup();
}

/* ---------------- 题库 ---------------- */
const BANK_PAGE = 150;        // 题库一次渲染的条数（题库可达数千条, 全渲染会卡住页面）
const bankUI = { subj: 'all', type: 'all', src: 'all', status: 'all', search: '', core: false, limit: BANK_PAGE };

function renderBankToolbar() {
  const tb = $('#bank-toolbar');
  tb.innerHTML =
    '<select id="bk-subj" class="input">' +
    '<option value="all">' + esc(EXAM_META[curExam()].name) + ' · 全部科目</option>' +
    '<option value="any">🌐 全部考试</option>' +
    subjOptionsGrouped() + '</select>' +
    '<select id="bk-type" class="input"><option value="all">全部题型</option><option value="single">单选</option><option value="fill">填空</option><option value="comp">综合/解答</option></select>' +
    '<select id="bk-src" class="input"><option value="all">全部来源</option><option value="builtin">内置</option><option value="user">我导入的</option></select>' +
    '<select id="bk-status" class="input"><option value="all">全部状态</option>' +
    '<option value="wrong">错题本</option><option value="fav">收藏</option><option value="undone">没做过</option>' +
    '<option value="m1">掌握度：完全不会</option><option value="m2">掌握度：不熟练</option><option value="m3">掌握度：已掌握</option>' +
    '</select>' +
    '<label class="chk-inline"><input type="checkbox" id="bk-core"' + (bankUI.core ? ' checked' : '') + '> ⭐ 只看核心题</label>' +
    '<input type="search" id="bk-search" class="input" placeholder="搜索题干 / 标签 / 来源 / 笔记" style="width:220px">' +
    '<span class="hint" id="bk-count"></span>' +
    '<span class="spacer"></span>' +
    '<button class="btn primary" id="bk-add">➕ 手动添加</button>';
  $('#bk-subj').value = bankUI.subj; $('#bk-type').value = bankUI.type;
  $('#bk-src').value = bankUI.src; $('#bk-status').value = bankUI.status;
  $('#bk-search').value = bankUI.search;
  [['bk-subj', 'subj'], ['bk-type', 'type'], ['bk-src', 'src'], ['bk-status', 'status']].forEach(([id, key]) => {
    $('#' + id).addEventListener('change', ev => {
      bankUI[key] = ev.target.value; bankUI.limit = BANK_PAGE; renderBankList();
    });
  });
  $('#bk-core').addEventListener('change', ev => {
    bankUI.core = ev.target.checked; bankUI.limit = BANK_PAGE; renderBankList();
  });
  let t = null;
  $('#bk-search').addEventListener('input', ev => {
    clearTimeout(t);
    t = setTimeout(() => {
      bankUI.search = ev.target.value.trim().toLowerCase();
      bankUI.limit = BANK_PAGE;
      renderBankList();
    }, 200);
  });
  $('#bk-add').addEventListener('click', () => openEditor(null));
}

function bankFiltered() {
  return S.questions.filter(q => {
    if (!subjInScope(q.subj, bankUI.subj)) return false;
    if (bankUI.type !== 'all' && q.type !== bankUI.type) return false;
    if (bankUI.src === 'builtin' && !q.builtin) return false;
    if (bankUI.src === 'user' && q.builtin) return false;
    const r = rec(q.id);
    if (bankUI.status === 'wrong' && !r.wrong) return false;
    if (bankUI.status === 'fav' && !r.fav) return false;
    if (bankUI.status === 'undone' && r.attempts > 0) return false;
    if (/^m[123]$/.test(bankUI.status) && (r.mastery || 0) !== +bankUI.status.slice(1)) return false;
    if (bankUI.core && !q.core) return false;
    if (bankUI.search) {
      const hay = (qPlain(q.stem) + ' ' + (q.tags || '') + ' ' + (q.src || '') + ' ' + (r.note || '')).toLowerCase();
      if (hay.indexOf(bankUI.search) < 0) return false;
    }
    return true;
  });
}

const MASTERY = { 1: { t: '完全不会', c: 'm-bad' }, 2: { t: '不熟练', c: 'm-mid' }, 3: { t: '已掌握', c: 'm-good' } };
function masteryChip(r) {
  const m = MASTERY[r.mastery || 0];
  return m ? '<span class="m-chip ' + m.c + '">' + m.t + '</span>' : '';
}

function renderBankList() {
  const all = bankFiltered();
  const shown = Math.min(bankUI.limit, all.length);
  const list = all.slice(0, shown);
  $('#bk-count').textContent = '共 ' + all.length + ' 道' +
    (shown < all.length ? '（显示前 ' + shown + '）' : '');
  $('#bank-list').innerHTML = list.map(q => {
    const r = rec(q.id);
    // 图片题：题干只是占位文字，必须把题面图显示出来，否则题库页看不到题目内容。
    // 用 loading="lazy" 避免上千张图一次性加载。
    const imgHtml = q.img
      ? '<img class="bank-img" src="/images/' + esc(q.img) + '" alt="题面" loading="lazy">' : '';
    const stemHtml = q.img && /^【图片题】/.test(q.stem || '')
      ? '<div class="bank-srcline">' + esc(q.stem.replace(/^【图片题】/, '')) + '</div>'
      : '<div class="bank-stem' + (isRich(q.stem) ? ' is-rich' : '') + '" data-expand>' + qBody(q.stem) + '</div>';
    return '<div class="bank-item" data-qid="' + q.id + '">' +
      stemHtml + imgHtml +
      '<div class="bank-meta">' + qMetaChips(q) +
      (q.core ? '<span class="tag-core">⭐ 核心</span>' : '') +
      (q.tags ? '<span class="chip tag-kp" title="' + esc(q.tags) + '">' + esc(q.tags.length > 24 ? q.tags.slice(0, 24) + '…' : q.tags) + '</span>' : '') +
      masteryChip(r) +
      (r.wrong ? '<span class="tag-wrong">错题</span>' : '') +
      (r.fav ? '<span class="tag-fav">★ 收藏</span>' : '') +
      '<span class="stat">做过 ' + r.attempts + ' 次' + (r.attempts ? ' · 对 ' + r.correct : '') + '</span>' +
      '<span class="spacer"></span>' +
      '<button class="btn small" data-act="note">' + (r.note ? '📝 笔记' : '📝 记笔记') + '</button>' +
      '<button class="btn small" data-act="fav">' + (r.fav ? '取消收藏' : '收藏') + '</button>' +
      '<button class="btn small" data-act="edit">编辑</button>' +
      '<button class="btn small danger" data-act="del">删除</button>' +
      '</div>' +
      (r.note ? '<div class="q-note">📝 ' + esc(r.note) + '</div>' : '') +
      '</div>';
  }).join('') || '<p class="hint" style="padding:20px">没有符合条件的题目。可以去「导入」页添加真题，或点右上角手动添加。</p>';
  if (shown < all.length) {
    $('#bank-list').insertAdjacentHTML('beforeend',
      '<div class="row bank-more"><button class="btn" id="bk-more">再显示 ' +
      Math.min(BANK_PAGE, all.length - shown) + ' 道（还剩 ' + (all.length - shown) + '）</button>' +
      '<span class="hint">题多时可用上方筛选或搜索更快定位</span></div>');
    $('#bk-more').addEventListener('click', () => {
      bankUI.limit += BANK_PAGE;
      renderBankList();
    });
  }
}

/* 题目笔记（借鉴在线题库：每题可写自己的思路/易错点） */
function openNote(q) {
  const r = rec(q.id);
  const box = $('#modal-box');
  box.innerHTML =
    '<h3>📝 题目笔记</h3>' +
    '<div class="note-stem">' + qBody(q.stem) + '</div>' +
    '<textarea id="nt-text" class="textarea" rows="7" placeholder="记下这道题的思路、易错点、公式……"></textarea>' +
    '<div class="modal-actions"><button class="btn" id="nt-cancel">取消</button>' +
    '<button class="btn primary" id="nt-save">保存</button></div>';
  $('#modal-wrap').classList.remove('hidden');
  $('#nt-text').value = r.note || '';
  $('#nt-text').focus();
  $('#nt-cancel').addEventListener('click', closeModal);
  $('#nt-save').addEventListener('click', async () => {
    const btn = $('#nt-save');
    if (btn.disabled) return;
    btn.disabled = true;
    const note = $('#nt-text').value;
    try {
      await api('/api/note', 'POST', { qid: q.id, note });
      S.records[q.id] = Object.assign({}, rec(q.id), { note });
      closeModal();
      if (ui.view === 'bank') renderBankList();
      if (practice.session) renderNoteRow();
      toast(note.trim() ? '笔记已保存' : '笔记已清空');
    } catch (e) { btn.disabled = false; toast('保存失败：' + e.message); }
  });
}

function bindBank() {
  $('#bank-list').addEventListener('click', async ev => {
    const item = ev.target.closest('.bank-item'); if (!item) return;
    const qid = item.dataset.qid;
    const q = S.questions.find(x => x.id === qid); if (!q) return;
    const act = ev.target.closest('[data-act]');
    if (ev.target.classList.contains('bank-img')) { ev.target.classList.toggle('open'); return; }
    if (ev.target.closest('[data-expand]')) { ev.target.closest('[data-expand]').classList.toggle('open'); return; }
    if (!act) return;
    if (act.dataset.act === 'fav') {
      const r = rec(qid); const on = !r.fav;
      S.records[qid] = Object.assign({}, r, { fav: on });
      renderBankList();
      try { await api('/api/fav', 'POST', { qid, fav: on }); } catch (e) { toast(e.message); }
    } else if (act.dataset.act === 'note') {
      openNote(q);
    } else if (act.dataset.act === 'edit') {
      openEditor(q);
    } else if (act.dataset.act === 'del') {
      if (!confirm('确定删除这道题吗？（做题记录一并删除）')) return;
      try {
        await api('/api/questions/' + qid, 'DELETE');
        S.questions = S.questions.filter(x => x.id !== qid);
        delete S.records[qid];
        syncSessionWithBank();
        renderBankList(); toast('已删除');
      } catch (e) { toast('删除失败：' + e.message); }
    }
  });
}

/* ---- 题目编辑弹窗 ---- */
function editorChOptions(subj, cur) {
  return chapterOptions(subj, false).replace('value="' + cur + '"', 'value="' + cur + '" selected');
}

function openEditor(q) {
  const isNew = !q;
  const ds = defaultSubj();
  q = q || { type: 'single', subj: ds, ch: ds + '1', stem: '', opts: ['', '', '', ''], ans: '', ansText: '', expl: '', diff: 2, src: '手动添加' };
  const wrap = $('#modal-wrap'), box = $('#modal-box');
  box.innerHTML =
    '<h3>' + (isNew ? '添加题目' : '编辑题目') + '</h3>' +
    '<div class="form-grid">' +
    '<label>题型</label><select id="ed-type" class="input">' + typeOptions(q.type) + '</select>' +
    '<label>科目</label><select id="ed-subj" class="input">' + subjOptionsGrouped(q.subj) + '</select>' +
    '<label>章节</label><select id="ed-ch" class="input">' + chapterOptions(q.subj, false) + '</select>' +
    '<label>题干</label><textarea id="ed-stem" class="textarea" rows="4"></textarea>' +
    '<label class="ed-single">选项A</label><input id="ed-a" class="input ed-single">' +
    '<label class="ed-single">选项B</label><input id="ed-b" class="input ed-single">' +
    '<label class="ed-single">选项C</label><input id="ed-c" class="input ed-single">' +
    '<label class="ed-single">选项D</label><input id="ed-d" class="input ed-single">' +
    '<label class="ed-single">答案</label><select id="ed-ans" class="input ed-single"><option value="">（未定）</option><option>A</option><option>B</option><option>C</option><option>D</option></select>' +
    '<label class="ed-comp">参考答案/解答</label><textarea id="ed-anstext" class="textarea ed-comp" rows="5"></textarea>' +
    '<label>解析</label><textarea id="ed-expl" class="textarea" rows="3"></textarea>' +
    '<label>附图</label><div class="full-cell"><input type="file" id="ed-img" accept="image/*" class="file-input">' +
    (q.img ? '<img class="rq-img-preview" src="/images/' + esc(q.img) + '">' : '') + '</div>' +
    '</div>' +
    '<div class="modal-actions"><button class="btn" id="ed-cancel">取消</button>' +
    '<button class="btn primary" id="ed-save">保存</button></div>';
  wrap.classList.remove('hidden');

  $('#ed-type').value = q.type; $('#ed-subj').value = q.subj;
  $('#ed-ch').value = q.ch || '';
  $('#ed-stem').value = q.stem;
  $('#ed-a').value = q.opts[0] || ''; $('#ed-b').value = q.opts[1] || '';
  $('#ed-c').value = q.opts[2] || ''; $('#ed-d').value = q.opts[3] || '';
  $('#ed-ans').value = q.ans || ''; $('#ed-anstext').value = q.ansText || '';
  $('#ed-expl').value = q.expl || '';

  function syncType() {
    const isSingle = $('#ed-type').value === 'single';
    $$('.ed-single').forEach(el => el.style.display = isSingle ? '' : 'none');
    $$('.ed-comp').forEach(el => el.style.display = isSingle ? 'none' : '');
  }
  syncType();
  $('#ed-type').addEventListener('change', syncType);
  $('#ed-subj').addEventListener('change', () => {
    $('#ed-ch').innerHTML = chapterOptions($('#ed-subj').value, false);
  });
  $('#ed-cancel').addEventListener('click', closeModal);
  $('#ed-save').addEventListener('click', async () => {
    const saveBtn = $('#ed-save');
    if (saveBtn.disabled) return;        // 防连点重复新建
    const nq = {
      type: $('#ed-type').value, subj: $('#ed-subj').value, ch: $('#ed-ch').value,
      stem: $('#ed-stem').value.trim(),
      opts: [$('#ed-a').value, $('#ed-b').value, $('#ed-c').value, $('#ed-d').value],
      ans: $('#ed-ans').value, ansText: $('#ed-anstext').value,
      expl: $('#ed-expl').value, diff: q.diff || 2,
      src: q.src || '手动添加',
      tags: q.tags || '', core: !!q.core,
    };
    if (!nq.stem) { toast('题干不能为空'); return; }
    saveBtn.disabled = true;
    try {
      let qid = q.id;
      if (isNew) {
        const res = await api('/api/questions', 'POST', { question: nq });
        qid = res.added[0];
      } else {
        await api('/api/questions/' + qid, 'PUT', nq);
      }
      const imgFile = $('#ed-img').files[0];
      if (imgFile && qid) {
        const dataUrl = await compressImage(imgFile);
        await api('/api/questions/' + qid + '/image', 'POST', { dataUrl });
      }
      await reloadState();
      syncSessionWithBank();
      closeModal(); renderBankList(); toast(isNew ? '已添加' : '已保存');
    } catch (e) {
      saveBtn.disabled = false;        // 失败允许重试
      toast('保存失败：' + e.message);
    }
  });
}

/* 题库增删改后，把正在进行的刷题会话重新指向最新题目对象，
   避免会话继续用已删除/旧版本的题判分。 */
function syncSessionWithBank() {
  const ss = practice.session;
  if (!ss) return;
  const curId = ss.list[ss.idx] ? ss.list[ss.idx].id : null;
  const list = ss.list.map(o => S.questions.find(x => x.id === o.id)).filter(Boolean);
  if (!list.length) {
    practice.session = null;
    if (ui.view === 'practice') showPracticeSetup();
    return;
  }
  let idx = list.findIndex(x => x.id === curId);
  if (idx < 0) idx = Math.min(ss.idx, list.length - 1);   // 当前题被删则顺延
  ss.list = list;
  ss.idx = idx;
  if (ui.view === 'practice') renderQuestion();
}

function closeModal() { $('#modal-wrap').classList.add('hidden'); $('#modal-box').innerHTML = ''; }

function compressImage(fileOrBlob, maxW) {
  maxW = maxW || 1000;
  return new Promise((resolve, reject) => {
    const fr = new FileReader();
    fr.onload = () => {
      const img = new Image();
      img.onload = () => {
        const scale = Math.min(1, maxW / img.width);
        const cv = document.createElement('canvas');
        cv.width = Math.round(img.width * scale);
        cv.height = Math.round(img.height * scale);
        cv.getContext('2d').drawImage(img, 0, 0, cv.width, cv.height);
        resolve(cv.toDataURL('image/jpeg', 0.82));
      };
      img.onerror = reject;
      img.src = fr.result;
    };
    fr.onerror = reject;
    fr.readAsDataURL(fileOrBlob);
  });
}

/* ---------------- 导入：PDF / 文本 → 切题 → 校对 → 入库 ---------------- */
const imp = { doc: null, segments: [], parsed: [] };

function normLetter(ch) {
  const map = { 'Ａ': 'A', 'Ｂ': 'B', 'Ｃ': 'C', 'Ｄ': 'D' };
  return map[ch] || ch;
}
function normLetters(s) { return s.split('').map(normLetter).join(''); }

/* 从文本中提取答案表: 返回 {题号: 'A'} */
function extractAnswerKey(text) {
  const ansMap = {};
  const runRe = /(\d{1,3})\s*[-—–~～]\s*(\d{1,3})\s*[:：.、．\s]?\s*([A-DＡ-Ｄ]{2,})/g;
  let m;
  while ((m = runRe.exec(text))) {
    const a = parseInt(m[1], 10), b = parseInt(m[2], 10);
    const letters = normLetters(m[3]);
    if (b >= a && b - a + 1 === letters.length) {
      for (let i = 0; i < letters.length; i++) ansMap[a + i] = letters[i];
    }
  }
  // 「参考答案」之后的逐题式: 1.A 2.B / 1：(A)
  const headRe = /(参考答案|答案速查|试题答案|答案部分|答案[:：])/g;
  let headIdx = -1, hm;
  while ((hm = headRe.exec(text))) headIdx = hm.index;
  let cutIdx = -1;
  if (headIdx >= 0 && headIdx > text.length * 0.3) {
    cutIdx = headIdx;
    const tail = text.slice(headIdx);
    const pairRe = /(\d{1,3})\s*[.、．:：]?\s*[（(]?\s*([A-DＡ-Ｄ])\s*[)）]?(?![A-DＡ-Ｄa-z一-龥])/g;
    while ((m = pairRe.exec(tail))) {
      const n = parseInt(m[1], 10);
      if (!(n in ansMap)) ansMap[n] = normLetter(m[2]);
    }
  }
  return { ansMap, cutIdx };
}

/* 主切题函数: text -> [{num, stem, opts, ans, type, page}] */
function parseQuestions(text, pageAt) {
  text = String(text || '').replace(/\r\n?/g, '\n');
  const { ansMap, cutIdx } = extractAnswerKey(text);
  const qtext = cutIdx > 0 ? text.slice(0, cutIdx) : text;

  const starts = [];
  const startRe = /(?:^|\n)[ \t　]{0,6}(\d{1,3})\s*[.、．]\s*/g;
  let m;
  while ((m = startRe.exec(qtext))) {
    const num = parseInt(m[1], 10);
    if (num < 1 || num > 300) continue;
    starts.push({ num, at: m.index, bodyAt: m.index + m[0].length });
  }
  const items = [];
  for (let i = 0; i < starts.length; i++) {
    const st = starts[i];
    const end = i + 1 < starts.length ? starts[i + 1].at : qtext.length;
    let body = qtext.slice(st.bodyAt, end).trim();
    if (!body || body.length < 4) continue;
    body = body.replace(/\n{3,}/g, '\n\n');

    // 选项识别: A. B. C. D. 依序出现
    const optRe = /(?:^|[\s　])([A-DＡ-Ｄ])\s*[.、．]\s*/g;
    const marks = [];
    let om;
    while ((om = optRe.exec(body))) {
      marks.push({ letter: normLetter(om[1]), at: om.index, bodyAt: om.index + om[0].length });
    }
    // 只保留从 A 开始按序递增的标记
    const seq = [];
    const want = ['A', 'B', 'C', 'D'];
    for (const mk of marks) {
      if (mk.letter === want[seq.length]) seq.push(mk);
      if (seq.length === 4) break;
    }
    let stem = body, opts = [], type = 'comp';
    if (seq.length >= 2) {
      type = 'single';
      stem = body.slice(0, seq[0].at).trim();
      for (let k = 0; k < seq.length; k++) {
        const from = seq[k].bodyAt;
        const to = k + 1 < seq.length ? seq[k + 1].at : body.length;
        opts.push(body.slice(from, to).trim().replace(/\n+/g, ' '));
      }
      while (opts.length < 4) opts.push('');
    }
    const dSubj = defaultSubj();
    items.push({
      num: st.num,
      stem, opts,
      ans: type === 'single' ? (ansMap[st.num] || '') : '',
      type,
      page: pageAt ? pageAt(st.at) : null,
      include: true,
      subj: dSubj, ch: dSubj + '1',
      attachPage: false,
    });
  }
  return items;
}

/* ---- PDF 上传与提取 ---- */
function bindImport() {
  // 批量科目/章节
  $('#bulk-subj').innerHTML = subjOptionsGrouped(defaultSubj());
  $('#bulk-ch').innerHTML = chapterOptions($('#bulk-subj').value, false);
  $('#bulk-subj').addEventListener('change', () => {
    $('#bulk-ch').innerHTML = chapterOptions($('#bulk-subj').value, false);
  });
  $('#btn-bulk-apply').addEventListener('click', () => {
    const subj = $('#bulk-subj').value, ch = $('#bulk-ch').value;
    imp.parsed.forEach(it => { it.subj = subj; it.ch = ch; });
    renderReview(); toast('已批量指定科目/章节');
  });

  bindPackImport();
  $('#pdf-file').addEventListener('change', uploadPdf);
  $('#btn-extract').addEventListener('click', extractPages);
  $('#btn-split').addEventListener('click', () => {
    const text = $('#import-text').value;
    if (!text.trim()) { toast('请先提取或粘贴题目文本'); return; }
    let pageAt = null;
    if (imp.segments.length) {
      const segs = imp.segments;
      pageAt = (offset) => {
        for (const sg of segs) { if (offset >= sg.start && offset < sg.end) return sg.page; }
        return null;
      };
    }
    imp.parsed = parseQuestions(text, pageAt);
    if (!imp.parsed.length) {
      toast('没有识别到题号，请检查文本中是否有「1.」「2.」样式的题号');
      return;
    }
    renderReview();
    $('#review-card').classList.remove('hidden');
    $('#review-card').scrollIntoView({ behavior: 'smooth' });
  });
  $('#btn-save-questions').addEventListener('click', saveParsed);
}

/* ---------------- 题库数据包导入（合作题库方提供的 JSON） ---------------- */
const pack = { file: null, busy: false };

function bindPackImport() {
  const sel = $('#pack-exam');
  sel.innerHTML = EXAM_ORDER.map(e =>
    '<option value="' + e + '">' + esc(EXAM_META[e].name) + '</option>').join('');
  sel.value = curExam();
  sel.addEventListener('change', () => { if (pack.file) analyzePack(pack.file); });
  $('#pack-file').addEventListener('change', ev => {
    const f = ev.target.files[0];
    ev.target.value = '';
    if (!f) return;
    analyzePack(f);
  });
}

async function analyzePack(f) {
  pack.file = f;
  const box = $('#pack-preview');
  box.classList.remove('hidden');
  box.innerHTML = '<p class="hint">正在分析《' + esc(f.name) + '》…</p>';
  try {
    const fd = new FormData();
    fd.append('file', f);
    fd.append('exam', $('#pack-exam').value);
    const r = await api('/api/pack/preview', 'POST', fd);
    renderPackPreview(f, r);
  } catch (e) {
    box.innerHTML = '<p class="verdict no">分析失败：' + esc(e.message) + '</p>';
  }
}

function renderPackPreview(file, r) {
  $('#pack-preview').classList.remove('hidden');
  const chRows = Object.keys(r.byChapter).sort().map(k =>
    '<span class="chip">' + esc(k === '未指定' ? '未指定章节' : chName(k)) + ' ' + r.byChapter[k] + '</span>').join('');
  const tRows = Object.keys(r.byType).map(k =>
    '<span class="chip">' + (TYPE_NAME[k] || k) + ' ' + r.byType[k] + '</span>').join('');
  const ys = Object.keys(r.years).sort();
  $('#pack-preview').innerHTML =
    '<div class="pack-sum">' +
    '<div class="pack-line"><b>' + esc(file.name) + '</b>' +
    '<span class="hint">共 ' + r.total + ' 题 · 导入到 ' + esc(EXAM_META[r.exam] ? EXAM_META[r.exam].name : r.exam) + '</span></div>' +
    '<div class="tiles pack-tiles">' +
    '<div class="tile"><div class="t-label">可导入</div><div class="t-value">' + r.importable + '</div></div>' +
    '<div class="tile"><div class="t-label">已存在（跳过）</div><div class="t-value">' + r.duplicate + '</div></div>' +
    '<div class="tile"><div class="t-label">本门不考（跳过）</div><div class="t-value">' + r.skipped + '</div></div>' +
    '</div>' +
    (r.attribution ? '<p class="hint">来源署名：<b>' + esc(r.attribution) + '</b></p>' : '') +
    '<div class="row"><label>题型</label>' + (tRows || '<span class="hint">—</span>') + '</div>' +
    '<div class="row"><label>章节分布</label>' + (chRows || '<span class="hint">—</span>') + '</div>' +
    (ys.length ? '<div class="row"><label>真题年份</label><span class="hint">' + ys.join('、') +
      '　共 ' + ys.reduce((a, y) => a + r.years[y], 0) + ' 题，将自动挂到真题页对应题号</span></div>' : '') +
    '<div class="row">' +
    '<button class="btn primary" id="pack-go"' + (r.importable ? '' : ' disabled') + '>✅ 导入 ' + r.importable + ' 道题</button>' +
    '<button class="btn ghost" id="pack-cancel">取消</button>' +
    '</div></div>';
  $('#pack-cancel').addEventListener('click', () => {
    pack.file = null;
    $('#pack-preview').classList.add('hidden');
    $('#pack-preview').innerHTML = '';
  });
  $('#pack-go').addEventListener('click', doPackImport);
}

async function doPackImport() {
  if (pack.busy || !pack.file) return;
  pack.busy = true;
  const btn = $('#pack-go');
  btn.disabled = true;
  btn.textContent = '正在导入…';
  try {
    const fd = new FormData();
    fd.append('file', pack.file);
    fd.append('exam', $('#pack-exam').value);
    const r = await api('/api/pack/import', 'POST', fd);
    await reloadState();
    $('#pack-preview').innerHTML =
      '<p class="verdict ok">✅ 导入完成：新增 ' + r.added + ' 道题' +
      (r.duplicate ? '，跳过已有 ' + r.duplicate + ' 道' : '') +
      (r.linked ? '，自动挂接真题 ' + r.linked + ' 题' : '') + '</p>' +
      '<p class="hint">去「✏️ 刷题」或「🗂 题库」页就能用了。</p>';
    pack.file = null;
    renderHeader();
    toast('题库已更新，新增 ' + r.added + ' 道题', 3500);
  } catch (e) {
    btn.disabled = false;
    btn.textContent = '✅ 重试导入';
    toast('导入失败：' + e.message, 4000);
  }
  pack.busy = false;
}

async function uploadPdf(ev) {
  const file = ev.target.files[0];
  if (!file) return;
  const fd = new FormData();
  fd.append('file', file);
  toast('正在上传并分析 PDF…');
  try {
    const res = await api('/api/import/upload', 'POST', fd);
    imp.doc = res;
    const textPages = res.pages.filter(p => p.chars >= 20).length;
    const scanPages = res.pageCount - textPages;
    let html = '📄 <b>' + esc(res.name) + '</b> · 共 ' + res.pageCount + ' 页：' +
      textPages + ' 页有文字层，' + scanPages + ' 页疑似扫描件';
    if (scanPages > 0) {
      if (ocrStatus && ocrStatus.available) {
        html += '<br>扫描页将使用本地 OCR（' + (ocrStatus.engine === 'rapid' ? 'RapidOCR' : 'Tesseract') + '）识别，速度较慢，请耐心等待。';
      } else {
        html += '<br>⚠ 未检测到 OCR 引擎，扫描页将无法识别。' + esc((ocrStatus && ocrStatus.hint) || '');
      }
    }
    $('#pdf-meta').innerHTML = html;
    $('#pg-from').value = 1; $('#pg-from').max = res.pageCount;
    $('#pg-to').value = res.pageCount; $('#pg-to').max = res.pageCount;
    $('#pdf-info').classList.remove('hidden');
    // 换了新文档: 清掉旧文档的页码归属与已切题, 并把框选卡片同步到新文档,
    // 否则会把新 PDF 的页面截图挂到旧 PDF 的题目上。
    imp.segments = [];
    imp.parsed = [];
    $('#import-text').value = '';
    $('#review-card').classList.add('hidden');
    crop.page = 1;
    if (!$('#crop-card').classList.contains('hidden')) showCropCard();
  } catch (e) {
    toast('上传失败：' + e.message, 4000);
  }
}

async function extractPages() {
  if (!imp.doc) return;
  const from = Math.max(1, parseInt($('#pg-from').value, 10) || 1);
  const to = Math.min(imp.doc.pageCount, parseInt($('#pg-to').value, 10) || imp.doc.pageCount);
  if (to < from) { toast('页码范围不对'); return; }
  const btn = $('#btn-extract');
  btn.disabled = true;
  $('#extract-progress').classList.remove('hidden');
  const segs = [];
  let acc = '';
  for (let p = from; p <= to; p++) {
    const info = imp.doc.pages[p - 1];
    const isText = info && info.chars >= 20;
    $('#extract-text').textContent = '第 ' + p + ' / ' + to + ' 页 ' + (isText ? '提取文本' : 'OCR 识别中…');
    $('#extract-fill').style.width = Math.round((p - from) / (to - from + 1) * 100) + '%';
    let pageText = '';
    try {
      const r = await api('/api/import/' + (isText ? 'text' : 'ocr') + '?doc=' + imp.doc.docId + '&page=' + p);
      pageText = r.text || '';
    } catch (e) {
      pageText = '';
      toast('第 ' + p + ' 页识别失败：' + e.message, 3500);
    }
    const start = acc.length;
    acc += pageText.trim() + '\n\n';
    segs.push({ page: p, start, end: acc.length });
  }
  $('#extract-fill').style.width = '100%';
  $('#extract-text').textContent = '完成';
  imp.segments = segs;
  $('#import-text').value = acc;
  btn.disabled = false;
  toast('提取完成，可先在文本框修正明显错误，然后点「自动切题」');
}

/* ---- 校对界面 ---- */
function renderReview() {
  $('#review-count').textContent = '（识别到 ' + imp.parsed.length + ' 道题）';
  $('#review-list').innerHTML = imp.parsed.map((it, i) => {
    const optRows = it.type === 'single'
      ? ['A', 'B', 'C', 'D'].map((L, k) =>
        '<div class="optrow"><b>' + L + '</b><input class="input" data-ri="' + i + '" data-f="opt' + k + '" value="' + esc(it.opts[k] || '') + '"></div>').join('')
      : '';
    return '<div class="rq' + (it.include ? '' : ' excluded') + '" data-ri="' + i + '">' +
      '<div class="rq-head">' +
      '<label><input type="checkbox" data-ri="' + i + '" data-f="include"' + (it.include ? ' checked' : '') + '> 入库</label>' +
      '<span class="num">题 ' + it.num + '</span>' +
      (it.page ? '<span class="chip">来自第 ' + it.page + ' 页</span>' : '') +
      '<select class="input" data-ri="' + i + '" data-f="type">' +
      '<option value="single"' + (it.type === 'single' ? ' selected' : '') + '>单选</option>' +
      '<option value="fill"' + (it.type === 'fill' ? ' selected' : '') + '>填空</option>' +
      '<option value="comp"' + (it.type === 'comp' ? ' selected' : '') + '>综合/解答</option></select>' +
      '<span class="spacer"></span>' +
      '<button class="btn small danger" data-ri="' + i + '" data-f="remove">移除</button>' +
      '</div>' +
      '<textarea class="textarea" rows="3" data-ri="' + i + '" data-f="stem">' + esc(it.stem) + '</textarea>' +
      optRows +
      '<div class="rq-foot">' +
      (it.type === 'single'
        ? '<label>答案</label><select class="input" data-ri="' + i + '" data-f="ans">' +
          '<option value="">（未知）</option>' + ['A', 'B', 'C', 'D'].map(L =>
            '<option' + (it.ans === L ? ' selected' : '') + '>' + L + '</option>').join('') + '</select>'
        : '') +
      '<label>科目</label><select class="input" data-ri="' + i + '" data-f="subj">' +
      subjOptionsGrouped(it.subj) + '</select>' +
      '<label>章节</label><select class="input" data-ri="' + i + '" data-f="ch">' + chapterOptions(it.subj, false).replace('<option value="' + it.ch + '"', '<option value="' + it.ch + '" selected') + '</select>' +
      (it.page && imp.doc
        ? '<label><input type="checkbox" data-ri="' + i + '" data-f="attachPage"' + (it.attachPage ? ' checked' : '') + '> 附第 ' + it.page + ' 页截图</label>'
        : '') +
      '</div>' +
      (it.attachPage && it.page && imp.doc
        ? '<img class="rq-img-preview" src="/api/import/pageimg?doc=' + imp.doc.docId + '&page=' + it.page + '&zoom=1.2">'
        : '') +
      '</div>';
  }).join('');
}

function bindReviewEvents() {
  $('#review-list').addEventListener('input', ev => {
    const el = ev.target;
    if (el.dataset.ri === undefined) return;
    const it = imp.parsed[+el.dataset.ri]; if (!it) return;
    const f = el.dataset.f;
    if (f === 'stem') it.stem = el.value;
    else if (f && f.startsWith('opt')) it.opts[+f.slice(3)] = el.value;
  });
  $('#review-list').addEventListener('change', ev => {
    const el = ev.target;
    if (el.dataset.ri === undefined) return;
    const i = +el.dataset.ri;
    const it = imp.parsed[i]; if (!it) return;
    const f = el.dataset.f;
    if (f === 'include') { it.include = el.checked; renderReview(); }
    else if (f === 'type') { it.type = el.value; if (it.type === 'single' && !it.opts.length) it.opts = ['', '', '', '']; renderReview(); }
    else if (f === 'ans') it.ans = el.value;
    else if (f === 'subj') { it.subj = el.value; it.ch = SYLLABUS.find(s => s.id === it.subj).chapters[0].id; renderReview(); }
    else if (f === 'ch') it.ch = el.value;
    else if (f === 'attachPage') { it.attachPage = el.checked; renderReview(); }
  });
  $('#review-list').addEventListener('click', ev => {
    const el = ev.target.closest('[data-f="remove"]'); if (!el) return;
    imp.parsed.splice(+el.dataset.ri, 1);
    renderReview();
  });
}

async function saveParsed() {
  const items = imp.parsed.filter(it => it.include && it.stem.trim());
  if (!items.length) { toast('没有可入库的题目'); return; }
  const srcName = imp.doc ? imp.doc.name : '文本导入';
  const batch = items.map(it => ({
    type: it.type, subj: it.subj, ch: it.ch,
    stem: it.stem, opts: it.type === 'single' ? it.opts : [],
    ans: it.type === 'single' ? it.ans : '',
    ansText: '', expl: '', diff: 2,
    src: '导入 · ' + srcName,
  }));
  const btn = $('#btn-save-questions');
  btn.disabled = true;
  try {
    const res = await api('/api/questions', 'POST', { batch });
    // 附页面截图
    for (let k = 0; k < items.length; k++) {
      const it = items[k], qid = res.added[k];
      if (it.attachPage && it.page && imp.doc && qid) {
        try {
          const blob = await (await fetch('/api/import/pageimg?doc=' + imp.doc.docId + '&page=' + it.page + '&zoom=1.5')).blob();
          const dataUrl = await compressImage(blob, 1100);
          await api('/api/questions/' + qid + '/image', 'POST', { dataUrl });
        } catch (e) { /* 单张失败不阻塞 */ }
      }
    }
    await reloadState();
    toast('✅ 已入库 ' + res.count + ' 道题，去「刷题」页练起来吧');
    imp.parsed = [];
    $('#review-card').classList.add('hidden');
    $('#import-text').value = '';
  } catch (e) {
    toast('入库失败：' + e.message, 4000);
  }
  btn.disabled = false;
}

/* ---------------- 统计·设置 ---------------- */
function subjOfQ(q) { return q.subj || 'ds'; }

function renderStats() {
  const area = $('#stats-area');
  // 做题统计
  let attempts = 0, correct = 0, wrongCnt = 0, favCnt = 0;
  const bySubj = {};
  SUBJ_ORDER.forEach(s => bySubj[s] = { attempts: 0, correct: 0 });
  S.questions.forEach(q => {
    const r = rec(q.id);
    attempts += r.attempts; correct += r.correct;
    if (r.wrong) wrongCnt++;
    if (r.fav) favCnt++;
    const bs = bySubj[subjOfQ(q)];
    if (bs) { bs.attempts += r.attempts; bs.correct += r.correct; }
  });
  const acc = attempts ? Math.round(correct / attempts * 100) : 0;

  // 三轮进度块（只列当前考试的科目，避免三门考试的科目全堆在一起）
  const curSubjects = examSubjects(curExam());
  const roundRows = curSubjects.map(subj => {
    const rows = ['1', '2', '3'].map(rn => {
      const st = subjectStats(subj, S.progress[rn] || {});
      const p = st.total ? st.done / st.total * 100 : 0;
      return '<div class="stat-row">' +
        '<span class="r-label">' + (rn === '1' ? esc(subj.name) : '') + '</span>' +
        '<span class="r-round">' + '一二三'[+rn - 1] + '轮</span>' +
        '<div class="bar thin"><div class="fill" style="width:' + p + '%;background:var(--c-' + subj.id + ')"></div></div>' +
        '<span class="r-num">' + st.done + '/' + st.total + ' · ' + Math.round(p) + '%</span>' +
        '</div>';
    }).join('');
    return rows;
  }).join('');

  // 做题正确率块（同上，只列当前考试）
  const accRows = curSubjects.map(subj => {
    const bs = bySubj[subj.id];
    const p = bs.attempts ? bs.correct / bs.attempts * 100 : 0;
    return '<div class="stat-row">' +
      '<span class="r-label">' + esc(subj.name) + '</span>' +
      '<span class="r-round">' + bs.attempts + ' 次</span>' +
      '<div class="bar thin"><div class="fill" style="width:' + p + '%;background:var(--c-' + subj.id + ')"></div></div>' +
      '<span class="r-num">' + (bs.attempts ? '正确率 ' + Math.round(p) + '%' : '未做题') + '</span>' +
      '</div>';
  }).join('');

  // 近 7 天完成考点数(所有轮次合计)
  const dayKeys = [], dayCounts = [];
  const now = new Date();
  for (let i = 6; i >= 0; i--) {
    const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() - i);
    dayKeys.push(d);
    dayCounts.push(0);
  }
  const dayIndex = ts => {
    const d = new Date(ts * 1000);
    for (let i = 0; i < 7; i++) {
      const k = dayKeys[i];
      if (d.getFullYear() === k.getFullYear() && d.getMonth() === k.getMonth() && d.getDate() === k.getDate()) return i;
    }
    return -1;
  };
  ['1', '2', '3'].forEach(rn => {
    Object.values(S.progress[rn] || {}).forEach(ts => {
      const i = dayIndex(ts);
      if (i >= 0) dayCounts[i]++;
    });
  });
  const maxDay = Math.max(1, ...dayCounts);
  const chart =
    '<div class="days-chart">' + dayCounts.map((c, i) =>
      '<div class="day-col" title="' + (dayKeys[i].getMonth() + 1) + '月' + dayKeys[i].getDate() + '日 完成 ' + c + ' 个考点">' +
      '<span class="v">' + (c || '') + '</span>' +
      '<div class="dbar" style="height:' + Math.round(c / maxDay * 88) + '%"></div></div>').join('') +
    '</div><div class="days-labels">' + dayKeys.map((k, i) =>
      '<span>' + (i === 6 ? '今天' : (k.getMonth() + 1) + '/' + k.getDate()) + '</span>').join('') + '</div>';

  // 掌握度分布（借鉴在线题库的三档掌握度）
  const mCount = { 1: 0, 2: 0, 3: 0 };
  S.questions.forEach(q => { const m = rec(q.id).mastery || 0; if (mCount[m] !== undefined) mCount[m]++; });
  const mTotal = mCount[1] + mCount[2] + mCount[3];
  const masteryBlock = mTotal
    ? '<div class="card"><h3 class="card-title">掌握度分布 <span class="hint">共自评 ' + mTotal + ' 道</span></h3>' +
      '<div class="m-bar">' +
      [[3, '已掌握'], [2, '不熟练'], [1, '完全不会']].map(([k, t]) =>
        mCount[k] ? '<span class="m-seg m-' + (k === 3 ? 'good' : k === 2 ? 'mid' : 'bad') + '" style="width:' +
          (mCount[k] / mTotal * 100) + '%" title="' + t + ' ' + mCount[k] + ' 道"></span>' : '').join('') +
      '</div><div class="m-legend">' +
      [[3, '已掌握', 'good'], [2, '不熟练', 'mid'], [1, '完全不会', 'bad']].map(([k, t, c]) =>
        '<span><i class="m-' + c + '"></i>' + t + ' <b>' + mCount[k] + '</b></span>').join('') +
      '</div></div>'
    : '';

  // 各考试的本轮进度（当前考试排在最前）
  const examOrder = [curExam()].concat(EXAM_ORDER.filter(e => e !== curExam()));
  const examTiles = examOrder.map(ex => {
    const ov = overallStats(bucket(), ex);
    if (!ov.total) return '';
    const p = Math.round(ov.done / ov.total * 100);
    return '<div class="tile' + (ex === curExam() ? ' tile-cur' : '') + '">' +
      '<div class="t-label">' + esc(EXAM_META[ex].name) + ' 本轮进度</div>' +
      '<div class="t-value">' + p + '%</div>' +
      '<div class="t-sub">' + ov.done + ' / ' + ov.total + ' 考点 · 覆盖约 ' +
      ov.weighted.toFixed(0) + '/' + EXAM_META[ex].full + ' 分</div></div>';
  }).join('');

  area.innerHTML =
    '<div class="tiles">' + examTiles +
    '<div class="tile"><div class="t-label">累计做题</div><div class="t-value">' + attempts + '</div><div class="t-sub">总正确率 ' + acc + '%</div></div>' +
    '<div class="tile"><div class="t-label">错题本</div><div class="t-value">' + wrongCnt + '</div><div class="t-sub">收藏 ' + favCnt + ' 道</div></div>' +
    '<div class="tile"><div class="t-label">题库规模</div><div class="t-value">' + S.questions.length + '</div><div class="t-sub">内置 + 导入</div></div>' +
    '</div>' +
    '<div class="card"><h3 class="card-title">三轮复习进度 <span class="hint">' + esc(EXAM_META[curExam()].name) + '</span></h3><div class="stat-block">' + roundRows + '</div></div>' +
    masteryBlock +
    calendarBlock() +
    '<div class="card"><h3 class="card-title">分科做题情况 <span class="hint">' + esc(EXAM_META[curExam()].name) + '</span></h3><div class="stat-block">' + accRows + '</div></div>' +
    '<div class="card"><h3 class="card-title">近 7 天完成考点数</h3>' + chart + '</div>';
  bindCalendar();
}

/* ---------- 学习日历（借鉴在线题库：月历热力图 + 连续天数） ---------- */
const calUI = { offset: 0 };     // 0 = 本月

function dayKeyOf(d) {
  return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
}
/* 每天的活跃量 = 当天完成的考点数 + 当天做题数 */
function activityMap() {
  const m = {};
  const add = (ts, k) => {
    if (!ts) return;
    const key = dayKeyOf(new Date(ts * 1000));
    if (!m[key]) m[key] = { topics: 0, quiz: 0 };
    m[key][k]++;
  };
  ['1', '2', '3'].forEach(rn => {
    Object.values(S.progress[rn] || {}).forEach(ts => add(ts, 'topics'));
  });
  Object.values(S.records || {}).forEach(r => add(r.last, 'quiz'));
  return m;
}
function streakDays(map) {
  let n = 0;
  const d = new Date();
  for (; ;) {
    const k = dayKeyOf(d);
    const a = map[k];
    if (a && (a.topics || a.quiz)) { n++; d.setDate(d.getDate() - 1); continue; }
    // 今天还没学不算断（昨天有就继续数）
    if (n === 0 && k === dayKeyOf(new Date())) { d.setDate(d.getDate() - 1); continue; }
    break;
  }
  return n;
}
function calendarBlock() {
  const map = activityMap();
  const now = new Date();
  const base = new Date(now.getFullYear(), now.getMonth() + calUI.offset, 1);
  const year = base.getFullYear(), month = base.getMonth();
  const first = new Date(year, month, 1);
  const days = new Date(year, month + 1, 0).getDate();
  const lead = (first.getDay() + 6) % 7;          // 周一为第一列
  const todayKey = dayKeyOf(now);
  const vals = [];
  for (let i = 1; i <= days; i++) {
    const a = map[dayKeyOf(new Date(year, month, i))];
    vals.push(a ? a.topics + a.quiz : 0);
  }
  const max = Math.max(1, ...vals);
  let cells = '';
  for (let i = 0; i < lead; i++) cells += '<span class="cal-cell empty"></span>';
  for (let i = 1; i <= days; i++) {
    const key = dayKeyOf(new Date(year, month, i));
    const a = map[key] || { topics: 0, quiz: 0 };
    const v = a.topics + a.quiz;
    const lv = v === 0 ? 0 : Math.min(4, Math.ceil(v / max * 4));
    cells += '<span class="cal-cell lv' + lv + (key === todayKey ? ' today' : '') + '"' +
      ' title="' + key + '：完成考点 ' + a.topics + ' 个 · 做题 ' + a.quiz + ' 道">' +
      '<b>' + i + '</b></span>';
  }
  const monthTotal = vals.reduce((x, y) => x + y, 0);
  const activeDays = vals.filter(v => v > 0).length;
  return '<div class="card" id="cal-card">' +
    '<h3 class="card-title">📅 学习日历' +
    '<span class="streak" title="连续有学习记录的天数">🔥 连续 ' + streakDays(map) + ' 天</span></h3>' +
    '<div class="cal-head">' +
    '<button class="btn small ghost" id="cal-prev">‹ 上月</button>' +
    '<b>' + year + ' 年 ' + (month + 1) + ' 月</b>' +
    '<button class="btn small ghost" id="cal-next"' + (calUI.offset >= 0 ? ' disabled' : '') + '>下月 ›</button>' +
    '<span class="hint">本月活跃 ' + activeDays + ' 天 · 共 ' + monthTotal + ' 次操作</span>' +
    '</div>' +
    '<div class="cal-week">' + ['一', '二', '三', '四', '五', '六', '日'].map(d => '<span>' + d + '</span>').join('') + '</div>' +
    '<div class="cal-grid">' + cells + '</div>' +
    '</div>';
}
function bindCalendar() {
  const p = $('#cal-prev'), n = $('#cal-next');
  if (p) p.addEventListener('click', () => { calUI.offset--; renderStats(); });
  if (n) n.addEventListener('click', () => { if (calUI.offset < 0) { calUI.offset++; renderStats(); } });
}

function bindSettings() {
  $('#btn-save-date').addEventListener('click', async () => {
    const v = $('#exam-date').value;
    if (!v) { toast('请选择日期'); return; }
    S.settings.examDate = v;
    renderHeader();
    try { await api('/api/settings', 'POST', { examDate: v }); toast('已保存考试日期'); }
    catch (e) { toast('保存失败：' + e.message); }
  });
  $('#restore-file').addEventListener('change', async ev => {
    const f = ev.target.files[0];
    if (!f) return;
    if (!confirm('恢复备份将覆盖当前全部数据，确定继续吗？')) { ev.target.value = ''; return; }
    const fd = new FormData();
    fd.append('file', f);
    try {
      await api('/api/import-backup', 'POST', fd);
      await reloadState();
      refreshCurrentView(); renderHeader();
      toast('✅ 备份已恢复');
    } catch (e) { toast('恢复失败：' + e.message, 4000); }
    ev.target.value = '';
  });
  $('#mathbak-file').addEventListener('change', async ev => {
    const f = ev.target.files[0];
    if (!f) return;
    const fd = new FormData();
    fd.append('file', f);
    try {
      const r = await api('/api/import-mathbak', 'POST', fd);
      await reloadState();
      refreshCurrentView(); renderHeader();
      toast('✅ 迁移完成：知识点 ' + r.topics + ' 个、题目 ' + r.questions + ' 道、真题登分 ' + r.slots + ' 格', 5000);
    } catch (e) { toast('迁移失败：' + e.message, 4000); }
    ev.target.value = '';
  });
}

/* ---------------- 真题：历年套卷逐题登分（移植自数学二单文件版并扩展到 408） ---------------- */
const examUI = { exam: null, year: null };

function slotOf(examId, year, n) {
  if (!S.exams) S.exams = {};
  const a = S.exams[examId] || (S.exams[examId] = {});
  const b = a[String(year)] || (a[String(year)] = {});
  return b[String(n)] || (b[String(n)] = { st: 0, sc: null, ch: '', qid: null });
}
function slotRead(examId, year, n) {
  return (((S.exams || {})[examId] || {})[String(year)] || {})[String(n)] || null;
}
async function saveSlot(examId, year, n, patch) {
  Object.assign(slotOf(examId, year, n), patch);
  try { await api('/api/exam/slot', 'POST', Object.assign({ exam: examId, year: String(year), n: String(n) }, patch)); }
  catch (e) { toast('保存失败：' + e.message); }
}
function yearSummary(examId, y) {
  const qs = paperQuestions(examId, y);
  let answered = 0, score = 0, wrong = 0;
  qs.forEach(q => {
    const s = slotRead(examId, y, q.n);
    if (!s || !s.st) return;
    answered++;
    if (s.st === 2) wrong++;
    if (q.big && s.sc != null) score += s.sc;
    else if (s.st === 1) score += q.pts;
  });
  return { answered, total: qs.length, score, wrong };
}

function renderExamView() {
  const exam = curExam();
  if (examUI.year && examUI.exam === exam) {
    $('#exam-years').classList.add('hidden');
    $('#exam-detail').classList.remove('hidden');
    renderExamSheet();
  } else {
    examUI.year = null;
    $('#exam-detail').classList.add('hidden');
    $('#exam-years').classList.remove('hidden');
    renderYearGrid();
    renderExamChart();
  }
}

function renderYearGrid() {
  const exam = curExam();
  const years = PAPER_YEARS[exam];
  $('#exam-years-hint').textContent = EXAM_META[exam].name + ' · ' + years[years.length - 1] + '–' + years[0] + ' 共 ' + years.length + ' 年';
  $('#year-grid').innerHTML = years.map(y => {
    const s = yearSummary(exam, y);
    const era = exam === '408' ? '40选+7综合' : (y >= 2021 ? '10选+6填+6解' : '8选+6填+9解');
    return '<div class="year-card" data-y="' + y + '">' +
      '<span class="yr">' + y + '年</span><span class="era">' + era + '</span>' +
      '<div class="bar thin"><div class="fill" style="width:' + (s.answered / s.total * 100) + '%"></div></div>' +
      '<div class="ymeta"><span>' + s.answered + '/' + s.total + ' 题</span>' +
      (s.answered ? '<span class="score">自评 ' + s.score + ' 分</span>' : '<span>未开始</span>') + '</div>' +
      '</div>';
  }).join('');
}

function renderExamChart() {
  const exam = curExam();
  const years = PAPER_YEARS[exam].slice().reverse();
  const pts = years.map((y, i) => {
    const s = yearSummary(exam, y);
    return { y, i, score: s.answered ? s.score : null, answered: s.answered, total: s.total };
  });
  if (!pts.some(p => p.score != null)) {
    $('#exam-chart').innerHTML = '<p class="hint" style="margin:4px 0">做完任意一年真题并记录对错后，这里会显示历年自评得分曲线。</p>';
    return;
  }
  const W = 760, H = 220, padL = 40, padB = 26, padT = 14, padR = 14;
  const xw = (W - padL - padR) / Math.max(1, pts.length - 1);
  const yv = v => H - padB - (H - padB - padT) * (v / 150);
  let g = '';
  [0, 30, 60, 90, 120, 150].forEach(v => {
    g += '<line x1="' + padL + '" y1="' + yv(v) + '" x2="' + (W - padR) + '" y2="' + yv(v) + '" style="stroke:var(--grid)" stroke-width="1"/>';
    g += '<text x="' + (padL - 6) + '" y="' + (yv(v) + 4) + '" text-anchor="end" font-size="11" style="fill:var(--muted)">' + v + '</text>';
  });
  pts.forEach(p => {
    g += '<text x="' + (padL + p.i * xw) + '" y="' + (H - 8) + '" text-anchor="middle" font-size="10" style="fill:var(--muted)">\'' + String(p.y).slice(2) + '</text>';
  });
  const scored = pts.filter(p => p.score != null);
  if (scored.length > 1) {
    const d = scored.map((p, k) => (k ? 'L' : 'M') + (padL + p.i * xw) + ' ' + yv(p.score)).join(' ');
    g += '<path d="' + d + '" fill="none" style="stroke:var(--accent)" stroke-width="2" stroke-linejoin="round"/>';
  }
  scored.forEach(p => {
    const cx = padL + p.i * xw, cy = yv(p.score);
    g += '<circle cx="' + cx + '" cy="' + cy + '" r="4" style="fill:var(--accent);stroke:var(--surface)" stroke-width="2"><title>' + p.y + '年：自评 ' + p.score + ' 分（已做 ' + p.answered + '/' + p.total + ' 题）</title></circle>';
    g += '<text x="' + cx + '" y="' + (cy - 10) + '" text-anchor="middle" font-size="11" style="fill:var(--ink-2)">' + p.score + '</text>';
  });
  g += '<line x1="' + padL + '" y1="' + (H - padB) + '" x2="' + (W - padR) + '" y2="' + (H - padB) + '" style="stroke:var(--baseline)" stroke-width="1"/>';
  $('#exam-chart').innerHTML = '<svg width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + ' ' + H + '" style="min-width:620px">' + g + '</svg>';
}

function examChapterOptions(examId, cur) {
  let h = '<option value="">考点章节…</option>';
  examSubjects(examId).forEach(s => {
    h += '<optgroup label="' + esc(s.name) + '">';
    s.chapters.forEach(c => {
      h += '<option value="' + c.id + '"' + (c.id === cur ? ' selected' : '') + '>' + esc(c.name) + '</option>';
    });
    h += '</optgroup>';
  });
  return h;
}

function renderExamSheet() {
  const exam = examUI.exam, y = examUI.year;
  if (!y) return;
  $('#exam-title').textContent = y + ' 年 ' + EXAM_META[exam].name + ' 真题';
  const s = yearSummary(exam, y);
  $('#exam-score').innerHTML = '已做 ' + s.answered + '/' + s.total + ' 题 · 自评总分 <b>' + s.score + '</b> / 150';
  let html = '';
  paperStructure(exam, y).forEach(sec => {
    const totalPts = sec.big ? sec.scores.reduce((a, b) => a + b, 0) : (sec.to - sec.from + 1) * sec.per;
    html += '<div class="exam-sec-title">' + esc(sec.name) + '（第 ' + sec.from + '–' + sec.to + ' 题，' +
      (sec.big ? '共 ' + totalPts + ' 分' : '每题 ' + sec.per + ' 分') +
      (sec.flex ? '；各年每题分值略有出入，按你的实际得分填写即可' : '') + '）</div>';
    for (let n = sec.from; n <= sec.to; n++) {
      const slot = slotRead(exam, y, n) || { st: 0, sc: null, ch: '', qid: null };
      const q = slot.qid ? S.questions.find(x => x.id === slot.qid) : null;
      const pts = sec.big ? sec.scores[n - sec.from] : sec.per;
      html += '<div class="eq-row" data-n="' + n + '" data-st="' + slot.st + '">' +
        '<span class="eq-no">第' + n + '题</span><span class="eq-pts">' + pts + '分</span>' +
        // 独立的对/错按钮：不再经过中间态，避免把「对」误记进做题记录
        '<span class="eq-set">' +
        '<button class="eq-b ok' + (slot.st === 1 ? ' on' : '') + '" data-set="1" title="标记做对">✓</button>' +
        '<button class="eq-b no' + (slot.st === 2 ? ' on' : '') + '" data-set="2" title="标记做错">✗</button>' +
        '<button class="eq-b clr' + (slot.st === 0 ? ' on' : '') + '" data-set="0" title="清除标记">–</button>' +
        '</span>' +
        (sec.big
          ? '<input type="number" class="input eq-sc" min="0" max="' + (sec.flex ? 20 : pts) + '" placeholder="得分" value="' + (slot.sc == null ? '' : slot.sc) + '"' + (slot.st ? '' : ' style="visibility:hidden"') + '>'
          : '') +
        '<select class="input eq-ch">' + examChapterOptions(exam, slot.ch) + '</select>' +
        (q ? '<button class="btn small" data-viewq>查看题面</button>' : '<span class="hint">未挂题面</span>') +
        (q ? '<div class="eq-view">' + (q.img ? '<img src="/images/' + esc(q.img) + '" alt="第' + n + '题">' : '<div class="txt' + (isRich(q.stem) ? ' is-rich' : '') + '">' + qBody(q.stem) + '</div>') + '</div>' : '') +
        '</div>';
    }
  });
  $('#exam-sheet').innerHTML = html;
}

/* 状态切换的联动：标错自动进错题本；已挂题面的题同步做题记录 */
async function examRecordSideEffects(exam, y, n, oldSt, newSt) {
  const slot = slotOf(exam, y, n);
  const q = slot.qid ? S.questions.find(x => x.id === slot.qid) : null;
  if (newSt === 2 && !q) {
    // 无题面时生成错题占位，让它进入错题本，之后可补充题面
    const info = paperQuestions(exam, y).find(x => x.n === n);
    const subj = slot.ch ? slot.ch.replace(/[0-9].*$/, '') : examSubjects(exam)[0].id;
    const nq = {
      type: 'comp', subj: subj, ch: slot.ch || '',
      stem: y + ' 年 ' + EXAM_META[exam].name + ' 第 ' + n + ' 题（' + info.sec + '，' + info.pts + ' 分）——真题错题记录。可在题库中编辑补充题面，或在「导入 → 框选截图录题」里把题面截图挂到本题。',
      opts: [], ans: '', ansText: '', expl: '', diff: 2,
      src: y + ' 年' + EXAM_META[exam].name + '真题',
    };
    try {
      const res = await api('/api/questions', 'POST', { question: nq });
      const qid = res.added[0];
      await api('/api/record', 'POST', { qid: qid, correct: false, answer: '' });
      await saveSlot(exam, y, n, { qid: qid });
      await reloadState();
    } catch (e) { toast('错题记录失败：' + e.message); }
    return;
  }
  if (q && newSt > 0 && oldSt !== newSt) {
    const r = rec(q.id);
    const nr = Object.assign({}, r);
    nr.attempts++;
    if (newSt === 1) nr.correct++;
    nr.mastery = newSt === 1 ? 3 : 1;
    nr.wrong = newSt !== 1;
    S.records[q.id] = nr;
    try {
      await api('/api/record', 'POST', {
        qid: q.id, correct: newSt === 1, answer: '', mastery: newSt === 1 ? 3 : 1
      });
    } catch (e) { /* 忽略 */ }
  }
}

function bindExam() {
  $('#year-grid').addEventListener('click', ev => {
    const c = ev.target.closest('.year-card'); if (!c) return;
    examUI.exam = curExam();
    examUI.year = +c.dataset.y;
    $('#exam-years').classList.add('hidden');
    $('#exam-detail').classList.remove('hidden');
    renderExamSheet();
  });
  $('#btn-exam-back').addEventListener('click', () => {
    examUI.year = null;
    $('#exam-detail').classList.add('hidden');
    $('#exam-years').classList.remove('hidden');
    renderYearGrid(); renderExamChart();
  });
  $('#btn-exam-pdf').addEventListener('click', () => {
    const y = examUI.year;
    switchView('import');
    if (imp.doc) {
      showCropCard();
    } else {
      toast('请先在本页上传你的真题 PDF，再点「🖼 框选截图录题」，即可逐题框选挂到对应题号', 5000);
    }
    fillCropExamYears();
    if (y) { $('#crop-exam-year').value = String(y); fillCropExamQ(); }
  });
  $('#exam-sheet').addEventListener('click', async ev => {
    const row = ev.target.closest('.eq-row'); if (!row) return;
    const exam = examUI.exam, y = examUI.year, n = +row.dataset.n;
    const setBtn = ev.target.closest('[data-set]');
    if (setBtn) {
      if (setBtn.disabled) return;
      const st = +setBtn.dataset.set;
      const oldSt = slotOf(exam, y, n).st;
      if (st === oldSt) return;
      $$('#exam-sheet .eq-row[data-n="' + n + '"] .eq-b').forEach(b => { b.disabled = true; });
      await saveSlot(exam, y, n, { st: st });
      await examRecordSideEffects(exam, y, n, oldSt, st);
      renderExamSheet();
    } else if (ev.target.closest('[data-viewq]')) {
      row.classList.toggle('viewing');
    }
  });
  $('#exam-sheet').addEventListener('change', async ev => {
    const row = ev.target.closest('.eq-row'); if (!row) return;
    const exam = examUI.exam, y = examUI.year, n = +row.dataset.n;
    if (ev.target.classList.contains('eq-ch')) {
      await saveSlot(exam, y, n, { ch: ev.target.value });
      const slot = slotOf(exam, y, n);
      if (slot.qid && ev.target.value) {
        const q = S.questions.find(x => x.id === slot.qid);
        if (q) {
          q.ch = ev.target.value;
          q.subj = ev.target.value.replace(/[0-9].*$/, '');
          try { await api('/api/questions/' + q.id, 'PUT', q); } catch (e) { /* 忽略 */ }
        }
      }
    } else if (ev.target.classList.contains('eq-sc')) {
      const max = +ev.target.max || 20;
      const v = ev.target.value.trim();
      const sc = v === '' ? null : Math.max(0, Math.min(max, +v || 0));
      ev.target.value = sc == null ? '' : sc;
      await saveSlot(exam, y, n, { sc: sc });
      const s = yearSummary(exam, y);
      $('#exam-score').innerHTML = '已做 ' + s.answered + '/' + s.total + ' 题 · 自评总分 <b>' + s.score + '</b> / 150';
    }
  });
}

/* ---------------- 框选截图录题（移植自数学二单文件版，改为服务端渲染页面图） ---------------- */
const crop = { page: 1, dataUrl: null };

function showCropCard() {
  if (!imp.doc) { toast('请先上传 PDF'); return; }
  $('#crop-card').classList.remove('hidden');
  $('#crop-total').textContent = '/ ' + imp.doc.pageCount;
  $('#crop-page').max = imp.doc.pageCount;
  const first = defaultSubj();
  $('#crop-subj').innerHTML = subjOptionsGrouped(first);
  $('#crop-ch').innerHTML = chapterOptions(first, false);
  fillCropExamYears();
  setCropPage(Math.min(crop.page || 1, imp.doc.pageCount));
  $('#crop-card').scrollIntoView({ behavior: 'smooth' });
}
function setCropPage(p) {
  if (!imp.doc) return;
  p = Math.min(Math.max(1, p), imp.doc.pageCount);
  crop.page = p;
  $('#crop-page').value = p;
  $('#crop-img').src = '/api/import/pageimg?doc=' + imp.doc.docId + '&page=' + p + '&zoom=1.6';
  clearCropSel();
}
function clearCropSel() {
  crop.dataUrl = null;
  $('#crop-selbox').style.display = 'none';
  $('#crop-preview').classList.add('hidden');
  $('#btn-crop-save').disabled = true;
  $('#btn-crop-ocr').disabled = true;
  resetCropOcrPanel();
}
function fillCropExamYears() {
  const exam = curExam();
  const sel = $('#crop-exam-year');
  const cur = sel.value;
  sel.innerHTML = '<option value="">不关联真题</option>' +
    PAPER_YEARS[exam].map(y => '<option value="' + y + '">' + y + ' 年' + EXAM_META[exam].short + '真题</option>').join('');
  if (cur && PAPER_YEARS[exam].indexOf(+cur) >= 0) sel.value = cur;
  fillCropExamQ();
}
function fillCropExamQ(preferN) {
  const exam = curExam();
  const y = +$('#crop-exam-year').value;
  const qsel = $('#crop-exam-q');
  if (!y) { qsel.classList.add('hidden'); qsel.innerHTML = ''; return; }
  const qs = paperQuestions(exam, y);
  let target = preferN;
  if (!target) {
    const firstEmpty = qs.find(q => !(slotRead(exam, y, q.n) || {}).qid);
    target = firstEmpty ? firstEmpty.n : qs[0].n;
  }
  qsel.innerHTML = qs.map(q =>
    '<option value="' + q.n + '"' + (q.n === target ? ' selected' : '') + '>第' + q.n + '题 ' + q.pts + '分' +
    ((slotRead(exam, y, q.n) || {}).qid ? ' ✓已挂' : '') + '</option>').join('');
  qsel.classList.remove('hidden');
}

let cropSaving = false;
async function saveCropQuestion(asImage) {
  if (cropSaving) return;
  if (asImage && !crop.dataUrl) return;
  const exam = curExam();
  const y = +$('#crop-exam-year').value || 0;
  const n = y ? +$('#crop-exam-q').value : 0;
  const stemText = asImage ? '' : $('#crop-ocr-text').value.trim();
  if (!asImage && !stemText) { toast('识别结果为空'); return; }
  const stem = stemText ||
    (y ? y + ' 年 ' + EXAM_META[exam].name + ' 第 ' + n + ' 题（题面见附图）' : '（截图题，题面见附图）');
  const src = y ? (y + ' 年' + EXAM_META[exam].name + '真题')
    : ('截图 · ' + (imp.doc ? imp.doc.name : '') + ' 第 ' + crop.page + ' 页');

  cropSaving = true;
  $('#btn-crop-save').disabled = true;
  $('#btn-crop-save-text').disabled = true;
  try {
    // 该题号已有挂接题目（例如标错自动生成的占位）时, 直接补到那道题上,
    // 这样错题记录留在同一 qid, 不产生孤儿占位。
    const existing = (y && n) ? (slotRead(exam, y, n) || {}).qid : null;
    const existQ = existing ? S.questions.find(x => x.id === existing) : null;
    let qid;
    if (existQ) {
      qid = existQ.id;
      const upd = Object.assign({}, existQ, {
        stem: stemText || existQ.stem, src: existQ.src || src,
        subj: $('#crop-subj').value || existQ.subj,
        ch: $('#crop-ch').value || existQ.ch,
      });
      await api('/api/questions/' + qid, 'PUT', upd);
    } else {
      const res = await api('/api/questions', 'POST', {
        question: {
          type: 'comp', subj: $('#crop-subj').value, ch: $('#crop-ch').value,
          stem: stem, opts: [], ans: '', ansText: '', expl: '', diff: 2, src: src,
        }
      });
      qid = res.added[0];
    }
    if (asImage && crop.dataUrl) {
      await api('/api/questions/' + qid + '/image', 'POST', { dataUrl: crop.dataUrl });
    }
    let nextN = null;
    if (y && n) {
      if (!existQ) await saveSlot(exam, y, n, { qid: qid });
      const qs = paperQuestions(exam, y);
      const idx = qs.findIndex(x => x.n === n);
      nextN = ($('#crop-auto-next').checked && qs[idx + 1]) ? qs[idx + 1].n : n;
    }
    await reloadState();
    clearCropSel();                    // 存完清空选区, 强制重新框选下一题
    if (nextN) fillCropExamQ(nextN);
    if (examUI.year && !$('#exam-detail').classList.contains('hidden')) renderExamSheet();
    toast(y
      ? ('✅ 已' + (existQ ? '补到' : '挂到') + ' ' + y + ' 年第 ' + n + ' 题，可继续框选下一题')
      : '✅ 已入库，可继续框选下一题');
  } catch (e) {
    toast('入库失败：' + e.message, 4000);
  } finally {
    cropSaving = false;
    $('#btn-crop-save').disabled = !crop.dataUrl;
    $('#btn-crop-save-text').disabled = false;
  }
}

function resetCropOcrPanel() {
  $('#crop-ocr-text').value = '';
  $('#crop-ocr-text').classList.add('hidden');
  $('#crop-ocr-save-row').classList.add('hidden');
  $('#crop-ocr-status').textContent = '';
}

async function cropOcr() {
  if (!crop.dataUrl) return;
  const snap = crop.dataUrl;              // 记下发起时的选区, 翻页/重框后丢弃过期结果
  const btn = $('#btn-crop-ocr');
  btn.disabled = true;
  $('#crop-ocr-status').textContent = 'OCR 识别中…（首次较慢）';
  try {
    const r = await api('/api/ocr/image', 'POST', { dataUrl: snap });
    if (crop.dataUrl !== snap) return;    // 选区已变, 结果作废
    $('#crop-ocr-text').value = (r.text || '').trim();
    $('#crop-ocr-text').classList.remove('hidden');
    $('#crop-ocr-save-row').classList.remove('hidden');
    $('#crop-ocr-status').textContent = '识别完成，请校对（数学公式建议直接存截图题）';
  } catch (e) {
    if (crop.dataUrl !== snap) return;
    $('#crop-ocr-status').textContent = 'OCR 失败：' + e.message;
  } finally {
    btn.disabled = !crop.dataUrl;
  }
}

function bindCrop() {
  $('#btn-crop-mode').addEventListener('click', showCropCard);
  $('#crop-prev').addEventListener('click', () => setCropPage(crop.page - 1));
  $('#crop-next').addEventListener('click', () => setCropPage(crop.page + 1));
  $('#crop-page').addEventListener('change', () => setCropPage(parseInt($('#crop-page').value, 10) || 1));
  $('#crop-subj').addEventListener('change', () => {
    $('#crop-ch').innerHTML = chapterOptions($('#crop-subj').value, false);
  });
  $('#crop-exam-year').addEventListener('change', () => fillCropExamQ());
  $('#btn-crop-save').addEventListener('click', () => saveCropQuestion(true));
  $('#btn-crop-save-text').addEventListener('click', () => saveCropQuestion(false));
  $('#btn-crop-ocr').addEventListener('click', cropOcr);

  const stage = $('#crop-stage'), box = $('#crop-selbox'), img = $('#crop-img');
  let start = null;
  const pos = e => {
    const r = stage.getBoundingClientRect();
    return { x: e.clientX - r.left + stage.scrollLeft, y: e.clientY - r.top + stage.scrollTop };
  };
  stage.addEventListener('mousedown', e => {
    if (!imp.doc || !img.naturalWidth) return;
    e.preventDefault();
    start = pos(e);
    box.style.display = 'block';
    box.style.left = start.x + 'px'; box.style.top = start.y + 'px';
    box.style.width = '0'; box.style.height = '0';
  });
  window.addEventListener('mousemove', e => {
    if (!start) return;
    const p = pos(e);
    box.style.left = Math.min(p.x, start.x) + 'px';
    box.style.top = Math.min(p.y, start.y) + 'px';
    box.style.width = Math.abs(p.x - start.x) + 'px';
    box.style.height = Math.abs(p.y - start.y) + 'px';
  });
  window.addEventListener('mouseup', e => {
    if (!start) return;
    const p = pos(e), s0 = start; start = null;
    const x = Math.min(p.x, s0.x), y = Math.min(p.y, s0.y);
    const w = Math.abs(p.x - s0.x), h = Math.abs(p.y - s0.y);
    if (w < 12 || h < 12) { box.style.display = 'none'; return; }
    const scale = img.naturalWidth / img.clientWidth;
    const cv = document.createElement('canvas');
    cv.width = Math.round(w * scale); cv.height = Math.round(h * scale);
    cv.getContext('2d').drawImage(img, x * scale, y * scale, w * scale, h * scale, 0, 0, cv.width, cv.height);
    crop.dataUrl = cv.toDataURL('image/png');
    resetCropOcrPanel();            // 新选区作废上一次的 OCR 文字, 防止存错内容
    const pv = $('#crop-preview');
    pv.src = crop.dataUrl;
    pv.classList.remove('hidden');
    $('#btn-crop-save').disabled = false;
    $('#btn-crop-ocr').disabled = false;
  });
}

/* ---------------- 视图切换 / 启动 ---------------- */
function switchView(v) {
  ui.view = v;
  $$('.tab').forEach(t => t.classList.toggle('on', t.dataset.view === v));
  $$('.view').forEach(x => x.classList.toggle('on', x.id === 'view-' + v));
  refreshCurrentView();
}

function refreshCurrentView() {
  if (ui.view === 'progress') renderProgress();
  else if (ui.view === 'practice') { if (!practice.session) showPracticeSetup(); }
  else if (ui.view === 'exam') renderExamView();
  else if (ui.view === 'bank') { renderBankToolbar(); renderBankList(); }
  else if (ui.view === 'stats') { renderStats(); $('#exam-date').value = S.settings.examDate || '2026-12-19'; }
}

async function reloadState() {
  S = await api('/api/state');
}

async function boot() {
  try {
    await reloadState();
  } catch (e) {
    document.body.innerHTML = '<p style="padding:40px;font-size:16px">无法连接后端服务：' + esc(e.message) + '<br>请确认已运行 python app.py</p>';
    return;
  }
  // 顶部
  $('#round-seg').addEventListener('click', async ev => {
    const b = ev.target.closest('button'); if (!b) return;
    S.settings.round = +b.dataset.round;
    renderHeader(); refreshCurrentView();
    try { await api('/api/settings', 'POST', { round: S.settings.round }); }
    catch (e) { toast('保存失败：' + e.message); }
  });
  $('#exam-seg').addEventListener('click', async ev => {
    const b = ev.target.closest('button'); if (!b) return;
    if (b.dataset.exam === curExam()) return;
    S.settings.exam = b.dataset.exam;
    // 换考试后, 上一门残留的科目/章节筛选没有意义, 归零
    if (bankUI.subj !== 'any') { bankUI.subj = 'all'; }
    bankUI.limit = BANK_PAGE;
    if (practice.criteria) {
      if (practice.criteria.subj !== 'any') practice.criteria.subj = 'all';
      practice.criteria.ch = 'all';
    }
    examUI.year = null;
    renderHeader(); refreshCurrentView();
    if (!$('#crop-card').classList.contains('hidden')) fillCropExamYears();
    try { await api('/api/settings', 'POST', { exam: S.settings.exam }); }
    catch (e) { toast('保存失败：' + e.message); }
  });
  $('#tabs').addEventListener('click', ev => {
    const t = ev.target.closest('.tab'); if (!t) return;
    switchView(t.dataset.view);
  });
  $('#modal-wrap').addEventListener('click', ev => { if (ev.target.id === 'modal-wrap') closeModal(); });

  bindProgress();
  bindBank();
  bindImport();
  bindReviewEvents();
  bindSettings();
  bindExam();
  bindCrop();

  api('/api/ocr/status').then(r => { ocrStatus = r; }).catch(() => { ocrStatus = { available: false }; });

  renderHeader();
  switchView('progress');
}

document.addEventListener('DOMContentLoaded', boot);
