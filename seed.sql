PRAGMA foreign_keys = ON;

INSERT INTO employees (employee_id, full_name, email, phone) VALUES
    ('00000000-0000-4000-8000-000000000001', 'Morgan Ellis', 'morgan@kotova.example', '+358 40 000 0001'),
    ('00000000-0000-4000-8000-000000000002', 'Alex Morgan', 'alex@kotova.example', '+358 40 000 0002'),
    ('00000000-0000-4000-8000-000000000003', 'Taylor Reed', 'taylor@kotova.example', '+358 40 000 0003');

INSERT INTO administrators (employee_id) VALUES
    ('00000000-0000-4000-8000-000000000001');

INSERT INTO cleaners (employee_id) VALUES
    ('00000000-0000-4000-8000-000000000002'),
    ('00000000-0000-4000-8000-000000000003');

INSERT INTO customers (customer_id, full_name, email, phone) VALUES
    ('10000000-0000-4000-8000-000000000001', 'Olivia Chen', 'olivia@example.com', '+358 50 000 0101'),
    ('10000000-0000-4000-8000-000000000002', 'Noah Patel', 'noah@example.com', '+358 50 000 0102'),
    ('10000000-0000-4000-8000-000000000003', 'Ava Robinson', 'ava@example.com', '+358 50 000 0103');

INSERT INTO cleaning_requests (
    request_id, customer_id, service_type, home_size, service_address,
    preferred_date, notes, status
) VALUES
    ('20000000-0000-4000-8000-000000000001', '10000000-0000-4000-8000-000000000001',
     'Deep clean', '3 bedrooms', '24 Willow Lane, Helsinki',
     '2026-12-03', 'Two friendly cats at home.', 'ACCEPTED'),
    ('20000000-0000-4000-8000-000000000002', '10000000-0000-4000-8000-000000000002',
     'Standard clean', '2 bedrooms', '8 Garden Street, Helsinki',
     '2026-12-03', '', 'ACCEPTED'),
    ('20000000-0000-4000-8000-000000000003', '10000000-0000-4000-8000-000000000003',
     'Move in / move out', '4+ bedrooms', '51 Park Avenue, Espoo',
     '2026-12-04', 'Please bring cleaning supplies.', 'PENDING');

INSERT INTO cleaner_calendars (calendar_id, cleaner_id, timezone) VALUES
    ('30000000-0000-4000-8000-000000000001', '00000000-0000-4000-8000-000000000002', 'Europe/Helsinki'),
    ('30000000-0000-4000-8000-000000000002', '00000000-0000-4000-8000-000000000003', 'Europe/Helsinki');

INSERT INTO tasks (
    task_id, request_id, calendar_id, assigned_by_admin_id,
    scheduled_start, scheduled_end, status
) VALUES
    ('40000000-0000-4000-8000-000000000001', '20000000-0000-4000-8000-000000000001',
     '30000000-0000-4000-8000-000000000001', '00000000-0000-4000-8000-000000000001',
     '2026-12-03T09:00:00Z', '2026-12-03T12:00:00Z', 'SCHEDULED'),
    ('40000000-0000-4000-8000-000000000002', '20000000-0000-4000-8000-000000000002',
     '30000000-0000-4000-8000-000000000001', '00000000-0000-4000-8000-000000000001',
     '2026-12-03T13:00:00Z', '2026-12-03T15:00:00Z', 'SCHEDULED');
