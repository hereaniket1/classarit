const list = document.querySelector('#all-notifications');
let rows = [];

function render(filter = 'all') {
  if (!list) return;
  list.replaceChildren();
  const visible = rows.filter(item => filter === 'all' || (filter === 'unread' ? !item.is_read : item.is_read));
  if (!visible.length) {
    const empty = document.createElement('p');
    empty.className = 'notification-empty';
    empty.textContent = 'No notifications here.';
    list.append(empty);
    return;
  }
  visible.forEach(item => {
    const link = document.createElement('a');
    link.className = `notification-item${item.is_read ? '' : ' is-unread'}`;
    link.href = `/notifications/${encodeURIComponent(item.id)}`;
    link.setAttribute('aria-label', `${item.title}. Open notification details`);
    const title = document.createElement('strong');
    title.textContent = item.title;
    const body = document.createElement('span');
    body.textContent = item.body || '';
    const time = document.createElement('time');
    time.dateTime = item.created_at || '';
    time.textContent = item.created_at ? new Date(item.created_at).toLocaleString() : '';
    const open = document.createElement('span');
    open.className = 'notification-open-hint';
    open.textContent = 'Open details →';
    link.append(title, body, time, open);
    list.append(link);
  });
}

async function load() {
  if (!list) return;
  try {
    const response = await fetch('/api/notifications?all=true', {cache: 'no-store'});
    if (!response.ok) throw new Error(`Notifications could not be loaded (${response.status}).`);
    const data = await response.json();
    rows = data.notifications || [];
    const badge = document.querySelector('#notification-count');
    if (badge) { badge.textContent = data.unread || ''; badge.hidden = !(data.unread > 0); }
    render(document.querySelector('[data-filter].active')?.dataset.filter || 'all');
  } catch (error) {
    list.replaceChildren();
    const message = document.createElement('p');
    message.className = 'notification-empty';
    message.textContent = error.message || 'Notifications could not be loaded.';
    list.append(message);
  }
}

document.querySelectorAll('[data-filter]').forEach(button => button.addEventListener('click', () => {
  document.querySelectorAll('[data-filter]').forEach(item => item.classList.remove('active'));
  button.classList.add('active');
  render(button.dataset.filter);
}));

document.querySelector('#page-read-all')?.addEventListener('click', async () => {
  const button = document.querySelector('#page-read-all');
  button.disabled = true;
  try {
    const response = await fetch('/api/notifications/read-all', {method: 'POST', headers: {'X-CSRF-Token': document.querySelector('meta[name="csrf-token"]')?.content || ''}});
    if (!response.ok) throw new Error('Could not mark notifications as read.');
    rows = rows.map(item => ({...item, is_read: true}));
    render(document.querySelector('[data-filter].active')?.dataset.filter || 'all');
    document.dispatchEvent(new Event('notifications-updated'));
  } catch (error) {
    window.alert(error.message);
  } finally {
    button.disabled = false;
  }
});

load();
