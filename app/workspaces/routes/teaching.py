from uuid import UUID
from fastapi import APIRouter, Depends, BackgroundTasks, Query, Request
from ..access import access
from ..schemas import (
    ActivityInput,
    VenueInput,
    StudentInput,
    ProgramInput,
    EnrollmentInput,
    JoinRequestDecisionInput,
    OfflinePaymentInput,
    ProgramPricingInput,
    RescheduleInput,
)
from ..services import catalog
from ...services.student_invitations import issue as issue_student_invitation, send as send_student_invitation
from ...services import notifications
from ...services.in_app_notifications import create as create_notification, notify_user_ids
from pydantic import BaseModel, ConfigDict, Field, field_validator
from datetime import date, datetime
from zoneinfo import ZoneInfo
from fastapi import HTTPException
from ..access import MANAGERS

router = APIRouter(prefix="/api/workspaces/{workspace_id}")


class DiscoveryInput(BaseModel):
    student_discoverable: bool


class ClassStudentInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    full_name: str = Field(min_length=1, max_length=150)
    email: str | None = Field(default=None, max_length=254, pattern=r'^[^\s@]+@[^\s@]+\.[^\s@]+$')
    phone: str | None = Field(default=None, max_length=30)
    starts_on: date

    @field_validator('email', mode='before')
    @classmethod
    def normalize_email(cls, value):
        return value.strip().lower() if isinstance(value, str) and value.strip() else None

    @field_validator('phone', mode='before')
    @classmethod
    def normalize_phone(cls, value):
        return value.strip() if isinstance(value, str) and value.strip() else None


def _can_review_request(a, request):
    a.program(request['program_id'])


@router.get('/join-requests')
def join_requests(a=Depends(access)):
    a.allow(*MANAGERS, 'TEACHER')
    teacher_clause = "" if a.roles.intersection(MANAGERS) else "AND EXISTS (SELECT 1 FROM {s}.program_teachers pt WHERE pt.workspace_id=jr.workspace_id AND pt.program_id=jr.program_id AND pt.membership_id=:m)"
    return {'requests': a.db.all(f"""SELECT jr.id,jr.program_id,jr.student_id,jr.status,jr.requested_at,jr.reviewed_at,jr.note,
        p.name AS program_name,p.program_kind,p.pricing_type,p.price_amount,w.currency,
        st.full_name AS student_name,st.email AS student_email
        FROM {{s}}.class_join_requests jr
        JOIN {{s}}.teaching_programs p ON p.workspace_id=jr.workspace_id AND p.id=jr.program_id
        JOIN {{s}}.workspaces w ON w.id=jr.workspace_id
        JOIN {{s}}.students st ON st.workspace_id=jr.workspace_id AND st.id=jr.student_id
        WHERE jr.workspace_id=:w {teacher_clause}
        ORDER BY CASE WHEN jr.status='PENDING' THEN 0 ELSE 1 END,jr.requested_at DESC""", w=a.id, m=a.member['id'])}


