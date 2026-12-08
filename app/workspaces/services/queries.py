"""Dashboard projection. Teacher-only memberships see assigned teaching records."""

from datetime import date, datetime, timezone, timedelta
import re
from zoneinfo import ZoneInfo
from ..access import MANAGERS


def snapshot(a):
    db = a.db
    result = {
        "workspace": a.workspace,
        "roles": sorted(a.roles),
        "membership_id": a.member["id"],
    }
    tables = {
        "activities": "activities",
        "venues": "venues",
        "spaces": "venue_spaces",
        "programs": "teaching_programs",
        "program_teachers": "program_teachers",
        "students": "students",
        "enrollments": "enrollments",
        "sessions": "class_sessions",
        "recurring_series": "recurring_session_series",
        "session_teachers": "session_teachers",
        "participants": "session_participants",
        "attendance": "attendance",
        "entitlements": "makeup_entitlements",
        "bookings": "makeup_bookings",
        "guardians": "guardians",
        "student_guardians": "student_guardians",
        "join_requests": "class_join_requests",
        "offline_payments": "offline_payments",
    }
    for key, table in tables.items():
        result[key] = db.all(
            f"SELECT * FROM {{s}}.{table} WHERE workspace_id=:w", w=a.id
        )
    result["members"] = db.all(
        "SELECT m.id,m.status,u.full_name,array_agg(r.role ORDER BY r.role) roles FROM {s}.workspace_memberships m JOIN {s}.app_users u ON u.id=m.user_id JOIN {s}.membership_roles r ON r.membership_id=m.id AND r.workspace_id=m.workspace_id WHERE m.workspace_id=:w GROUP BY m.id,u.full_name ORDER BY u.full_name",
        w=a.id,
    )
    result["policy"] = db.first(
        "SELECT * FROM {s}.makeup_policies WHERE workspace_id=:w", w=a.id
    )
    if not a.roles.intersection(MANAGERS):
        programs = {
            r["program_id"]
            for r in result["program_teachers"]
            if r["membership_id"] == a.member["id"]
        }
        sessions = {
            r["session_id"]
            for r in result["session_teachers"]
            if r["membership_id"] == a.member["id"]
        }
        result["sessions"] = [r for r in result["sessions"] if r["id"] in sessions]
        series_ids = {r["recurring_series_id"] for r in result["sessions"] if r.get("recurring_series_id")}
        result["recurring_series"] = [r for r in result["recurring_series"] if r["id"] in series_ids]
        enrollment_programs = programs.copy()
        programs.update(r["program_id"] for r in result["sessions"])
        result["programs"] = [r for r in result["programs"] if r["id"] in programs]
        result["program_teachers"] = [
            r for r in result["program_teachers"] if r["program_id"] in programs
        ]
        result["session_teachers"] = [
            r for r in result["session_teachers"] if r["session_id"] in sessions
        ]
        result["participants"] = [
            r for r in result["participants"] if r["session_id"] in sessions
        ]
        participants = {r["id"] for r in result["participants"]}
        result["enrollments"] = [
            r for r in result["enrollments"] if r["program_id"] in enrollment_programs
        ]
        result["join_requests"] = [
            r for r in result["join_requests"] if r["program_id"] in programs
        ]
        result["offline_payments"] = [
            r for r in result["offline_payments"] if r["program_id"] in programs
        ]
        students = {
            r["student_id"] for r in result["participants"] + result["enrollments"]
        }
        result["students"] = [r for r in result["students"] if r["id"] in students]
        result["student_guardians"] = [
            r for r in result["student_guardians"] if r["student_id"] in students
        ]
        guardians = {r["guardian_id"] for r in result["student_guardians"]}
        result["guardians"] = [r for r in result["guardians"] if r["id"] in guardians]
        result["attendance"] = [
            r for r in result["attendance"] if r["participant_id"] in participants
        ]
        result["entitlements"] = [
            r
            for r in result["entitlements"]
            if r["original_participant_id"] in participants
        ]
        # A teacher sees class/session details, not company-wide catalog or policies.
        activity_ids = {r["activity_id"] for r in result["programs"]}
        venue_ids = {r["venue_id"] for r in result["sessions"]} | {
            r["default_venue_id"] for r in result["programs"]
        }
        member_ids = {
            r["membership_id"]
            for r in result["session_teachers"] + result["program_teachers"]
        } | {a.member["id"]}
        result["activities"] = [
            r for r in result["activities"] if r["id"] in activity_ids
        ]
        result["venues"] = [r for r in result["venues"] if r["id"] in venue_ids]
        result["spaces"] = [r for r in result["spaces"] if r["venue_id"] in venue_ids]
        result["members"] = [r for r in result["members"] if r["id"] in member_ids]
        result["policy"] = None
        result["entitlements"] = []
        credits = {r["id"] for r in result["entitlements"]}
        result["bookings"] = [
            r
            for r in result["bookings"]
            if r["entitlement_id"] in credits
            and r["replacement_participant_id"] in participants
        ]
    result["invitations"] = (
        db.all(
            "SELECT id,email,proposed_roles,status,expires_at FROM {s}.workspace_invitations WHERE workspace_id=:w ORDER BY created_at DESC",
            w=a.id,
        )
        if a.roles.intersection({"OWNER", "ADMIN"})
        else []
    )
    return result


