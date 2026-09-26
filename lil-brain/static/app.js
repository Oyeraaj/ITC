/* Lil Brain — front-end app (plain JavaScript, no build step needed) */
'use strict';

const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => Array.from(el.querySelectorAll(sel));

const S = {
  brain: null,        // everything the server knows
  suggestion: null,   // current "What now?" pick
  skip: 0,            // how many times "Something else" was pressed
  draft: null,        // unsaved settings edits
  dirty: false,
  newKey: null,       // API key typed but not yet saved ('' = remove)
  sending: false,
};

/* ------------------------------------------------------------------ */
/* Small utilities                                                     */
/* ------------------------------------------------------------------ */

function localNow() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}
const todayKey = () => localNow().slice(0, 10);

function store(key, value) {
  try {
    if (value === undefined) return JSON.parse(localStorage.getItem('lilbrain.' + key) || 'null');
    localStorage.setItem('lilbrain.' + key, JSON.stringify(value));
  } catch (e) { /* storage blocked — the app still works */ }
  return null;
}

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

/** Tiny, safe Markdown: **bold**, _italic_, bullet lists, paragraphs. */
function md(src) {
  const inline = (s) => s
    .replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
    .replace(/(^|[\s(])_([^_\n]+?)_(?=[\s.,!?)]|$)/g, '$1<i>$2</i>')
    .replace(/(^|[\s(])\*([^*\n]+?)\*(?=[\s.,!?)]|$)/g, '$1<i>$2</i>');
  let html = '';
  let inList = false;
  for (const line of esc(src).split('\n')) {
    const m = /^\s*(?:[-*•]|\d+[.)])\s+(.*)$/.exec(line);
    if (m) {
      if (!inList) { html += '<ul>'; inList = true; }
      html += `<li>${inline(m[1])}</li>`;
      continue;
    }
    if (inList) { html += '</ul>'; inList = false; }
    if (line.trim()) html += `<p>${inline(line)}</p>`;
  }
  if (inList) html += '</ul>';
  return html;
}

async function api(path, body = {}) {
  const res = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ now: localNow(), exclude: doneToday(), ...body }),
  });
  let data = {};
  try { data = await res.json(); } catch (e) { /* ignore */ }
  if (!res.ok) throw new Error(data.error || `Something went wrong (${res.status})`);
  return data;
}

async function loadBrain() {
  const res = await fetch('/api/brain?now=' + encodeURIComponent(localNow()));
  if (!res.ok) throw new Error('Could not load your brain');
  S.brain = await res.json();
  return S.brain;
}

/* Titles of suggestions you've marked done today (so they don't come back). */
function doneToday() {
  const d = store('done') || {};
  return d.date === todayKey() ? d.titles : [];
}
function markDoneToday(title) {
  const titles = doneToday();
  titles.push(title);
  store('done', { date: todayKey(), titles: titles.slice(-50) });
}

/* ------------------------------------------------------------------ */
/* Toasts, sound, confetti                                             */
/* ------------------------------------------------------------------ */

function toast(msg, { big = false, ms = 3600 } = {}) {
  const el = document.createElement('div');
  el.className = 'toast' + (big ? ' big' : '');
  el.textContent = msg;
  $('#toasts').appendChild(el);
  setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 350); }, ms);
}

let audioCtx = null;
function chime(kind = 'done') {
  if (S.brain && !S.brain.settings.sound) return;
  try {
    audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
    const notes = kind === 'done' ? [659.25, 783.99, 1046.5, 1318.5] : [523.25, 659.25];
    notes.forEach((f, i) => {
      const o = audioCtx.createOscillator();
      const g = audioCtx.createGain();
      o.type = 'sine';
      o.frequency.value = f;
      const t = audioCtx.currentTime + i * 0.16;
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(0.25, t + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t + 0.5);
      o.connect(g).connect(audioCtx.destination);
      o.start(t);
      o.stop(t + 0.55);
    });
  } catch (e) { /* no audio available */ }
}

const Confetti = (() => {
  const canvas = $('#confetti');
  const ctx = canvas.getContext('2d');
  const colors = ['#6d5dfc', '#ff7ab6', '#ffd166', '#1fb57a', '#4cc9f0', '#ff9f43'];
  let parts = [];
  let raf = null;

  function resize() {
    canvas.width = innerWidth * devicePixelRatio;
    canvas.height = innerHeight * devicePixelRatio;
  }
  function frame() {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    parts = parts.filter((p) => p.y < canvas.height + 40 && p.life > 0);
    for (const p of parts) {
      p.vy += 0.18 * devicePixelRatio;
      p.vx *= 0.99;
      p.x += p.vx;
      p.y += p.vy;
      p.rot += p.vr;
      p.life -= 1;
      ctx.save();
      ctx.translate(p.x, p.y);
      ctx.rotate(p.rot);
      ctx.fillStyle = p.color;
      if (p.emoji) {
        ctx.font = `${p.size * 2.4}px serif`;
        ctx.fillText(p.emoji, 0, 0);
      } else {
        ctx.fillRect(-p.size / 2, -p.size / 4, p.size, p.size / 2);
      }
      ctx.restore();
    }
    raf = parts.length ? requestAnimationFrame(frame) : (ctx.clearRect(0, 0, canvas.width, canvas.height), null);
  }
  function burst(power = 1, emoji = null) {
    if (S.brain && !S.brain.settings.celebrations) return;
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    resize();
    const count = Math.round(90 * power);
    const dpr = devicePixelRatio;
    for (let i = 0; i < count; i++) {
      const fromLeft = i % 2 === 0;
      parts.push({
        x: fromLeft ? canvas.width * 0.1 : canvas.width * 0.9,
        y: canvas.height * 0.75,
        vx: (fromLeft ? 1 : -1) * (4 + Math.random() * 9) * dpr,
        vy: -(9 + Math.random() * 11) * dpr * Math.min(1.4, 0.8 + power / 3),
        size: (6 + Math.random() * 7) * dpr,
        rot: Math.random() * 6,
        vr: (Math.random() - 0.5) * 0.3,
        color: colors[i % colors.length],
        emoji: emoji && i % 6 === 0 ? emoji : null,
        life: 260,
      });
    }
    if (!raf) raf = requestAnimationFrame(frame);
  }
  addEventListener('resize', resize);
  return { burst };
})();

/* ------------------------------------------------------------------ */
/* Theme & tabs                                                        */
/* ------------------------------------------------------------------ */

function applyTheme(theme) {
  if (theme === 'light' || theme === 'dark') document.documentElement.dataset.theme = theme;
  else delete document.documentElement.dataset.theme;
}