@router.post('/join-requests/{request_id}/decision')
def decide_join_request(request_id: UUID, p: JoinRequestDecisionInput, background_tasks: BackgroundTasks, a=Depends(access)):
    a.allow(*MANAGERS, 'TEACHER')
    row = a.db.first("SELECT * FROM {s}.class_join_requests WHERE workspace_id=:w AND id=:id FOR UPDATE", w=a.id, id=request_id)
    if not row:
        raise HTTPException(404, 'Join request not found.')
    _can_review_request(a, row)
    if row['status'] != 'PENDING':
        raise HTTPException(409, 'This join request has already been reviewed.')
    if p.decision == 'DECLINE':
        a.db.execute("UPDATE {s}.class_join_requests SET status='DECLINED',reviewed_at=CURRENT_TIMESTAMP,reviewed_by_membership_id=:m,note=:note WHERE workspace_id=:w AND id=:id", w=a.id, id=request_id, m=a.member['id'], note=p.note)
        student_user = a.db.first("SELECT linked_user_id FROM {s}.students WHERE workspace_id=:w AND id=:id", w=a.id, id=row['student_id'])
        if student_user and student_user.get('linked_user_id'):
            declined_program = a.program(row['program_id'])
            create_notification(a.db, student_user['linked_user_id'], 'Join request declined',
                f"Your request to join {declined_program['name']} was declined.",
                '/student/classes', kind='JOIN_DECLINED', entity_type='class_join_request', entity_id=request_id,
                background_tasks=background_tasks)
        return {'status': 'DECLINED'}
    program = a.program(row['program_id'])
    student = a.db.first("SELECT * FROM {s}.students WHERE workspace_id=:w AND id=:id AND status='ACTIVE'", w=a.id, id=row['student_id'])
    if not student:
        raise HTTPException(409, 'The student record is no longer active.')
    active = a.db.first("SELECT id FROM {s}.enrollments WHERE workspace_id=:w AND program_id=:p AND student_id=:st AND status IN ('ACTIVE','PAUSED')", w=a.id, p=row['program_id'], st=row['student_id'])
    enrollment = active or catalog.enroll_student(a, program, EnrollmentInput(student_id=row['student_id'], starts_on=datetime.now(ZoneInfo(a.workspace['timezone'])).date()))
    a.db.execute("UPDATE {s}.class_join_requests SET status='APPROVED',reviewed_at=CURRENT_TIMESTAMP,reviewed_by_membership_id=:m,note=:note WHERE workspace_id=:w AND id=:id", w=a.id, id=request_id, m=a.member['id'], note=p.note)
    if student.get('linked_user_id'):
        create_notification(a.db, student['linked_user_id'], 'Join request approved',
            f"Your request to join {program['name']} was approved.",
            '/student/classes', kind='JOIN_APPROVED', entity_type='class_join_request', entity_id=request_id,
            background_tasks=background_tasks)
    return {'status': 'APPROVED', 'enrollment_id': enrollment['id']}


@router.post('/reschedule-requests/{request_id}/decision')
def decide_reschedule_request(
    request_id: UUID, payload: JoinRequestDecisionInput, background_tasks: BackgroundTasks,
    a=Depends(access),
):
    a.allow(*MANAGERS)
    request = a.db.first("""SELECT * FROM {s}.session_reschedule_requests
        WHERE workspace_id=:workspace AND id=:id FOR UPDATE""", workspace=a.id, id=request_id)
    if not request:
        raise HTTPException(404, 'Reschedule request not found.')
    if request['status'] != 'PENDING':
        raise HTTPException(409, 'This reschedule request has already been reviewed.')
    student = a.db.first("""SELECT id,full_name,linked_user_id FROM {s}.students
        WHERE workspace_id=:workspace AND id=:id AND status='ACTIVE'""",
        workspace=a.id, id=request['student_id'])
    if not student:
        raise HTTPException(409, 'The student record is no longer active.')
    if payload.decision == 'APPROVE':
        session = a.session(request['session_id'])
        program = a.program(session['program_id'])
        duration = session['ends_at'] - session['starts_at']
        updated = scheduling.reschedule(a, request['session_id'], RescheduleInput(
            starts_at=request['requested_starts_at'],
            ends_at=request['requested_starts_at'] + duration,
            delivery_mode=session['delivery_mode'], meeting_url=session.get('meeting_url'),
            venue_id=session.get('venue_id'), space_id=session.get('space_id')))
        status = 'APPROVED'
        body = f"Your requested time for {session.get('title') or program['name']} was approved. The session now starts at {updated['starts_at']} ({a.workspace['timezone']})."
        # Other booked students receive a schedule-change notice too.
        others = a.db.all("""SELECT DISTINCT st.linked_user_id FROM {s}.session_participants sp
            JOIN {s}.students st ON st.workspace_id=sp.workspace_id AND st.id=sp.student_id
            WHERE sp.workspace_id=:workspace AND sp.session_id=:session AND sp.status='BOOKED'
              AND st.linked_user_id IS NOT NULL AND st.id<>:student""",
            workspace=a.id, session=request['session_id'], student=student['id'])
        notify_user_ids(a.db, [row['linked_user_id'] for row in others], 'Class session rescheduled',
            f"A class session was moved to {updated['starts_at']} ({a.workspace['timezone']}).",
            '/student/calendar', kind='SESSION_RESCHEDULED', entity_type='class_session',
            entity_id=request['session_id'], background_tasks=background_tasks)
    else:
        status = 'DECLINED'
        body = f"Your request to move the class session was declined by the teaching team."
    a.db.execute("""UPDATE {s}.session_reschedule_requests SET status=:status,
        reviewed_at=CURRENT_TIMESTAMP,reviewed_by_membership_id=:membership,decision_note=:note
        WHERE workspace_id=:workspace AND id=:id""", status=status, membership=a.member['id'],
        note=payload.note or None, workspace=a.id, id=request_id)
    if student.get('linked_user_id'):
        create_notification(a.db, student['linked_user_id'],
            'Reschedule request approved' if status == 'APPROVED' else 'Reschedule request declined',
            body, '/student/calendar',
            kind='RESCHEDULE_APPROVED' if status == 'APPROVED' else 'RESCHEDULE_DECLINED',
            entity_type='session_reschedule_request', entity_id=request_id,
            background_tasks=background_tasks)
    return {'status': status}


