import { expect, test } from '@playwright/test';

const cleaner = {
  id: '00000000-0000-4000-8000-000000000002',
  name: 'Alex Morgan',
  email: 'alex@kotova.example',
  is_admin: false,
  is_cleaner: true,
};

const customer = {
  id: '10000000-0000-4000-8000-000000000001',
  name: 'Olivia Chen',
  email: 'olivia@example.com',
};

const task = {
  id: '40000000-0000-4000-8000-000000000001',
  customer: 'Olivia Chen',
  address: 'Helsinki',
  service: 'Standard clean',
  size: '2 bedrooms',
  schedule_date: '2026-12-02',
  scheduled_start: '2026-12-02T08:00:00Z',
  scheduled_end: '2026-12-02T10:00:00Z',
  start_time: '10:00',
  end_time: '12:00',
  time: '10:00 AM',
  status: 'IN_PROGRESS',
  cleaner_confirmed_at: '2026-12-02T08:00:00Z',
  has_open_completion_report: false,
};

let profileQueries;
let createdRequest;
let taskActions;
let tasks;

test.beforeEach(async ({ page }) => {
  profileQueries = [];
  createdRequest = null;
  taskActions = [];
  tasks = [{ ...task }];

  await page.route('https://unpkg.com/**', (route) =>
    route.fulfill({ status: 200, body: '' }),
  );
  await page.route('**/api/**', async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const method = request.method();
    let body = {};
    let status = 200;

    if (method === 'POST' || method === 'PUT') {
      try {
        body = request.postDataJSON();
      } catch {
        body = {};
      }
    }

    if (url.pathname === '/api/time') {
      body = {
        simulated_at: '2026-12-02T08:00:00Z',
        simulated_date: '2026-12-02',
        rate: 1,
        running: false,
      };
    } else if (url.pathname === '/api/auth/session') {
      body = { authenticated: false, demo_profile_switching: true };
    } else if (url.pathname === '/api/profiles') {
      profileQueries.push(url.searchParams.get('role'));
      body = url.searchParams.get('role') === 'cleaner' ? [cleaner] : [customer];
    } else if (url.pathname === '/api/auth/demo-switch') {
      body = {
        role: body.role,
        profile: body.role === 'cleaner'
          ? cleaner
          : body.role === 'manager'
            ? { ...cleaner, id: 'manager-1', name: 'Morgan Ellis', is_admin: true, is_cleaner: false }
            : customer,
      };
    } else if (url.pathname === '/api/requests' && method === 'POST') {
      createdRequest = body;
      status = 201;
      body = { id: 'request-1', status: 'PENDING' };
    } else if (url.pathname === '/api/tasks' && method === 'GET') {
      body = tasks;
    } else if (url.pathname.startsWith('/api/tasks/') && url.pathname.endsWith('/complete')) {
      taskActions.push({ method, path: url.pathname, body });
      tasks = tasks.map((item) => ({ ...item, status: 'COMPLETED' }));
      body = { id: task.id, status: 'COMPLETED' };
    } else if (url.pathname === '/api/cleaners') {
      body = [{ ...cleaner, calendar_id: 'calendar-1' }];
    } else if (url.pathname === '/api/requests') {
      body = [];
    } else if (url.pathname === '/api/summary') {
      body = { today_tasks: 0, open_requests: 0, completed_this_week: 0 };
    } else if (url.pathname === '/api/map-locations') {
      body = [];
    } else if (url.pathname === '/api/completion-reports') {
      body = [];
    } else if (url.pathname === '/api/auth/logout') {
      status = 204;
      body = null;
    } else {
      status = 404;
      body = { detail: `Unhandled mock API route: ${method} ${url.pathname}` };
    }

    await route.fulfill({
      status,
      contentType: 'application/json',
      body: body === null ? '' : JSON.stringify(body),
    });
  });
});

test('loads profiles for the active page and fills the selected customer', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: /Guest/ }).click();
  await expect(page.getByRole('button', { name: /Olivia Chen/ })).toBeVisible();
  expect(profileQueries).toEqual(['customer']);

  await page.getByRole('button', { name: /Olivia Chen/ }).click();
  await expect(page.locator('#request-form [name="name"]')).toHaveValue(customer.name);
  await expect(page.locator('#request-form [name="email"]')).toHaveValue(customer.email);
});

test('submits a customer cleaning request', async ({ page }) => {
  await page.goto('/');
  await page.locator('#request-form [name="name"]').fill('Jamie Example');
  await page.locator('#request-form [name="email"]').fill('jamie@example.invalid');
  await page.locator('#request-form [name="address"]').fill('Helsinki');
  await page.locator('#request-form [name="size"]').selectOption('2 bedrooms');
  await page.locator('#request-form [name="service"]').selectOption('Standard clean');
  await page.locator('#request-form [name="date"]').fill('2026-12-03');
  await page.getByRole('button', { name: /Send cleaning request/ }).click();

  await expect(page.locator('#toast')).toHaveText('Your cleaning request has been sent.');
  expect(createdRequest).toMatchObject({
    name: 'Jamie Example',
    email: 'jamie@example.invalid',
    address: 'Helsinki',
    size: '2 bedrooms',
    service: 'Standard clean',
    date: '2026-12-03',
  });
});

test('lets a cleaner complete an assigned task', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'Cleaner' }).click();
  await page.getByRole('button', { name: /Guest/ }).click();
  await expect(page.getByRole('button', { name: /Alex Morgan/ })).toBeVisible();
  expect(profileQueries).toContain('cleaner');

  await page.getByRole('button', { name: /Alex Morgan/ }).click();
  await page.getByRole('button', { name: 'Mark complete' }).last().click();

  await expect(page.locator('#toast')).toHaveText('Task marked complete.');
  expect(taskActions).toEqual([{
    method: 'POST',
    path: `/api/tasks/${task.id}/complete`,
    body: { outcome: 'completed' },
  }]);
});
