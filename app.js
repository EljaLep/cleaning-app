import {
  api,
  clearApiError,
  dateOffset,
  escapeHTML,
  formatDate,
  showApiError,
  showToast,
} from './app-utils.js';
import { createCleanerCalendar, createTeamCalendars } from './calendar.js';

let employee = null;
let selectedCustomerProfile = null;
let demoProfileSwitching = false;
const PORTAL = ['manager', 'customer', 'cleaner'].includes(window.KOTOVA_PORTAL) ? window.KOTOVA_PORTAL : null;
let cleaners = [];
let teamTasks = [];
let requests = [];
let pendingTask = null;
let map = null;
const HELSINKI_CENTER = [60.1699, 24.9384];
let summary = { today_tasks: 0, open_requests: 0, completed_this_week: 0 };
let simulatedNow = new Date();
let todayDate;
let clockSyncInFlight = false;

const requestList = document.querySelector('#requests-list');
const cleanerCalendar = createCleanerCalendar({
  getEmployee: () => employee,
  getCleaners: () => cleaners,
  getTodayDate: () => todayDate,
  getSimulatedNow: () => simulatedNow,
  refreshManagerWorkflows: () => Promise.all([
    refreshManagerWorkflows(),
    refreshRequestsAndSummary(),
    refreshTeamSchedule(),
  ]),
});

function initials(name) {
  return String(name ?? '')
    .trim()
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0])
    .join('')
    .toUpperCase() || '?';
}

const teamCalendars = createTeamCalendars({
  getTodayDate: () => todayDate,
  escapeHTML,
  initials,
});

function taskQuery(start, end, cleanerId) {
  const query = new URLSearchParams({ start, end });
  if (cleanerId) query.set('cleaner_id', cleanerId);
  return query;
}

async function refreshTeamSchedule() {
  if (!employee?.is_admin) return;
  await teamCalendars.sync(cleaners);
  renderTeam();
}

function renderTeam() {
  if (!cleaners.length) {
    document.querySelector('#team-summary').textContent = 'Add active cleaner profiles to view calendars.';
    return;
  }
  document.querySelector('#team-summary').textContent =
    `${cleaners.length} active ${cleaners.length === 1 ? 'cleaner' : 'cleaners'} · full weekly calendars.`;
}