@router.get('/offline-payments')
def offline_payments(a=Depends(access)):
    a.allow(*MANAGERS, 'TEACHER')
    teacher_clause = "" if a.roles.intersection(MANAGERS) else "AND EXISTS (SELECT 1 FROM {s}.program_teachers pt WHERE pt.workspace_id=op.workspace_id AND pt.program_id=op.program_id AND pt.membership_id=:m)"
    return {'payments': a.db.all(f"""SELECT op.*,st.full_name AS student_name,p.name AS program_name,
        COALESCE(cs.title,p.name) AS session_title
        FROM {{s}}.offline_payments op
        JOIN {{s}}.students st ON st.workspace_id=op.workspace_id AND st.id=op.student_id
        JOIN {{s}}.teaching_programs p ON p.workspace_id=op.workspace_id AND p.id=op.program_id
        LEFT JOIN {{s}}.class_sessions cs ON cs.workspace_id=op.workspace_id AND cs.id=op.session_id
        WHERE op.workspace_id=:w {teacher_clause}
        ORDER BY op.payment_date DESC,op.created_at DESC""", w=a.id, m=a.member['id'])}


@router.post('/offline-payments', status_code=201)
def create_offline_payment(p: OfflinePaymentInput, a=Depends(access)):
    a.allow(*MANAGERS, 'TEACHER')
    program = a.program(p.program_id)
    student = a.db.first("SELECT id FROM {s}.students WHERE workspace_id=:w AND id=:id AND status='ACTIVE'", w=a.id, id=p.student_id)
    if not student:
        raise HTTPException(404, 'Active student not found.')
    if p.session_id:
        session = a.session(p.session_id)
        if session['program_id'] != p.program_id:
            raise HTTPException(422, 'The selected session belongs to another class.')
    row = a.db.insert('offline_payments', workspace_id=a.id, student_id=p.student_id,
                      program_id=p.program_id, session_id=p.session_id, amount=p.amount,
                      currency=a.workspace['currency'], payment_date=p.payment_date,
                      payment_method=p.payment_method, transaction_number=p.transaction_number,
                      notes=p.notes, recorded_by_membership_id=a.member['id'])
    return row


