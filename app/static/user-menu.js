const userMenu = document.querySelector('#user-dropdown');
const notificationCenter = document.querySelector('#notification-center');
const notificationTrigger = document.querySelector('#notification-trigger');
const notificationPanel = document.querySelector('#notification-panel');
const notificationList = document.querySelector('#notification-list');
const notificationCount = document.querySelector('#notification-count');

function renderNotifications(items) {
  if (!notificationList) return;
  notificationList.replaceChildren();
  if (!items.length) {
    const empty = document.createElement('p'); empty.className = 'notification-empty'; empty.textContent = 'You’re all caught up.'; notificationList.append(empty); return;
  }
  items.forEach(item => {
    const link = document.createElement('a'); link.className = `notification-item${item.is_read ? '' : ' is-unread'}`; link.href = `/notifications/${encodeURIComponent(item.id)}`;
    link.setAttribute('aria-label', `${item.title}. Open notification details`);
    const title = document.createElement('strong'); title.textContent = item.title;
    const body = document.createElement('span'); body.textContent = item.body || '';
    const time = document.createElement('time'); time.textContent = item.created_at ? new Date(item.created_at).toLocaleString() : '';
    const open = document.createElement('span'); open.className = 'notification-open-hint'; open.textContent = 'Open details →';
    link.append(title, body, time, open); notificationList.append(link);
  });
  const more = document.createElement('a'); more.className = 'notification-show-more'; more.href = document.body.dataset.workspace ? `/workspaces/${encodeURIComponent(document.body.dataset.workspace)}#notifications` : '/notifications'; more.textContent = 'Show more'; notificationList.append(more);
}

async function loadNotifications() {
  if (!notificationList) return;
  try {
    const response = await fetch('/api/notifications', {cache:'no-store'});
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || `Notifications could not be loaded (${response.status}).`);
    renderNotifications(data.notifications || []);
    if (notificationCount) { notificationCount.textContent = data.unread || ''; notificationCount.hidden = !(data.unread > 0); }
  } catch (error) {
    notificationList.textContent = error.message || 'Notifications could not be loaded.';
  }
}
notificationTrigger?.addEventListener('click', () => { const opening = notificationPanel?.hidden !== false; if (notificationPanel) notificationPanel.hidden = !opening; notificationTrigger.setAttribute('aria-expanded', String(opening)); if (opening) loadNotifications(); });
document.addEventListener('notifications-updated', loadNotifications);
document.querySelector('#notifications-read-all')?.addEventListener('click', async () => {
  const button = document.querySelector('#notifications-read-all');
  button.disabled = true;
  try {
    const response = await fetch('/api/notifications/read-all', {method:'POST', headers:{'X-CSRF-Token': document.querySelector('meta[name="csrf-token"]')?.content || ''}});
    if (!response.ok) throw new Error('Could not mark notifications as read.');
    await loadNotifications();
  } catch (error) {
    if (notificationList) notificationList.textContent = error.message;
  } finally { button.disabled = false; }
});
if (!document.body.dataset.notificationsPage) loadNotifications();
document.addEventListener('click', event => {
  if (userMenu?.open && !userMenu.contains(event.target)) userMenu.open = false;
  if (notificationPanel && !notificationCenter?.contains(event.target)) { notificationPanel.hidden = true; notificationTrigger?.setAttribute('aria-expanded', 'false'); }
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && userMenu?.open) {
    userMenu.open = false;
    userMenu.querySelector('summary').focus();
  }
});

if (!document.body.dataset.workspace) {
  document.querySelector('#workspace-picker')?.addEventListener('change', event => {
    if (event.target.value) window.location.assign(`/workspaces/${encodeURIComponent(event.target.value)}`);
  });
}
