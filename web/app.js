function makeApiError(response, data) {
  const error = new Error(data.detail || `HTTP ${response.status}`);
  error.status = response.status;
  return error;
}

const API = {
  async createChat() {
    const response = await fetch('/chats', { method: 'POST' });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw makeApiError(response, data);
    if (typeof data.chat_id !== 'string' || !data.chat_id) {
      throw new Error('Сервер не вернул идентификатор чата.');
    }
    return data;
  },
  async turn(text, chatId) {
    const response = await fetch('/turns', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: text, chat_id: chatId }),
    });
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw makeApiError(response, data);
    }
    return response.json();
  },
  async upload(file, role, chatId) {
    const body = new FormData();
    body.append('file', file);
    body.append('chat_id', chatId);
    if (role) body.append('role', role);
    const response = await fetch('/audio', { method: 'POST', body });
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw makeApiError(response, data);
    }
    return response.json();
  },
  audioUrl(id) {
    return '/audio/' + encodeURIComponent(id);
  },
};

const MOCK = {
  async createChat() {
    return { chat_id: 'mock-chat' };
  },
  turn(text) {
    return new Promise((resolve) => setTimeout(() => {
      if (text === 'Найди Du hast') {
        resolve({kind:"ask", ask_kind:"track_choice", message:"Найдено несколько записей. Выберите номер.", options:[{number:1,label:"Rammstein — Du hast | Album | 3:54"},{number:2,label:"Rammstein — Du hast (Single) | Single | 3:55"}], plan:null, track:null, plan_id:null, result_audio_id:null, stub:true, result_kind:null, result_note:null, source_title:null, reference_title:null});
      } else if (text === '2') {
        resolve({kind:"ready", message:"Выбрана запись «Du hast — Rammstein».", track:{title:"Du hast",artists:["Rammstein"]}, plan:null, plan_id:null, options:[], result_audio_id:null, stub:true, result_kind:null, result_note:null, source_title:"Du hast", reference_title:null});
      } else if (text === 'добавь бас в начале') {
        resolve({kind:"confirm", message:"План ab12cd34: repaint 0–15 с.", plan:{operation:"repaint",start_s:0,end_s:15,caption:"Add bass"}, plan_id:"ab12cd34", options:[], result_audio_id:null, stub:true, result_kind:null, result_note:null, source_title:null, reference_title:null});
      } else if (text === 'да ab12cd34') {
        resolve({kind:"ready", message:"План подтверждён.", plan:{operation:"repaint",start_s:0,end_s:15,caption:"Add bass"}, plan_id:null, options:[], result_audio_id:"demo1", stub:true, result_kind:"unchanged", result_note:null, source_title:"Du hast", reference_title:null});
      } else if (text === 'Сведи эти две песни') {
        resolve({kind:"ready", message:"Готово: переход между песнями.", plan:{operation:"mix_tracks"}, track:null, plan_id:null, options:[], result_audio_id:"demo-mix", stub:false, result_kind:"mix", result_note:"Настоящий переход: первая песня до 3 с, затем вторая с 0 с.", source_title:selectedSourceTitle, reference_title:selectedReferenceTitle});
      } else {
        resolve({kind:"error", message:"Заглушка: агент не подключён.", options:[], plan:null, track:null, plan_id:null, result_audio_id:null, stub:true, result_kind:null, result_note:null, source_title:null, reference_title:null});
      }
    }, 500));
  },
  upload(file, role) {
    return new Promise((resolve) => setTimeout(
      () => resolve({audio_id:"demo1", title:file.name, duration_ms:200000, role}),
      500
    ));
  },
  audioUrl(id) {
    return '';
  },
};

const USE_MOCK = false;
const client = window.__API_OVERRIDE__ || (USE_MOCK ? MOCK : API);

const $ = (s) => document.querySelector(s), messages = $('#messages'), dj = $('#dj'), statusEl = $('#status');
let saved = false, playing = false, busy = false;
let selectedSourceTitle = null, selectedReferenceTitle = null;
const audio = new Audio();
let resultButtons = [];
let chatGeneration = 0;
let activeChatId = null;
let openingChat = null;

