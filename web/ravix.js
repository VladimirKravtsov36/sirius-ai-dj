const $ = selector => document.querySelector(selector);
const input = $('#prompt');
const dialog = $('#login');
let active, chats = [];
let revision = 0;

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
    row.append(bubble);
    messages.append(row);
  }
  messages.scrollTop = messages.scrollHeight;
  input.disabled = $('.send').disabled = false;
  list();
}

async function openChat(id) {
  const current = ++revision;
  drawer(false);
  const chat = id ? await api('/chats/' + id) : await api('/chats', {});
  if (current !== revision) return;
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
  if (input.disabled || !input.value.trim()) return;
  const current = revision;
  input.disabled = $('.send').disabled = true;
  try {
    const chat = await api('/turns', {chat_id:active.id, message:input.value});
    chats.find(c => c.id === chat.id).title = chat.title;
    if (current === revision) {
      input.value = '';
      render(chat);
    } else list();
  } catch (error) {
    if (current === revision) input.disabled = $('.send').disabled = false;
    notify(error);
  }
};
start().catch(error => { if (!dialog.open) notify(error); });
