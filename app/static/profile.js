(() => {
  'use strict';
  const form = document.querySelector('[data-profile-form]');
  const clear = form?.querySelector('[data-profile-clear]');
  if (!clear) return;

  // Only the editable controls. Keep the CSRF token and the saved profile intact.
  const fields = [...form.querySelectorAll('.field input, .field textarea, .field select')];
  const error = document.querySelector('[data-profile-error]');
  let previous = null;
  clear.hidden = false;

  clear.addEventListener('click', () => {
    if (previous) {
      fields.forEach((field, i) => { field.value = previous[i]; });
      previous = null;
      clear.textContent = 'Очистить поля';
      if (error) error.hidden = false;
      return;
    }
    if (!fields.some(field => field.value !== '' || field.validity.badInput)) return;
    previous = fields.map(field => field.value);
    fields.forEach(field => { field.value = ''; });
    if (error) error.hidden = true;
    clear.textContent = 'Вернуть значения';
  });

  // Do not let undo overwrite edits made after clearing.
  form.addEventListener('input', () => {
    previous = null;
    clear.textContent = 'Очистить поля';
  });
})();
