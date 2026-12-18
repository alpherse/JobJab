(() => {
  const form = document.getElementById('vacancy-search');
  document.querySelectorAll('#vacancy-search select, select[form=vacancy-search]').forEach(select => {
    select.addEventListener('change', () => form.requestSubmit());
  });

  const date = form.elements.published_from;
  form.querySelector('[data-clear-date]').addEventListener('click', () => {
    date.value = '';
    form.requestSubmit();
  });

  const drawer = document.getElementById('catalog-filters');
  const openButton = form.querySelector('.all-filters');
  const drawerForm = drawer.querySelector('form');
  const fields = drawerForm.querySelectorAll('input, select');
  const minimum = drawerForm.elements.salary_min;
  const maximum = drawerForm.elements.salary_max;

  openButton.hidden = typeof drawer.showModal !== 'function';
  openButton.addEventListener('click', () => {
    drawerForm.reset();
    maximum.setCustomValidity('');
    drawer.querySelector('.drawer-fields').scrollTop = 0;
    drawer.showModal();
  });
  drawer.querySelector('.drawer-close').addEventListener('click', () => drawer.close());
  drawer.addEventListener('click', event => {
    if (event.target === drawer) drawer.close();
  });
  drawer.querySelector('[data-clear-filters]').addEventListener('click', () => {
    for (const field of fields) field.value = '';
    maximum.setCustomValidity('');
  });
  drawerForm.addEventListener('input', () => maximum.setCustomValidity(''));
  drawerForm.addEventListener('submit', event => {
    event.preventDefault();
    if (minimum.valueAsNumber > maximum.valueAsNumber) {
      maximum.setCustomValidity('Укажите сумму не меньше нижней границы');
      maximum.reportValidity();
      return;
    }
    // Preserve the live query, publication date and toolbar sort, but drop pagination.
    const params = new URLSearchParams(new FormData(form));
    for (const field of fields) {
      if (field.value.trim()) params.set(field.name, field.value.trim());
      else params.delete(field.name);
    }
    drawer.close();
    location.assign(form.action + '?' + params);
  });

  const picker = document.querySelector('.view-switch');
  if (!picker) return;
  const list = document.querySelector('.vacancy-list');
  const key = 'jobjab.catalog.view';
  function setView(view) {
    list.classList.toggle('is-grid', view === 'grid');
    for (const button of picker.children) {
      button.setAttribute('aria-pressed', String(button.dataset.view === view));
    }
  }
  try {
    if (localStorage.getItem(key) === 'grid') setView('grid');
  } catch { /* The switch also works without storage. */ }
  picker.hidden = false;
  picker.addEventListener('click', event => {
    const button = event.target.closest('button');
    if (!button) return;
    setView(button.dataset.view);
    try { localStorage.setItem(key, button.dataset.view); } catch { /* Private browsing. */ }
  });
})();
