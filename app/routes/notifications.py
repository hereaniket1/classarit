from uuid import UUID
from fastapi import APIRouter, Depends, Query, Request, HTTPException
from fastapi.responses import HTMLResponse
from ..auth.dependencies import require_dashboard_user
from ..workspaces.db import transaction
from ..services.in_app_notifications import ensure_table, for_user, detail, mark_read, mark_all_read
from ..services.in_app_notifications import create as create_notification
from ..views import templates

router = APIRouter()


def _backfill_join_requests(db, user):
    """Ensure pending requests remain visible even if created before notifications existed."""
    recipients = db.all("""SELECT DISTINCT w.id AS workspace_id, jr.id, jr.student_id, p.name AS program_name,
        st.full_name AS student_name
        FROM {s}.class_join_requests jr
        JOIN {s}.teaching_programs p ON p.id=jr.program_id AND p.workspace_id=jr.workspace_id
        JOIN {s}.students st ON st.id=jr.student_id AND st.workspace_id=jr.workspace_id
        JOIN {s}.workspace_memberships m ON m.workspace_id=jr.workspace_id AND m.status='ACTIVE' AND m.user_id=:u
        JOIN {s}.membership_roles mr ON mr.workspace_id=m.workspace_id AND mr.membership_id=m.id
        JOIN {s}.workspaces w ON w.id=jr.workspace_id
        WHERE jr.status='PENDING' AND (
            mr.role IN ('OWNER','ADMIN','OPERATOR') OR
            (mr.role='TEACHER' AND EXISTS (SELECT 1 FROM {s}.program_teachers pt
                WHERE pt.workspace_id=jr.workspace_id AND pt.program_id=jr.program_id
                  AND pt.membership_id=m.id))
          )
          AND NOT EXISTS (SELECT 1 FROM {s}.notifications n WHERE n.user_id=:u AND n.entity_type='class_join_request' AND n.entity_id=jr.id)""", u=user['id'])
    for row in recipients:
        create_notification(db, user['id'], 'New class join request',
            f"{row['student_name']} requested to join {row['program_name']}.",
            f"/workspaces/{row['workspace_id']}#classes", kind='JOIN_REQUEST',
            entity_type='class_join_request', entity_id=row['id'])
    if (user.get('email') or '').lower() == 'aniketpathak1@gmail.com':
        requests=db.all("""SELECT i.id,i.full_name,i.email,i.country,i.usage_type
            FROM {s}.interest i WHERE i.status='PENDING'
              AND (NOT i.verification_required OR i.email_verified_at IS NOT NULL)
              AND NOT EXISTS (SELECT 1 FROM {s}.notifications n WHERE n.user_id=:u
                AND n.kind='INVITATION_REQUEST' AND n.entity_type='invitation_request' AND n.entity_id=i.id)""", u=user['id'])
        for row in requests:
            create_notification(db,user['id'],'New invitation request',
                f"{row['full_name']} ({row['email']}) requested {row['usage_type']} access from {row['country']}.",
                '/executive',kind='INVITATION_REQUEST',entity_type='invitation_request',entity_id=row['id'])


@router.get('/api/notifications')
def notifications(all: bool = Query(False), user=Depends(require_dashboard_user), db=Depends(transaction)):
    # Notification tables and preferences are prepared during application startup.
    # Avoid running schema DDL and legacy backfills on every page/API load.
    rows = for_user(db, user['id'], limit=10, all_items=all)
    unread = db.first("SELECT count(*) AS total FROM {s}.notifications WHERE user_id=:u AND NOT is_read", u=user['id'])
    return {'notifications': rows, 'unread': int((unread or {}).get('total') or 0)}


