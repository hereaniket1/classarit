-- Student requests for moving a booked class session.
BEGIN;
SET LOCAL search_path = classarit, pg_catalog;

CREATE TABLE IF NOT EXISTS classarit.session_reschedule_requests (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL,
    session_id uuid NOT NULL,
    student_id uuid NOT NULL,
    requested_starts_at timestamptz NOT NULL,
    note text,
    status text NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING','APPROVED','DECLINED')),
    requested_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    reviewed_at timestamptz,
    reviewed_by_membership_id uuid,
    decision_note text
);
CREATE INDEX IF NOT EXISTS idx_reschedule_requests_workspace_status
    ON classarit.session_reschedule_requests(workspace_id,status,requested_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS idx_reschedule_requests_one_pending
    ON classarit.session_reschedule_requests(session_id,student_id) WHERE status='PENDING';
INSERT INTO classarit.notification_preferences(event_type,in_app_enabled,email_enabled) VALUES
    ('RESCHEDULE_REQUEST',true,false),
    ('RESCHEDULE_REQUEST_RECEIVED',true,false),
    ('RESCHEDULE_APPROVED',true,false),
    ('RESCHEDULE_DECLINED',true,false)
ON CONFLICT(event_type) DO NOTHING;
COMMIT;