function showTab(name) {
  $$('.tab').forEach((t) => t.classList.toggle('active', t.dataset.tab === name));
  $$('.view').forEach((v) => v.classList.toggle('active', v.id === 'view-' + name));
  store('tab', name);
  if (name === 'chat') {
    scrollChat();
    if (matchMedia('(min-width: 721px)').matches) $('#chatText').focus();
  }
  window.scrollTo({ top: 0 });
}

/* ------------------------------------------------------------------ */
/* Header                                                              */
/* ------------------------------------------------------------------ */

function partOfDay() {
  const h = new Date().getHours();
  if (h >= 5 && h < 12) return 'Good morning';
  if (h >= 12 && h < 17) return 'Good afternoon';
  if (h >= 17 && h < 22) return 'Good evening';
  return 'Hello, night owl';
}

function renderHeader() {
  const b = S.brain;
  const name = b.profile.name;
  $('#greeting').textContent = `${partOfDay()}${name ? ', ' + name : ''} 👋`;
  $('#levelChip').textContent = `⭐ Lv ${b.stats.level}`;
  tickClock();
}

function tickClock() {
  const d = new Date();
  $('#clock').textContent = d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  if (!S.brain) return;
  const st = S.brain.state;
  const feel = { high: '⚡ high energy', tired: '😴 tired', normal: '' }[st.energy];
  const flags = { short: '⏱️ 15 mins', behind: '🏃 behind', overwhelmed: '🫠 overwhelmed' };
  const bits = [d.toLocaleDateString([], { weekday: 'long' }), d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })];
  if (feel) bits.push(feel);
  st.flags.forEach((f) => bits.push(flags[f]));
  $('#nowLine').textContent = bits.join(' · ');
}

/* ------------------------------------------------------------------ */
/* Home: What now?                                                     */
/* ------------------------------------------------------------------ */

function renderSuggestion(s, { flash = false } = {}) {
  S.suggestion = s;
  const box = $('#suggestion');
  box.classList.remove('hidden');
  $('#sEmoji').textContent = s.emoji || '✨';
  $('#sTitle').textContent = s.title;
  $('#sDetail').textContent = s.detail;
  $('#sReasons').innerHTML = (s.reasons || []).map((r) => `<li>${esc(r)}</li>`).join('');
  const start = $('#sStart');
  if (s.minutes) {
    start.classList.remove('hidden');
    start.textContent = `▶ Start ${s.minutes}-min timer`;
  } else {
    start.classList.add('hidden');
  }
  $('#sNext').textContent = s.total > 1 ? `↻ Something else (${s.index + 1}/${s.total})` : '↻ Something else';
  if (flash) {
    box.classList.remove('flash');
    void box.offsetWidth; // restart animation
    box.classList.add('flash');
  }
  renderNowNext(s);
}

async function whatNow(skip = 0) {
  const btn = $('#whatNowBtn');
  btn.classList.add('thinking');
  S.skip = skip;
  try {
    const s = await api('/api/whatnow', { skip });
    await new Promise((r) => setTimeout(r, 250)); // a little "thinking" moment
    renderSuggestion(s, { flash: true });
  } catch (e) {
    toast('⚠️ ' + e.message);
  } finally {
    btn.classList.remove('thinking');
  }
}

async function suggestionDone() {
  const s = S.suggestion;
  if (!s) return;
  if (s.kind === 'habit' && s.habit_id) {
    const h = S.brain.habits.find((x) => x.id === s.habit_id);
    if (h && !h.done_today) await toggleHabit(s.habit_id);
  } else {
    markDoneToday(s.title);
    if (s.minutes && ['goal', 'routine', 'prepare', 'plan', 'reset'].includes(s.kind)) {
      await logSession(s.minutes, s.title, s.goal_id, 'done');
    }
    Confetti.burst(0.6);
    toast('🎉 Nice work! On to the next thing.');
  }
  await whatNow(0);
}

function renderNowNext(s) {
  const cur = s.current_block;
  const nxt = s.next_block;
  $('#nowNext').innerHTML = `
    <div class="nn"><small>Now</small><b>${cur ? esc(cur.emoji + ' ' + cur.title) : '🌤️ Free time'}</b>
      <span>${cur ? esc(cur.time) : 'Nothing scheduled right now'}</span></div>
    <div class="nn"><small>Next</small><b>${nxt ? esc(nxt.emoji + ' ' + nxt.title) : '🌙 All done for today'}</b>
      <span>${nxt ? esc(nxt.time) : 'No more routine blocks today'}</span></div>`;
}

/* ------------------------------------------------------------------ */
/* Home: status toggles                                                */
/* ------------------------------------------------------------------ */

function renderToggles() {
  const st = S.brain.state;
  $$('#energyToggles .toggle').forEach((b) => b.classList.toggle('on', b.dataset.energy === st.energy));
  $$('#flagToggles .toggle').forEach((b) => b.classList.toggle('on', st.flags.includes(b.dataset.flag)));
  tickClock();
}

async function changeState(body, button) {
  if (button) {
    button.classList.remove('bump');
    void button.offsetWidth;
    button.classList.add('bump');
  }
  try {
    const res = await api('/api/state', body);
    S.brain.state = res.state;
    renderToggles();
    renderSuggestion(res.whatnow, { flash: true });
    toast('🧠 Recalculated: ' + res.whatnow.title, { ms: 2600 });
  } catch (e) {
    toast('⚠️ ' + e.message);
  }
}

/* ------------------------------------------------------------------ */
/* Habits                                                              */
/* ------------------------------------------------------------------ */

function streakText(h) {
  if (h.streak >= 2) return `🔥 ${h.streak}-day streak`;
  if (h.streak === 1) return '🔥 1 day — keep going!';
  return h.best ? `Best: ${h.best} days` : 'Start a streak today';
}

function renderHomeHabits() {
  const habits = S.brain.habits;
  const done = habits.filter((h) => h.done_today).length;
  $('#habitCount').textContent = `${done}/${habits.length}`;
  const grid = $('#homeHabits');
  if (!habits.length) {
    grid.innerHTML = '<div class="empty">No habits yet — add some in Settings ✨</div>';
    return;
  }
  grid.innerHTML = habits.map((h) => `
    <button class="habit-tile ${h.done_today ? 'done' : ''}" data-habit="${esc(h.id)}" aria-pressed="${h.done_today}">
      <span class="h-check">${h.done_today ? '✓' : ''}</span>
      <span class="h-emoji">${esc(h.emoji)}</span>
      <span class="h-name">${esc(h.name)}</span>
      <span class="h-streak">${esc(streakText(h))}</span>
    </button>`).join('');
}