@router.get('/notifications', response_class=HTMLResponse)
def notifications_page(request: Request, user=Depends(require_dashboard_user), db=Depends(transaction)):
    from ..workspaces.services.organizations import memberships
    workspaces = memberships(db, user) if user.get('account_type') != 'STUDENT' else []
    current = next((w for w in workspaces if str(w['id']) == str(user.get('default_workspace_id'))), None) or (workspaces[0] if workspaces else None)
    roles = {role for item in workspaces for role in (item.get('roles') or [])}
    return templates.TemplateResponse('notifications.html', {
        'request': request, 'user': user, 'csrf_token': request.session.get('csrf', ''),
        'workspaces': workspaces, 'workspace': current,
        'organization_account': user.get('account_type') == 'ORGANIZATION',
        'display_role': user.get('user_type') or 'MEMBER',
        'teacher_only': bool(roles) and not roles.intersection({'OWNER','ADMIN','OPERATOR'}),
        'owner_view': 'OWNER' in roles,
        'executive_access': (user.get('email') or '').lower() == 'aniketpathak1@gmail.com',
    })


@router.get('/notifications/{notification_id}', response_class=HTMLResponse)
def notification_detail_page(notification_id: UUID, request: Request, user=Depends(require_dashboard_user), db=Depends(transaction)):
    from ..workspaces.services.organizations import memberships
    workspaces = memberships(db, user) if user.get('account_type') != 'STUDENT' else []
    current = next((w for w in workspaces if str(w['id']) == str(user.get('default_workspace_id'))), None) or (workspaces[0] if workspaces else None)
    roles = {role for item in workspaces for role in (item.get('roles') or [])}
    return templates.TemplateResponse('notification_detail.html', {
        'request': request, 'user': user, 'csrf_token': request.session.get('csrf', ''),
        'notification_id': str(notification_id), 'workspaces': workspaces, 'workspace': current,
        'organization_account': user.get('account_type') == 'ORGANIZATION',
        'display_role': user.get('user_type') or 'MEMBER',
        'teacher_only': bool(roles) and not roles.intersection({'OWNER','ADMIN','OPERATOR'}),
        'owner_view': 'OWNER' in roles,
        'executive_access': (user.get('email') or '').lower() == 'aniketpathak1@gmail.com',
        'sidebar_active': 'notifications',
    })