function updateCalendarDates() {
  const today = new Date(`${todayDate}T12:00:00`);
  const format = (date, options) => new Intl.DateTimeFormat('en', options).format(date);
  document.querySelector('#manager-date').textContent = format(today, { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' }).toUpperCase();
  document.querySelector('#cleaner-date').textContent = format(today, { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' }).toUpperCase();
  document.querySelector('#request-form [name="date"]').min = todayDate;
}

function initMap() {
  if (map) return;
  const leafletBase = 'https://unpkg.com/leaflet@1.9.4/dist';
  L.Icon.Default.mergeOptions({
    iconRetinaUrl: `${leafletBase}/images/marker-icon-2x.png`,
    iconUrl: `${leafletBase}/images/marker-icon.png`,
    shadowUrl: `${leafletBase}/images/marker-shadow.png`,
  });
  map = L.map('map-container', { zoomControl: true }).setView(HELSINKI_CENTER, 12);
  L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19,
    attribution: '© OpenStreetMap contributors',
  }).addTo(map);
}

function clearMapMarkers() {
  if (!map) return;
  map.eachLayer((layer) => {
    if (layer instanceof L.Marker) map.removeLayer(layer);
  });
}

async function refreshMapLocations() {
  if (!employee?.is_admin) return;
  const container = document.querySelector('#map-container');
  const empty = document.querySelector('#map-empty');
  const pill = document.querySelector('#map-pill');
  if (!container) return;
  try {
    const locations = await api('/api/map-locations');
    pill.textContent = `${locations.length} location${locations.length === 1 ? '' : 's'}`;
    if (!locations.length) {
      container.hidden = true;
      empty.hidden = false;
      return;
    }
    container.hidden = false;
    empty.hidden = true;
    window.requestAnimationFrame(() => map?.invalidateSize());
    initMap();
    map.setView(HELSINKI_CENTER, 12);
    clearMapMarkers();
    const markers = [];
    for (const location of locations) {
      const { latitude: lat, longitude: lon } = location;
      if (lat == null || lon == null) continue;
      const marker = L.marker([lat, lon]).addTo(map);
      markers.push(marker);
      marker.bindPopup(`
        <strong>${escapeHTML(location.customer)}</strong><br>
        ${escapeHTML(location.address)}<br>
        <span style="color: var(--muted); font-size: 11px;">${escapeHTML((location.status || '').toLowerCase().replace('_', ' '))} · ${escapeHTML(formatDate(location.date))}</span>
      `);
    }
    if (markers.length) {
      const group = L.featureGroup(markers);
      map.fitBounds(group.getBounds().pad(0.15));
    }
  } catch (error) {
    // Map locations enhance the manager view but must never break it.
    console.warn('Could not load customer map locations.', error);
    container.hidden = true;
    empty.hidden = false;
    empty.textContent = 'Map locations unavailable.';
  }
}

async function syncSimulatedClock() {
  if (clockSyncInFlight) return;
  clockSyncInFlight = true;
  try {
    const clock = await api('/api/time');
    const previousDate = todayDate;
    simulatedNow = new Date(clock.simulated_at);
    todayDate = clock.simulated_date;
    const clockLabel = new Intl.DateTimeFormat('en', {
      timeZone: 'Europe/Helsinki',
      dateStyle: 'medium',
      timeStyle: 'short',
    }).format(simulatedNow);
    document.querySelector('#simulated-clock').textContent =
      `Simulated time: ${clockLabel} · ${clock.running ? `${clock.rate}×` : 'Paused'}`;
    if (employee?.is_admin) {
      updateIdentity();
      renderTeam();
    }
    if (employee) {
      cleanerCalendar.refreshSelectedTask();
    }
    if (!previousDate || previousDate !== todayDate) {
      updateCalendarDates();
      if (previousDate && employee) {
        cleanerCalendar.goToDate(todayDate);
        teamCalendars.goToDate(todayDate);
        await refreshEmployeeData();
      }
    } else {
      document.querySelector('#request-form [name="date"]').min = todayDate;
    }
  } finally {
    clockSyncInFlight = false;
  }
}

function setView(name) {
  if (PORTAL && name !== PORTAL && name !== 'login') name = PORTAL;
  if (name === 'manager' && !employee?.is_admin && !demoProfileSwitching) return;
  if (name === 'cleaner' && !employee?.is_cleaner && !demoProfileSwitching) return;
  document.querySelectorAll('.view').forEach((view) => {
    const active = view.id === `${name}-view`;
    view.classList.toggle('active', active);
    view.hidden = !active;
  });
  document.querySelectorAll('.role-button').forEach((button) => {
    const active = button.dataset.view === name;
    button.classList.toggle('active', active);
    if (active) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  });
  if (name === 'cleaner') {
    window.requestAnimationFrame(() => cleanerCalendar.resize());
  } else if (name === 'manager') {
    window.requestAnimationFrame(() => teamCalendars.resize());
    window.requestAnimationFrame(() => map?.invalidateSize());
  }
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

function updateIdentity() {
  const managerButton = document.querySelector('[data-manager-only]');
  const cleanerButton = document.querySelector('[data-employee-only]');
  const loginButton = document.querySelector('#signin-button');
  const logoutButton = document.querySelector('#signout-button');
  const name = selectedCustomerProfile?.name || employee?.name || 'Guest';
  document.querySelector('#user-name').textContent = name;
  document.querySelector('#user-avatar').textContent = employee || selectedCustomerProfile
    ? initials(name)
    : '?';
  document.querySelector('#manager-greeting').textContent = employee?.is_admin
    ? `${managerGreeting()}, ${employee.name.trim().split(/\s+/)[0]}`
    : 'Management overview';
  managerButton.hidden = PORTAL ? PORTAL !== 'manager' : (!employee?.is_admin && !demoProfileSwitching);
  cleanerButton.hidden = PORTAL ? PORTAL !== 'cleaner' : (!employee?.is_cleaner && !demoProfileSwitching);
  const customerButton = document.querySelector('.role-button[data-view="customer"]');
  if (customerButton) customerButton.hidden = Boolean(PORTAL && PORTAL !== 'customer');
  loginButton.hidden = Boolean(employee);
  logoutButton.hidden = !employee;
  document.querySelector('#calendar-cleaner').hidden = !employee?.is_admin;
}

function managerGreeting() {
  const hour = Number(new Intl.DateTimeFormat('en', {
    timeZone: 'Europe/Helsinki',
    hour: 'numeric',
    hourCycle: 'h23',
  }).format(simulatedNow));
  if (hour < 12) return 'Good morning';
  if (hour < 18) return 'Good afternoon';
  return 'Good evening';
}

async function initializeEmployee() {
  selectedCustomerProfile = null;
  updateIdentity();
  if (PORTAL === 'customer') {
    setView('customer');
    return;
  }
  if (!employee) {
    if (PORTAL === 'manager' || PORTAL === 'cleaner') {
      setView(demoProfileSwitching ? PORTAL : 'login');
    } else {
      setView('customer');
    }
    return;
  }
  if (employee.is_admin && PORTAL !== 'cleaner') {
    [cleaners, requests, summary] = await Promise.all([
      api('/api/cleaners'),
      api('/api/requests'),
      api('/api/summary'),
    ]);
    renderRequests();
    renderCleanerOptions();
    await refreshMapLocations();
    await Promise.all([cleanerCalendar.refresh(), refreshManagerWorkflows(), refreshTeamSchedule()]);
    setView('manager');
  } else if (employee.is_cleaner && PORTAL !== 'manager') {
    resetEmployeeState();
    cleaners = await api('/api/cleaners');
    await cleanerCalendar.refresh();
    await refreshCleanerTasks();
    setView('cleaner');
  } else if (PORTAL === 'manager' || PORTAL === 'cleaner') {
    setView(demoProfileSwitching ? PORTAL : 'login');
  } else {
    employee = null;
    updateIdentity();
    setView('customer');
  }
}

function activeProfileRole() {
  const active = document.querySelector('.view.active')?.id.replace('-view', '');
  if (active === 'manager' || active === 'cleaner' || active === 'customer') return active;
  if (employee?.is_admin) return 'manager';
  if (employee?.is_cleaner) return 'cleaner';
  return 'customer';
}

function closeProfileMenu() {
  const trigger = document.querySelector('#profile-trigger');
  trigger.setAttribute('aria-expanded', 'false');
  document.querySelector('#profile-menu').hidden = true;
}

async function openProfileMenu() {
  const trigger = document.querySelector('#profile-trigger');
  const menu = document.querySelector('#profile-menu');
  if (!menu.hidden) {
    closeProfileMenu();
    return;
  }
  const menuTitle = document.querySelector('#profile-menu-title');
  const options = document.querySelector('#profile-options');
  if (!demoProfileSwitching) {
    menuTitle.textContent = employee ? 'Signed in' : 'Staff account';
    options.innerHTML = employee
      ? `<div class="profile-empty">${escapeHTML(employee.email)}</div>`
      : '<div class="profile-empty">Sign in with your employee email and password.</div>';
    menu.hidden = false;
    trigger.setAttribute('aria-expanded', 'true');
    return;
  }
  const role = activeProfileRole();
  menuTitle.textContent =
    `Choose ${role === 'manager' ? 'a manager' : role === 'cleaner' ? 'a cleaner' : 'a customer'} profile`;
  options.innerHTML = '<div class="profile-empty">Loading profiles…</div>';
  menu.hidden = false;
  trigger.setAttribute('aria-expanded', 'true');
  try {
    const profiles = await api(`/api/profiles?role=${encodeURIComponent(role)}`);
    if (!profiles.length) {
      options.innerHTML = '<div class="profile-empty">No profiles found in the database.</div>';
      return;
    }
    const selectedId = role === 'customer'
      ? selectedCustomerProfile?.id
      : employee?.id;
    options.innerHTML = profiles.map((profile) => `
      <button class="profile-option" type="button" role="listitem"
        data-profile-id="${escapeHTML(profile.id)}"
        data-profile-role="${role}"
        aria-current="${profile.id === selectedId ? 'true' : 'false'}">
        <span class="avatar">${escapeHTML(initials(profile.name))}</span>
        <span class="profile-option-copy"><strong>${escapeHTML(profile.name)}</strong><small>${escapeHTML(profile.email)}</small></span>
      </button>
    `).join('');
  } catch (error) {
    options.innerHTML = '<div class="profile-empty">Could not load profiles.</div>';
    showApiError(error);
  }
}

async function refreshEmployeeData() {
  if (employee?.is_admin) {
    await Promise.all([
      refreshRequestsAndSummary(),
      cleanerCalendar.refresh(),
      refreshManagerWorkflows(),
      refreshTeamSchedule(),
    ]);
  } else if (employee?.is_cleaner) {
    await Promise.all([cleanerCalendar.refresh(), refreshCleanerTasks()]);
  }
}

async function refreshRequestsAndSummary() {
  [requests, summary] = await Promise.all([api('/api/requests'), api('/api/summary')]);
  renderRequests();
  if (employee?.is_admin) await refreshMapLocations();
}

function renderRequests() {
  const openRequests = requests.filter((request) => request.status === 'PENDING');
  document.querySelector('#today-count').textContent = String(summary.today_tasks);
  document.querySelector('#unassigned-count').textContent = String(summary.open_requests);
  document.querySelector('#completed-count').textContent = String(summary.completed_this_week);
  document.querySelector('#request-pill').textContent = `${summary.open_requests} open`;
  if (!openRequests.length) {
    requestList.innerHTML = '<div class="empty-state"><span>✓</span>All caught up! Every request has a cleaner.</div>';
    return;
  }
  requestList.innerHTML = openRequests.map((request) => `
    <article class="request-card">
      <div class="request-info">
        <strong>${escapeHTML(request.name)}</strong>
        <p>${escapeHTML(request.service)} · ${escapeHTML(request.size)}<br>${escapeHTML(request.address)}</p>
        <p class="request-meta">${escapeHTML(formatDate(request.date))}${request.notes ? ` · ${escapeHTML(request.notes)}` : ''}</p>
      </div>
      <div class="assignment">
        <select data-assign="${escapeHTML(request.id)}" aria-label="Assign ${escapeHTML(request.name)} to a cleaner">
          <option value="">Assign cleaner</option>
          ${cleaners.map((cleaner) => `<option value="${escapeHTML(cleaner.id)}">${escapeHTML(cleaner.name)}</option>`).join('')}
        </select>
        <input type="date" data-schedule-date aria-label="Schedule date for ${escapeHTML(request.name)}" value="${escapeHTML(request.date)}" min="${escapeHTML(todayDate)}">
        <input type="time" data-schedule-start aria-label="Start time for ${escapeHTML(request.name)}" value="09:00">
        <input type="time" data-schedule-end aria-label="End time for ${escapeHTML(request.name)}" value="12:00">
        <button class="button button-primary schedule-button" type="button" data-schedule="${escapeHTML(request.id)}">Schedule</button>
        <button class="button button-secondary schedule-button" type="button" data-auto-schedule="${escapeHTML(request.id)}">Auto-assign</button>
        <button class="button button-secondary request-cancel-button" type="button" data-cancel-request="${escapeHTML(request.id)}">Decline request</button>
      </div>
    </article>
  `).join('');
}

function renderCleanerOptions() {
  const options = cleaners.map((cleaner) =>
    `<option value="${escapeHTML(cleaner.id)}">${escapeHTML(cleaner.name)}</option>`,
  ).join('');
  const calendarSelect = document.querySelector('#calendar-cleaner');
  const credentialsSelect = document.querySelector('#credentials-form [name="cleaner_id"]');
  calendarSelect.innerHTML = options;
  credentialsSelect.innerHTML = `<option value="">Choose a cleaner</option>${options}`;
  if (employee?.is_cleaner && cleaners.length) {
    calendarSelect.value = cleaners[0].id;
  }
}

async function refreshManagerWorkflows() {
  if (!employee?.is_admin) return;
  const query = taskQuery(dateOffset(-365, todayDate), dateOffset(365, todayDate));
  const [managerTasks, reports] = await Promise.all([
    api(`/api/tasks?${query}`),
    api('/api/completion-reports'),
  ]);
  renderManagerTasks(managerTasks);
  renderCompletionReports(reports);
}

function resetEmployeeState() {
  cleaners = [];
  teamTasks = [];
  requests = [];
  summary = { today_tasks: 0, open_requests: 0, completed_this_week: 0 };
  cleanerCalendar.clear();
  teamCalendars.clear();
  document.querySelector('#team-list').innerHTML = '<div class="empty-state">No active cleaners found.</div>';
  renderRequests();
  renderCleanerOptions();
  renderTeam();
  renderManagerTasks([]);
  renderCompletionReports([]);
  renderCleanerTasks([]);
}

async function refreshCleanerTasks() {
  if (!employee?.is_cleaner) return;
  const query = taskQuery(dateOffset(-365, todayDate), dateOffset(365, todayDate));
  const tasks = await api(`/api/tasks?${query}`);
  renderCleanerTasks(tasks);
  await refreshNewTaskCard(tasks);
}

function renderNewTaskCard(task) {
  const card = document.querySelector('#new-task-card');
  card.innerHTML = `
    <h2 id="new-task-title">New task</h2>
    <div class="task-info">
      <strong>${escapeHTML(task.customer)}</strong>
      <p>${escapeHTML(task.address)} · ${escapeHTML(task.size)}</p>
      <p>${escapeHTML(task.service)} · ${escapeHTML(formatDate(task.schedule_date))}, ${escapeHTML(task.start_time)}–${escapeHTML(task.end_time)}</p>
    </div>
    <div class="task-actions">
      <button class="button button-primary" type="button" data-new-task-confirm="${escapeHTML(task.id)}">Accept</button>
      <button class="button button-secondary" type="button" data-new-task-decline="${escapeHTML(task.id)}">Decline</button>
    </div>
  `;
}

async function refreshNewTaskCard(tasks) {
  const panel = document.querySelector('#new-task-panel');
  if (!panel) return;
  const pending = tasks.find((task) => task.status === 'SCHEDULED' && !task.cleaner_confirmed_at);
  if (!pending) {
    panel.hidden = true;
    pendingTask = null;
    return;
  }
  pendingTask = pending;
  renderNewTaskCard(pending);
  panel.hidden = false;
}

function renderCleanerTaskActions(task) {
  if (task.status === 'COMPLETED' || task.status === 'CANCELLED') {
    return `<span class="task-status">${escapeHTML(task.status.toLowerCase().replace('_', ' '))}</span>`;
  }
  const canConfirm = task.status === 'SCHEDULED' && !task.cleaner_confirmed_at;
  const canStart = task.status === 'SCHEDULED' && Boolean(task.cleaner_confirmed_at);
  const canComplete = task.status === 'IN_PROGRESS' && !task.has_open_completion_report;
  return `
    <button class="button button-secondary task-action" type="button" data-cleaner-confirm="${escapeHTML(task.id)}" ${canConfirm ? '' : 'disabled'}>Confirm task</button>
    <button class="button button-secondary task-action" type="button" data-cleaner-decline="${escapeHTML(task.id)}" ${canConfirm ? '' : 'disabled'}>Decline task</button>
    <button class="button button-primary task-action" type="button" data-cleaner-start="${escapeHTML(task.id)}" ${canStart ? '' : 'disabled'}>Start task</button>
    <button class="button button-primary task-action" type="button" data-cleaner-complete="${escapeHTML(task.id)}" ${canComplete ? '' : 'disabled'}>Mark complete</button>
    <input class="issue-input" data-cleaner-issue-for="${escapeHTML(task.id)}" maxlength="2000" placeholder="Describe an issue" ${canComplete ? '' : 'disabled'}>
    <button class="button button-secondary task-action" type="button" data-cleaner-report="${escapeHTML(task.id)}" ${canComplete ? '' : 'disabled'}>Report issue</button>
    ${task.has_open_completion_report ? '<span class="task-status">Issue reported · waiting for management</span>' : ''}
  `;
}

function renderCleanerTasks(tasks) {
  const root = document.querySelector('#cleaner-all-tasks');
  if (!root) return;
  if (!tasks.length) {
    root.innerHTML = '<div class="empty-state">No tasks assigned yet.</div>';
    return;
  }
  root.innerHTML = tasks.map((task) => `
    <article class="request-card">
      <div class="request-info">
        <strong>${escapeHTML(task.customer)} · ${escapeHTML(task.service)}</strong>
        <p>${escapeHTML(formatDate(task.schedule_date))}, ${escapeHTML(task.start_time)}–${escapeHTML(task.end_time)} · ${escapeHTML(task.status.toLowerCase().replace('_', ' '))}<br>${escapeHTML(task.address)} · ${escapeHTML(task.size)}</p>
      </div>
      <div class="task-actions">${renderCleanerTaskActions(task)}</div>
    </article>
  `).join('');
}

document.querySelector('#cleaner-all-tasks')?.addEventListener('click', async (event) => {
  const confirm = event.target.closest('[data-cleaner-confirm]');
  const decline = event.target.closest('[data-cleaner-decline]');
  const start = event.target.closest('[data-cleaner-start]');
  const complete = event.target.closest('[data-cleaner-complete]');
  const report = event.target.closest('[data-cleaner-report]');
  const button = confirm || decline || start || complete || report;
  if (!button) return;
  button.disabled = true;
  try {
    if (confirm) {
      await api(`/api/tasks/${encodeURIComponent(confirm.dataset.cleanerConfirm)}/confirm`, { method: 'POST' });
      showToast('Task confirmed.');
    } else if (decline) {
      await api(`/api/tasks/${encodeURIComponent(decline.dataset.cleanerDecline)}/decline`, { method: 'POST' });
      showToast('Task declined and returned to management.');
    } else if (start) {
      await api(`/api/tasks/${encodeURIComponent(start.dataset.cleanerStart)}/start`, { method: 'POST' });
      showToast('Task started.');
    } else if (complete) {
      await api(`/api/tasks/${encodeURIComponent(complete.dataset.cleanerComplete)}/complete`, {
        method: 'POST',
        body: JSON.stringify({ outcome: 'completed' }),
      });
      showToast('Task marked complete.');
    } else {
      const taskId = report.dataset.cleanerReport;
      const issue = document.querySelector(`[data-cleaner-issue-for="${CSS.escape(taskId)}"]`).value.trim();
      if (!issue) {
        showToast('Describe the issue before submitting.');
        return;
      }
      await api(`/api/tasks/${encodeURIComponent(taskId)}/complete`, {
        method: 'POST',
        body: JSON.stringify({ outcome: 'issue', issue }),
      });
      showToast('Issue sent to management for review.');
    }
    await Promise.all([cleanerCalendar.refresh(), refreshCleanerTasks()]);
    clearApiError();
  } catch (error) {
    showApiError(error);
  } finally {
    button.disabled = false;
  }
});

document.querySelector('#new-task-card')?.addEventListener('click', async (event) => {
  const confirm = event.target.closest('[data-new-task-confirm]');
  const decline = event.target.closest('[data-new-task-decline]');
  const button = confirm || decline;
  if (!button) return;
  button.disabled = true;
  try {
    if (confirm) {
      await api(`/api/tasks/${encodeURIComponent(confirm.dataset.newTaskConfirm)}/confirm`, { method: 'POST' });
      showToast('Task accepted.');
    } else {
      await api(`/api/tasks/${encodeURIComponent(decline.dataset.newTaskDecline)}/decline`, { method: 'POST' });
      showToast('Task declined and returned to management.');
    }
    await refreshCleanerTasks();
    clearApiError();
  } catch (error) {
    showApiError(error);
  } finally {
    button.disabled = false;
  }
});

function renderManagerTasks(managerTasks) {
  const root = document.querySelector('#manager-tasks');
  const active = managerTasks.filter((task) => ['SCHEDULED', 'IN_PROGRESS'].includes(task.status));
  if (!active.length) {
    root.innerHTML = '<div class="empty-state">No active tasks.</div>';
    return;
  }
  root.innerHTML = active.map((task) => {
    const disabled = task.status === 'SCHEDULED' ? '' : 'disabled';
    const statusLabel = task.status === 'SCHEDULED'
      ? (task.cleaner_confirmed_at ? 'confirmed' : 'awaiting cleaner confirmation')
      : task.status.toLowerCase().replace('_', ' ');
    return `
    <article class="request-card manager-task">
      <div class="request-info"><strong>${escapeHTML(task.customer)} · ${escapeHTML(task.cleaner)}</strong>
        <p>${escapeHTML(formatDate(task.schedule_date))}, ${escapeHTML(task.start_time)}–${escapeHTML(task.end_time)} · ${escapeHTML(statusLabel)}<br>${escapeHTML(task.address)}</p>
      </div>
      <div class="assignment">
        <select data-task-cleaner="${escapeHTML(task.id)}" aria-label="Cleaner for ${escapeHTML(task.customer)}" ${disabled}>
          ${cleaners.map((cleaner) => `<option value="${escapeHTML(cleaner.id)}" ${cleaner.id === task.cleaner_id ? 'selected' : ''}>${escapeHTML(cleaner.name)}</option>`).join('')}
        </select>
        <input type="date" data-task-date="${escapeHTML(task.id)}" value="${escapeHTML(task.schedule_date)}" min="${escapeHTML(todayDate)}" ${disabled}>
        <input type="time" data-task-start="${escapeHTML(task.id)}" value="${escapeHTML(task.start_time)}" ${disabled}>
        <input type="time" data-task-end="${escapeHTML(task.id)}" value="${escapeHTML(task.end_time)}" ${disabled}>
        ${task.status === 'SCHEDULED' ? `<button class="button button-primary schedule-button" type="button" data-reschedule="${escapeHTML(task.id)}">Save schedule</button>` : ''}
        <button class="button button-secondary request-cancel-button" type="button" data-cancel-task="${escapeHTML(task.id)}">Cancel task</button>
      </div>
    </article>`;
  }).join('');
}

function renderCompletionReports(reports) {
  const root = document.querySelector('#completion-reports');
  if (!reports.length) {
    root.innerHTML = '<div class="empty-state">No completion issues need review.</div>';
    return;
  }
  root.innerHTML = reports.map((report) => `
    <article class="request-card">
      <div class="request-info"><strong>${escapeHTML(report.customer)} · ${escapeHTML(report.cleaner)}</strong>
        <p>${escapeHTML(report.issue)}</p>
      </div>
      <div class="review-actions">
        <input data-resolution-note="${escapeHTML(report.id)}" maxlength="2000" placeholder="Resolution note" aria-label="Resolution note">
        <button class="button button-primary" type="button" data-resolve="${escapeHTML(report.id)}" data-resolution="complete">Mark complete</button>
        <button class="button button-secondary" type="button" data-resolve="${escapeHTML(report.id)}" data-resolution="reopen">Reopen for cleaner</button>
      </div>
    </article>
  `).join('');
}

document.querySelectorAll('[data-view], [data-go]').forEach((button) => {
  button.addEventListener('click', () => setView(button.dataset.view || button.dataset.go));
});

document.querySelector('#profile-trigger').addEventListener('click', () => {
  openProfileMenu().catch(showApiError);
});

document.querySelector('#profile-options').addEventListener('click', async (event) => {
  const option = event.target.closest('[data-profile-id]');
  if (!option) return;
  const role = option.dataset.profileRole;
  try {
    const result = await api('/api/auth/demo-switch', {
      method: 'POST',
      body: JSON.stringify({ profile_id: option.dataset.profileId, role }),
    });
    closeProfileMenu();
    clearApiError();
    if (role === 'customer') {
      employee = null;
      resetEmployeeState();
      selectedCustomerProfile = result.profile;
      document.querySelector('#request-form [name="name"]').value = result.profile.name;
      document.querySelector('#request-form [name="email"]').value = result.profile.email;
      updateIdentity();
      setView('customer');
    } else {
      employee = result.profile;
      await initializeEmployee();
    }
    showToast(`Switched to ${result.profile.name}.`);
  } catch (error) {
    showApiError(error);
  }
});

document.addEventListener('click', (event) => {
  if (!event.target.closest('.user-chip')) closeProfileMenu();
});

document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape') closeProfileMenu();
});

document.querySelector('#signin-button').addEventListener('click', () => {
  closeProfileMenu();
  setView('login');
});

document.querySelector('#signout-button').addEventListener('click', async () => {
  try {
    await api('/api/auth/logout', { method: 'POST' });
    employee = null;
    selectedCustomerProfile = null;
    resetEmployeeState();
    closeProfileMenu();
    clearApiError();
    updateIdentity();
    setView('customer');
  } catch (error) {
    showApiError(error);
  }
});

document.querySelector('#login-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const data = new FormData(form);
  try {
    const result = await api('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email: data.get('email'), password: data.get('password') }),
    });
    employee = result.employee;
    form.reset();
    clearApiError();
    await initializeEmployee();
  } catch (error) {
    showApiError(error);
  }
});

