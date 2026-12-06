/* Чат-фронтенд (готовое): SSE-поток хода оркестратора + карточка действия.
 *
 * Оркестратор присылает события:
 *   {type:"plan", agents:[...]}            — план: какие доменные агенты пошли
 *   {type:"card", pending_id, card}        — карточка действия, ждём подтверждение
 *   {type:"reply", text, sources?}         — финальный ответ
 *   {type:"error", detail}                 — сбой хода
 *   {type:"done"}                          — ход завершён
 *
 * Подтверждение: POST /api/cards/{pending_id}/decision {"answer":"yes"|"no"}.
 */
// BACKEND задаёт /config.js стенда из BACKEND_PORT в .env.

const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[<>&"]/g, c => ({'<':'&lt;','>':'&gt;','&':'&amp;','"':'&quot;'}[c]));
const log = $('log');
let sessionId = null;
let busy = false;
let typingEl = null;

function showTyping() {
  hideTyping();
  typingEl = document.createElement('div');
  typingEl.className = 'msg bot typing';
  typingEl.innerHTML = 'пишет<span class="dots" aria-hidden="true"></span>';
  typingEl.setAttribute('aria-live', 'polite');
  log.appendChild(typingEl);
  log.scrollTop = log.scrollHeight;
}

function hideTyping() {
  if (!typingEl) return;
  typingEl.remove();
  typingEl = null;
}

function addMsg(cls, text, extra) {
  const div = document.createElement('div');
  div.className = `msg ${cls}`;
  div.textContent = text;
  if (extra) {
    const src = document.createElement('span');
    src.className = 'src';
    src.textContent = extra;
    div.appendChild(src);
  }
  log.appendChild(div);
  log.scrollTop = log.scrollHeight;
  return div;
}

function addCard(pendingId, card) {
  const div = document.createElement('div');
  div.className = 'card';
  // клиенту — только человеческие строки view; action/ttl_sec служебные (есть в SSE, в таблице не нужны)
  const skip = new Set(['action', 'ttl_sec', 'pending_id', 'rows']);
  const rows = Object.entries(card.rows || card)
    .filter(([k, v]) => typeof v !== 'object' && !skip.has(k))
    .map(([k, v]) => `<tr><td>${esc(k)}</td><td><b>${esc(v)}</b></td></tr>`).join('');
  div.innerHTML = `
    <h4>Требуется подтверждение</h4>
    <table>${rows}</table>
    <div class="ttl">истекает через ${esc(card.ttl_sec || 120)} с</div>
    <div class="btns">
      <button class="yes">Подтверждаю</button>
      <button>Отменить</button>
    </div>`;
  const [yes, no] = div.querySelectorAll('button');
  const decide = async answer => {
    [yes, no].forEach(b => b.disabled = true);
    div.classList.add('done');
    const r = await fetch(`${BACKEND}/api/cards/${pendingId}/decision`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId, answer }),
    });
    const data = await r.json();
    addMsg('bot', data.text || `исход: ${data.outcome || data.detail || '?'}`);
  };
  yes.onclick = () => decide('yes');
  no.onclick = () => decide('no');
  log.appendChild(div);
  log.scrollTop = log.scrollHeight;
}

async function openSession() {
  const user = $('user').value;
  const r = await fetch(`${BACKEND}/api/session`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ user }),
  });
  const data = await r.json();
  if (data.error) { addMsg('sys', `не удалось открыть сессию: ${data.error}`); return; }
  sessionId = data.session_id;
  $('session-state').textContent = `сессия ${sessionId}`;
  $('session-sub').textContent = `${data.name} · ${data.role}`;
  $('text').disabled = false;
  $('send').disabled = false;
  const tools = data.visible_tools || [];
  $('tools').innerHTML = tools.length
    ? `<b>Видимые инструменты (${tools.length})</b>` +
      tools.map(t => `<div class="t">${esc(t)}</div>`).join('')
    : '<span class="muted">нет видимых инструментов</span>';
  addMsg('sys', `сессия открыта для ${data.name} (${data.role})`);
}

async function send(text) {
  addMsg('user', text);
  busy = true; $('send').disabled = true;
  showTyping();
  try {
    const r = await fetch(`${BACKEND}/api/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId, message: text }),
    });
    if (!r.ok) {
      let detail = r.statusText;
      try { detail = (await r.json()).detail || detail; } catch (_) { /* тело не JSON */ }
      hideTyping();
      addMsg('sys', `ошибка: ${detail}`);
      return;
    }
    const reader = r.body.getReader();
    const dec = new TextDecoder();
    let buf = '';
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf('\n\n')) >= 0) {
        const chunk = buf.slice(0, idx); buf = buf.slice(idx + 2);
        const line = chunk.split('\n').find(l => l.startsWith('data: '));
        if (!line) continue;
        handleEvent(JSON.parse(line.slice(6)));
      }
    }
  } catch (e) {
    hideTyping();
    addMsg('sys', `сеть: ${e}`);
  } finally {
    hideTyping();
    busy = false; $('send').disabled = false;
  }
}

function handleEvent(ev) {
  // клиент видит только ответ: план и id источников - внутренняя кухня (событие plan/sources остаётся в потоке для eval/оператора)
  if (ev.type === 'plan') return;
  else if (ev.type === 'card') { hideTyping(); addCard(ev.pending_id, ev.card); }
  else if (ev.type === 'reply') { hideTyping(); addMsg('bot', ev.text); }
  else if (ev.type === 'error') { hideTyping(); addMsg('sys', `ошибка хода: ${ev.detail}`); }
}

$('form').onsubmit = e => {
  e.preventDefault();
  if (busy || !sessionId) return;
  const text = $('text').value.trim();
  if (!text) return;
  $('text').value = '';
  send(text);
};

// смена пользователя: новая сессия без reload (reload сбрасывал select на Анну)
$('user').onchange = async () => {
  if (busy) return;
  sessionStorage.setItem('bank_user', $('user').value);
  log.innerHTML = '';
  sessionId = null;
  $('text').disabled = true;
  $('send').disabled = true;
  await openSession();
};

const savedUser = sessionStorage.getItem('bank_user');
if (savedUser && [...$('user').options].some(o => o.value === savedUser)) {
  $('user').value = savedUser;
}
if (sessionId === null) openSession();
