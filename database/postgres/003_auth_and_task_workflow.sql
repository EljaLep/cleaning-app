CREATE TABLE IF NOT EXISTS employee_credentials (
    employee_id UUID PRIMARY KEY REFERENCES employees(employee_id) ON DELETE CASCADE,
    password_hash TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS auth_sessions (
    token_hash TEXT PRIMARY KEY,
    employee_id UUID NOT NULL REFERENCES employees(employee_id) ON DELETE CASCADE,
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS auth_sessions_expiry_idx ON auth_sessions(expires_at);

ALTER TABLE tasks ADD COLUMN IF NOT EXISTS started_at TIMESTAMPTZ;
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS completed_at TIMESTAMPTZ;
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS cleaner_confirmed_at TIMESTAMPTZ;

CREATE TABLE IF NOT EXISTS task_completion_reports (
    report_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    task_id UUID NOT NULL REFERENCES tasks(task_id),
    cleaner_id UUID NOT NULL REFERENCES cleaners(employee_id),
    issue TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'OPEN'
        CHECK (status IN ('OPEN', 'COMPLETED', 'REOPENED')),
    resolution_note TEXT NOT NULL DEFAULT '',
    resolved_by_admin_id UUID REFERENCES administrators(employee_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved_at TIMESTAMPTZ
);

CREATE UNIQUE INDEX IF NOT EXISTS one_open_completion_report_per_task
    ON task_completion_reports(task_id) WHERE status = 'OPEN';

CREATE INDEX IF NOT EXISTS completion_reports_status_idx
    ON task_completion_reports(status, created_at);
