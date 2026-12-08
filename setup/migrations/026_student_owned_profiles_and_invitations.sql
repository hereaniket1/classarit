CREATE TABLE IF NOT EXISTS classarit.student_invitations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(), workspace_id uuid NOT NULL,
    student_id uuid NOT NULL, email text NOT NULL, token_hash text NOT NULL UNIQUE,
    status text NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','ACCEPTED','REVOKED','EXPIRED')),
    invited_by_membership_id uuid NOT NULL, created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP + interval '14 days',
    accepted_by uuid, accepted_at timestamptz,
    FOREIGN KEY (workspace_id, student_id) REFERENCES classarit.students(workspace_id,id),
    FOREIGN KEY (workspace_id, invited_by_membership_id) REFERENCES classarit.workspace_memberships(workspace_id,id)
);
CREATE INDEX IF NOT EXISTS idx_student_invitations_email ON classarit.student_invitations(lower(email),status);
INSERT INTO classarit.notification_preferences(event_type,in_app_enabled,email_enabled)
VALUES ('STUDENT_INVITATION',false,true) ON CONFLICT(event_type) DO NOTHING;