@router.get('/api/notifications/{notification_id}')
def notification_detail(notification_id: UUID, user=Depends(require_dashboard_user), db=Depends(transaction)):
    row = detail(db, user['id'], notification_id)
    if not row:
        raise HTTPException(404, 'Notification not found.')
    mark_read(db, user['id'], notification_id)
    row['is_read'] = True
    info = {}
    action = None
    if row.get('entity_type') == 'class_join_request' and row.get('entity_id'):
        info = db.first("""SELECT jr.id,jr.status,jr.requested_at,jr.note,p.name AS class_name,
            st.full_name AS student_name,st.email AS student_email,w.id AS workspace_id,w.name AS workspace_name
            FROM {s}.class_join_requests jr JOIN {s}.teaching_programs p ON p.workspace_id=jr.workspace_id AND p.id=jr.program_id
            JOIN {s}.students st ON st.workspace_id=jr.workspace_id AND st.id=jr.student_id
            JOIN {s}.workspaces w ON w.id=jr.workspace_id WHERE jr.id=:id""", id=row['entity_id']) or {}
        if info.get('status') == 'PENDING':
            permitted = db.first("""SELECT 1 FROM {s}.workspace_memberships m JOIN {s}.membership_roles r
                ON r.workspace_id=m.workspace_id AND r.membership_id=m.id
                WHERE m.workspace_id=:w AND m.user_id=:u AND m.status='ACTIVE'
                  AND r.role IN ('OWNER','ADMIN','OPERATOR')
                UNION ALL SELECT 1 FROM {s}.workspace_memberships m JOIN {s}.membership_roles r
                ON r.workspace_id=m.workspace_id AND r.membership_id=m.id
                JOIN {s}.program_teachers pt ON pt.workspace_id=m.workspace_id AND pt.membership_id=m.id
                JOIN {s}.class_join_requests jr ON jr.workspace_id=pt.workspace_id AND jr.program_id=pt.program_id
                WHERE m.workspace_id=:w AND m.user_id=:u AND m.status='ACTIVE' AND r.role='TEACHER' AND jr.id=:id LIMIT 1""",
                w=info.get('workspace_id'), u=user['id'], id=row['entity_id'])
            if permitted:
                action = {'type':'join_request','workspace_id':str(info['workspace_id']),
                          'request_id':str(row['entity_id']), 'decision_url':f"/api/workspaces/{info['workspace_id']}/join-requests/{row['entity_id']}/decision",
                          'workspace_url':f"/workspaces/{info['workspace_id']}#classes"}
    elif row.get('entity_type') == 'invitation_request' and row.get('entity_id'):
        if (user.get('email') or '').lower() in {'aniketpathak1@gmail.com'}:
            from ..auth.database import auth_engine, schema_name
            from sqlalchemy import text
            with auth_engine().connect() as conn:
                result=conn.execute(text(f"SELECT id,full_name,email,country,usage_type,status,requested_at,email_verified_at FROM {schema_name()}.interest WHERE id=:id"), {'id':row['entity_id']}).mappings().first()
            info=dict(result) if result else {}
            if info.get('status') == 'PENDING' and info.get('email_verified_at'):
                action={'type':'invitation_request','request_id':str(row['entity_id']),
                        'decision_url':f"/api/executive/invitation-requests/{row['entity_id']}",
                        'workspace_url':'/executive'}
    elif row.get('entity_type') == 'session_reschedule_request' and row.get('entity_id'):
        info = db.first("""SELECT r.id,r.status,r.requested_at,r.requested_starts_at,r.note,r.decision_note,
            cs.starts_at AS current_starts_at,cs.ends_at AS current_ends_at,
            COALESCE(cs.title,p.name) AS session_title,p.name AS class_name,
            st.full_name AS student_name,st.email AS student_email,
            w.id AS workspace_id,w.name AS workspace_name,w.timezone
            FROM {s}.session_reschedule_requests r
            JOIN {s}.class_sessions cs ON cs.workspace_id=r.workspace_id AND cs.id=r.session_id
            JOIN {s}.teaching_programs p ON p.workspace_id=cs.workspace_id AND p.id=cs.program_id
            JOIN {s}.students st ON st.workspace_id=r.workspace_id AND st.id=r.student_id
            JOIN {s}.workspaces w ON w.id=r.workspace_id WHERE r.id=:id""", id=row['entity_id']) or {}
        if info.get('status') == 'PENDING':
            permitted = db.first("""SELECT 1 FROM {s}.workspace_memberships m
                JOIN {s}.membership_roles r ON r.workspace_id=m.workspace_id AND r.membership_id=m.id
                WHERE m.workspace_id=:workspace AND m.user_id=:user AND m.status='ACTIVE'
                  AND r.role IN ('OWNER','ADMIN','OPERATOR') LIMIT 1""",
                workspace=info.get('workspace_id'), user=user['id'])
            if permitted:
                action={'type':'reschedule_request','request_id':str(row['entity_id']),
                    'decision_url':f"/api/workspaces/{info['workspace_id']}/reschedule-requests/{row['entity_id']}/decision",
                    'workspace_url':f"/workspaces/{info['workspace_id']}#sessions"}
    elif row.get('entity_type') == 'class_session' and row.get('entity_id'):
        info = db.first("""SELECT cs.id,cs.title,cs.starts_at,cs.ends_at,cs.status,p.name AS class_name,
            w.id AS workspace_id,w.name AS workspace_name,w.timezone
            FROM {s}.class_sessions cs JOIN {s}.teaching_programs p ON p.workspace_id=cs.workspace_id AND p.id=cs.program_id
            JOIN {s}.workspaces w ON w.id=cs.workspace_id WHERE cs.id=:id""", id=row['entity_id']) or {}
        if info.get('workspace_id'):
            target='/student/calendar' if user.get('account_type') == 'STUDENT' else f"/workspaces/{info['workspace_id']}#sessions"
            action={'type':'open_page','workspace_url':target}
    return {'notification':row,'details':info,'action':action}


@router.post('/api/notifications/{notification_id}/read')
def read(notification_id: UUID, user=Depends(require_dashboard_user), db=Depends(transaction)):
    ensure_table(db)
    return {'ok': bool(mark_read(db, user['id'], notification_id))}


@router.post('/api/notifications/read-all')
def read_all(user=Depends(require_dashboard_user), db=Depends(transaction)):
    ensure_table(db)
    mark_all_read(db, user['id'])
    return {'ok': True}