function renderHabitsTab() {
  const { habits, stats } = S.brain;
  const pct = Math.round((stats.level_progress / stats.level_size) * 100);
  $('#levelCard').innerHTML = `
    <div class="level-badge">Lv${stats.level}</div>
    <div class="level-info">
      <h3>${esc(stats.level_title)} · ${stats.points} points</h3>
      <div class="bar" style="margin-top:8px"><div class="bar-fill" style="width:${pct}%"></div></div>
      <div class="muted small" style="margin-top:4px">${stats.level_size - stats.level_progress} points to level ${stats.level + 1} · +10 per habit, +1 per focus minute</div>
      <div class="stats-row">
        <span>✅ <b>${stats.habits_done_today}/${stats.habits_total}</b> habits today</span>
        <span>⏱️ <b>${stats.focus_minutes_today}</b> focus mins today</span>
        <span>🧠 <b>${stats.focus_minutes}</b> focus mins total</span>
        <span>📅 <b>${stats.checkins}</b> check-ins</span>
      </div>
    </div>`;
  $('#habitList').innerHTML = habits.length ? habits.map((h) => `
    <div class="habit-row ${h.done_today ? 'done' : ''}">
      <button class="check-btn" data-habit="${esc(h.id)}" aria-label="Mark ${esc(h.name)} done">${h.done_today ? '✓' : esc(h.emoji)}</button>
      <div class="meta">
        <b>${esc(h.name)}</b>
        <div class="week">${h.week.map((d) => `<i class="${d.done ? 'on' : ''}" title="${esc(d.date)}">${esc(d.label)}</i>`).join('')}</div>
      </div>
      <div class="streak-num"><b>${h.streak}🔥</b><small>best ${h.best} · ${h.total} total</small></div>
    </div>`).join('') : '<div class="empty">No habits yet — add some in Settings ✨</div>';
  $('#badges').innerHTML = stats.badges.map((b) => `
    <div class="badge ${b.earned ? '' : 'locked'}" title="${esc(b.how)}">
      <div class="b-emoji">${esc(b.emoji)}</div><b>${esc(b.name)}</b><small>${esc(b.how)}</small>
    </div>`).join('');
}

async function toggleHabit(id) {
  try {
    const res = await api('/api/habits/toggle', { habit_id: id });
    const idx = S.brain.habits.findIndex((h) => h.id === id);
    if (idx >= 0) S.brain.habits[idx] = res.habit;
    S.brain.stats = res.stats;
    renderHomeHabits();
    renderHabitsTab();
    renderHeader();
    if (res.completed) {
      $$(`[data-habit="${CSS.escape(id)}"]`).forEach((el) => el.closest('.habit-tile, .habit-row')?.classList.add('pop'));
      chime('tick');
      celebrateHabit(res);
    } else {
      toast(`↩️ Unchecked ${res.habit.name}`, { ms: 2000 });
    }
    if (S.suggestion) renderSuggestion(res.whatnow);
  } catch (e) {
    toast('⚠️ ' + e.message);
  }
}

function celebrateHabit(res) {
  const h = res.habit;
  if (res.milestone) {
    Confetti.burst(2.2, '🔥');
    toast(`🔥 ${res.milestone}-DAY STREAK on “${h.name}”! Incredible!`, { big: true, ms: 5000 });
  } else if (res.all_done) {
    Confetti.burst(2, '🌟');
    toast('🌟 Every habit done today — perfect day!', { big: true, ms: 5000 });
  } else {
    Confetti.burst(0.9, h.emoji);
    const msgs = ['Nice! ✨', 'Boom! 💥', 'Look at you go! 🚀', 'Streak saved! 🔥', 'Yes! 🙌', 'One more brick in the wall 🧱'];
    toast(`${msgs[Math.floor(Math.random() * msgs.length)]} ${h.name} — ${h.streak}-day streak`);
  }
  (res.new_badges || []).forEach((b, i) => setTimeout(() => toast(`🏅 Badge unlocked: ${b.emoji} ${b.name}!`, { big: true, ms: 5000 }), 700 * (i + 1)));
}

/* ------------------------------------------------------------------ */
/* Timer & stopwatch                                                   */
/* ------------------------------------------------------------------ */