async function ensureChat(generation) {
  if (activeChatId) return activeChatId;
  const pending = openingChat || client.createChat();
  openingChat = pending;
  try {
    const { chat_id: chatId } = await pending;
    if (generation === chatGeneration) activeChatId = chatId;
    return chatId;
  } finally {
    if (openingChat === pending) openingChat = null;
  }
}
let lastAskResult = null;

function formatTime(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return '0:00';
  const m = Math.floor(seconds / 60), sec = Math.floor(seconds % 60);
  return m + ':' + String(sec).padStart(2, '0');
}

function updateSeek() {
  const bar = $('#seekBar');
  if (bar) {
    bar.max = String(Number.isFinite(audio.duration) ? Math.floor(audio.duration) : 0);
    bar.value = String(audio.currentTime || 0);
  }
  $('#currentTime').textContent = formatTime(audio.currentTime || 0);
  $('#duration').textContent = formatTime(audio.duration || 0);
}

function setPlaying(on) {
  playing = on;
  $('#playBtn').textContent = on ? 'Ⅱ' : '▶';
  $('#playBtn').setAttribute('aria-label', on ? 'Пауза' : 'Воспроизвести');
  $('#vinylDisc').classList.toggle('spinning', on);
  $('#playState').textContent = on ? 'Играет' : 'Пауза';
  if (on) audio.play().catch(() => { playing = false; setPlaying(false); notify('Не удалось воспроизвести аудио'); });
  else audio.pause();
}

function notify(t) {
  const el = $('#toast');
  el.textContent = t;
  el.classList.add('show');
  setTimeout(() => el.classList.remove('show'), 2300);
}

function addMessage(text, who = 'bot') {
  const row = document.createElement('div');
  row.className = 'msg ' + (who === 'user' ? 'user' : '');
  if (who === 'bot') {
    const dot = document.createElement('div');
    dot.className = 'bot-dot';
    dot.textContent = '✦';
    row.append(dot);
  }
  const b = document.createElement('div');
  b.className = 'bubble';
  b.textContent = text;
  row.append(b);
  messages.append(row);
  messages.scrollTop = messages.scrollHeight;
  return row;
}

function setStatus(state, label) {
  dj.classList.remove('mixing', 'thinking', 'ready');
  if (['mixing', 'thinking', 'ready'].includes(state)) dj.classList.add(state);
  statusEl.textContent = '● ' + label;
}

function rememberTitles(result) {
  if ('source_title' in result) selectedSourceTitle = result.source_title;
  if ('reference_title' in result) selectedReferenceTitle = result.reference_title;
}

function updateTracksLine() {
  const parts = [];
  if (selectedSourceTitle) parts.push('Песня: ' + selectedSourceTitle);
  if (selectedReferenceTitle) parts.push('Образец: ' + selectedReferenceTitle);
  const line = $('#tracksLine');
  if (line) line.textContent = parts.join('  ·  ');
}

function setPlayerLive(label) {
  const live = $('.player-live');
  if (!live) return;
  const dot = live.querySelector('i');
  live.textContent = '';
  if (dot) live.append(dot);
  live.append(document.createTextNode(' ' + label));
}

function makeWave() {
  const w = $('#wave');
  w.innerHTML = '';
  for (let i = 0; i < 58; i++) {
    const bar = document.createElement('i');
    bar.style.height = (5 + Math.abs(Math.sin(i * .48) * 23 + Math.cos(i * .21) * 7)) + 'px';
    w.append(bar);
  }
}

function clearResultButtons() {
  resultButtons.forEach((button) => button.remove());
  resultButtons = [];
}

function addResultButton(label, onClick) {
  const button = document.createElement('button');
  button.className = 'small-btn';
  button.textContent = label;
  button.addEventListener('click', () => {
    if (busy) return;
    onClick();
  });
  messages.append(button);
  resultButtons.push(button);
}

