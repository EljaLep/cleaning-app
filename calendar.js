import { api, clearApiError, escapeHTML, showApiError, showToast } from './app-utils.js';

const START_HOUR = 7;
const END_HOUR = 21;
const HOUR_HEIGHT = 36;

function shiftDate(value, days) {
  const date = new Date(`${value}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

function mondayOfWeek(dateString) {
  const date = new Date(`${dateString}T00:00:00Z`);
  const day = date.getUTCDay(); // 0=Sun..6=Sat
  const diff = day === 0 ? -6 : 1 - day;
  date.setUTCDate(date.getUTCDate() + diff);
  return date.toISOString().slice(0, 10);
}

function formatWeekTitle(weekStart) {
  const start = new Date(`${weekStart}T12:00:00Z`);
  const end = new Date(`${shiftDate(weekStart, 6)}T12:00:00Z`);
  const fmtStart = new Intl.DateTimeFormat('en', { month: 'short', day: 'numeric', timeZone: 'UTC' }).format(start);
  const fmtEnd = new Intl.DateTimeFormat('en', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' }).format(end);
  return `${fmtStart} – ${fmtEnd}`;
}

function formatDayHeader(dateString) {
  const date = new Date(`${dateString}T12:00:00Z`);
  return new Intl.DateTimeFormat('en', { weekday: 'short', day: 'numeric', timeZone: 'UTC' }).format(date);
}

function timeToMinutes(hhmm) {
  const [h, m] = String(hhmm).split(':').map(Number);
  return (h * 60) + (m || 0);
}

function helsinkiMinutes(dateObj) {
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Europe/Helsinki',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).formatToParts(dateObj);
  const map = Object.fromEntries(parts.map(({ type, value }) => [type, value]));
  return (Number(map.hour) * 60) + Number(map.minute);
}

function renderWeekGrid(container, { weekStart, todayDate, simulatedNow, tasks, selectedTaskId, onSelectTask, onNavigate }) {
  const days = Array.from({ length: 7 }, (_, i) => shiftDate(weekStart, i));
  const hours = Array.from({ length: END_HOUR - START_HOUR }, (_, i) => START_HOUR + i);
  const minMinutes = START_HOUR * 60;
  const maxMinutes = END_HOUR * 60;
  const nowMinutes = simulatedNow ? helsinkiMinutes(simulatedNow) : null;

  container.innerHTML = `
    <div class="week-cal">
      <div class="week-cal-toolbar">
        <div class="week-cal-nav">
          <button class="week-cal-btn" type="button" data-cal-nav="prev" aria-label="Previous week">‹</button>
          <button class="week-cal-btn" type="button" data-cal-nav="next" aria-label="Next week">›</button>
          <button class="week-cal-btn" type="button" data-cal-nav="today">Today</button>
        </div>
        <div class="week-cal-title">${escapeHTML(formatWeekTitle(weekStart))}</div>
      </div>
      <div class="week-cal-scroll">
        <div class="week-cal-grid">
          <div class="week-cal-header">
            <div></div>
            ${days.map((day) => `<div class="week-cal-day-head${day === todayDate ? ' is-today' : ''}">${escapeHTML(formatDayHeader(day))}</div>`).join('')}
          </div>
          <div class="week-cal-body">
            <div class="week-cal-hours">
              ${hours.map((h) => `<div class="week-cal-hour">${String(h).padStart(2, '0')}:00</div>`).join('')}
            </div>
            ${days.map((day) => {
              const dayTasks = tasks.filter((task) => task.schedule_date === day);
              const showNow = day === todayDate && nowMinutes !== null && nowMinutes >= minMinutes && nowMinutes <= maxMinutes;
              const nowTop = showNow ? ((nowMinutes - minMinutes) / 60) * HOUR_HEIGHT : 0;
              return `
                <div class="week-cal-day-col${day === todayDate ? ' is-today' : ''}">
                  ${showNow ? `<div class="week-cal-now" style="top:${nowTop}px"></div>` : ''}
                  ${dayTasks.map((task) => {
                    const startMin = Math.max(minMinutes, timeToMinutes(task.start_time));
                    const endMin = Math.min(maxMinutes, Math.max(startMin + 30, timeToMinutes(task.end_time)));
                    const top = ((startMin - minMinutes) / 60) * HOUR_HEIGHT;
                    const height = Math.max(20, ((endMin - startMin) / 60) * HOUR_HEIGHT - 2);
                    const selectedClass = task.id === selectedTaskId ? ' is-selected' : '';
                    return `
                      <button type="button" class="week-cal-event task-event-${escapeHTML(task.status.toLowerCase())}${selectedClass}"
                        data-task-id="${escapeHTML(task.id)}"
                        style="top:${top}px;height:${height}px"
                        title="${escapeHTML(`${task.start_time}–${task.end_time} ${task.customer} (${task.service})`)}">
                        <strong>${escapeHTML(task.customer)}</strong>
                        <small>${escapeHTML(`${task.start_time} · ${task.service}`)}</small>
                      </button>`;
                  }).join('')}
                </div>`;
            }).join('')}
          </div>
        </div>
      </div>
    </div>`;

  container.querySelectorAll('[data-cal-nav]').forEach((btn) => {
    btn.addEventListener('click', () => onNavigate(btn.dataset.calNav));
  });
  if (onSelectTask) {
    container.querySelectorAll('[data-task-id]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const task = tasks.find((t) => t.id === btn.dataset.taskId);
        if (task) onSelectTask(task);
      });
    });
  }
}

export function createCleanerCalendar({
  getEmployee,
  getCleaners,
  getTodayDate,
  getSimulatedNow,
  refreshManagerWorkflows,
}) {
  let weekStart;
  let tasks = [];
  let selectedTaskId = null;

  async function initialize() {
    weekStart = mondayOfWeek(getTodayDate());
    document.querySelector('#calendar-task-actions').addEventListener('click', handleTaskAction);
    render();
  }

  async function refresh() {
    const employee = getEmployee();
    const cleanerId = employee?.is_admin
      ? document.querySelector('#calendar-cleaner').value
      : getCleaners()[0]?.id;
    if (!employee || (employee.is_cleaner && !cleanerId)) {
      tasks = [];
      render();
      return;
    }
    if (employee.is_admin && !cleanerId) return;
    if (!weekStart) weekStart = mondayOfWeek(getTodayDate());
    const end = shiftDate(weekStart, 6);
    const query = new URLSearchParams({ start: weekStart, end });
    if (cleanerId) query.set('cleaner_id', cleanerId);
    tasks = await api(`/api/tasks?${query}`);
    render();
  }

  function render() {
    const container = document.querySelector('#cleaner-calendar');
    if (!container || !weekStart) return;
    const titleEl = document.querySelector('#schedule-title');
    if (titleEl) titleEl.textContent = formatWeekTitle(weekStart);

    renderWeekGrid(container, {
      weekStart,
      todayDate: getTodayDate(),
      simulatedNow: getSimulatedNow(),
      tasks,
      selectedTaskId,
      onSelectTask: (task) => {
        showTask(task);
        render();
      },
      onNavigate: (dir) => {
        if (dir === 'prev') weekStart = shiftDate(weekStart, -7);
        else if (dir === 'next') weekStart = shiftDate(weekStart, 7);
        else weekStart = mondayOfWeek(getTodayDate());
        refresh().catch(showApiError);
      },
    });

    if (selectedTaskId) {
      const selectedTask = tasks.find((task) => task.id === selectedTaskId);
      if (selectedTask) showTask(selectedTask);
      else {
        selectedTaskId = null;
        document.querySelector('#calendar-task-detail').hidden = true;
      }
    }
  }

  function showTask(task) {
    selectedTaskId = task.id;
    document.querySelector('#calendar-task-detail').hidden = false;
    document.querySelector('#calendar-task-title').textContent = task.customer;
    document.querySelector('#calendar-task-description').textContent =
      `${task.address} · ${task.service} · ${task.size} · ${task.status.toLowerCase().replace('_', ' ')}`;
    const actions = document.querySelector('#calendar-task-actions');
    if (!getEmployee()?.is_cleaner) {
      actions.innerHTML = `<span class="task-status">${escapeHTML(task.status.toLowerCase().replace('_', ' '))}</span>`;
      return;
    }
    if (task.status === 'SCHEDULED') {
      actions.innerHTML = task.cleaner_confirmed_at
        ? `<button class="button button-primary task-action" type="button" data-start-task="${escapeHTML(task.id)}">Start task</button>`
        : `<button class="button button-primary task-action" type="button" data-confirm-task="${escapeHTML(task.id)}">Confirm task</button>
          <button class="button button-secondary task-action" type="button" data-decline-task="${escapeHTML(task.id)}">Decline task</button>`;
    } else if (task.status === 'IN_PROGRESS') {
      actions.innerHTML = task.has_open_completion_report
        ? '<span class="task-status">Issue reported · waiting for management</span>'
        : `<button class="button button-primary task-action" type="button" data-complete-task="${escapeHTML(task.id)}">Mark complete</button>
          <input class="issue-input" data-issue-for="${escapeHTML(task.id)}" maxlength="2000" placeholder="Describe an issue">
          <button class="button button-secondary task-action" type="button" data-report-issue="${escapeHTML(task.id)}">Report issue</button>`;
    } else {
      actions.innerHTML = `<span class="task-status">${escapeHTML(task.status.toLowerCase().replace('_', ' '))}</span>`;
    }
  }

  async function handleTaskAction(event) {
    const confirm = event.target.closest('[data-confirm-task]');
    const decline = event.target.closest('[data-decline-task]');
    const start = event.target.closest('[data-start-task]');
    const complete = event.target.closest('[data-complete-task]');
    const report = event.target.closest('[data-report-issue]');
    const button = confirm || decline || start || complete || report;
    if (!button) return;
    button.disabled = true;
    try {
      if (confirm) {
        await api(`/api/tasks/${encodeURIComponent(confirm.dataset.confirmTask)}/confirm`, { method: 'POST' });
        showToast('Task confirmed.');
      } else if (decline) {
        await api(`/api/tasks/${encodeURIComponent(decline.dataset.declineTask)}/decline`, { method: 'POST' });
        showToast('Task declined and returned to management.');
      } else if (start) {
        await api(`/api/tasks/${encodeURIComponent(start.dataset.startTask)}/start`, { method: 'POST' });
        showToast('Task started.');
      } else if (complete) {
        await api(`/api/tasks/${encodeURIComponent(complete.dataset.completeTask)}/complete`, {
          method: 'POST',
          body: JSON.stringify({ outcome: 'completed' }),
        });
        showToast('Task marked complete.');
      } else {
        const taskId = report.dataset.reportIssue;
        const issue = document.querySelector(`[data-issue-for="${CSS.escape(taskId)}"]`).value.trim();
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
      await Promise.all([
        refresh(),
        getEmployee()?.is_admin ? refreshManagerWorkflows() : Promise.resolve(),
      ]);
      clearApiError();
    } catch (error) {
      showApiError(error);
    } finally {
      button.disabled = false;
    }
  }

  return {
    clear() {
      tasks = [];
      selectedTaskId = null;
      document.querySelector('#calendar-task-detail').hidden = true;
      render();
    },
    goToDate(date) {
      weekStart = mondayOfWeek(date);
      render();
    },
    initialize,
    refresh,
    refreshSelectedTask() {
      if (!selectedTaskId) return;
      const selectedTask = tasks.find((task) => task.id === selectedTaskId);
      if (!selectedTask || selectedTask.status !== 'SCHEDULED') return;
      const canStart = new Date(selectedTask.scheduled_start) <= getSimulatedNow();
      const hasStartButton = Boolean(document.querySelector('#calendar-task-actions [data-start-task]'));
      if (canStart !== hasStartButton) showTask(selectedTask);
    },
    resize() {
      render();
    },
  };
}

export function createTeamCalendars({ getTodayDate, escapeHTML: esc, initials }) {
  const state = new Map();
  let currentCleaners = [];

  function clear() {
    state.clear();
    currentCleaners = [];
  }

  async function renderCleaner(cleaner) {
    const entry = state.get(cleaner.id);
    if (!entry) return;
    const el = document.querySelector(`#team-calendar-${CSS.escape(cleaner.id)}`);
    if (!el) return;
    const end = shiftDate(entry.weekStart, 6);
    const query = new URLSearchParams({ start: entry.weekStart, end, cleaner_id: cleaner.id });
    const tasks = await api(`/api/tasks?${query}`);
    renderWeekGrid(el, {
      weekStart: entry.weekStart,
      todayDate: getTodayDate(),
      simulatedNow: null,
      tasks,
      selectedTaskId: null,
      onNavigate: (dir) => {
        if (dir === 'prev') entry.weekStart = shiftDate(entry.weekStart, -7);
        else if (dir === 'next') entry.weekStart = shiftDate(entry.weekStart, 7);
        else entry.weekStart = mondayOfWeek(getTodayDate());
        renderCleaner(cleaner).catch(showApiError);
      },
    });
  }

  async function sync(cleaners) {
    currentCleaners = cleaners;
    const container = document.querySelector('#team-list');
    if (!cleaners.length) {
      clear();
      container.innerHTML = '<div class="empty-state">No active cleaners found.</div>';
      return;
    }

    const defaultWeek = mondayOfWeek(getTodayDate());
    const existingIds = new Set(state.keys());
    const nextIds = new Set(cleaners.map((c) => c.id));
    const sameCleaners = existingIds.size === nextIds.size && [...nextIds].every((id) => existingIds.has(id));

    if (!sameCleaners) {
      state.clear();
      container.innerHTML = cleaners.map((cleaner, index) => {
        state.set(cleaner.id, { weekStart: defaultWeek });
        const avatarClass = ['avatar-green', 'avatar-blue', 'avatar-yellow'][index % 3];
        return `
          <section class="team-calendar-card" data-team-cleaner="${esc(cleaner.id)}">
            <div class="team-calendar-header">
              <span class="avatar ${avatarClass}">${esc(initials(cleaner.name))}</span>
              <div class="member-copy">
                <strong>${esc(cleaner.name)}</strong>
                <span>${esc(cleaner.email)}</span>
              </div>
            </div>
            <div class="team-calendar-grid" id="team-calendar-${esc(cleaner.id)}" aria-label="${esc(cleaner.name)} weekly calendar"></div>
          </section>`;
      }).join('');
    }

    await Promise.all(cleaners.map((cleaner) => renderCleaner(cleaner)));
  }

  async function refresh() {
    await Promise.all(currentCleaners.map((cleaner) => renderCleaner(cleaner)));
  }

  function goToDate(date) {
    const nextWeek = mondayOfWeek(date);
    state.forEach((entry) => { entry.weekStart = nextWeek; });
  }

  function resize() {
    // CSS grid responds automatically without manual resize
  }

  return { clear, goToDate, refresh, resize, sync };
}
