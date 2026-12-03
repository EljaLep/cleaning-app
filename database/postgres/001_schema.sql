CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE TABLE employees (
    employee_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    full_name TEXT NOT NULL,
    email TEXT NOT NULL,
    phone TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE
);
CREATE UNIQUE INDEX employees_email_unique ON employees (lower(email));

CREATE TABLE cleaners (
    employee_id UUID PRIMARY KEY REFERENCES employees(employee_id) ON DELETE CASCADE
);

CREATE TABLE administrators (
    employee_id UUID PRIMARY KEY REFERENCES employees(employee_id) ON DELETE CASCADE
);

CREATE TABLE customers (
    customer_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    full_name TEXT NOT NULL,
    email TEXT NOT NULL,
    phone TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX customers_email_unique ON customers (lower(email));

CREATE TABLE cleaning_requests (
    request_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_id UUID NOT NULL REFERENCES customers(customer_id),
    service_type TEXT NOT NULL,
    home_size TEXT NOT NULL,
    service_address TEXT NOT NULL,
    preferred_date DATE NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING', 'ACCEPTED', 'CANCELLED')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE cleaner_calendars (
    calendar_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    cleaner_id UUID NOT NULL UNIQUE REFERENCES cleaners(employee_id),
    timezone TEXT NOT NULL DEFAULT 'UTC',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE simulation_clock (
    clock_key BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (clock_key),
    simulated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    rate DOUBLE PRECISION NOT NULL DEFAULT 1 CHECK (rate > 0 AND rate <= 1000),
    running BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE tasks (
    task_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id UUID NOT NULL UNIQUE REFERENCES cleaning_requests(request_id),
    calendar_id UUID NOT NULL REFERENCES cleaner_calendars(calendar_id),
    assigned_by_admin_id UUID NOT NULL REFERENCES administrators(employee_id),
    scheduled_start TIMESTAMPTZ NOT NULL,
    scheduled_end TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL DEFAULT 'SCHEDULED'
        CHECK (status IN ('SCHEDULED', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (scheduled_end > scheduled_start),
    CONSTRAINT no_overlapping_active_tasks
        EXCLUDE USING gist (
            calendar_id WITH =,
            tstzrange(scheduled_start, scheduled_end, '[)') WITH &&
        )
        WHERE (status IN ('SCHEDULED', 'IN_PROGRESS'))
);

CREATE INDEX cleaning_requests_customer_status_idx
    ON cleaning_requests(customer_id, status);
CREATE INDEX tasks_calendar_start_idx
    ON tasks(calendar_id, scheduled_start);
CREATE INDEX tasks_admin_idx
    ON tasks(assigned_by_admin_id);

CREATE FUNCTION enforce_task_request_status() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    request_status TEXT;
BEGIN
    SELECT status INTO request_status
    FROM cleaning_requests
    WHERE request_id = NEW.request_id;

    IF NEW.status IN ('SCHEDULED', 'IN_PROGRESS')
       AND request_status IS DISTINCT FROM 'ACCEPTED' THEN
        RAISE EXCEPTION 'task requires an accepted cleaning request'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER tasks_require_accepted_request_insert
    BEFORE INSERT ON tasks
    FOR EACH ROW EXECUTE FUNCTION enforce_task_request_status();
CREATE TRIGGER tasks_require_accepted_request_update
    BEFORE UPDATE OF request_id, status ON tasks
    FOR EACH ROW EXECUTE FUNCTION enforce_task_request_status();

CREATE FUNCTION prevent_active_task_request_cancellation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status <> 'ACCEPTED'
       AND EXISTS (
           SELECT 1 FROM tasks
           WHERE request_id = NEW.request_id
             AND status IN ('SCHEDULED', 'IN_PROGRESS')
       ) THEN
        RAISE EXCEPTION 'cannot change request status while its task is active'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER requests_prevent_active_task_cancellation
    BEFORE UPDATE OF status ON cleaning_requests
    FOR EACH ROW EXECUTE FUNCTION prevent_active_task_request_cancellation();
