-- Public class pricing, teacher-approved student requests and offline payment records.
BEGIN;
SET LOCAL search_path = classarit, pg_catalog;

ALTER TABLE classarit.teaching_programs
    ADD COLUMN pricing_type text NOT NULL DEFAULT 'FREE'
        CHECK (pricing_type IN ('FREE','PER_CLASS','MONTHLY','PACKAGE')),
    ADD COLUMN price_amount numeric(12,2)
        CHECK (price_amount IS NULL OR price_amount >= 0);

CREATE TABLE classarit.class_join_requests (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES classarit.workspaces(id),
    program_id uuid NOT NULL,
    student_id uuid NOT NULL,
    status text NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING','APPROVED','DECLINED','CANCELLED')),
    requested_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    reviewed_at timestamptz,
    reviewed_by_membership_id uuid,
    note text,
    UNIQUE (workspace_id, program_id, id),
    FOREIGN KEY (workspace_id, program_id) REFERENCES classarit.teaching_programs(workspace_id, id),
    FOREIGN KEY (workspace_id, student_id) REFERENCES classarit.students(workspace_id, id),
    FOREIGN KEY (workspace_id, reviewed_by_membership_id) REFERENCES classarit.workspace_memberships(workspace_id, id)
);
CREATE UNIQUE INDEX uq_pending_class_join_request
    ON classarit.class_join_requests(workspace_id, program_id, student_id)
    WHERE status = 'PENDING';
CREATE INDEX idx_class_join_requests_workspace_status
    ON classarit.class_join_requests(workspace_id, status, requested_at DESC);

CREATE TABLE classarit.offline_payments (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES classarit.workspaces(id),
    student_id uuid NOT NULL,
    program_id uuid NOT NULL,
    session_id uuid,
    amount numeric(12,2) NOT NULL CHECK (amount >= 0),
    currency varchar(3) NOT NULL DEFAULT 'INR' CHECK (currency ~ '^[A-Z]{3}$'),
    payment_date date NOT NULL,
    payment_method text NOT NULL DEFAULT 'OTHER'
        CHECK (payment_method IN ('CASH','UPI','BANK_TRANSFER','CARD','OTHER')),
    transaction_number text,
    notes text,
    recorded_by_membership_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (workspace_id, student_id) REFERENCES classarit.students(workspace_id, id),
    FOREIGN KEY (workspace_id, program_id) REFERENCES classarit.teaching_programs(workspace_id, id),
    FOREIGN KEY (workspace_id, session_id) REFERENCES classarit.class_sessions(workspace_id, id),
    FOREIGN KEY (workspace_id, recorded_by_membership_id) REFERENCES classarit.workspace_memberships(workspace_id, id)
);
CREATE INDEX idx_offline_payments_workspace_date
    ON classarit.offline_payments(workspace_id, payment_date DESC);
CREATE INDEX idx_offline_payments_student_program
    ON classarit.offline_payments(workspace_id, student_id, program_id);
COMMIT;
