from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from ..access import access, MANAGERS
from ..schemas import (
    SessionInput,
    RecurringSessionInput,
    RecurringSeriesUpdateInput,
    RescheduleInput,
    ParticipantInput,
    CancelInput,
    AttendanceInput,
    EntitlementInput,
    BookingInput,
)
from ..services import scheduling, makeups
from ...services import notifications
from ...services.in_app_notifications import notify_workspace_roles, notify_user_ids

router = APIRouter(prefix="/api/workspaces/{workspace_id}")


def _notify_session_event(a, session_id, event_type, background_tasks, note=None):
    session = a.db.first("""SELECT cs.id,cs.title,cs.starts_at,cs.status,p.name AS program_name
        FROM {s}.class_sessions cs JOIN {s}.teaching_programs p
          ON p.workspace_id=cs.workspace_id AND p.id=cs.program_id
        WHERE cs.workspace_id=:w AND cs.id=:id""", w=a.id, id=session_id)
    if not session:
        return
    name = session.get('title') or session['program_name']
    action = {'SESSION_CREATED':'created','SESSION_RESCHEDULED':'rescheduled','SESSION_CANCELLED':'cancelled'}[event_type]
    body = note or f"{name} was {action} for {session['starts_at']} ({a.workspace['timezone']})."
    url=f"/workspaces/{a.id}#sessions"
    notify_workspace_roles(a.db,a.id,('OWNER',),f"Class session {action}",body,url,
        kind=event_type,entity_type='class_session',entity_id=session_id,
        exclude_user_id=a.user['id'],background_tasks=background_tasks)
    if event_type != 'SESSION_CREATED' or session.get('status') == 'SCHEDULED':
        linked=a.db.all("""SELECT DISTINCT st.linked_user_id FROM {s}.session_participants sp
            JOIN {s}.students st ON st.workspace_id=sp.workspace_id AND st.id=sp.student_id
            WHERE sp.workspace_id=:w AND sp.session_id=:id AND sp.status='BOOKED' AND st.linked_user_id IS NOT NULL""",
            w=a.id,id=session_id)
        notify_user_ids(a.db,[r['linked_user_id'] for r in linked],f"Class session {action}",body,
            '/student/calendar',kind=event_type,entity_type='class_session',entity_id=session_id,
            background_tasks=background_tasks)


@router.post("/sessions", status_code=201)
def create(p: SessionInput, background_tasks: BackgroundTasks, a=Depends(access)):
    row = scheduling.create(a, p)
    _notify_session_event(a,row['id'],'SESSION_CREATED',background_tasks)
    notifications.send_student_schedule_notice(background_tasks, a, [row["id"]], "added")
    return row


@router.post("/sessions/recurring", status_code=201)
def create_recurring(p: RecurringSessionInput, background_tasks: BackgroundTasks, a=Depends(access)):
    result = scheduling.create_recurring(a, p)
    if not result.get('replayed'):
        created=result.get('sessions',[])
        if created:
            _notify_session_event(a,created[0]['id'],'SESSION_CREATED',background_tasks,
                f"Recurring schedule created for {result.get('count',len(created))} sessions. First session: {created[0]['starts_at']} ({a.workspace['timezone']}).")
        notifications.send_student_schedule_notice(background_tasks, a, [row["id"] for row in result.get("sessions", [])], "added")
    return result


@router.post("/recurring-series/{series_id}/disable")
def disable_recurring_series(series_id: UUID, a=Depends(access)):
    return scheduling.disable_recurring_series(a, series_id)


@router.patch("/recurring-series/{series_id}")
def update_recurring_series(series_id: UUID, p: RecurringSeriesUpdateInput, a=Depends(access)):
    return scheduling.update_recurring_series(a, series_id, p)


@router.post("/recurring-series/{series_id}/restore")
def restore_recurring_series(series_id: UUID, a=Depends(access)):
    return scheduling.restore_recurring_series(a, series_id)


@router.patch("/sessions/{session_id}")
def reschedule(session_id: UUID, p: RescheduleInput, background_tasks: BackgroundTasks, a=Depends(access)):
    row=scheduling.reschedule(a, session_id, p)
    _notify_session_event(a,session_id,'SESSION_RESCHEDULED',background_tasks)
    return row


@router.post("/sessions/{session_id}/participants", status_code=201)
def participant(session_id: UUID, p: ParticipantInput, background_tasks: BackgroundTasks, a=Depends(access)):
    row = scheduling.book_event(a, session_id, p)
    notifications.send_student_schedule_notice(background_tasks, a, [session_id], "added")
    return row


@router.post("/sessions/{session_id}/cancel")
def cancel(session_id: UUID, p: CancelInput, background_tasks: BackgroundTasks, a=Depends(access)):
    result = makeups.cancel(a, session_id, p)
    _notify_session_event(a,session_id,'SESSION_CANCELLED',background_tasks,p.reason or None)
    notifications.send_student_schedule_notice(background_tasks, a, [session_id], "removed")
    return result


@router.delete("/sessions/{session_id}")
def delete_session(
    session_id: UUID,
    background_tasks: BackgroundTasks,
    a=Depends(access),
):
    result = makeups.cancel(
        a,
        session_id,
        CancelInput(reason="Deleted from workspace settings", grant_makeups=False),
    )
    _notify_session_event(a,session_id,'SESSION_CANCELLED',background_tasks,'A scheduled class session was cancelled.')
    notifications.send_student_schedule_notice(
        background_tasks, a, [session_id], "removed"
    )
    return result


@router.post("/sessions/{session_id}/complete")
def complete(session_id: UUID, a=Depends(access)):
    from datetime import datetime, timezone

    session = a.session(session_id)
    if session["status"] != "SCHEDULED" or session["ends_at"] > datetime.now(
        timezone.utc
    ):
        raise HTTPException(409, "Complete a scheduled session after its end time.")
    if a.db.first(
        "SELECT 1 FROM {s}.session_participants p LEFT JOIN {s}.attendance at ON at.workspace_id=p.workspace_id AND at.participant_id=p.id WHERE p.workspace_id=:w AND p.session_id=:s AND p.status='BOOKED' AND at.id IS NULL",
        w=a.id,
        s=session_id,
    ):
        raise HTTPException(409, "Mark attendance for all booked students first.")
    a.db.execute(
        "UPDATE {s}.class_sessions SET status='COMPLETED' WHERE workspace_id=:w AND id=:id",
        w=a.id,
        id=session_id,
    )
    return {"ok": True}


@router.put("/participants/{participant_id}/attendance")
def attendance(participant_id: UUID, p: AttendanceInput, a=Depends(access)):
    return scheduling.attendance(a, participant_id, p)


@router.post("/makeup-entitlements", status_code=201)
def grant(p: EntitlementInput, a=Depends(access)):
    return makeups.grant(a, p)


@router.post("/makeup-entitlements/{entitlement_id}/book", status_code=201)
def book(entitlement_id: UUID, p: BookingInput, a=Depends(access)):
    return makeups.book(a, entitlement_id, p)


@router.delete("/makeup-bookings/{booking_id}")
def release(booking_id: UUID, a=Depends(access)):
    return makeups.release(a, booking_id)