@router.get('/students/search')
def search_students(q: str = Query('', max_length=150), a=Depends(access)):
    """Return minimal active-student matches for staff lookup fields."""
    term = q.strip()
    if len(term) < 2:
        return {'students': []}
    return {'students': a.db.all("""WITH known_students AS (
        SELECT st.id,st.full_name,st.email,st.phone,w.name AS workspace_name,
               CASE WHEN st.workspace_id=:w THEN 0 ELSE 1 END AS scope_rank
        FROM {s}.students st
        JOIN {s}.workspaces w ON w.id=st.workspace_id AND w.status='ACTIVE'
        WHERE st.status='ACTIVE'
          AND (st.full_name ILIKE :q OR COALESCE(st.email,'') ILIKE :q)
    ), verified_student_accounts AS (
        SELECT NULL::uuid AS id,u.full_name,e.email,u.phone,NULL::text AS workspace_name,2 AS scope_rank
        FROM {s}.app_users u
        JOIN {s}.user_emails e ON e.app_user_id=u.id AND e.is_primary=true AND e.verified_at IS NOT NULL
        WHERE u.status='ACTIVE' AND u.account_type='STUDENT'
          AND (u.full_name ILIKE :q OR e.email::text ILIKE :q)
          AND NOT EXISTS (
            SELECT 1 FROM {s}.students st
            WHERE st.linked_user_id=u.id AND st.status='ACTIVE'
          )
    )
    SELECT id,full_name,email,phone,workspace_name
    FROM (SELECT * FROM known_students UNION ALL SELECT * FROM verified_student_accounts) matches
    ORDER BY scope_rank,lower(full_name),id NULLS LAST LIMIT 20""", w=a.id, q=f'%{term}%')}


@router.put('/programs/{program_id}/discovery')
def discovery(program_id: UUID, p: DiscoveryInput, a=Depends(access)):
    a.allow(*MANAGERS, 'TEACHER')
    program = a.program(program_id)
    if program['program_kind'] != 'COURSE':
        raise HTTPException(422, 'Only courses support student self-enrollment.')
    a.db.execute('UPDATE {s}.teaching_programs SET student_discoverable=:listed WHERE workspace_id=:w AND id=:p',
                 listed=p.student_discoverable, w=a.id, p=program_id)
    return {'ok': True}


@router.post('/programs/{program_id}/student-enrollment', status_code=201)
def class_student(program_id: UUID, p: ClassStudentInput, request: Request,
                  background_tasks: BackgroundTasks, a=Depends(access)):
    a.allow(*MANAGERS, 'TEACHER')
    program = a.program(program_id)  # Teachers can add only to their assigned classes.
    catalog.reject_existing_teacher_or_student_email(a, p.email)
    student = a.db.first('SELECT * FROM {s}.students WHERE workspace_id=:w AND lower(btrim(email))=:email ORDER BY created_at,id LIMIT 1',
                         w=a.id, email=(p.email or '').strip().lower()) if p.email else None
    if not student:
        student = catalog.create_student_record(a, StudentInput(full_name=p.full_name.strip(),email=p.email,phone=p.phone))
    invitation = issue_student_invitation(a, student)
    invitation_sent = False
    if invitation:
        invite_url = str(request.url_for('student_invitation_page', token=invitation['token']))
        invitation_sent = send_student_invitation(background_tasks, invitation['email'], invitation['full_name'], a.workspace['name'], invite_url, a.db)
    existing = a.db.first("SELECT id FROM {s}.enrollments WHERE workspace_id=:w AND program_id=:p AND student_id=:st AND status IN ('ACTIVE','PAUSED')",
                          w=a.id,p=program_id,st=student['id'])
    if existing:
        return {**existing, 'student_invitation_sent': invitation_sent,
                'student_invitation_created': bool(invitation),
                'student_profile_linked': bool(student.get('linked_user_id')),
                'student_has_email': bool(student.get('email'))}
    enrollment = catalog.enroll_student(a, program, EnrollmentInput(student_id=student['id'], starts_on=p.starts_on))
    return {**enrollment, 'student_invitation_sent': invitation_sent,
            'student_invitation_created': bool(invitation),
            'student_profile_linked': bool(student.get('linked_user_id')),
            'student_has_email': bool(student.get('email'))}


@router.post("/activities", status_code=201)
def activity(p: ActivityInput, a=Depends(access)):
    return catalog.activity(a, p)


@router.post("/venues", status_code=201)
def venue(p: VenueInput, a=Depends(access)):
    return catalog.venue(a, p)


