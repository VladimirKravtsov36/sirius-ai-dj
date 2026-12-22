const $ = selector => document.querySelector(selector);
const input = $('#prompt');
const dialog = $('#login');
let active, chats = [];
let revision = 0, navigation = 0;

$('#dj').dataset.day = $('#dj').src;
$('#brandImg').dataset.daySrc = $('#brandImg').src;
applyTheme(document.documentElement.dataset.theme);
$('#themeSwitch').onclick = () => applyTheme(document.documentElement.dataset.theme === 'night' ? 'ember' : 'night', true);

function notify(error) {
  $('#toast').textContent = error.message;
  $('#toast').classList.add('show');
  setTimeout(() => $('#toast').classList.remove('show'), 4000);
}

async function api(path, body) {
  const response = await fetch(path, body ? {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body)
  } : {});
  if (response.status === 401 && !dialog.open) dialog.showModal();
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error(typeof data?.detail === 'string' ? data.detail : 'Ошибка сервера');
  return data;
}

function drawer(open) {
  document.body.classList.toggle('chats-open', open);
  $('#drawerBackdrop').hidden = !open;
}
$('#bottomNav button').onclick = () => drawer(!document.body.classList.contains('chats-open'));
$('#drawerBackdrop').onclick = $('.nav button').onclick = () => drawer(false);
$('#chatSearch').oninput = list;

function list() {
  $('#chatList').replaceChildren();
  $('#chatsBadge').textContent = chats.length;
  for (const chat of chats) {
    if (!chat.title.toLowerCase().includes($('#chatSearch').value.toLowerCase())) continue;
    const row = document.createElement('button');
    row.className = 'chat-item' + (chat.id === active?.id ? ' active' : '');
    const title = document.createElement('span');
    title.className = 'chat-title';
    title.textContent = chat.title;
    row.append(title);
    row.onclick = () => openChat(chat.id).catch(notify);
    $('#chatList').append(row);
  }
}

function render(chat) {
  active = chat;
  sessionStorage.setItem('chat', chat.id);
  $('#wsChatTitle').textContent = chat.title;
  const messages = $('#messages');
  messages.replaceChildren();
  for (const event of chat.events) {
    const row = document.createElement('div');
    row.className = event.role === 'user' ? 'msg user' : 'msg bot';
    if (event.role !== 'user') {
      const avatar = document.createElement('div');
      avatar.className = 'bot-dot';
      const img = new Image();
      img.src = $('#dj').dataset[document.documentElement.dataset.theme === 'night' ? 'nightBot' : 'dayBot'];
      avatar.append(img);
      row.append(avatar);
    }
    const bubble = document.createElement('div');
    bubble.className = 'bubble';
    bubble.textContent = event.text;
    if (event.retry && !chat.active_job) {
      const retry = document.createElement('button');
      retry.className = 'mix-chip';
      retry.textContent = 'Повторить';
      retry.onclick = () => submitTurn(event.job_id);
      bubble.append(document.createElement('br'), retry);
    }
    if (event.audio_id) {
      const card = document.createElement("button");
      card.className = "mix-chip";
      card.textContent = "▶ " + event.track.artists.join(", ") + " — " + event.track.title;
      card.onclick = () => { selectTrack(event); play(); };
      bubble.append(document.createElement("br"), card);
    }
    row.append(bubble);
    messages.append(row);
  }
  renderPlayer(chat);
  messages.scrollTop = messages.scrollHeight;
  input.disabled = $('.send').disabled = Boolean(chat.active_job);
  if (chat.active_job) watch(chat, revision);
  list();
}

function watch(chat, current) {
  setTimeout(async () => {
    if (revision !== current) return;
    try {
      const job = await api('/jobs/' + chat.active_job);
      if (job.status !== 'running') {
        const updated = await api('/chats/' + chat.id);
        if (revision === current) render(updated);
        return;
      }
    } catch (error) {
      if (dialog.open) return;
    }
    watch(chat, current);
  }, 2500);
}

async function openChat(id) {
  const current = ++navigation;
  drawer(false);
  const chat = id ? await api('/chats/' + id) : await api('/chats', {});
  if (current !== navigation) return;
  revision++;
  if (!id) chats.unshift({id:chat.id, title:chat.title});
  input.value = '';
  render(chat);
}

