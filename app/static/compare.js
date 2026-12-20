(() => {
  'use strict';

  const KEY = 'jobjab.compare.v1';
  const LIMIT = 4;
  const MAX_ID = '9223372036854775807';
  const isValidId = (id) => typeof id === 'string' && /^[1-9]\d{0,18}$/.test(id)
    && (id.length < MAX_ID.length || id <= MAX_ID);
  const normalize = (value) => Array.isArray(value)
    ? [...new Set(value.filter(isValidId))].slice(0, LIMIT) : [];
  let storage = null;
  for (const kind of ['localStorage', 'sessionStorage']) {
    try {
      const candidate = window[kind];
      const probe = `${KEY}.probe`;
      candidate.setItem(probe, '1');
      candidate.removeItem(probe);
      storage = candidate;
      break;
    } catch { /* browser storage may be disabled */ }
  }
  let memory = [];
  function read() {
    if (!storage) return memory;
    try {
      return normalize(JSON.parse(storage.getItem(KEY) || '[]'));
    } catch {
      return [];
    }
  }
  function write(ids) {
    memory = normalize(ids);
    if (!storage) return false;
    try {
      storage.setItem(KEY, JSON.stringify(memory));
      return true;
    } catch {
      storage = null;
      return false;
    }
  }

  const toast = document.querySelector('[data-compare-toast]');
  let toastTimer;
  function announce(message) {
    if (!toast) return;
    clearTimeout(toastTimer);
    toast.textContent = message;
    toastTimer = setTimeout(() => { toast.textContent = ''; }, 3500);
  }
  function updateControls(ids) {
    document.querySelectorAll('[data-compare-count]').forEach((el) => {
      el.textContent = String(ids.length);
      el.hidden = ids.length === 0;
    });
    document.querySelectorAll('[data-compare-id]').forEach((button) => {
      const selected = ids.includes(button.dataset.compareId);
      button.hidden = false;
      button.setAttribute('aria-pressed', String(selected));
      button.querySelector('span').textContent = selected ? 'В сравнении' : 'Сравнить';
    });
  }
  function change(ids, message) {
    const persisted = write(ids);
    updateControls(read());
    announce(persisted ? message : 'Хранилище браузера недоступно — выбор не сохранится при переходе');
    if (page) load();
  }

  document.addEventListener('click', (event) => {
    const button = event.target.closest('[data-compare-id]');
    if (!button) return;
    const id = button.dataset.compareId;
    if (!isValidId(id)) return;
    const ids = read();
    if (ids.includes(id)) {
      change(ids.filter((item) => item !== id), 'Вакансия удалена из сравнения');
    } else if (ids.length >= LIMIT) {
      announce(`Можно сравнить не более ${LIMIT} вакансий — удалите одну из выбранных`);
    } else {
      change([...ids, id], 'Вакансия добавлена к сравнению');
    }
  });

  const page = document.querySelector('[data-compare-page]');
  const toolbar = page?.querySelector('[data-compare-toolbar]');
  const total = page?.querySelector('[data-compare-total]');
  const message = page?.querySelector('[data-compare-message]');
  const notice = page?.querySelector('[data-compare-notice]');
  const wrap = page?.querySelector('[data-compare-table-wrap]');
  const table = page?.querySelector('[data-compare-table]');
  const onlyDifferences = page?.querySelector('[data-compare-differences]');
  const differenceControl = page?.querySelector('[data-compare-differences-control]');
  const pdf = page?.querySelector('[data-compare-pdf]');
  let pdfIds = [];
  let currentRequest;

  async function downloadPdf() {
    const selection = pdfIds;
    if (selection.length < 2 || pdf.disabled) return;
    const url = new URL(pdf.dataset.comparePdf, location.href);
    selection.forEach(id => url.searchParams.append('ids', id));
    if (onlyDifferences.checked) url.searchParams.set('differences', 'true');
    pdf.disabled = true;
    try {
      const response = await fetch(url, { cache: 'no-store' });
      if (!response.ok || !response.headers.get('content-type')?.startsWith('application/pdf')) {
        throw new Error('PDF unavailable');
      }
      const blob = await response.blob();
      if (selection !== pdfIds) return;
      const anchor = document.createElement('a');
      anchor.href = URL.createObjectURL(blob);
      anchor.download = 'JobJab-comparison.pdf';
      document.body.append(anchor);
      anchor.click();
      anchor.remove();
      setTimeout(() => URL.revokeObjectURL(anchor.href), 60000);
    } catch {
      if (selection === pdfIds) {
        notice.textContent = 'Не удалось скачать PDF — обновите сравнение и попробуйте ещё раз';
        notice.hidden = false;
      }
    } finally {
      pdf.disabled = false;
    }
  }

  const fields = [
    ['Работодатель', 'company'],
    ['Зарплата', 'salary'],
    ['Регион', 'region'],
    ['Формат работы', 'work_format'],
    ['Уровень опыта', 'experience_level'],
    ['Источник', 'source'],
    ['Дата публикации', 'published_at'],
    ['Статус', 'status'],
  ];
  function element(tag, value, className) {
    const el = document.createElement(tag);
    if (value !== undefined) el.textContent = value;
    if (className) el.className = className;
    return el;
  }
  function link(label, url, className) {
    const a = element('a', label, className);
    // Never interpret source-provided text as HTML or allow non-HTTP URLs.
    try {
      const target = new URL(url, location.href);
      if (target.protocol === 'https:' || target.protocol === 'http:') a.href = target.href;
    } catch { /* malformed URL */ }
    return a;
  }
  function applyDifferences() {
    const enabled = onlyDifferences.checked && !differenceControl.hidden;
    table.querySelectorAll('[data-compare-equal]').forEach((row) => {
      row.hidden = enabled && row.dataset.compareEqual === 'true';
    });
  }
  function render(vacancies) {
    table.replaceChildren();
    const thead = element('thead');
    const header = element('tr');
    const parameter = element('th', 'Характеристика');
    parameter.scope = 'col';
    header.append(parameter);
    for (const vacancy of vacancies) {
      const th = element('th');
      th.scope = 'col';
      th.append(link(vacancy.title, vacancy.detail_url));
      const remove = element('button', 'Удалить из сравнения', 'compare-remove');
      remove.type = 'button';
      remove.setAttribute('aria-label', `Удалить из сравнения: ${vacancy.title}`);
      remove.addEventListener('click', () => {
        change(read().filter((id) => id !== vacancy.id), 'Вакансия удалена из сравнения');
      });
      th.append(remove);
      header.append(th);
    }
    thead.append(header);
    table.append(thead);
    const tbody = element('tbody');
    for (const [label, key] of fields) {
      const row = element('tr');
      const th = element('th', label);
      th.scope = 'row';
      row.append(th);
      const values = vacancies.map((vacancy) => {
        const value = vacancy[key] ?? 'Не указано';
        if (key === 'work_format' && value === 'office') return 'В офисе';
        if (key === 'salary') return value.replace(' RUB', ' ₽').replace('–', ' – ');
        return value;
      });
      const equal = new Set(values).size <= 1;
      row.dataset.compareEqual = String(equal);
      if (!equal) row.classList.add('compare-different');
      values.forEach((value) => row.append(element('td', value)));
      tbody.append(row);
    }
    const links = element('tr');
    const title = element('th', 'Объявление');
    title.scope = 'row';
    links.append(title);
    for (const vacancy of vacancies) {
      const td = element('td');
      if (vacancy.original_url) td.append(link('На сайте источника ↗', vacancy.original_url, 'text-link'));
      else td.textContent = 'Недоступно';
      links.append(td);
    }
    tbody.append(links);
    table.append(tbody);
    pdfIds = vacancies.map(item => item.id);
    pdf.hidden = vacancies.length < 2;
    differenceControl.hidden = vacancies.length < 2;
    applyDifferences();
    wrap.hidden = false;
  }
  function setMessage(value) {
    message.textContent = value;
    message.hidden = !value;
  }
  async function load() {
    pdfIds = [];
    pdf.hidden = true;
    currentRequest?.abort();
    const controller = new AbortController();
    currentRequest = controller;
    const ids = read();
    updateControls(ids);
    total.textContent = String(ids.length);
    toolbar.hidden = false;
    page.querySelector('[data-compare-clear]').disabled = ids.length === 0;
    differenceControl.hidden = true;
    notice.hidden = true;
    wrap.hidden = true;
    if (!ids.length) {
      setMessage('Добавьте в каталоге хотя бы две вакансии для сравнения');
      return;
    }
    setMessage('Загрузка сравнения…');
    try {
      const url = new URL(page.dataset.api, location.href);
      ids.forEach((id) => url.searchParams.append('ids', id));
      const response = await fetch(url, { signal: controller.signal, cache: 'no-store' });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      if (controller.signal.aborted) return;
      const missing = new Set(data.missing_ids);
      if (missing.size) {
        const remaining = ids.filter((id) => !missing.has(id));
        write(remaining);
        updateControls(remaining);
        total.textContent = String(remaining.length);
        page.querySelector('[data-compare-clear]').disabled = remaining.length === 0;
        notice.textContent = `Недоступные или закрытые вакансии удалены из сравнения: ${missing.size}`;
        notice.hidden = false;
      }
      if (data.vacancies.length === 0) {
        setMessage('Нет доступных вакансий для сравнения — выберите новые в каталоге');
        return;
      }
      setMessage(data.vacancies.length === 1 ? 'Добавьте ещё одну вакансию, чтобы увидеть различия' : '');
      render(data.vacancies);
    } catch (error) {
      if (controller.signal.aborted) return;
      setMessage('Не удалось загрузить вакансии — выбор сохранён, попробуйте обновить страницу');
    }
  }

  updateControls(read());
  if (page) {
    page.querySelector('[data-compare-clear]').addEventListener('click', () => change([], 'Сравнение очищено'));
    pdf.addEventListener('click', downloadPdf);
    onlyDifferences.addEventListener('change', applyDifferences);
    load();
  }
  window.addEventListener('storage', (event) => {
    if (event.storageArea === storage && (event.key === KEY || event.key === null)) {
      updateControls(read());
      if (page) load();
    }
  });
  window.addEventListener('pageshow', (event) => {
    if (event.persisted) {
      updateControls(read());
      if (page) load();
    }
  });
})();
