'use strict';

function showRecoveryCode(form, code) {
  form.closest('[data-auth-screen]').hidden = true;
  document.getElementById('auth-recovery-value').textContent = code;
  const reset = form.dataset.authAction === 'reset';
  document.getElementById('auth-recovery-description').textContent = reset
    ? 'Your password was reset. Save this new code in a private place.'
    : 'Store this code somewhere private. You can use it to reset your password.';
  const next = document.getElementById('auth-continue');
  if (reset) {
    next.href = '/login';
    next.textContent = 'Continue to sign in';
  }
  document.getElementById('auth-recovery-result').hidden = false;
  document.getElementById('auth-recovery-title').focus();
}

document.querySelectorAll('[data-password-toggle]').forEach(toggle => {
  const field = document.getElementById(toggle.dataset.passwordToggle);
  toggle.addEventListener('click', () => {
    const visible = field.type === 'password';
    field.type = visible ? 'text' : 'password';
    toggle.textContent = visible ? 'Hide' : 'Show';
    toggle.setAttribute('aria-label', visible ? 'Hide password' : 'Show password');
  });
});

document.getElementById('auth-copy-code').addEventListener('click', async () => {
  const code = document.getElementById('auth-recovery-value');
  const status = document.getElementById('auth-copy-status');
  try {
    await navigator.clipboard.writeText(code.textContent);
    status.textContent = 'Recovery code copied.';
  } catch {
    const selection = getSelection();
    selection.selectAllChildren(code);
    status.textContent = 'Copy the selected recovery code.';
  }
});

document.querySelectorAll('[data-auth-action]').forEach(form => {
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const button = form.querySelector('button[type="submit"]');
    const label = button.firstChild;
    const idleLabel = label.nodeValue;
    const error = form.querySelector('[role="alert"]');
    const values = Object.fromEntries(new FormData(form));
    values.username = values.username.trim();
    for (const field of ['invite', 'recovery_code']) {
      if (field in values) values[field] = values[field].trim();
    }
    button.disabled = true;
    label.nodeValue = 'Please wait… ';
    error.hidden = true;
    try {
      const response = await fetch(form.getAttribute('action'), {
        method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(values),
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw Error(typeof result.detail === 'string' ? result.detail : 'The service did not respond. Try again.');
      form.reset();
      if (result.recovery_code) showRecoveryCode(form, result.recovery_code);
      else location.replace('/');
    } catch (failure) {
      error.textContent = failure.message === 'Failed to fetch'
        ? 'Could not reach PolicyPilot. Check your connection and try again.' : failure.message;
      error.hidden = false;
    } finally {
      button.disabled = false;
      label.nodeValue = idleLabel;
    }
  });
});
