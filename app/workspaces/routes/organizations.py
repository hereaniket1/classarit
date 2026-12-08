from uuid import UUID
from fastapi import APIRouter, Depends, Request, HTTPException, Query, BackgroundTasks
from ...auth.dependencies import require_user
from ..db import transaction
from ..access import access
from ..schemas import (
    WorkspaceInput,
    WorkspaceUpdateInput,
    WorkspaceDeleteInput,
    InviteInput,
    MemberInput,
    PolicyInput,
)
from ..services import organizations, queries, makeups, overview
from ...services import notifications
from ...services.in_app_notifications import notify_workspace_roles

router = APIRouter(prefix="/api")


@router.get("/workspaces")
def listing(db=Depends(transaction), user=Depends(require_user)):
    return organizations.memberships(db, user)


@router.post("/workspaces", status_code=201)
def create(p: WorkspaceInput, db=Depends(transaction), user=Depends(require_user)):
    return organizations.create_workspace(db, user, p)


@router.patch("/workspaces/{workspace_id}")
def update_workspace(p: WorkspaceUpdateInput, a=Depends(access)):
    return organizations.update_workspace(a, p)


@router.delete("/workspaces/{workspace_id}")
def delete_workspace(p: WorkspaceDeleteInput, a=Depends(access)):
    return organizations.delete_workspace(a, p)


@router.post("/invitations/{token}/accept")
def accept(
    token: str, request: Request, background_tasks: BackgroundTasks,
    db=Depends(transaction), user=Depends(require_user)
):
    result = organizations.accept_invite(db, user, token)
    workspace = db.first("SELECT name FROM {s}.workspaces WHERE id=:w", w=result['workspace_id'])
    notify_workspace_roles(db,result['workspace_id'],('OWNER',),'Team invitation accepted',
        f"{user.get('full_name') or user.get('email') or 'A team member'} accepted the invitation to {workspace['name'] if workspace else 'your workspace'}.",
        f"/workspaces/{result['workspace_id']}#settings",kind='STAFF_INVITATION_ACCEPTED',
        entity_type='workspace',entity_id=result['workspace_id'],exclude_user_id=user['id'],
        background_tasks=background_tasks)
    request.session.pop("pending_invitation", None)
    return result


@router.get("/workspaces/{workspace_id}/snapshot")
def snapshot(a=Depends(access)):
    return queries.snapshot(a)


@router.get("/workspaces/{workspace_id}/calendar")
def calendar(month: str = Query(pattern=r"^\d{4}-\d{2}$"), a=Depends(access)):
    return queries.calendar_month(a, month)


@router.get("/workspaces/{workspace_id}/section/{section}")
def workspace_section(
    section: str,
    month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    history: bool = False,
    a=Depends(access),
):
    return queries.section(a, section, month, history=history)


@router.post("/workspaces/{workspace_id}/invitations", status_code=201)
def invite(p: InviteInput, request: Request, background_tasks: BackgroundTasks, a=Depends(access)):
    result = organizations.invite(a, p)
    result["url"] = str(request.url_for("invitation_page", token=result.pop("token")))
    notifications.send_invitation(
        background_tasks,
        result["email"],
        a.workspace["name"],
        result["url"],
        p.roles,
        expires_hours=72,
    )
    return result


@router.delete("/workspaces/{workspace_id}/invitations/{invitation_id}")
def revoke(invitation_id: UUID, a=Depends(access)):
    a.allow("OWNER", "ADMIN")
    a.db.get("workspace_invitations", a.id, invitation_id)
    a.db.execute(
        "UPDATE {s}.workspace_invitations SET status='REVOKED' WHERE workspace_id=:w AND id=:id AND status='PENDING'",
        w=a.id,
        id=invitation_id,
    )
    return {"ok": True}


@router.patch("/workspaces/{workspace_id}/members/{member_id}")
def member(member_id: UUID, p: MemberInput, background_tasks: BackgroundTasks, a=Depends(access)):
    before = organizations.member_contact(a, member_id)
    result = organizations.update_member(a, member_id, p)
    after = organizations.member_contact(a, member_id)
    if before and after and before.get("email"):
        old_roles = set(before.get("roles") or [])
        new_roles = set(after.get("roles") or [])
        teacher_related = "TEACHER" in old_roles or "TEACHER" in new_roles
        removed = before.get("status") == "ACTIVE" and after.get("status") != "ACTIVE"
        changed = old_roles != new_roles
        if teacher_related and (removed or changed):
            if removed:
                change = "Your teacher access was removed or deactivated."
            elif "TEACHER" in new_roles and "TEACHER" not in old_roles:
                change = "You were added as a teacher."
            elif "TEACHER" in old_roles and "TEACHER" not in new_roles:
                change = "Your teacher role was removed."
            else:
                change = "Your teacher access was updated."
            notifications.send_staff_change(background_tasks, before["email"], a.workspace["name"], before.get("full_name"), change)
    return result


@router.delete("/workspaces/{workspace_id}/members/{member_id}")
def remove_member(
    member_id: UUID,
    background_tasks: BackgroundTasks,
    a=Depends(access),
):
    before = organizations.member_contact(a, member_id)
    result = organizations.remove_member(a, member_id)
    if before and before.get("email"):
        notifications.send_staff_change(
            background_tasks,
            before["email"],
            a.workspace["name"],
            before.get("full_name"),
            "Your workspace access was removed.",
        )
    return result


@router.put("/workspaces/{workspace_id}/makeup-policy")
def policy(p: PolicyInput, a=Depends(access)):
    return makeups.policy(a, p)


@router.get("/dashboard/overview")
def account_overview(user=Depends(require_user), db=Depends(transaction)):
    return overview.dashboard_data(db, user)