requestList.addEventListener('click', async (event) => {
  const scheduleButton = event.target.closest('[data-schedule]');
  const autoScheduleButton = event.target.closest('[data-auto-schedule]');
  const cancelButton = event.target.closest('[data-cancel-request]');
  const button = scheduleButton || autoScheduleButton || cancelButton;
  if (!button) return;
  button.disabled = true;
  try {
    if (scheduleButton) {
      const card = button.closest('.request-card');
      const cleanerSelect = card.querySelector('[data-assign]');
      if (!cleanerSelect.value) {
        showToast('Choose a cleaner before scheduling.');
        cleanerSelect.focus();
        return;
      }
      const scheduleDate = card.querySelector('[data-schedule-date]').value;
      const startTime = card.querySelector('[data-schedule-start]').value;
      const endTime = card.querySelector('[data-schedule-end]').value;
      if (!scheduleDate || !startTime || !endTime) {
        showToast('Choose a date, start time, and end time.');
        return;
      }
      await api(`/api/requests/${encodeURIComponent(button.dataset.schedule)}/schedule`, {
        method: 'POST',
        body: JSON.stringify({
          cleaner_id: cleanerSelect.value,
          schedule_date: scheduleDate,
          start_time: startTime,
          end_time: endTime,
        }),
      });
      showToast('Cleaning task scheduled.');
    } else if (autoScheduleButton) {
      const result = await api(`/api/requests/${encodeURIComponent(autoScheduleButton.dataset.autoSchedule)}/auto-schedule`, {
        method: 'POST',
      });
      showToast(`Auto-assigned to ${result.cleaner}.`);
    } else {
      await api(`/api/requests/${encodeURIComponent(button.dataset.cancelRequest)}/cancel`, { method: 'POST' });
      showToast('Request declined.');
    }
    await refreshEmployeeData();
    clearApiError();
  } catch (error) {
    showApiError(error);
  } finally {
    button.disabled = false;
  }
});