const RING = 2 * Math.PI * 52;
const Timer = {
  s: { mode: 'timer', duration: 1500, remaining: 1500, endAt: 0, running: false, done: false,
       label: 'Focus session', goalId: null, swStart: 0, swElapsed: 0 },

  init() {
    const saved = store('timer');
    const def = (S.brain?.settings.focus_minutes || 25) * 60;
    this.s.duration = this.s.remaining = def;
    if (saved && typeof saved === 'object') Object.assign(this.s, saved);
    $('#ringFg').style.strokeDasharray = RING;
    this.syncMode();
    if (this.s.mode === 'timer' && this.s.running && this.s.endAt <= Date.now()) this.finish();
    this.render();
    setInterval(() => this.tick(), 250);
  },
  save() { store('timer', this.s); },

  fmt(sec) {
    sec = Math.max(0, Math.round(sec));
    const h = Math.floor(sec / 3600);
    const m = Math.floor((sec % 3600) / 60);
    const s = sec % 60;
    const p = (n) => String(n).padStart(2, '0');
    return h ? `${h}:${p(m)}:${p(s)}` : `${p(m)}:${p(s)}`;
  },
  left() { return this.s.running ? Math.max(0, (this.s.endAt - Date.now()) / 1000) : this.s.remaining; },
  elapsedSw() { return (this.s.swElapsed + (this.s.running ? Date.now() - this.s.swStart : 0)) / 1000; },

  tick() {
    if (this.s.mode === 'timer' && this.s.running && Date.now() >= this.s.endAt) this.finish();
    this.render();
  },

  render() {
    const s = this.s;
    const card = $('#timerCard');
    let text;
    let progress;
    let sub;
    if (s.mode === 'timer') {
      const left = this.left();
      text = this.fmt(Math.ceil(left));
      progress = s.duration ? 1 - left / s.duration : 0;
      sub = s.done ? 'done! 🎉' : s.running ? 'focus…' : (left < s.duration ? 'paused' : `${Math.round(s.duration / 60)} min`);
    } else {
      const el = this.elapsedSw();
      text = this.fmt(el);
      progress = (el % 3600) / 3600;
      sub = s.running ? 'counting up…' : (el ? 'paused' : 'ready');
    }
    $('#timerTime').textContent = text;
    $('#timerSub').textContent = sub;
    $('#timerLabel').textContent = s.label || 'Focus session';
    $('#ringFg').style.strokeDashoffset = RING * (1 - Math.min(1, Math.max(0, progress)));
    $('#barFill').style.width = `${Math.min(100, Math.max(0, progress * 100))}%`;
    card.classList.toggle('running', s.running);
    card.classList.toggle('done', s.done && s.mode === 'timer');
    $('#timerStart').textContent = s.running ? '⏸ Pause' : (s.mode === 'timer' && s.remaining < s.duration && !s.done ? '▶ Resume' : '▶ Start');
    $('#swLog').classList.toggle('hidden', !(s.mode === 'stopwatch' && this.elapsedSw() >= 60));
    $$('#presets [data-min]').forEach((b) => b.classList.toggle('active', s.mode === 'timer' && +b.dataset.min * 60 === s.duration));
    document.title = s.running ? `${text} · ${s.label || 'Lil Brain'}` : 'Lil Brain';
  },

  syncMode() {
    $$('.seg-btn').forEach((b) => b.classList.toggle('active', b.dataset.mode === this.s.mode));
    $('#presets').classList.toggle('hidden', this.s.mode !== 'timer');
  },

  setMode(mode) {
    if (this.s.running) { toast('Pause the clock first ⏸'); return; }
    this.s.mode = mode;
    this.s.done = false;
    this.syncMode();
    this.save();
    this.render();
  },

  startPause() {
    const s = this.s;
    if (!s.running && 'Notification' in window && Notification.permission === 'default') {
      Notification.requestPermission().catch(() => {});
    }
    if (s.mode === 'timer') {
      if (s.running) {
        s.remaining = this.left();
        s.running = false;
      } else {
        if (s.done || s.remaining <= 0) s.remaining = s.duration;
        s.done = false;
        s.endAt = Date.now() + s.remaining * 1000;
        s.running = true;
      }
    } else if (s.running) {
      s.swElapsed += Date.now() - s.swStart;
      s.running = false;
    } else {
      s.swStart = Date.now();
      s.running = true;
    }
    this.save();
    this.render();
  },

  reset() {
    const s = this.s;
    s.running = false;
    s.done = false;
    if (s.mode === 'timer') s.remaining = s.duration;
    else { s.swElapsed = 0; s.swStart = 0; }
    this.save();
    this.render();
  },

  setMinutes(min) {
    if (this.s.mode !== 'timer') return;
    min = Math.max(1, Math.min(180, min));
    if (this.s.running) {
      const delta = min * 60 - this.s.duration;
      this.s.endAt += delta * 1000;
      if (this.s.endAt <= Date.now()) this.s.endAt = Date.now() + 1000;
    } else {
      this.s.remaining = min * 60;
    }
    this.s.duration = min * 60;
    this.s.done = false;
    this.save();
    this.render();
  },

  load(minutes, label, goalId) {
    Object.assign(this.s, { mode: 'timer', duration: minutes * 60, remaining: minutes * 60, running: false,
      done: false, label: label || 'Focus session', goalId: goalId || null });
    this.syncMode();
    this.startPause();
    showTab('home');
    setTimeout(() => $('#timerCard').scrollIntoView({ behavior: 'smooth', block: 'center' }), 60);
    toast(`⏱️ ${minutes}-minute timer started. You've got this!`, { ms: 2600 });
  },

  finish() {
    const s = this.s;
    s.running = false;
    s.remaining = 0;
    s.done = true;
    this.save();
    chime('done');
    Confetti.burst(1.6, '⏰');
    const mins = Math.round(s.duration / 60);
    toast(`⏰ Time's up! ${mins} focused minutes on “${s.label}”. Take a breather.`, { big: true, ms: 6000 });
    if (document.hidden && 'Notification' in window && Notification.permission === 'granted') {
      try { new Notification('Lil Brain ⏰', { body: `Time's up! ${mins} minutes of ${s.label}.`, icon: '/icon.svg' }); } catch (e) { /* ignore */ }
    }
    logSession(mins, s.label, s.goalId, 'timer');
  },

  logStopwatch() {
    const mins = Math.round(this.elapsedSw() / 60);
    if (mins < 1) return;
    logSession(mins, this.s.label, this.s.goalId, 'stopwatch');
    toast(`💾 Logged ${mins} minutes. Nice!`);
    Confetti.burst(0.8);
    this.reset();
  },
};

async function logSession(minutes, title, goalId, kind) {
  try {
    const res = await api('/api/session', { minutes, title, goal_id: goalId, kind });
    S.brain.stats = res.stats;
    renderHabitsTab();
    renderHeader();
    (res.new_badges || []).forEach((b, i) => setTimeout(() => toast(`🏅 Badge unlocked: ${b.emoji} ${b.name}!`, { big: true, ms: 5000 }), 900 * (i + 1)));
  } catch (e) {
    toast('⚠️ Could not save the session: ' + e.message);
  }
}

/* ------------------------------------------------------------------ */
/* Chat                                                                */
/* ------------------------------------------------------------------ */

function modeLabel() {
  const st = S.brain.settings;
  if (st.ai_mode === 'claude') return `✨ Claude · ${st.claude_model}`;
  if (st.ai_mode === 'ollama') return `🦙 Ollama · ${st.ollama_model}`;
  return '🧠 Offline coach · add an AI in Settings for deeper chats';
}

function msgHtml(m) {
  const timer = m.timer ? `<button class="btn small timer-btn" data-timer="${m.timer.minutes}" data-label="${esc(m.timer.label)}">▶ Start ${m.timer.minutes}-min timer</button>` : '';
  const when = m.ts ? new Date(m.ts).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }) : '';
  const src = m.role === 'assistant' ? `<span class="src">${esc(when)}${m.source && m.source !== 'offline' ? ' · ' + esc(m.source) : ''}</span>` : '';
  return `<div class="msg ${m.role}">${m.role === 'user' ? `<p>${esc(m.content).replace(/\n/g, '<br>')}</p>` : md(m.content)}${timer}${src}</div>`;
}

function renderChat() {
  $('#chatMode').textContent = modeLabel();
  const log = $('#chatLog');
  const convo = S.brain.conversations;
  if (!convo.length) {
    const name = S.brain.profile.name;
    log.innerHTML = msgHtml({ role: 'assistant', content: `Hi${name ? ' ' + name : ''}! 👋 I'm your Lil Brain. I know your goals, routine and habits.\n\nTell me how you're feeling or ask **“What should I do now?”** — I'll tailor everything to you.` });
  } else {
    log.innerHTML = convo.map(msgHtml).join('');
  }
  scrollChat();
}

function scrollChat() {
  const log = $('#chatLog');
  requestAnimationFrame(() => { log.scrollTop = log.scrollHeight; });
}

function addNote(text, warn = false) {
  const el = document.createElement('div');
  el.className = 'note' + (warn ? ' warn' : '');
  el.textContent = text;
  $('#chatLog').appendChild(el);
}