def calendar_month(a, month):
    if not re.fullmatch(r"\d{4}-\d{2}", month or ""):
        from fastapi import HTTPException

        raise HTTPException(422, "Month must use YYYY-MM format.")
    first = date.fromisoformat(f"{month}-01")
    next_month = (
        date(first.year + 1, 1, 1)
        if first.month == 12
        else date(first.year, first.month + 1, 1)
    )
    last = date.fromordinal(next_month.toordinal() - 1)
    params = {
        "w": a.id,
        "tz": a.workspace["timezone"],
        "first": first,
        "last": last,
        "m": a.member["id"],
    }
    teacher_clause = ""
    if not a.roles.intersection(MANAGERS):
        teacher_clause = """
        AND EXISTS (
            SELECT 1 FROM {s}.session_teachers st
            WHERE st.workspace_id=s.workspace_id
              AND st.session_id=s.id
              AND st.membership_id=:m
        )
        """
    sessions = a.db.all(
        f"""SELECT s.*
        FROM {{s}}.class_sessions s
        WHERE s.workspace_id=:w
          AND s.status IN ('SCHEDULED','COMPLETED')
          AND (s.starts_at AT TIME ZONE :tz)::date <= :last
          AND ((s.ends_at - interval '1 millisecond') AT TIME ZONE :tz)::date >= :first
          {teacher_clause}
        ORDER BY s.starts_at""",
        **params,
    )
    return {"month": month, "sessions": sessions}


SECTION_TABLE_KEYS = {
    "activities": "activities",
    "venues": "venues",
    "spaces": "venue_spaces",
    "programs": "teaching_programs",
    "program_teachers": "program_teachers",
    "students": "students",
    "enrollments": "enrollments",
    "sessions": "class_sessions",
    "recurring_series": "recurring_session_series",
    "session_teachers": "session_teachers",
    "participants": "session_participants",
    "attendance": "attendance",
    "entitlements": "makeup_entitlements",
    "bookings": "makeup_bookings",
    "guardians": "guardians",
    "student_guardians": "student_guardians",
    "join_requests": "class_join_requests",
    "offline_payments": "offline_payments",
}


def _blank(a):
    result = {
        "workspace": a.workspace,
        "roles": sorted(a.roles),
        "membership_id": a.member["id"],
        "policy": None,
        "invitations": [],
        "members": [],
        "business_profile": None,
        "metrics": {},
    }
    for key in SECTION_TABLE_KEYS:
        result[key] = []
    return result


def _all(a, table, order="id"):
    return a.db.all(
        f"SELECT * FROM {{s}}.{table} WHERE workspace_id=:w ORDER BY {order}",
        w=a.id,
    )


def _related(a, table, key, ids, order="id"):
    if not ids:
        return []
    return a.db.all(
        f"SELECT * FROM {{s}}.{table} WHERE workspace_id=:w AND {key}=ANY(:ids) ORDER BY {order}",
        w=a.id, ids=list(ids))


