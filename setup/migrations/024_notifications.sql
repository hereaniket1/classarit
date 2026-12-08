-- Persistent in-app notifications for requests, approvals and other activity.
BEGIN;
SET LOCAL search_path = classarit, pg_catalog;

CREATE TABLE IF NOT EXISTS classarit.notifications (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES classarit.app_users(id) ON DELETE CASCADE,
    kind text NOT NULL DEFAULT 'INFO',
    title text NOT NULL,
    body text,
    url text NOT NULL,
    entity_type text,
    entity_id uuid,
    is_read boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    read_at timestamptz
);
CREATE INDEX IF NOT EXISTS idx_notifications_user_created
    ON classarit.notifications(user_id, is_read, created_at DESC);

CREATE TABLE IF NOT EXISTS classarit.notification_preferences (
    event_type text PRIMARY KEY,
    in_app_enabled boolean NOT NULL DEFAULT true,
    email_enabled boolean NOT NULL DEFAULT false,
    updated_by uuid REFERENCES classarit.app_users(id),
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);
INSERT INTO classarit.notification_preferences(event_type,in_app_enabled,email_enabled) VALUES
    ('JOIN_REQUEST',true,false),('JOIN_APPROVED',true,false),('JOIN_DECLINED',true,false),
    ('INVITATION_REQUEST',true,true),('SESSION_CREATED',true,false),
    ('SESSION_RESCHEDULED',true,false),('SESSION_CANCELLED',true,false),
    ('STAFF_INVITATION_ACCEPTED',true,false),('RESCHEDULE_REQUEST',true,false)
ON CONFLICT(event_type) DO NOTHING;
-- Upgrade an earlier untouched default without overriding choices made in the executive dashboard.
UPDATE classarit.notification_preferences SET email_enabled=true
WHERE event_type='INVITATION_REQUEST' AND updated_by IS NULL AND NOT email_enabled;
COMMIT;