document.querySelector('#auto-schedule-all').addEventListener('click', async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    const result = await api('/api/requests/auto-schedule', { method: 'POST' });
    await refreshEmployeeData();
    clearApiError();
    if (!result.scheduled.length && !result.failed.length) {
      showToast('No pending requests to assign.');
    } else if (result.failed.length) {
      showToast(`Auto-assigned ${result.scheduled.length}; ${result.failed.length} had no available slot.`);
    } else {
      showToast(`Auto-assigned ${result.scheduled.length} ${result.scheduled.length === 1 ? 'request' : 'requests'}.`);
    }
  } catch (error) {
    showApiError(error);
  } finally {
    button.disabled = false;
  }
});

document.querySelector('#manager-tasks').addEventListener('click', async (event) => {
  const reschedule = event.target.closest('[data-reschedule]');
  const cancel = event.target.closest('[data-cancel-task]');
  const button = reschedule || cancel;
  if (!button) return;
  button.disabled = true;
  try {
    if (reschedule) {
      const taskId = button.dataset.reschedule;
      const root = button.closest('.request-card');
      const cleanerId = root.querySelector(`[data-task-cleaner="${CSS.escape(taskId)}"]`).value;
      const scheduleDate = root.querySelector(`[data-task-date="${CSS.escape(taskId)}"]`).value;
      const startTime = root.querySelector(`[data-task-start="${CSS.escape(taskId)}"]`).value;
      const endTime = root.querySelector(`[data-task-end="${CSS.escape(taskId)}"]`).value;
      if (!cleanerId || !scheduleDate || !startTime || !endTime) {
        showToast('Choose a cleaner, date, start time, and end time.');
        return;
      }
      await api(`/api/tasks/${encodeURIComponent(taskId)}/schedule`, {
        method: 'PUT',
        body: JSON.stringify({
          cleaner_id: cleanerId,
          schedule_date: scheduleDate,
          start_time: startTime,
          end_time: endTime,
        }),
      });
      showToast('Task rescheduled.');
    } else {
      await api(`/api/tasks/${encodeURIComponent(button.dataset.cancelTask)}/cancel`, { method: 'POST' });
      showToast('Task cancelled.');
    }
    await refreshEmployeeData();
    clearApiError();
  } catch (error) {
    showApiError(error);
  } finally {
    button.disabled = false;
  }
});