async function start() {
  chats = await api('/chats');
  const last = chats.find(c => c.id === sessionStorage.getItem('chat'));
  await openChat(last?.id || chats[0]?.id);
}
dialog.oncancel = event => event.preventDefault();
$('#loginForm').onsubmit = async event => {
  event.preventDefault();
  try {
    await api('/login', {password: $('#login input').value});
    event.target.reset();
    dialog.close();
    await start();
  } catch (error) {
    if (dialog.open) $('#login small').textContent = error.message;
    else notify(error);
  }
};
$('#newChatBtn').onclick = () => openChat().catch(notify);
input.onkeydown = event => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $('#chatForm').requestSubmit();
  }
};
$('#chatForm').onsubmit = async event => {
  event.preventDefault();
  submitTurn();
};
async function submitTurn(retryId) {
  if (input.disabled || (!retryId && !input.value.trim())) return;
  const current = revision;
  input.disabled = $('.send').disabled = true;
  try {
    const chat = await api('/turns', {chat_id:active.id, seen_update:active.updated, player_version:selected?.version, message:retryId ? "Повторить" : input.value, retry_job_id:retryId});
    chats.find(c => c.id === chat.id).title = chat.title;
    if (current === revision) {
      if (!retryId) input.value = '';
      render(chat);
    } else list();
  } catch (error) {
    if (current === revision) input.disabled = $('.send').disabled = false;
    notify(error);
  }
};
start().catch(error => { if (!dialog.open) notify(error); });

const audio = document.createElement('audio');
audio.preload = 'none';
document.body.append(audio);
const seek = $('#seekBar');
seek.step = '0.01';
let playlist = [], selected;
function renderPlayer(chat) {
  const available = new Map();
  const events = chat.events.filter(event => event.audio_id);
  for (const event of events) {
    if (event.original_audio_id) {
      available.set(event.original_audio_id, {track:event.track, audio_id:event.original_audio_id});
    }
    available.set(event.audio_id, event);
  }
  playlist = [...available.values()];
  $('#versions').replaceChildren(...playlist.map(event => {
    const label = event.version ? 'Версия ' + event.version : 'Оригинал';
    return new Option(label + ' · ' + event.track.title, event.version || event.audio_id);
  }));
  $('#playerEmpty').hidden = !!playlist.length;
  $('#result').classList.toggle('show', !!playlist.length);
  $('.content-grid').classList.toggle('player-active', !!playlist.length);
  $('#prevTrackBtn').hidden = $('#nextTrackBtn').hidden = playlist.length < 2;

  selectTrack(events.at(-1));
}
$('#versions').onchange = event => selectTrack(playlist[event.target.selectedIndex]);
function selectTrack(event) {
  if (event) $('#versions').value = event.version || event.audio_id;
  if (selected?.audio_id === event?.audio_id) return;
  selected = event;
  $('#downloadBtn').hidden = !event?.job_id;
  audio.pause();
  audio.removeAttribute('src');
  if (event) {
    audio.src = '/audio/' + event.audio_id;
    $('#trackName').textContent = event.track.title;
    $('#trackDesc').textContent = [event.track.artists.join(', '), event.track.release, event.track.version].filter(Boolean).join(' · ');
  }
  audio.load();
  progress();
}
$('#downloadBtn').onclick = () => {
  if (!selected?.job_id) return;
  const link = document.createElement('a');
  link.href = audio.src;
  link.download = selected.track.title + ' — Версия ' + selected.version + '.wav';
  link.click();
};
function play() {
  audio.play().catch(error => {
    if (error.name !== 'AbortError') notify(new Error('Не удалось воспроизвести запись. Проверьте доступ к аудио.'));
  });
}
function skip(step) {
  const index = playlist.findIndex(event => event.audio_id === selected.audio_id);
  selectTrack(playlist[(index + step + playlist.length) % playlist.length]);
  play();
}
$('#prevTrackBtn').onclick = () => skip(-1);
$('#nextTrackBtn').onclick = () => skip(1);
$('#playBtn').onclick = () => audio.paused ? play() : audio.pause();
audio.onplay = audio.onpause = () => {
  $('#vinylDisc').classList.toggle('spinning', !audio.paused);
  $('#playBtn').textContent = audio.paused ? '▶' : 'Ⅱ';
  $('#playBtn').ariaLabel = audio.paused ? 'Слушать' : 'Пауза';
};
function formatTime(seconds) {
  return Math.floor(seconds/60) + ':' + String(Math.floor(seconds%60)).padStart(2, '0');
}
function progress() {
  const duration = audio.duration || (selected?.track.duration_ms || 0)/1000;
  seek.max = duration;
  seek.value = audio.currentTime;
  $('#currentTime').textContent = formatTime(audio.currentTime);
  $('#duration').textContent = formatTime(duration);
  seek.style.setProperty('--seek', (100*audio.currentTime/(duration || 1)) + '%');
}
audio.onloadedmetadata = audio.ontimeupdate = progress;
seek.oninput = () => { audio.currentTime = Number(seek.value); };
const volume = $('#volumeRange');
volume.oninput = () => {
  audio.volume = volume.value/100;
  volume.style.setProperty('--vol', volume.value + '%');
};
volume.oninput();
