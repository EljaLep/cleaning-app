const controlForm = document.querySelector('#control-form');
const generateForm = document.querySelector('#generate-form');
const message = document.querySelector('#message');

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...options.headers },
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.detail || 'Simulator request failed.');
  return result;
}

function showMessage(text, isError = false) {
  message.textContent = text;
  message.classList.toggle('error', isError);
}

function renderState(state) {
  const isRunning = state.clock.running;
  document.querySelector('#status-dot').classList.toggle('running', isRunning);
  document.querySelector('#clock-status').textContent = isRunning ? 'Clock running' : 'Clock paused';
  document.querySelector('#clock-label').textContent =
    `${state.simulated_local.replace('T', ' ')} · ${state.clock.rate}× Europe/Helsinki`;
  document.querySelector('#request-count').textContent = state.generated_requests;
  document.querySelector('#completion-count').textContent = state.completion_attempts;
  document.querySelector('.app-link').href = state.app_url;
  document.querySelector('#cleaner-actor-hint').textContent = state.cleaner_actors_configured
    ? `${state.cleaner_actors_configured} cleaner account${state.cleaner_actors_configured === 1 ? '' : 's'} configured for autonomous task actions.`
    : 'Customer generation and simulated time work without cleaner credentials; autonomous cleaner actions require configured cleaner accounts.';

  if (!controlForm.contains(document.activeElement)) {
    document.querySelector('#simulated-local').value = state.simulated_local;
    document.querySelector('#rate').value = String(Number(state.clock.rate));
    document.querySelector('#clock-running').checked = isRunning;
    document.querySelector('#actors-running').checked = state.actors_running;
  }

  const eventList = document.querySelector('#event-list');
  if (!state.events.length) {
    eventList.innerHTML = '<li class="empty">No simulator activity yet. Generate requests or enable the actors.</li>';
    return;
  }
  eventList.replaceChildren(...state.events.map((entry) => {
    const item = document.createElement('li');
    item.className = `event ${entry.kind}`;
    const time = document.createElement('time');
    time.textContent = entry.at;
    const text = document.createElement('span');
    text.textContent = entry.message;
    item.append(time, text);
    return item;
  }));
}

async function refreshState() {
  renderState(await api('/api/state'));
  if (message.classList.contains('error')) showMessage('');
}

controlForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  const button = controlForm.querySelector('button');
  button.disabled = true;
  try {
    const state = await api('/api/control', {
      method: 'PUT',
      body: JSON.stringify({
        simulated_local: document.querySelector('#simulated-local').value,
        rate: Number(document.querySelector('#rate').value),
        clock_running: document.querySelector('#clock-running').checked,
        actors_running: document.querySelector('#actors-running').checked,
      }),
    });
    renderState(state);
    showMessage('Shared clock and simulator actors updated.');
  } catch (error) {
    showMessage(error.message, true);
  } finally {
    button.disabled = false;
  }
});

generateForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  const button = generateForm.querySelector('button');
  button.disabled = true;
  try {
    const result = await api('/api/generate', {
      method: 'POST',
      body: JSON.stringify({ count: Number(document.querySelector('#generate-count').value) }),
    });
    showMessage(`Created ${result.created} customer request${result.created === 1 ? '' : 's'}.`);
    await refreshState();
  } catch (error) {
    showMessage(error.message, true);
  } finally {
    button.disabled = false;
  }
});

refreshState().catch((error) => showMessage(error.message, true));
window.setInterval(() => refreshState().catch((error) => showMessage(error.message, true)), 2000);