@router.post("/students", status_code=201)
def student(p: StudentInput, request: Request, background_tasks: BackgroundTasks, a=Depends(access)):
    row = catalog.student(a, p)
    invitation = issue_student_invitation(a, row)
    sent = False
    if invitation:
        invite_url = str(request.url_for('student_invitation_page', token=invitation['token']))
        sent = send_student_invitation(background_tasks, invitation['email'], invitation['full_name'], a.workspace['name'], invite_url, a.db)
    return {**row, 'student_invitation_sent': sent,
            'student_invitation_created': bool(invitation),
            'student_profile_linked': bool(row.get('linked_user_id')),
            'student_has_email': bool(row.get('email'))}


@router.post("/programs", status_code=201)
def program(p: ProgramInput, a=Depends(access)):
    return catalog.program(a, p)


@router.patch("/programs/{program_id}")
def update_program(program_id: UUID, p: ProgramInput, a=Depends(access)):
    return catalog.update_program(a, program_id, p)


@router.patch("/programs/{program_id}/pricing")
def update_program_pricing(program_id: UUID, p: ProgramPricingInput, a=Depends(access)):
    a.allow(*MANAGERS, "TEACHER")
    a.program(program_id)
    return a.db.first("""UPDATE {s}.teaching_programs
        SET pricing_type=:pricing_type, price_amount=:price_amount, updated_at=CURRENT_TIMESTAMP
        WHERE workspace_id=:w AND id=:id RETURNING *""", w=a.id, id=program_id,
        pricing_type=p.pricing_type, price_amount=p.price_amount)


@router.delete("/programs/{program_id}")
def delete_program(
    program_id: UUID,
    background_tasks: BackgroundTasks,
    a=Depends(access),
):
    result = catalog.archive_program(a, program_id)
    notifications.send_student_schedule_notice(
        background_tasks, a, result.get("cancelled_session_ids", []), "removed"
    )
    return result


@router.delete("/venues/{venue_id}")
def delete_venue(venue_id: UUID, a=Depends(access)):
    return catalog.archive_venue(a, venue_id)


@router.delete("/students/{student_id}")
def delete_student(
    student_id: UUID,
    background_tasks: BackgroundTasks,
    a=Depends(access),
):
    session_ids = [
        row["session_id"]
        for row in a.db.all(
            """SELECT DISTINCT sp.session_id
            FROM {s}.session_participants sp
            JOIN {s}.class_sessions cs
              ON cs.workspace_id=sp.workspace_id AND cs.id=sp.session_id
            WHERE sp.workspace_id=:w AND sp.student_id=:student
              AND sp.status='BOOKED' AND cs.status='SCHEDULED'
              AND cs.starts_at>CURRENT_TIMESTAMP""",
            w=a.id,
            student=student_id,
        )
    ]
    notifications.send_student_schedule_notice(
        background_tasks, a, session_ids, "removed"
    )
    return catalog.archive_student(a, student_id)


@router.post("/programs/{program_id}/enrollments", status_code=201)
def enroll(program_id: UUID, p: EnrollmentInput, a=Depends(access)):
    return catalog.enroll(a, program_id, p)


from ..schemas import TeacherAssignmentInput


@router.patch("/students/{student_id}")
def update_student(student_id: UUID, p: StudentInput, request: Request,
                   background_tasks: BackgroundTasks, a=Depends(access)):
    row = catalog.update_student(a, student_id, p)
    invitation = issue_student_invitation(a, row)
    sent = False
    if invitation:
        invite_url = str(request.url_for('student_invitation_page', token=invitation['token']))
        sent = send_student_invitation(background_tasks, invitation['email'], invitation['full_name'], a.workspace['name'], invite_url, a.db)
    return {**row, 'student_invitation_sent': sent,
            'student_invitation_created': bool(invitation),
            'student_profile_linked': bool(row.get('linked_user_id')),
            'student_has_email': bool(row.get('email'))}


@router.post("/enrollments/{enrollment_id}/end")
def end_enrollment(enrollment_id: UUID, a=Depends(access)):
    return catalog.end_enrollment(a, enrollment_id)


@router.put("/programs/{program_id}/teachers")
def assign_teachers(program_id: UUID, p: TeacherAssignmentInput, a=Depends(access)):
    return catalog.assign_teachers(a, program_id, p)
