let toastTimer;

const toast = document.querySelector('#toast');

export async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...options.headers },
  });
  if (response.status === 204) {
    if (!response.ok) throw new Error('The request could not be completed.');
    return null;
  }
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = Array.isArray(result.detail)
      ? result.detail.map((item) => item.msg || JSON.stringify(item)).join('; ')
      : result.detail;
    throw new Error(detail || 'The request could not be completed.');
  }
  return result;
}

export function showApiError(error) {
  console.error('API request failed.', error);
  const alert = document.querySelector('#api-error');
  alert.textContent = error.message || 'The server could not be reached.';
  alert.hidden = false;
  showToast(alert.textContent);
}

export function clearApiError() {
  const alert = document.querySelector('#api-error');
  alert.textContent = '';
  alert.hidden = true;
}

export function showToast(message) {
  toast.textContent = message;
  toast.classList.add('visible');
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => toast.classList.remove('visible'), 3200);
}

export function escapeHTML(value) {
  return String(value ?? '').replace(/[&<>"']/g, (character) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[character]);
}

export function dateOffset(days, todayDate) {
  const date = new Date(`${todayDate}T12:00:00`);
  date.setDate(date.getDate() + days);
  return dateKey(date);
}

export function dateKey(date) {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
}

export function formatDate(value, options = { weekday: 'short', month: 'short', day: 'numeric' }) {
  if (!value) return 'Date to be confirmed';
  return new Intl.DateTimeFormat('en', options).format(new Date(`${value}T12:00:00`));
}