document.querySelector('#completion-reports').addEventListener('click', async (event) => {
  const button = event.target.closest('[data-resolve]');
  if (!button) return;
  const id = button.dataset.resolve;
  const note = document.querySelector(`[data-resolution-note="${CSS.escape(id)}"]`).value.trim();
  if (!note) {
    showToast('Add a resolution note first.');
    return;
  }
  button.disabled = true;
  try {
    await api(`/api/completion-reports/${encodeURIComponent(id)}/resolve`, {
      method: 'POST',
      body: JSON.stringify({ resolution: button.dataset.resolution, note }),
    });
    await refreshEmployeeData();
    showToast('Completion report resolved.');
    clearApiError();
  } catch (error) {
    showApiError(error);
  } finally {
    button.disabled = false;
  }
});

document.querySelector('#calendar-cleaner').addEventListener('change', () => {
  cleanerCalendar.refresh().catch(showApiError);
});

document.querySelector('#credentials-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  if (!form.reportValidity()) return;
  const data = new FormData(form);
  try {
    await api(`/api/cleaners/${encodeURIComponent(data.get('cleaner_id'))}/credentials`, {
      method: 'PUT',
      body: JSON.stringify({ password: data.get('password') }),
    });
    form.reset();
    showToast('Cleaner password updated; existing sessions were signed out.');
    clearApiError();
  } catch (error) {
    showApiError(error);
  }
});

document.querySelector('#request-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  if (!form.reportValidity()) return;
  const data = new FormData(form);
  const request = {
    name: data.get('name').trim(),
    email: data.get('email').trim(),
    address: data.get('address').trim(),
    size: data.get('size'),
    service: data.get('service'),
    date: data.get('date'),
    notes: data.get('notes').trim(),
  };
  try {
    await api('/api/requests', { method: 'POST', body: JSON.stringify(request) });
    if (employee?.is_admin) await refreshRequestsAndSummary();
    clearApiError();
    form.reset();
    setView(employee?.is_admin ? 'manager' : 'customer');
    showToast('Your cleaning request has been sent.');
  } catch (error) {
    showApiError(error);
  }
});

async function initialize() {
  await syncSimulatedClock();
  updateCalendarDates();
  try {
    await cleanerCalendar.initialize();
  } catch (error) {
    showApiError(error);
  }
  const session = await api('/api/auth/session');
  demoProfileSwitching = session.demo_profile_switching;
  employee = session.authenticated ? session.employee : null;
  await initializeEmployee();
  window.setInterval(() => syncSimulatedClock().catch(showApiError), 1000);
}

initialize().catch(showApiError);
