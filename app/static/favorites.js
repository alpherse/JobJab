(() => {
  const meta = document.querySelector('meta[name="favorites-csrf"]');
  if (!meta) return;
  const buttons = [...document.querySelectorAll('[data-favorite-id]')];
  if (!buttons.length) return;
  const status = document.querySelector('[data-favorites-status]');
  const saved = new Set();
  let statusTimer;
  function announce(message) {
    clearTimeout(statusTimer);
    status.textContent = message;
    statusTimer = setTimeout(() => { status.textContent = ''; }, 3500);
  }
  function render(button) {
    const active = saved.has(button.dataset.favoriteId);
    button.setAttribute('aria-pressed', String(active));
    const label = active ? 'Удалить из избранного' : 'Добавить в избранное';
    button.setAttribute('aria-label', label);
    button.title = label;
  }
  async function api(path, method = 'GET') {
    const response = await fetch(path, {method, credentials: 'same-origin', cache: 'no-store', headers: {'X-CSRF-Token': meta.content}});
    if (response.status === 401) { location.assign('/login'); throw new Error('Войдите в аккаунт'); }
    if (!response.ok) throw new Error('Не удалось обновить избранное. Попробуйте ещё раз.');
    return response.json();
  }
  async function init() {
    try {
      const data = await api('/api/favorites');
      data.ids.forEach(id => saved.add(String(id)));
      buttons.forEach(button => { render(button); button.disabled = false; });
    } catch (error) { announce(error.message); }
  }
  buttons.forEach(button => button.addEventListener('click', async () => {
    const id = button.dataset.favoriteId;
    const related = buttons.filter(b => b.dataset.favoriteId === id);
    related.forEach(b => b.disabled = true);
    try {
      const data = await api(`/api/favorites/${encodeURIComponent(id)}`, saved.has(id) ? 'DELETE' : 'POST');
      if (data.saved) saved.add(id); else saved.delete(id);
      related.forEach(render);
      if (!data.saved && document.querySelector('[data-favorites-page]')) {
        button.closest('[data-favorite-row]')?.remove();
        if (!document.querySelector('[data-favorite-row]')) document.querySelector('[data-favorites-empty]').hidden = false;
      }
      announce(data.saved ? 'Добавлено в избранное' : 'Удалено из избранного');
    } catch (error) { announce(error.message); }
    finally { related.forEach(b => b.disabled = false); }
  }));
  init();
})();