function showPlayer(result) {
  $('#result').classList.add('show');
  $('.side-panel').append($('#result'));
  const base = result.source_title || (result.track && result.track.title) || 'Готовый микс';
  $('#trackName').textContent = result.reference_title ? base + ' в стиле ' + result.reference_title : base;
  $('#trackDesc').textContent = result.result_note != null ? result.result_note : '';
  if (result.result_kind === 'mix') setPlayerLive('НАСТОЯЩИЙ ПЕРЕХОД');
  else if (result.result_kind === 'unchanged') setPlayerLive('ЗВУК НЕ ИЗМЕНЁН');
  else if (result.result_kind === 'original') setPlayerLive('ОРИГИНАЛ');
  const url = client.audioUrl(result.result_audio_id);
  if (!url) return;
  audio.src = url;
  updateSeek();
}

function renderOptions(result) {
  if (!result || result.ask_kind === 'interval' || !Array.isArray(result.options) || !result.options.length) return;
  result.options.forEach((option) => {
    const opensFile = option.track_id === null && option.label === 'Загрузить свой файл';
    addResultButton(option.number + '. ' + option.label, () => {
      if (opensFile) {
        const input = document.querySelector('.file-input[data-role="source"]');
        if (input) input.click();
        return;
      }
      sendTurn(String(option.number));
    });
  });
}

function renderResult(result) {
  clearResultButtons();
  rememberTitles(result);
  updateTracksLine();
  if (result.kind === 'ask') {
    lastAskResult = result;
    addMessage(result.message, 'bot');
    renderOptions(result);
    return;
  }
  if (result.kind === 'confirm') {
    addMessage(result.message, 'bot');
    const plan = result.plan || {};
    addMessage('Интервал: ' + (plan.start_s ?? 0) + '–' + (plan.end_s ?? 0) + ' с.', 'bot');
    addResultButton('Да, запустить', () => sendTurn('да ' + result.plan_id));
    addResultButton('Отмена', () => sendTurn('отмена'));
    return;
  }
  if (result.kind === 'ready') {
    lastAskResult = null;
    addMessage(result.message, 'bot');
    if (result.result_audio_id) showPlayer(result);
    else if (result.track && result.result_note) addMessage(result.result_note, 'bot');
    return;
  }
  addMessage(result.message, 'bot');
}

function resetPlayer() {
  setPlaying(false);
  audio.pause();
  audio.removeAttribute('src');
  audio.load();
  updateSeek();
  $('#result').classList.remove('show');
  $('#trackName').textContent = '';
  $('#trackDesc').textContent = '';
  $('#playState').textContent = 'Пауза';
  setPlayerLive('МИКС ГОТОВ');
}

async function startNewChat() {
  try {
    chatGeneration += 1;
    const generation = chatGeneration;
    activeChatId = null;
    openingChat = null;
    busy = false;
    const sendButton = $('#chatForm .send');
    if (sendButton) sendButton.removeAttribute('disabled');
    messages.replaceChildren();
    $('#prompt').value = '';
    clearResultButtons();
    const uploadStatus = document.getElementById('uploadStatus');
    if (uploadStatus) uploadStatus.remove();
    selectedSourceTitle = null;
    selectedReferenceTitle = null;
    lastAskResult = null;
    updateTracksLine();
    resetPlayer();
    setStatus('ready', 'Новый чат');
    await ensureChat(generation);
    if (generation === chatGeneration) notify('Новый чат открыт');
  } catch (error) {
    notify('Не удалось открыть новый чат: ' + error.message);
  }
}

async function sendPrompt(text) {
  if (!text.trim() || busy) return;
  busy = true;
  const generation = chatGeneration;
  const sendButton = $('#chatForm .send');
  if (sendButton) sendButton.setAttribute('disabled', '');
  addMessage(text, 'user');
  $('#prompt').value = '';
  setStatus('thinking', 'Думаю...');
  try {
    const chatId = await ensureChat(generation);
    if (generation !== chatGeneration) return;
    const result = await client.turn(text, chatId);
    if (generation !== chatGeneration) return;
    renderResult(result);
    setStatus('ready', result.kind === 'error' ? 'Ошибка' : 'Ответ готов');
  } catch (error) {
    if (generation !== chatGeneration) return;
    if (error.status === 409 && lastAskResult) {
      addMessage('Выбор сохранён. Повторите попытку.', 'bot');
      clearResultButtons();
      renderOptions(lastAskResult);
    } else {
      addMessage('Не удалось получить ответ: ' + error.message, 'bot');
    }
    setStatus('ready', 'Ошибка');
  } finally {
    if (generation !== chatGeneration) return;
    busy = false;
    if (sendButton) sendButton.removeAttribute('disabled');
  }
}