async function sendChat(text) {
  text = text.trim();
  if (!text || S.sending) return;
  S.sending = true;
  const log = $('#chatLog');
  if (!S.brain.conversations.length) log.innerHTML = '';
  const userMsg = { role: 'user', content: text, ts: new Date().toISOString() };
  S.brain.conversations.push(userMsg);
  log.insertAdjacentHTML('beforeend', msgHtml(userMsg));
  log.insertAdjacentHTML('beforeend', '<div class="msg assistant typing" id="typing"><span></span><span></span><span></span></div>');
  scrollChat();
  $('#chatText').value = '';
  autoGrow();
  try {
    const res = await api('/api/chat', { message: text });
    $('#typing')?.remove();
    if (res.status_note) addNote('🧠 ' + res.status_note);
    if (res.notice) addNote('⚠️ ' + res.notice, true);
    (res.remembered || []).forEach((r) => addNote('💭 Saved to memory: ' + r));
    S.brain.conversations.push(res.message);
    log.insertAdjacentHTML('beforeend', msgHtml(res.message));
    S.brain.state = res.state;
    S.brain.memories = res.memories;
    renderToggles();
    if (S.suggestion) renderSuggestion(res.whatnow); else renderNowNext(res.whatnow);
    if (!S.dirty) { loadDraft(); renderMemories(); }
  } catch (e) {
    $('#typing')?.remove();
    addNote('⚠️ ' + e.message, true);
  } finally {
    S.sending = false;
    scrollChat();
  }
}

function autoGrow() {
  const ta = $('#chatText');
  ta.style.height = 'auto';
  ta.style.height = Math.min(160, ta.scrollHeight) + 'px';
}

/* ------------------------------------------------------------------ */
/* Settings                                                            */
/* ------------------------------------------------------------------ */

const DAY_LETTERS = ['M', 'T', 'W', 'T', 'F', 'S', 'S'];
const PRIORITIES = [[1, '🔥 Top priority'], [2, '⭐ Important'], [3, '🌱 Someday']];

function uid() { return Math.random().toString(16).slice(2, 12); }

function loadDraft() {
  const b = S.brain;
  S.draft = JSON.parse(JSON.stringify({
    profile: b.profile, goals: b.goals, memories: b.memories, settings: b.settings,
    routine: b.routine.map(({ id, start, end, title, type, days }) => ({ id, start, end, title, type, days })),
    habits: b.habits.map(({ id, name, emoji, minutes }) => ({ id, name, emoji, minutes })),
  }));
  S.newKey = null;
  setDirty(false);
}

function setDirty(on) {
  S.dirty = on;
  $('#saveBar').classList.toggle('hidden', !on);
}

function renderSettings() {
  const d = S.draft;
  $('#pName').value = d.profile.name || '';
  $('#pAbout').value = d.profile.about || '';
  renderGoals();
  renderRoutine();
  renderHabitEditor();
  renderMemories();
  renderAi();
  $('#focusMinutes').value = d.settings.focus_minutes;
  $('#soundOn').checked = !!d.settings.sound;
  $('#celebrateOn').checked = !!d.settings.celebrations;
  $('#themeSel').value = store('theme') || 'auto';
  $('#phoneOn').checked = !!d.settings.phone_access;
  const ph = S.brain.phone;
  $('#phoneInfo').innerHTML = ph.enabled
    ? `<b>Phone access is on.</b> On your phone (connected to the same Wi-Fi), open:<br><code>${esc(ph.url)}</code><br><span class="muted small">Keep this link private — it works like a key. Tip: use your browser's “Add to Home Screen” for an app icon.</span>`
    : (d.settings.phone_access ? '<span class="muted small">Restart Lil Brain (close its window and open it again) and your phone link will appear here.</span>' : '');
}

function renderGoals() {
  const box = $('#goalsEditor');
  if (!S.draft.goals.length) { box.innerHTML = '<div class="empty">No goals yet. Add your first one! 🎯</div>'; return; }
  box.innerHTML = S.draft.goals.map((g, i) => `
    <div class="ed-row goal-row" data-i="${i}">
      <label class="g-title" style="margin:0"><span class="mini-label">Goal</span><input data-f="title" value="${esc(g.title)}" placeholder="e.g. Pass my exam" maxlength="160"></label>
      <label style="margin:0"><span class="mini-label">Why it matters</span><input data-f="why" value="${esc(g.why)}" placeholder="Why it matters" maxlength="300"></label>
      <label style="margin:0"><span class="mini-label">Next small step</span><input data-f="next_step" value="${esc(g.next_step)}" placeholder="Next small step" maxlength="300"></label>
      <label style="margin:0"><span class="mini-label">Priority</span><select data-f="priority">${PRIORITIES.map(([v, l]) => `<option value="${v}" ${+g.priority === v ? 'selected' : ''}>${l}</option>`).join('')}</select></label>
      <button class="del" data-del="goals" title="Remove goal" aria-label="Remove goal">✕</button>
    </div>`).join('');
}

function renderRoutine() {
  const box = $('#routineEditor');
  const types = S.brain.block_types;
  if (!S.draft.routine.length) { box.innerHTML = '<div class="empty">No routine yet. Add blocks or paste your day as text. 🗓️</div>'; return; }
  box.innerHTML = S.draft.routine.map((b, i) => `
    <div class="ed-row routine-row" data-i="${i}">
      <label style="margin:0"><span class="mini-label">Start</span><input type="time" data-f="start" value="${esc(b.start)}"></label>
      <label style="margin:0"><span class="mini-label">End</span><input type="time" data-f="end" value="${esc(b.end)}"></label>
      <label class="r-title" style="margin:0"><span class="mini-label">Activity</span><input data-f="title" value="${esc(b.title)}" placeholder="What happens" maxlength="120"></label>
      <label style="margin:0"><span class="mini-label">Type</span><select data-f="type">${Object.entries(types).map(([k, v]) => `<option value="${k}" ${b.type === k ? 'selected' : ''}>${v.emoji} ${v.label}</option>`).join('')}</select></label>
      <div class="days" title="Days (none = every day)">${DAY_LETTERS.map((l, d) => `<button type="button" data-day="${d}" class="${(b.days || []).includes(d) ? 'on' : ''}" aria-label="${['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'][d]}">${l}</button>`).join('')}</div>
      <button class="del" data-del="routine" title="Remove block" aria-label="Remove block">✕</button>
    </div>`).join('');
}

