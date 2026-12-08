"""Persistent in-app notifications and their owner-configurable delivery channels."""
from html import escape

from sqlalchemy import text

from ..auth.database import auth_engine, schema_name
from .emailer import send_email_safely

EVENTS = {
    'JOIN_REQUEST': ('Student join request', 'A student requests to join a class. Sent to the workspace owner and teaching team.'),
    'JOIN_APPROVED': ('Join request approved', 'A student is added to the requested class.'),
    'JOIN_DECLINED': ('Join request declined', 'A teacher declines a student class request.'),
    'INVITATION_REQUEST': ('Access invitation request', 'A person verifies their email and requests access to Classarit.'),
    'STUDENT_INVITATION': ('Student profile invitation', 'A workspace invites a student to verify their email and complete their profile.'),
    'SESSION_CREATED': ('New class session', 'A teacher creates a class session for a workspace.'),
    'SESSION_RESCHEDULED': ('Class session changed', 'A scheduled class is moved to a different time or venue.'),
    'SESSION_CANCELLED': ('Class session cancelled', 'A scheduled class is cancelled.'),
    'STAFF_INVITATION_ACCEPTED': ('Staff invitation accepted', 'A team member accepts a workspace invitation.'),
    'RESCHEDULE_REQUEST': ('Student reschedule request', 'A student asks the teaching team to move a class session.'),
    'RESCHEDULE_REQUEST_RECEIVED': ('Reschedule request received', 'We received your request to move a class session.'),
    'RESCHEDULE_APPROVED': ('Reschedule request approved', 'The teaching team approved your requested class time.'),
    'RESCHEDULE_DECLINED': ('Reschedule request declined', 'The teaching team could not approve your requested class time.'),
}

# Invitation approval is part of the current beta workflow, so its owner email
# starts enabled. The executive dashboard can turn either channel off later.
EMAIL_DEFAULTS = {'INVITATION_REQUEST': True, 'STUDENT_INVITATION': True}