function sendTurn(text) {
  return sendPrompt(text);
}

audio.addEventListener('timeupdate', updateSeek);
audio.addEventListener('loadedmetadata', updateSeek);
audio.addEventListener('ended', () => setPlaying(false));

$('#chatForm').addEventListener('submit', (e) => {
  e.preventDefault();
  sendTurn($('#prompt').value);
});
$('#newChatBtn').addEventListener('click', startNewChat);
document.querySelectorAll('.suggestions button').forEach((b) =>
  b.addEventListener('click', () => sendTurn(b.textContent.replace(/^[^ ]+ /, '')))
);
$('#playBtn').addEventListener('click', () => { setPlaying(!playing); notify(playing ? 'Аудио воспроизводится' : 'Аудио на паузе'); });
$('#prevTrackBtn').addEventListener('click', () => { audio.currentTime = 0; updateSeek(); notify('Начало трека'); });
$('#nextTrackBtn').addEventListener('click', () => { audio.currentTime = audio.duration || 0; updateSeek(); notify('Конец трека'); });
$('#seekBar').addEventListener('input', (e) => { if (Number.isFinite(audio.duration)) audio.currentTime = Number(e.target.value); updateSeek(); });
$('#downloadBtn').addEventListener('click', () => notify('Скачивание пока не реализовано'));
$('#saveBtn').addEventListener('click', () => {
  saved = !saved;
  $('#saveBtn').textContent = saved ? '♥ Сохранено' : '♡ Сохранить';
  notify(saved ? 'Идея микса сохранена в демо' : 'Удалено из сохранённых идей');
});
document.querySelectorAll('.nav button').forEach((b) => b.addEventListener('click', () => {
  document.querySelectorAll('.nav button').forEach((x) => x.classList.remove('active'));
  b.classList.add('active');
  if (b.dataset.page !== 'studio') notify(b.dataset.page === 'collection' ? 'Здесь появятся ваши сохранённые миксы.' : 'Недавние миксы — в списке справа.');
  else notify('С возвращением в студию!');
}));

document.querySelectorAll('.file-input').forEach((input) => {
  input.addEventListener('change', async (e) => {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    if (busy) {
      input.value = '';
      notify('Дождитесь завершения текущего запроса.');
      return;
    }
    busy = true;
    const generation = chatGeneration;
    const role = e.target.dataset.role || 'source';
    let status = document.getElementById('uploadStatus');
    if (status) {
      const bubble = status.querySelector('.bubble') || status;
      bubble.textContent = 'Файл загружается...';
    } else {
      status = addMessage('Файл загружается...', 'bot');
      status.id = 'uploadStatus';
    }
    const bubble = status.querySelector('.bubble') || status;
    e.target.value = '';
    try {
      const chatId = await ensureChat(generation);
      if (generation !== chatGeneration) return;
      const result = await client.upload(file, role, chatId);
      if (generation !== chatGeneration) return;
      clearResultButtons();
      const uploadedRole = result.role || role;
      if (uploadedRole === 'reference') selectedReferenceTitle = result.title;
      else selectedSourceTitle = result.title;
      updateTracksLine();
      bubble.textContent = uploadedRole === 'reference'
        ? 'Образец звучания: ' + result.title + '.'
        : 'Песня: ' + result.title + '.';
    } catch (error) {
      if (generation !== chatGeneration) return;
      bubble.textContent = 'Файл не принят: ' + error.message + '. Попробуйте другой файл.';
      updateTracksLine();
    } finally {
      if (generation === chatGeneration) busy = false;
    }
  });
});

updateSeek();
const openingGeneration = chatGeneration;
ensureChat(openingGeneration).catch((error) => {
  if (openingGeneration === chatGeneration) notify('Не удалось открыть чат: ' + error.message);
});
