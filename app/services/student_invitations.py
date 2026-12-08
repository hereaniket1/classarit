"""Student profile invitations issued by workspace staff."""

import hashlib
import secrets
from sqlalchemy import text
from ..auth.database import schema_name


def ensure_table(db):
    db.execute("""CREATE TABLE IF NOT EXISTS {s}.student_invitations (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL,
        student_id uuid NOT NULL, email text NOT NULL, token_hash text NOT NULL UNIQUE,
        status text NOT NULL DEFAULT 'PENDING' CHECK(status IN ('PENDING','ACCEPTED','REVOKED','EXPIRED')),
        invited_by_membership_id uuid NOT NULL, created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
        expires_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP + interval '14 days',
        accepted_by uuid, accepted_at timestamptz,
        FOREIGN KEY(workspace_id,student_id) REFERENCES {s}.students(workspace_id,id),
        FOREIGN KEY(workspace_id,invited_by_membership_id) REFERENCES {s}.workspace_memberships(workspace_id,id)
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_student_invitations_email ON {s}.student_invitations(lower(email),status)")


def ensure_schema():
    from ..auth.database import auth_engine
    from ..workspaces.db import Store

    with auth_engine().begin() as connection:
        ensure_table(Store(connection))


def issue(a, student):
    ensure_table(a.db)
    email = (student.get('email') or '').strip().lower()
    a.db.execute("""UPDATE {s}.student_invitations SET status='REVOKED'
        WHERE workspace_id=:w AND student_id=:st AND status='PENDING'
          AND lower(email)<>:email""", w=a.id, st=student['id'], email=email)
    if not email or student.get('linked_user_id'):
        return None
    a.db.execute("""UPDATE {s}.student_invitations SET status='EXPIRED'
        WHERE workspace_id=:w AND student_id=:st AND status='PENDING' AND expires_at<=CURRENT_TIMESTAMP""",
        w=a.id, st=student['id'])
    # Keep only a hash in the database, so issue a fresh link whenever staff
    # explicitly saves the unclaimed student record.
    a.db.execute("""UPDATE {s}.student_invitations SET status='REVOKED'
        WHERE workspace_id=:w AND student_id=:st AND status='PENDING'""", w=a.id, st=student['id'])
    token = secrets.token_urlsafe(32)
    a.db.insert('student_invitations', workspace_id=a.id, student_id=student['id'], email=email,
        token_hash=hashlib.sha256(token.encode()).hexdigest(), invited_by_membership_id=a.member['id'])
    return {'token': token, 'email': email, 'full_name': student['full_name']}


def invitation_by_token(db, token, *, lock=False):
    if not token or len(token) > 100:
        return None
    ensure_table(db)
    suffix = ' FOR UPDATE' if lock else ''
    return db.first("""SELECT i.*,st.full_name,st.phone,w.name AS workspace_name
        FROM {s}.student_invitations i
        JOIN {s}.students st ON st.workspace_id=i.workspace_id AND st.id=i.student_id
        JOIN {s}.workspaces w ON w.id=i.workspace_id
        WHERE i.token_hash=:hash AND i.status='PENDING' AND i.expires_at>CURRENT_TIMESTAMP
          AND st.status='ACTIVE' AND w.status='ACTIVE'""" + suffix,
        hash=hashlib.sha256(token.encode()).hexdigest())


def invitation_from_connection(connection, token, email=None):
    if not token or len(token) > 100:
        return None
    s = schema_name()
    params = {'hash': hashlib.sha256(token.encode()).hexdigest()}
    email_clause = ''
    if email is not None:
        email_clause = ' AND lower(btrim(i.email))=:email'
        params['email'] = (email or '').strip().lower()
    row = connection.execute(text(f"""SELECT i.id,i.workspace_id,i.student_id,i.email,st.full_name,
        st.phone,w.name AS workspace_name FROM {s}.student_invitations i
        JOIN {s}.students st ON st.workspace_id=i.workspace_id AND st.id=i.student_id
        JOIN {s}.workspaces w ON w.id=i.workspace_id
        WHERE i.token_hash=:hash AND i.status='PENDING' AND i.expires_at>CURRENT_TIMESTAMP
          AND st.status='ACTIVE' AND w.status='ACTIVE'{email_clause}"""), params).mappings().first()
    return dict(row) if row else None


def send(background_tasks, email, full_name, workspace_name, invite_url, db=None):
    from .notifications import _queue
    from .in_app_notifications import email_enabled

    if not email_enabled('STUDENT_INVITATION', db=db):
        return False
    subject = f"Complete your student profile for {workspace_name}"
    safe_name = (full_name or 'there').replace('<', '&lt;').replace('>', '&gt;')
    safe_workspace = (workspace_name or 'your class').replace('<', '&lt;').replace('>', '&gt;')
    html = (f"<h2>You're invited to Classarit</h2><p>Hi {safe_name},</p>"
            f"<p>{safe_workspace} added you as a student. Create or sign in to your student account "
            "with this email address, verify it, and complete your profile.</p>"
            f"<p><a href=\"{invite_url}\">Complete your student profile</a></p>")
    plain = (f"Hi {full_name or 'there'},\n\n{workspace_name} invited you to Classarit. "
             f"Use {email} to create or access your student account and complete your profile: {invite_url}")
    return bool(_queue(background_tasks, email, subject, html, plain))
