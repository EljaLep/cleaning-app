PRAGMA foreign_keys = ON;

CREATE TABLE employees (
    employee_id TEXT PRIMARY KEY CHECK (length(employee_id) = 36),
    full_name TEXT NOT NULL,
    email TEXT NOT NULL COLLATE NOCASE UNIQUE,
    phone TEXT,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);

CREATE TABLE cleaners (
    employee_id TEXT PRIMARY KEY
        REFERENCES employees(employee_id) ON DELETE CASCADE
);

CREATE TABLE administrators (
    employee_id TEXT PRIMARY KEY
        REFERENCES employees(employee_id) ON DELETE CASCADE
);

CREATE TABLE customers (
    customer_id TEXT PRIMARY KEY CHECK (length(customer_id) = 36),
    full_name TEXT NOT NULL,
    email TEXT NOT NULL COLLATE NOCASE,
    phone TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE cleaning_requests (
    request_id TEXT PRIMARY KEY CHECK (length(request_id) = 36),
    customer_id TEXT NOT NULL REFERENCES customers(customer_id),
    service_type TEXT NOT NULL,
    home_size TEXT NOT NULL,
    service_address TEXT NOT NULL,
    preferred_date TEXT NOT NULL
        CHECK (date(preferred_date) IS NOT NULL AND preferred_date = date(preferred_date)),
    notes TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING', 'ACCEPTED', 'CANCELLED')),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE cleaner_calendars (
    calendar_id TEXT PRIMARY KEY CHECK (length(calendar_id) = 36),
    cleaner_id TEXT NOT NULL UNIQUE REFERENCES cleaners(employee_id),
    timezone TEXT NOT NULL DEFAULT 'UTC',
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE tasks (
    task_id TEXT PRIMARY KEY CHECK (length(task_id) = 36),
    request_id TEXT NOT NULL UNIQUE REFERENCES cleaning_requests(request_id),
    calendar_id TEXT NOT NULL REFERENCES cleaner_calendars(calendar_id),
    assigned_by_admin_id TEXT NOT NULL REFERENCES administrators(employee_id),
    scheduled_start TEXT NOT NULL,
    scheduled_end TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'SCHEDULED'
        CHECK (status IN ('SCHEDULED', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED')),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    CHECK (
        strftime('%Y-%m-%dT%H:%M:%SZ', scheduled_start) IS NOT NULL
        AND strftime('%Y-%m-%dT%H:%M:%SZ', scheduled_start) = scheduled_start
        AND strftime('%Y-%m-%dT%H:%M:%SZ', scheduled_end) IS NOT NULL
        AND strftime('%Y-%m-%dT%H:%M:%SZ', scheduled_end) = scheduled_end
        AND julianday(scheduled_end) > julianday(scheduled_start)
    )
);

CREATE INDEX idx_requests_customer_status
    ON cleaning_requests(customer_id, status);
CREATE INDEX idx_calendars_cleaner
    ON cleaner_calendars(cleaner_id);
CREATE INDEX idx_tasks_calendar_start
    ON tasks(calendar_id, scheduled_start);
CREATE INDEX idx_tasks_admin
    ON tasks(assigned_by_admin_id);

CREATE TRIGGER tasks_require_accepted_request_insert
BEFORE INSERT ON tasks
WHEN (SELECT status FROM cleaning_requests WHERE request_id = NEW.request_id) != 'ACCEPTED'
BEGIN
    SELECT RAISE(ABORT, 'task requires an accepted cleaning request');
END;

CREATE TRIGGER tasks_require_accepted_request_update
BEFORE UPDATE OF request_id, status ON tasks
WHEN NEW.status IN ('SCHEDULED', 'IN_PROGRESS')
 AND (SELECT status FROM cleaning_requests WHERE request_id = NEW.request_id) != 'ACCEPTED'
BEGIN
    SELECT RAISE(ABORT, 'task requires an accepted cleaning request');
END;

CREATE TRIGGER requests_prevent_active_task_cancellation
BEFORE UPDATE OF status ON cleaning_requests
WHEN NEW.status != 'ACCEPTED'
 AND EXISTS (
    SELECT 1
    FROM tasks
    WHERE tasks.request_id = NEW.request_id
      AND tasks.status IN ('SCHEDULED', 'IN_PROGRESS')
 )
BEGIN
    SELECT RAISE(ABORT, 'cannot change request status while its task is active');
END;

CREATE TRIGGER tasks_prevent_calendar_overlap_insert
BEFORE INSERT ON tasks
WHEN NEW.status IN ('SCHEDULED', 'IN_PROGRESS')
 AND EXISTS (
    SELECT 1
    FROM tasks AS existing
    WHERE existing.calendar_id = NEW.calendar_id
      AND existing.status IN ('SCHEDULED', 'IN_PROGRESS')
      AND julianday(existing.scheduled_start) < julianday(NEW.scheduled_end)
      AND julianday(NEW.scheduled_start) < julianday(existing.scheduled_end)
 )
BEGIN
    SELECT RAISE(ABORT, 'task overlaps another active task on this calendar');
END;

CREATE TRIGGER tasks_prevent_calendar_overlap_update
BEFORE UPDATE OF calendar_id, scheduled_start, scheduled_end, status ON tasks
WHEN NEW.status IN ('SCHEDULED', 'IN_PROGRESS')
 AND EXISTS (
    SELECT 1
    FROM tasks AS existing
    WHERE existing.calendar_id = NEW.calendar_id
      AND existing.task_id != NEW.task_id
      AND existing.status IN ('SCHEDULED', 'IN_PROGRESS')
      AND julianday(existing.scheduled_start) < julianday(NEW.scheduled_end)
      AND julianday(NEW.scheduled_start) < julianday(existing.scheduled_end)
 )
BEGIN
    SELECT RAISE(ABORT, 'task overlaps another active task on this calendar');
END;