def _active_students(a):
    return a.db.all(
        """SELECT st.*,
        CASE
          WHEN st.date_of_birth IS NOT NULL
           AND st.date_of_birth > CURRENT_DATE - interval '18 years'
          THEN EXISTS (
            SELECT 1 FROM {s}.student_guardians sg
            JOIN {s}.guardians g ON g.workspace_id=sg.workspace_id AND g.id=sg.guardian_id
            JOIN {s}.user_emails ue ON ue.app_user_id=g.linked_user_id
              AND ue.is_primary=true AND ue.verified_at IS NOT NULL
            WHERE sg.workspace_id=st.workspace_id AND sg.student_id=st.id AND sg.is_primary
          )
          ELSE EXISTS (
            SELECT 1 FROM {s}.user_emails ue
            WHERE ue.app_user_id=st.linked_user_id
              AND ue.is_primary=true AND ue.verified_at IS NOT NULL
          )
        END AS is_verified,
        CASE
          WHEN st.date_of_birth IS NOT NULL
           AND st.date_of_birth > CURRENT_DATE - interval '18 years'
          THEN 'PARENT_EMAIL'
          ELSE 'STUDENT_EMAIL'
        END AS verification_source
        FROM {s}.students st
        WHERE st.workspace_id=:w AND st.status='ACTIVE' ORDER BY st.full_name""",
        w=a.id,
    )


def _members(a):
    return a.db.all(
        "SELECT m.id,m.status,u.full_name,e.email,array_agg(r.role ORDER BY r.role) roles "
        "FROM {s}.workspace_memberships m "
        "JOIN {s}.app_users u ON u.id=m.user_id "
        "LEFT JOIN {s}.user_emails e ON e.app_user_id=u.id AND e.is_primary=true "
        "JOIN {s}.membership_roles r ON r.membership_id=m.id AND r.workspace_id=m.workspace_id "
        "WHERE m.workspace_id=:w GROUP BY m.id,u.full_name,e.email ORDER BY u.full_name",
        w=a.id,
    )


def _teacher_programs(a):
    return a.db.all(
        """SELECT DISTINCT p.*
        FROM {s}.teaching_programs p
        LEFT JOIN {s}.program_teachers pt
          ON pt.workspace_id=p.workspace_id AND pt.program_id=p.id AND pt.membership_id=:m
        LEFT JOIN {s}.class_sessions cs
          ON cs.workspace_id=p.workspace_id AND cs.program_id=p.id
        LEFT JOIN {s}.session_teachers st
          ON st.workspace_id=cs.workspace_id AND st.session_id=cs.id AND st.membership_id=:m
        WHERE p.workspace_id=:w AND p.status='ACTIVE'
          AND (pt.membership_id IS NOT NULL OR st.membership_id IS NOT NULL)
        ORDER BY p.name""",
        w=a.id,
        m=a.member["id"],
    )


def _programs(a):
    return (
        a.db.all(
            "SELECT * FROM {s}.teaching_programs WHERE workspace_id=:w AND status='ACTIVE' ORDER BY name",
            w=a.id,
        )
        if a.roles.intersection(MANAGERS)
        else _teacher_programs(a)
    )


def _venues(a):
    return a.db.all(
        "SELECT * FROM {s}.venues WHERE workspace_id=:w AND archived_at IS NULL ORDER BY name",
        w=a.id,
    )


def _spaces(a):
    return a.db.all(
        "SELECT * FROM {s}.venue_spaces WHERE workspace_id=:w AND archived_at IS NULL ORDER BY name",
        w=a.id,
    )


def _program_ids(rows):
    return {r["id"] for r in rows}


def _sessions(a, include_history=False):
    history_filter = "" if include_history else "AND s.status='SCHEDULED' AND s.ends_at>=CURRENT_TIMESTAMP"
    teacher_clause = ""
    params = {"w": a.id, "m": a.member["id"]}
    if not a.roles.intersection(MANAGERS):
        teacher_clause = """
        AND EXISTS (
            SELECT 1 FROM {s}.session_teachers st
            WHERE st.workspace_id=s.workspace_id
              AND st.session_id=s.id
              AND st.membership_id=:m
        )
        """
    return a.db.all(
        f"""SELECT s.* FROM {{s}}.class_sessions s
        WHERE s.workspace_id=:w {history_filter} {teacher_clause}
        ORDER BY s.starts_at""",
        **params,
    )


def _rows_for_ids(rows, key, ids):
    return [r for r in rows if r.get(key) in ids]