function renderHabitEditor() {
  const box = $('#habitsEditor');
  if (!S.draft.habits.length) { box.innerHTML = '<div class="empty">No habits yet. Add one! 🔥</div>'; return; }
  box.innerHTML = S.draft.habits.map((h, i) => `
    <div class="ed-row habit-ed-row" data-i="${i}">
      <input data-f="emoji" value="${esc(h.emoji)}" maxlength="8" aria-label="Emoji" style="text-align:center;font-size:1.3rem">
      <input data-f="name" value="${esc(h.name)}" placeholder="e.g. Drink water" maxlength="100" aria-label="Habit">
      <label class="h-min" style="margin:0"><span class="mini-label">Minutes</span><input type="number" min="1" max="180" data-f="minutes" value="${esc(h.minutes)}" aria-label="Minutes it takes"></label>
      <button class="del" data-del="habits" title="Remove habit" aria-label="Remove habit">✕</button>
    </div>`).join('');
}

function renderMemories() {
  const box = $('#memoryEditor');
  if (!S.draft.memories.length) { box.innerHTML = '<div class="empty">Nothing yet. Try saying “remember that I work best in the mornings” in chat.</div>'; return; }
  box.innerHTML = S.draft.memories.map((m, i) => `
    <div class="ed-row memory-row" data-i="${i}">
      <input data-f="text" value="${esc(m.text)}" maxlength="400" aria-label="Memory">
      <button class="del" data-del="memories" title="Forget this" aria-label="Forget this">✕</button>
    </div>`).join('');
}

function renderAi() {
  const st = S.draft.settings;
  $$('input[name="aimode"]').forEach((r) => { r.checked = r.value === st.ai_mode; });
  $$('.mode-panel').forEach((p) => p.classList.toggle('show', p.id === 'panel-' + st.ai_mode));
  $('#claudeModel').value = st.claude_model;
  $('#ollamaUrl').value = st.ollama_url;
  $('#ollamaModel').value = st.ollama_model;
  const live = S.brain.settings;
  let keyMsg;
  if (S.newKey === '') keyMsg = '🗑️ Key will be removed when you save.';
  else if (S.newKey) keyMsg = '💾 New key will be saved when you press Save.';
  else if (live.api_key_from_env) keyMsg = '✅ Using the key from your ANTHROPIC_API_KEY environment variable.';
  else if (live.api_key_set) keyMsg = `✅ Key saved (${live.api_key_hint}). Type a new one to replace it.`;
  else keyMsg = 'No key saved yet.';
  $('#keyStatus').textContent = keyMsg;
  $('#removeKey').classList.toggle('hidden', !live.api_key_set || live.api_key_from_env);
  const lib = live.anthropic || {};
  $('#libStatus').textContent = lib.state === 'ready' ? '✅ Claude library installed.'
    : lib.state === 'installing' ? '⏳ Installing the Claude library (first run only)…'
    : lib.state === 'failed' ? '⚠️ ' + lib.detail : '';
}

