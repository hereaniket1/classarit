const detailCard = document.querySelector('#notification-detail');
const id = document.body.dataset.notificationId;
const csrf = document.querySelector('meta[name="csrf-token"]')?.content || '';
let detailData;

function safe(value) {
  const node = document.createElement('span');
  node.textContent = value ?? '';
  return node.innerHTML.replaceAll('"', '&quot;').replaceAll("'", '&#39;');
}

function format(value, timeZone) {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.valueOf())) return safe(value);
  try {
    return new Intl.DateTimeFormat(undefined, {
      dateStyle: 'medium', timeStyle: 'short', ...(timeZone ? {timeZone} : {}),
    }).format(date);
  } catch {
    return date.toLocaleString();
  }
}

function render(data) {
  detailData = data;
  const notification = data.notification || {};
  const details = data.details || {};
  const action = data.action;
  let summary = '';

  if (notification.entity_type === 'class_join_request') {
    summary = `<div class="notification-facts">
      <div><small>Student</small><strong>${safe(details.student_name || 'Student')}</strong><span>${safe(details.student_email || '')}</span></div>
      <div><small>Class</small><strong>${safe(details.class_name || '')}</strong></div>
      <div><small>Workspace</small><strong>${safe(details.workspace_name || '')}</strong></div>
      <div><small>Status</small><strong>${safe(details.status || '')}</strong></div>
      <div><small>Requested</small><strong>${format(details.requested_at)}</strong></div>
    </div>${details.note ? `<p class="notification-detail-note"><strong>Student note:</strong> ${safe(details.note)}</p>` : ''}${details.decision_note ? `<p class="notification-detail-note"><strong>Reviewer note:</strong> ${safe(details.decision_note)}</p>` : ''}`;
  } else if (notification.entity_type === 'invitation_request') {
    summary = `<div class="notification-facts">
      <div><small>Applicant</small><strong>${safe(details.full_name || '')}</strong><span>${safe(details.email || '')}</span></div>
      <div><small>Account type</small><strong>${safe(details.usage_type || '')}</strong></div>
      <div><small>Country</small><strong>${safe(details.country || '')}</strong></div>
      <div><small>Status</small><strong>${safe(details.status || '')}</strong></div>
      <div><small>Requested</small><strong>${format(details.requested_at)}</strong></div>
    </div>`;
  } else if (notification.entity_type === 'session_reschedule_request') {
    summary = `<div class="notification-facts">
      <div><small>Student</small><strong>${safe(details.student_name || 'Student')}</strong><span>${safe(details.student_email || '')}</span></div>
      <div><small>Class</small><strong>${safe(details.class_name || details.session_title || '')}</strong></div>
      <div><small>Workspace</small><strong>${safe(details.workspace_name || '')}</strong></div>
      <div><small>Current time</small><strong>${format(details.current_starts_at, details.timezone)} – ${format(details.current_ends_at, details.timezone)}</strong></div>
      <div><small>Requested time</small><strong>${format(details.requested_starts_at, details.timezone)} (${safe(details.timezone || '')})</strong></div>
      <div><small>Status</small><strong>${safe(details.status || '')}</strong></div>
    </div>${details.note ? `<p class="notification-detail-note"><strong>Student note:</strong> ${safe(details.note)}</p>` : ''}`;
  } else if (notification.entity_type === 'class_session') {
    summary = `<div class="notification-facts">
      <div><small>Class</small><strong>${safe(details.class_name || details.title || '')}</strong></div>
      <div><small>Workspace</small><strong>${safe(details.workspace_name || '')}</strong></div>
      <div><small>Starts</small><strong>${format(details.starts_at)}</strong></div>
      <div><small>Status</small><strong>${safe(details.status || '')}</strong></div>
    </div>`;
  }

  let actions = '';
  if (action?.type === 'join_request' && details.status === 'PENDING') {
    actions = '<button class="btn btn-primary" data-decision="APPROVE">Approve request</button><button class="btn btn-outline-danger" data-decision="DECLINE">Reject request</button>';
  } else if (action?.type === 'invitation_request' && details.status === 'PENDING') {
    actions = '<button class="btn btn-primary" data-decision="APPROVED">Approve access</button><button class="btn btn-outline-danger" data-decision="REJECTED">Reject request</button>';
  } else if (action?.type === 'reschedule_request' && details.status === 'PENDING') {
    actions = '<button class="btn btn-primary" data-decision="APPROVE">Approve new time</button><button class="btn btn-outline-danger" data-decision="DECLINE">Decline request</button>';
  }

  const pageLink = action?.workspace_url || notification.url || '/notifications';
  detailCard.innerHTML = `<div class="notification-detail-heading"><span class="notification-kind">${safe(notification.kind || 'INFO')}</span><time>${format(notification.created_at)}</time></div>
    <h2>${safe(notification.title || 'Notification')}</h2><p class="notification-detail-body">${safe(notification.body || '')}</p>
    ${summary}<div class="notification-detail-actions">${actions}<a class="btn btn-outline-primary" href="${safe(pageLink)}">Open related page</a></div>`;
  detailCard.querySelectorAll('[data-decision]').forEach(button => button.addEventListener('click', () => decide(button)));
}

async function load() {
  try {
    const response = await fetch(`/api/notifications/${encodeURIComponent(id)}`, {cache: 'no-store'});
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.detail || 'Could not load this notification.');
    render(payload);
    document.dispatchEvent(new Event('notifications-updated'));
  } catch (error) {
    detailCard.innerHTML = `<p class="notification-empty">${safe(error.message)}</p>`;
  }
}

async function decide(button) {
  if (!detailData?.action) return;
  button.disabled = true;
  const status = document.querySelector('#notification-action-status');
  status.textContent = 'Saving decision…';
  try {
    const action = detailData.action;
    const isInvitation = action.type === 'invitation_request';
    const response = await fetch(action.decision_url, {
      method: isInvitation ? 'PATCH' : 'POST',
      headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf},
      body: JSON.stringify(isInvitation ? {status: button.dataset.decision} : {decision: button.dataset.decision}),
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.detail || 'Could not save this decision.');
    status.textContent = button.dataset.decision === 'APPROVE' || button.dataset.decision === 'APPROVED'
      ? 'Request approved.' : 'Request declined.';
    await load();
  } catch (error) {
    status.textContent = error.message;
    button.disabled = false;
  }
}

load();