def _action_refs(a, result):
    # Small reference data needed by the header Quick Add buttons. Managers can create
    # sessions from every tab without forcing a full workspace snapshot first.
    if a.roles.intersection(MANAGERS | {"TEACHER"}):
        if not result["programs"]:
            result["programs"] = _programs(a)
        if not result["members"]:
            result["members"] = _members(a)
        if not result["venues"]:
            result["venues"] = _venues(a)
        if not result["spaces"]:
            result["spaces"] = _spaces(a)
        if not result["students"]:
            students = _active_students(a)
            if not a.roles.intersection(MANAGERS):
                program_ids = _program_ids(result["programs"])
                enrolled_ids = {r["student_id"] for r in _related(a, "enrollments", "program_id", program_ids)}
                participant_ids = set()
                if program_ids:
                    participant_ids = {r["student_id"] for r in a.db.all("""SELECT DISTINCT sp.student_id
                        FROM {s}.session_participants sp JOIN {s}.class_sessions cs
                          ON cs.workspace_id=sp.workspace_id AND cs.id=sp.session_id
                        WHERE sp.workspace_id=:w AND cs.program_id=ANY(:program_ids) AND sp.status='BOOKED'""", w=a.id, program_ids=list(program_ids))}
                students = [r for r in students if r["id"] in enrolled_ids | participant_ids]
            result["students"] = students
    return result


def _load_policy(a, result):
    result["policy"] = a.db.first(
        "SELECT * FROM {s}.makeup_policies WHERE workspace_id=:w", w=a.id
    )


def _load_business_profile(a, result):
    if not a.workspace.get("business_profile_id"):
        return
    result["business_profile"] = a.db.first(
        """SELECT legal_name,gstin,right(owner_aadhaar_number,4) AS owner_aadhaar_last4,
            address_line1,address_line2,city,state,postal_code,country
            FROM {s}.business_profiles WHERE id=:id""",
        id=a.workspace["business_profile_id"],
    )