/** Parse routine lines like "07:00-07:30 Morning walk" or "7am - 8am Gym". */
function parseTime(str) {
  const m = /^\s*(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?\s*$/i.exec(str || '');
  if (!m) return null;
  let h = +m[1];
  const min = +(m[2] || 0);
  const ap = (m[3] || '').toLowerCase().replace(/\./g, '');
  if (ap === 'pm' && h < 12) h += 12;
  if (ap === 'am' && h === 12) h = 0;
  if (h > 23 || min > 59) return null;
  return `${String(h).padStart(2, '0')}:${String(min).padStart(2, '0')}`;
}

function guessType(title) {
  const t = title.toLowerCase();
  const rules = [
    ['sleep', /sleep|bed|nap time/], ['meal', /breakfast|lunch|dinner|meal|eat|snack|cook/],
    ['health', /gym|exercise|workout|walk|run|yoga|stretch|sport|swim|cycle|meditat/],
    ['learning', /study|learn|read|course|class|lecture|revision|revise|practice|practise/],
    ['admin', /email|admin|chores|clean|laundry|errand|bills|plan/], ['rest', /break|rest|relax|chill|nap/],
    ['social', /family|friends|call|social|date|kids/], ['focus', /work|focus|deep|project|code|write|job|office/],
  ];
  for (const [type, re] of rules) if (re.test(t)) return type;
  return 'other';
}

function parseRoutineText(text) {
  const out = [];
  for (const raw of text.split('\n')) {
    const line = raw.trim();
    if (!line) continue;
    const m = /^([\d:.]+\s*(?:am|pm|a\.m\.|p\.m\.)?)\s*(?:-|–|—|to)\s*([\d:.]+\s*(?:am|pm|a\.m\.|p\.m\.)?)\s*[-–—:|,]?\s*(.+)$/i.exec(line)
      || /^([\d:.]+\s*(?:am|pm|a\.m\.|p\.m\.)?)()\s*[-–—:|,]?\s*(.+)$/i.exec(line);
    if (!m) continue;
    const start = parseTime(m[1]);
    if (!start) continue;
    let end = parseTime(m[2]);
    if (!end) {
      const [h, mi] = start.split(':').map(Number);
      const e = (h * 60 + mi + 30) % 1440;
      end = `${String(Math.floor(e / 60)).padStart(2, '0')}:${String(e % 60).padStart(2, '0')}`;
    }
    const title = m[3].trim();
    out.push({ id: uid(), start, end, title, type: guessType(title), days: [] });
  }
  return out;
}

async function saveSettings() {
  const d = S.draft;
  const body = { profile: d.profile, goals: d.goals, routine: d.routine, habits: d.habits, memories: d.memories, settings: d.settings };
  if (S.newKey !== null) body.api_key = S.newKey;
  const btn = $('#saveBtn');
  btn.disabled = true;
  try {
    S.brain = await api('/api/settings', body);
    $('#apiKey').value = '';
    loadDraft();
    renderAll();
    toast('✅ Saved! Your lil brain is updated.');
    return true;
  } catch (e) {
    toast('⚠️ ' + e.message, { ms: 6000 });
    return false;
  } finally {
    btn.disabled = false;
  }
}

/* ------------------------------------------------------------------ */
/* Rendering everything                                                */
/* ------------------------------------------------------------------ */

function renderAll() {
  renderHeader();
  renderToggles();
  renderHomeHabits();
  renderHabitsTab();
  renderChat();
  if (S.suggestion) renderSuggestion(S.brain.whatnow); else renderNowNext(S.brain.whatnow);
  if (!S.dirty) renderSettings();
}

async function refresh() {
  try {
    await loadBrain();
    renderHeader();
    renderToggles();
    renderHomeHabits();
    renderHabitsTab();
    renderNowNext(S.suggestion ? S.suggestion : S.brain.whatnow);
    $('#chatMode').textContent = modeLabel();
    if (!S.dirty) { loadDraft(); renderSettings(); }
  } catch (e) { /* server may be restarting; try again later */ }
}

/* ------------------------------------------------------------------ */
/* Event wiring                                                        */
/* ------------------------------------------------------------------ */

function wire() {
  $('#tabs').addEventListener('click', (e) => {
    const t = e.target.closest('.tab');
    if (t) showTab(t.dataset.tab);
  });
  document.addEventListener('click', (e) => {
    const go = e.target.closest('[data-goto]');
    if (go) {
      showTab(go.dataset.goto);
      if (go.dataset.section) setTimeout(() => $('#sec-' + go.dataset.section)?.scrollIntoView({ behavior: 'smooth' }), 50);
    }
    const hb = e.target.closest('[data-habit]');
    if (hb) toggleHabit(hb.dataset.habit);
    const tb = e.target.closest('[data-timer]');
    if (tb) Timer.load(+tb.dataset.timer, tb.dataset.label);
  });

  // What now?
  $('#whatNowBtn').addEventListener('click', () => whatNow(0));
  $('#sNext').addEventListener('click', () => whatNow(S.skip + 1));
  $('#sDone').addEventListener('click', suggestionDone);
  $('#sStart').addEventListener('click', () => {
    const s = S.suggestion;
    if (s && s.minutes) Timer.load(s.minutes, s.title.replace(/^[^\p{L}\p{N}“]+/u, ''), s.goal_id);
  });

  // Status toggles
  $('#energyToggles').addEventListener('click', (e) => {
    const b = e.target.closest('[data-energy]');
    if (b) changeState({ energy: b.dataset.energy }, b);
  });
  $('#flagToggles').addEventListener('click', (e) => {
    const b = e.target.closest('[data-flag]');
    if (b) changeState({ toggle: b.dataset.flag }, b);
  });
  $('#resetState').addEventListener('click', () => changeState({ reset: true }));

  // Timer
  $('#timerStart').addEventListener('click', () => Timer.startPause());
  $('#timerReset').addEventListener('click', () => Timer.reset());
  $('#swLog').addEventListener('click', () => Timer.logStopwatch());
  $$('.seg-btn').forEach((b) => b.addEventListener('click', () => Timer.setMode(b.dataset.mode)));
  $('#presets').addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b) return;
    if (b.dataset.min) Timer.setMinutes(+b.dataset.min);
    if (b.dataset.adjust) Timer.setMinutes(Math.round(Timer.s.duration / 60) + +b.dataset.adjust);
  });

  // Chat
  $('#chatForm').addEventListener('submit', (e) => { e.preventDefault(); sendChat($('#chatText').value); });
  $('#chatText').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); sendChat($('#chatText').value); }
  });
  $('#chatText').addEventListener('input', autoGrow);
  $('#quickPrompts').addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) sendChat(b.textContent); });
  $('#clearChat').addEventListener('click', async () => {
    if (!confirm('Clear the chat history? (Your goals, routine, habits and memories stay.)')) return;
    await api('/api/chat/clear');
    S.brain.conversations = [];
    renderChat();
  });

  // Settings — generic list editors
  const lists = { goalsEditor: 'goals', routineEditor: 'routine', habitsEditor: 'habits', memoryEditor: 'memories' };
  Object.entries(lists).forEach(([boxId, key]) => {
    const box = $('#' + boxId);
    box.addEventListener('input', (e) => {
      const row = e.target.closest('[data-i]');
      const f = e.target.dataset.f;
      if (!row || !f) return;
      const item = S.draft[key][+row.dataset.i];
      item[f] = e.target.type === 'number' || f === 'priority' ? +e.target.value : e.target.value;
      setDirty(true);
    });
    box.addEventListener('click', (e) => {
      const row = e.target.closest('[data-i]');
      if (!row) return;
      const i = +row.dataset.i;
      if (e.target.closest('[data-del]')) {
        const label = S.draft[key][i].title || S.draft[key][i].name || S.draft[key][i].text || 'this';
        if (key === 'habits' && !confirm(`Remove “${label}”? Its streak history will be deleted when you save.`)) return;
        S.draft[key].splice(i, 1);
        setDirty(true);
        ({ goals: renderGoals, routine: renderRoutine, habits: renderHabitEditor, memories: renderMemories })[key]();
      }
      const day = e.target.closest('[data-day]');
      if (day && key === 'routine') {
        const b = S.draft.routine[i];
        const d = +day.dataset.day;
        b.days = b.days.includes(d) ? b.days.filter((x) => x !== d) : [...b.days, d].sort();
        day.classList.toggle('on');
        setDirty(true);
      }
    });
  });
  // Selects fire "change" not always "input" in older browsers:
  $$('#goalsEditor, #routineEditor').forEach((box) => box.addEventListener('change', (e) => {
    if (e.target.tagName !== 'SELECT' && e.target.type !== 'time') return;
    const row = e.target.closest('[data-i]');
    const key = box.id === 'goalsEditor' ? 'goals' : 'routine';
    S.draft[key][+row.dataset.i][e.target.dataset.f] = e.target.dataset.f === 'priority' ? +e.target.value : e.target.value;
    setDirty(true);
  }));

  $('#addGoal').addEventListener('click', () => {
    S.draft.goals.push({ id: uid(), title: '', why: '', next_step: '', priority: 2 });
    renderGoals(); setDirty(true);
    $$('#goalsEditor [data-f="title"]').pop()?.focus();
  });
  $('#addBlock').addEventListener('click', () => {
    const last = S.draft.routine[S.draft.routine.length - 1];
    const start = last && last.end ? last.end : '09:00';
    S.draft.routine.push({ id: uid(), start, end: '', title: '', type: 'focus', days: [] });
    renderRoutine(); setDirty(true);
    $$('#routineEditor [data-f="title"]').pop()?.focus();
  });
  $('#addHabit').addEventListener('click', () => {
    S.draft.habits.push({ id: '', name: '', emoji: '✅', minutes: 10 });
    renderHabitEditor(); setDirty(true);
    $$('#habitsEditor [data-f="name"]').pop()?.focus();
  });
  $('#addMemory').addEventListener('click', () => {
    S.draft.memories.push({ id: uid(), text: '', date: todayKey() });
    renderMemories(); setDirty(true);
    $$('#memoryEditor [data-f="text"]').pop()?.focus();
  });
  $('#pasteRoutine').addEventListener('click', () => $('#pasteBox').classList.toggle('hidden'));
  const pasteIn = (replace) => {
    const blocks = parseRoutineText($('#pasteText').value);
    if (!blocks.length) { toast('Couldn’t read any lines. Use a format like “07:00-07:30 Morning walk”.', { ms: 5000 }); return; }
    S.draft.routine = replace ? blocks : [...S.draft.routine, ...blocks];
    S.draft.routine.sort((a, b) => a.start.localeCompare(b.start));
    $('#pasteText').value = '';
    $('#pasteBox').classList.add('hidden');
    renderRoutine(); setDirty(true);
    toast(`🗓️ Added ${blocks.length} blocks — press Save to keep them.`);
  };
  $('#pasteReplace').addEventListener('click', () => pasteIn(true));
  $('#pasteAppend').addEventListener('click', () => pasteIn(false));

  $('#pName').addEventListener('input', (e) => { S.draft.profile.name = e.target.value; setDirty(true); });
  $('#pAbout').addEventListener('input', (e) => { S.draft.profile.about = e.target.value; setDirty(true); });
  $('#modeCards').addEventListener('change', (e) => {
    if (e.target.name !== 'aimode') return;
    S.draft.settings.ai_mode = e.target.value;
    setDirty(true); renderAi();
  });
  $('#apiKey').addEventListener('input', (e) => { S.newKey = e.target.value.trim() || null; setDirty(true); renderAi(); });
  $('#removeKey').addEventListener('click', () => { S.newKey = ''; $('#apiKey').value = ''; setDirty(true); renderAi(); });
  $('#claudeModel').addEventListener('change', (e) => { S.draft.settings.claude_model = e.target.value; setDirty(true); });
  $('#ollamaUrl').addEventListener('input', (e) => { S.draft.settings.ollama_url = e.target.value; setDirty(true); });
  $('#ollamaModel').addEventListener('input', (e) => { S.draft.settings.ollama_model = e.target.value; setDirty(true); });
  $('#focusMinutes').addEventListener('input', (e) => { S.draft.settings.focus_minutes = +e.target.value || 25; setDirty(true); });
  $('#soundOn').addEventListener('change', (e) => { S.draft.settings.sound = e.target.checked; setDirty(true); });
  $('#celebrateOn').addEventListener('change', (e) => { S.draft.settings.celebrations = e.target.checked; setDirty(true); });
  $('#phoneOn').addEventListener('change', (e) => { S.draft.settings.phone_access = e.target.checked; setDirty(true); });
  $('#themeSel').addEventListener('change', (e) => { store('theme', e.target.value); applyTheme(e.target.value); });

  $('#saveBtn').addEventListener('click', saveSettings);
  $('#discardBtn').addEventListener('click', () => { loadDraft(); renderSettings(); $('#apiKey').value = ''; toast('↩️ Changes undone'); });
  $('#testAi').addEventListener('click', async () => {
    if (S.dirty && !(await saveSettings())) return;
    const out = $('#testResult');
    out.textContent = '⏳ Testing…';
    try {
      const res = await api('/api/test_ai');
      out.textContent = (res.ok ? '✅ ' : '⚠️ ') + res.reply;
    } catch (e) {
      out.textContent = '⚠️ ' + e.message;
    }
    refresh();
  });

  $('#importFile').addEventListener('change', async (e) => {
    const file = e.target.files[0];
    e.target.value = '';
    if (!file) return;
    try {
      const data = JSON.parse(await file.text());
      if (!confirm('Restore this backup? It will replace your current goals, routine, habits and history.')) return;
      S.brain = await api('/api/import', { brain: data });
      loadDraft(); renderAll();
      toast('✅ Backup restored!');
    } catch (err) {
      toast('⚠️ ' + (err instanceof SyntaxError ? 'That file isn’t a valid backup.' : err.message), { ms: 5000 });
    }
  });
  $('#resetAll').addEventListener('click', async () => {
    if (!confirm('Start over? This erases your goals, routine, habits, streaks, memories and chats (a backup is kept in the data/backups folder).')) return;
    S.brain = await api('/api/reset');
    store('timer', null);
    loadDraft(); renderAll();
    $('#welcome').classList.remove('hidden');
  });
  $('#shutdown').addEventListener('click', async () => {
    if (!confirm('Turn off Lil Brain? You can start it again from your desktop shortcut.')) return;
    try { await api('/api/shutdown'); } catch (e) { /* it is shutting down */ }
    document.body.innerHTML = '<div style="display:grid;place-items:center;min-height:100vh;text-align:center;padding:24px;font-family:system-ui"><div><div style="font-size:3rem">😴🧠</div><h2>Lil Brain is asleep.</h2><p>Start it again any time from your desktop shortcut. See you soon!</p></div></div>';
  });

  // Welcome
  const onboard = async (blank) => {
    try {
      S.brain = await api('/api/onboard', { name: $('#welcomeName').value, blank });
      $('#welcome').classList.add('hidden');
      loadDraft(); renderAll();
      Confetti.burst(1.2, '🧠');
      if (blank) { showTab('settings'); toast('✍️ Add your goals, routine and habits, then press Save.', { ms: 6000 }); }
      else toast('🎉 Welcome! Tap “What now?” to get your first nudge.', { ms: 5000 });
    } catch (e) { toast('⚠️ ' + e.message); }
  };
  $('#welcomeGo').addEventListener('click', () => onboard(false));
  $('#welcomeBlank').addEventListener('click', () => onboard(true));
  $('#welcomeName').addEventListener('keydown', (e) => { if (e.key === 'Enter') onboard(false); });

  addEventListener('beforeunload', (e) => { if (S.dirty) { e.preventDefault(); e.returnValue = ''; } });
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
}

/* ------------------------------------------------------------------ */
/* Start                                                               */
/* ------------------------------------------------------------------ */

async function boot() {
  applyTheme(store('theme') || 'auto');
  wire();
  try {
    await loadBrain();
  } catch (e) {
    document.querySelector('main').innerHTML = '<div class="card" style="max-width:520px;margin:40px auto;text-align:center"><div style="font-size:2.5rem">😵‍💫</div><h2>Can’t reach Lil Brain</h2><p class="muted">Make sure the Lil Brain window is still open on your computer, then refresh this page.</p></div>';
    return;
  }
  loadDraft();
  renderAll();
  Timer.init();
  const tab = store('tab');
  showTab(['home', 'chat', 'habits', 'settings'].includes(tab) ? tab : 'home');
  if (!S.brain.onboarded) {
    $('#welcome').classList.remove('hidden');
    setTimeout(() => $('#welcomeName').focus(), 100);
  }
  let lastDay = todayKey();
  setInterval(() => {
    tickClock();
    if (todayKey() !== lastDay) { lastDay = todayKey(); refresh(); }
  }, 15000);
  setInterval(refresh, 5 * 60 * 1000);
}

boot();