def ensure_table(db):
    """Create notification storage on older app databases as a safe rollout fallback."""
    db.execute("""CREATE TABLE IF NOT EXISTS {s}.notifications (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id uuid NOT NULL REFERENCES {s}.app_users(id) ON DELETE CASCADE,
        kind text NOT NULL DEFAULT 'INFO', title text NOT NULL, body text,
        url text NOT NULL DEFAULT '/notifications', entity_type text, entity_id uuid,
        is_read boolean NOT NULL DEFAULT false, created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
        read_at timestamptz)""")
    db.execute("""CREATE TABLE IF NOT EXISTS {s}.notification_preferences (
        event_type text PRIMARY KEY, in_app_enabled boolean NOT NULL DEFAULT true,
        email_enabled boolean NOT NULL DEFAULT false, updated_by uuid REFERENCES {s}.app_users(id),
        updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
    db.execute("""CREATE TABLE IF NOT EXISTS {s}.session_reschedule_requests (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL,
        session_id uuid NOT NULL, student_id uuid NOT NULL,
        requested_starts_at timestamptz NOT NULL, note text,
        status text NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','APPROVED','DECLINED')),
        requested_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
        reviewed_at timestamptz, reviewed_by_membership_id uuid, decision_note text)""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_notifications_user_created ON {s}.notifications(user_id,is_read,created_at DESC)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_reschedule_requests_workspace_status ON {s}.session_reschedule_requests(workspace_id,status,requested_at DESC)")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS idx_reschedule_requests_one_pending
        ON {s}.session_reschedule_requests(session_id,student_id) WHERE status='PENDING'""")
    for event_type in EVENTS:
        db.execute("""INSERT INTO {s}.notification_preferences(event_type,in_app_enabled,email_enabled)
            VALUES (:event,:in_app,:email) ON CONFLICT(event_type) DO NOTHING""",
            event=event_type, in_app=event_type != 'STUDENT_INVITATION', email=EMAIL_DEFAULTS.get(event_type, False))
    # Earlier builds seeded every email channel as off. Only migrate untouched
    # defaults; preserve explicit choices saved from the executive dashboard.
    db.execute("""UPDATE {s}.notification_preferences SET email_enabled=true
        WHERE event_type='INVITATION_REQUEST' AND updated_by IS NULL AND NOT email_enabled""")


def ensure_schema():
    """Create notification storage when the service starts, before any request backfill."""
    from ..workspaces.db import Store
    with auth_engine().begin() as connection:
        ensure_table(Store(connection))


def preferences(db):
    ensure_table(db)
    saved = {row['event_type']: row for row in db.all(
        "SELECT event_type,in_app_enabled,email_enabled FROM {s}.notification_preferences")}
    return [{'event_type': key, 'name': value[0], 'description': value[1],
             'in_app_enabled': saved.get(key, {}).get('in_app_enabled', True),
             'email_enabled': saved.get(key, {}).get('email_enabled', EMAIL_DEFAULTS.get(key, False))}
            for key, value in EVENTS.items()]


def update_preferences(db, updates, user_id):
    ensure_table(db)
    for event_type, channels in updates.items():
        if event_type not in EVENTS:
            continue
        current = db.first("SELECT in_app_enabled,email_enabled FROM {s}.notification_preferences WHERE event_type=:event", event=event_type) or {'in_app_enabled':True,'email_enabled':EMAIL_DEFAULTS.get(event_type, False)}
        if event_type == 'STUDENT_INVITATION':
            channels = {**channels, 'in_app_enabled': False}
        db.execute("""INSERT INTO {s}.notification_preferences(event_type,in_app_enabled,email_enabled,updated_by)
            VALUES (:event,:in_app,:email,:user)
            ON CONFLICT(event_type) DO UPDATE SET in_app_enabled=EXCLUDED.in_app_enabled,
                email_enabled=EXCLUDED.email_enabled,updated_by=EXCLUDED.updated_by,updated_at=CURRENT_TIMESTAMP""",
            event=event_type, in_app=bool(channels.get('in_app_enabled', current['in_app_enabled'])),
            email=bool(channels.get('email_enabled', current['email_enabled'])), user=user_id)
    return preferences(db)


def _channels(db, event_type):
    row = db.first("SELECT in_app_enabled,email_enabled FROM {s}.notification_preferences WHERE event_type=:event",
                   event=event_type)
    return row or {'in_app_enabled': True, 'email_enabled': False}


def email_enabled(event_type, db=None):
    if db is not None:
        ensure_table(db)
        row = db.first("SELECT email_enabled FROM {s}.notification_preferences WHERE event_type=:event", event=event_type)
        return bool(row['email_enabled']) if row else EMAIL_DEFAULTS.get(event_type, False)
    from ..workspaces.db import Store
    with auth_engine().begin() as connection:
        db = Store(connection)
        ensure_table(db)
        row = db.first("SELECT email_enabled FROM {s}.notification_preferences WHERE event_type=:event", event=event_type)
        return bool(row['email_enabled']) if row else EMAIL_DEFAULTS.get(event_type, False)


def create(db, user_id, title, body, url, *, kind='INFO', entity_type=None, entity_id=None, background_tasks=None):
    if not user_id:
        return None
    ensure_table(db)
    channels = _channels(db, kind)
    row = None
    if channels['in_app_enabled']:
        row = db.insert('notifications', user_id=user_id, kind=kind, title=title, body=body,
                        url=url or '/notifications', entity_type=entity_type, entity_id=entity_id)
    if channels['email_enabled']:
        email = db.first("SELECT email FROM {s}.user_emails WHERE app_user_id=:u AND verified_at IS NOT NULL ORDER BY is_primary DESC LIMIT 1", u=user_id)
        if email and email.get('email'):
            html = f"<h2>{escape(title)}</h2><p>{escape(body or '')}</p><p><a href='{escape(url or '/notifications', quote=True)}'>Open in Classarit</a></p>"
            plain = f"{title}\n\n{body or ''}\n\nOpen in Classarit: {url or '/notifications'}"
            if background_tasks is not None:
                background_tasks.add_task(send_email_safely, email['email'], f"Classarit: {title}", html, plain)
    return row


def notify_workspace_roles(db, workspace_id, roles, title, body, url, *, kind, entity_type=None, entity_id=None,
                           exclude_user_id=None, background_tasks=None):
    ensure_table(db)
    recipients = db.all("""SELECT DISTINCT m.user_id FROM {s}.workspace_memberships m
        JOIN {s}.membership_roles r ON r.workspace_id=m.workspace_id AND r.membership_id=m.id
        WHERE m.workspace_id=:w AND m.status='ACTIVE' AND r.role=ANY(:roles)
          AND (:exclude IS NULL OR m.user_id<>:exclude)""",
        w=workspace_id, roles=list(roles), exclude=exclude_user_id)
    result=[]
    for recipient in recipients:
        saved=create(db,recipient['user_id'],title,body,url,kind=kind,entity_type=entity_type,
                    entity_id=entity_id,background_tasks=background_tasks)
        if saved: result.append(saved)
    return result


def notify_user_ids(db, user_ids, title, body, url, *, kind, entity_type=None, entity_id=None, background_tasks=None):
    result=[]
    for user_id in set(str(value) for value in user_ids if value):
        saved=create(db,user_id,title,body,url,kind=kind,entity_type=entity_type,
                    entity_id=entity_id,background_tasks=background_tasks)
        if saved: result.append(saved)
    return result


def for_user(db, user_id, limit=30, all_items=False):
    if all_items:
        return db.all("""SELECT id,kind,title,body,url,entity_type,entity_id,is_read,created_at,read_at
            FROM {s}.notifications WHERE user_id=:u ORDER BY created_at DESC""", u=user_id)
    return db.all("""SELECT id,kind,title,body,url,entity_type,entity_id,is_read,created_at,read_at
        FROM {s}.notifications WHERE user_id=:u AND (NOT is_read OR created_at >= CURRENT_TIMESTAMP - interval '5 days')
        ORDER BY is_read,created_at DESC LIMIT :limit""", u=user_id, limit=max(1,min(int(limit),100)))


def detail(db, user_id, notification_id):
    ensure_table(db)
    return db.first("""SELECT id,kind,title,body,url,entity_type,entity_id,is_read,created_at,read_at
        FROM {s}.notifications WHERE user_id=:u AND id=:id""", u=user_id, id=notification_id)


def mark_read(db, user_id, notification_id):
    return db.first("""UPDATE {s}.notifications SET is_read=true,read_at=COALESCE(read_at,CURRENT_TIMESTAMP)
        WHERE id=:id AND user_id=:u RETURNING id,is_read""", id=notification_id, u=user_id)


def mark_all_read(db, user_id):
    db.execute("UPDATE {s}.notifications SET is_read=true,read_at=COALESCE(read_at,CURRENT_TIMESTAMP) WHERE user_id=:u AND NOT is_read", u=user_id)