def section(a, tab, month=None, history=False):
    from fastapi import HTTPException

    allowed = {"action-refs", "dashboard", "calendar", "classes", "students", "sessions", "venues", "team", "makeups", "reporting", "settings", "notifications"}
    if tab not in allowed:
        raise HTTPException(404, "Workspace section not found.")
    if tab == "reporting" and "OWNER" not in a.roles:
        raise HTTPException(403, "Only the workspace owner can view reporting.")

    result = _blank(a)
    if tab == "action-refs":
        _action_refs(a, result)
        result['program_teachers'] = _related(a, 'program_teachers', 'program_id', _program_ids(result['programs']), 'program_id')
        _load_business_profile(a, result)
        _load_policy(a, result)
        return result
    if tab == "settings":
        _load_business_profile(a, result)

    if tab == "notifications":
        from ...services.in_app_notifications import for_user

        result["notifications"] = for_user(a.db, a.user["id"], all_items=True)
        unread = a.db.first(
            "SELECT count(*) AS total FROM {s}.notifications WHERE user_id=:u AND NOT is_read",
            u=a.user["id"],
        )
        result["unread_notifications"] = int((unread or {}).get("total") or 0)
        return result

    if tab == "dashboard":
        now = datetime.now(timezone.utc)
        local = now.astimezone(ZoneInfo(a.workspace["timezone"]))
        until = (local + timedelta(days=7)).replace(hour=0, minute=0, second=0, microsecond=0)
        teacher_clause = "" if a.roles.intersection(MANAGERS) else """AND EXISTS (
            SELECT 1 FROM {s}.session_teachers st WHERE st.workspace_id=s.workspace_id
            AND st.session_id=s.id AND st.membership_id=:m)"""
        result["sessions"] = a.db.all(
            """SELECT s.* FROM {s}.class_sessions s WHERE s.workspace_id=:w
            AND s.status='SCHEDULED' AND s.ends_at>:now AND s.starts_at<:until """
            + teacher_clause + " ORDER BY s.starts_at",
            w=a.id, m=a.member["id"], now=now, until=until)
        return result

    if tab == "calendar":
        month_key = month
        if not month_key:
            month_key = datetime.now(timezone.utc).astimezone(ZoneInfo(a.workspace["timezone"])).strftime("%Y-%m")
        calendar = calendar_month(a, month_key)
        result["calendar"] = calendar
        result["sessions"] = calendar["sessions"]
        if any(row.get("venue_id") for row in result["sessions"]):
            result["venues"] = _venues(a)
        return result

    if tab == "classes":
        result["programs"] = _programs(a)
        program_ids = _program_ids(result["programs"])
        result["activities"] = _related(a, "activities", "id", {r["activity_id"] for r in result["programs"]}, "name")
        result["program_teachers"] = _related(a, "program_teachers", "program_id", program_ids, "program_id")
        result["enrollments"] = _related(a, "enrollments", "program_id", program_ids)
        active_students = _active_students(a)
        enrolled_ids = {r["student_id"] for r in result["enrollments"] if r.get("status") in ("ACTIVE", "PAUSED")}
        participant_ids = set()
        if program_ids:
            participant_ids = {r["student_id"] for r in a.db.all("""SELECT DISTINCT sp.student_id
                FROM {s}.session_participants sp JOIN {s}.class_sessions cs
                  ON cs.workspace_id=sp.workspace_id AND cs.id=sp.session_id
                WHERE sp.workspace_id=:w AND cs.program_id=ANY(:program_ids) AND sp.status='BOOKED'""", w=a.id, program_ids=list(program_ids))}
        result["students"] = active_students if a.roles.intersection(MANAGERS) else [r for r in active_students if r["id"] in enrolled_ids | participant_ids]
        result["members"] = _rows_for_ids(_members(a), "id", {r["membership_id"] for r in result["program_teachers"]})
        teacher_clause = "" if a.roles.intersection(MANAGERS) else "AND EXISTS (SELECT 1 FROM {s}.program_teachers pt WHERE pt.workspace_id=jr.workspace_id AND pt.program_id=jr.program_id AND pt.membership_id=:m)"
        result["join_requests"] = a.db.all(f"""SELECT jr.*, p.name AS program_name, p.program_kind,
            p.pricing_type, p.price_amount, st.full_name AS student_name, st.email AS student_email
            FROM {{s}}.class_join_requests jr
            JOIN {{s}}.teaching_programs p ON p.workspace_id=jr.workspace_id AND p.id=jr.program_id
            JOIN {{s}}.students st ON st.workspace_id=jr.workspace_id AND st.id=jr.student_id
            WHERE jr.workspace_id=:w {teacher_clause}
            ORDER BY CASE WHEN jr.status='PENDING' THEN 0 ELSE 1 END, jr.requested_at DESC""", w=a.id, m=a.member["id"])
        teacher_payment_clause = "" if a.roles.intersection(MANAGERS) else "AND EXISTS (SELECT 1 FROM {s}.program_teachers pt WHERE pt.workspace_id=op.workspace_id AND pt.program_id=op.program_id AND pt.membership_id=:m)"
        if program_ids:
            result["offline_payments"] = a.db.all(f"""SELECT op.*, st.full_name AS student_name, p.name AS program_name,
                COALESCE(cs.title,p.name) AS session_title
                FROM {{s}}.offline_payments op
                JOIN {{s}}.students st ON st.workspace_id=op.workspace_id AND st.id=op.student_id
                JOIN {{s}}.teaching_programs p ON p.workspace_id=op.workspace_id AND p.id=op.program_id
                LEFT JOIN {{s}}.class_sessions cs ON cs.workspace_id=op.workspace_id AND cs.id=op.session_id
                WHERE op.workspace_id=:w AND op.program_id=ANY(:program_ids)
                {teacher_payment_clause}
                ORDER BY op.payment_date DESC, op.created_at DESC""", w=a.id, program_ids=list(program_ids), m=a.member["id"])
        return result

    if tab == "students":
        if not a.roles.intersection(MANAGERS):
            raise HTTPException(403, "This section is not available for your role.")
        result["students"] = _active_students(a)
        student_ids = {r["id"] for r in result["students"]}
        result["student_guardians"] = _related(a, "student_guardians", "student_id", student_ids, "student_id")
        guardian_ids = {r["guardian_id"] for r in result["student_guardians"]}
        result["guardians"] = _related(a, "guardians", "id", guardian_ids, "full_name")
        result["enrollments"] = _all(a, "enrollments")
        result["offline_payments"] = _all(a, "offline_payments")
        if not result["programs"]:
            result["programs"] = _programs(a)
        return result

    if tab == "sessions":
        result["history_included"] = bool(history)
        result["sessions"] = _sessions(a, include_history=history)
        session_ids = {r["id"] for r in result["sessions"]}
        program_ids = {r["program_id"] for r in result["sessions"]}
        if not result["programs"]:
            result["programs"] = _rows_for_ids(_programs(a), "id", program_ids)
        result["recurring_series"] = _related(a, "recurring_session_series", "id", {r["recurring_series_id"] for r in result["sessions"] if r.get("recurring_series_id")}, "start_date")
        result["participants"] = _related(a, "session_participants", "session_id", session_ids)
        participant_ids = {r["id"] for r in result["participants"]}
        student_ids = {r["student_id"] for r in result["participants"]}
        if a.roles.intersection(MANAGERS):
            result["students"] = _active_students(a)
        else:
            # Teachers only receive students booked into their returned sessions, but
            # retain the same verification context shown to workspace managers.
            result["students"] = _rows_for_ids(_active_students(a), "id", student_ids)
        result["attendance"] = _related(a, "attendance", "participant_id", participant_ids)
        _load_policy(a, result)
        if any(row.get("venue_id") for row in result["sessions"]):
            result["venues"] = _venues(a)
        return result

    if tab == "venues":
        if not a.roles.intersection(MANAGERS):
            raise HTTPException(403, "This section is not available for your role.")
        result["venues"] = _venues(a)
        result["spaces"] = _spaces(a)
        return result

    if tab == "settings":
        can_delete_all = bool(a.roles.intersection({"OWNER", "ADMIN"}))
        can_delete_assigned = "TEACHER" in a.roles
        if can_delete_all or can_delete_assigned:
            result["programs"] = (
                _programs(a)
                if can_delete_all
                else a.db.all(
                    """SELECT DISTINCT p.*
                    FROM {s}.teaching_programs p
                    JOIN {s}.program_teachers pt
                      ON pt.workspace_id=p.workspace_id AND pt.program_id=p.id
                    WHERE p.workspace_id=:w AND p.status='ACTIVE'
                      AND pt.membership_id=:m
                    ORDER BY p.name""",
                    w=a.id,
                    m=a.member["id"],
                )
            )
            result["sessions"] = _sessions(a)
            # Settings groups upcoming sessions by their recurring schedule. Load
            # the same series records used by Schedule & attendance so recurring
            # sessions are not mistaken for an empty list here.
            series_ids = {
                row["recurring_series_id"]
                for row in result["sessions"]
                if row.get("recurring_series_id")
            }
            result["recurring_series"] = _related(
                a, "recurring_session_series", "id", series_ids, "start_date"
            )
        if can_delete_all:
            result["venues"] = _venues(a)
            result["students"] = _active_students(a)
            result["members"] = _members(a)
        return result

    if tab == "team":
        if not a.roles.intersection({"OWNER", "ADMIN"}):
            raise HTTPException(403, "This section is not available for your role.")
        result["members"] = _members(a)
        result["invitations"] = a.db.all(
            "SELECT id,email,proposed_roles,status,expires_at FROM {s}.workspace_invitations WHERE workspace_id=:w ORDER BY created_at DESC",
            w=a.id,
        )
        return result

    if tab == "makeups":
        if not a.roles.intersection(MANAGERS):
            raise HTTPException(403, "This section is not available for your role.")
        _load_policy(a, result)
        result["entitlements"] = _all(a, "makeup_entitlements")
        result["bookings"] = _all(a, "makeup_bookings")
        result["students"] = _active_students(a)
        result["participants"] = _all(a, "session_participants")
        result["sessions"] = _sessions(a)
        if not result["programs"]:
            result["programs"] = _programs(a)
        return result

    if tab == "reporting":
        result["metrics"] = a.db.first("""SELECT
            (SELECT count(*) FROM {s}.students WHERE workspace_id=:w AND status='ACTIVE') students,
            (SELECT count(*) FROM {s}.teaching_programs WHERE workspace_id=:w AND status='ACTIVE') classes,
            (SELECT count(*) FROM {s}.class_sessions WHERE workspace_id=:w AND status='SCHEDULED' AND starts_at>CURRENT_TIMESTAMP) upcoming_sessions,
            (SELECT count(DISTINCT m.id) FROM {s}.workspace_memberships m
             JOIN {s}.membership_roles r ON r.workspace_id=m.workspace_id AND r.membership_id=m.id AND r.role='TEACHER'
             WHERE m.workspace_id=:w AND m.status='ACTIVE') teachers""", w=a.id)
        return result

    return result
