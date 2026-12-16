// Local demo only. A server must enforce authentication before deployment.
const $ = selector => document.querySelector(selector);
const dialog = $('#auth');
const form = $('#credentials');
const fields = form.elements;
const sessionKey = 'jobjab:active';
const key = email => 'jobjab:demo:' + email;
const read = email => JSON.parse(localStorage.getItem(key(email)));
let user, pending, toastTimer;
try {
  const email = sessionStorage.getItem(sessionKey);
  if (email) user = read(email);
} catch {
  notify('Данные браузера недоступны');
}

function notify(message) {
  $('#toast').textContent = message;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $('#toast').textContent = '', 3000);
}

function update(changes) {
  try {
    const current = read(user.email);
    if (!current) throw new Error();
    const next = {...current, ...changes};
    localStorage.setItem(key(next.email), JSON.stringify(next));
    user = next;
    render();
    return true;
  } catch {
    notify('Не удалось сохранить данные в браузере');
    return false;
  }
}

function render() {
  document.querySelectorAll('[data-auth]').forEach(button => button.hidden = !!user);
  $('.account-link').hidden = !user;
  $('.saved-link').classList.toggle('filled', !!user?.saved.length);
  document.querySelectorAll('[data-save]').forEach(button => {
    const saved = !!user?.saved.some(item => item.id === button.dataset.save);
    button.setAttribute('aria-pressed', saved);
    button.title = saved ? 'Убрать из избранного' : 'В избранное';
    button.setAttribute('aria-label', button.title);
  });
  if (!$('#member')) return;
  $('#guest').hidden = !!user;
  $('#member').hidden = !user;
  if (!user) return;
  $('#member-name').textContent = user.username;
  $('#member-email').textContent = user.email;
  const profile = location.hash === '#profile';
  $('#profile').hidden = !profile;
  $('#saved').hidden = profile;
  document.querySelectorAll('#member aside a').forEach(link => {
    link.classList.toggle('current', link.hash === (profile ? '#profile' : '#saved'));
  });
  for (const name of ['username', 'job', 'city']) {
    $('#edit').elements[name].value = user[name] || '';
  }
  $('#saved p').hidden = !!user.saved.length;
  const list = $('#saved ul');
  list.replaceChildren();
  for (const item of user.saved) {
    const row = document.createElement('li');
    const link = document.createElement('a');
    link.href = '/vacancies/' + encodeURIComponent(item.id);
    link.textContent = item.title;
    const company = document.createElement('small');
    company.textContent = item.company;
    link.append(company);
    const remove = document.createElement('button');
    remove.className = 'text-link';
    remove.textContent = 'Убрать';
    remove.onclick = () => update({saved: user.saved.filter(other => other.id !== item.id)});
    row.append(link, remove);
    list.append(row);
  }
}

function passwordVisibility(show) {
  fields.password.type = show ? 'text' : 'password';
  $('.reveal').setAttribute('aria-label', show ? 'Скрыть пароль' : 'Показать пароль');
}
$('.reveal').onclick = () => passwordVisibility(fields.password.type === 'password');

function openAuth(mode) {
  const register = mode === 'register';
  form.dataset.mode = mode;
  fields.username.parentElement.hidden = !register;
  fields.username.disabled = !register;
  fields.username.required = register;
  fields.password.autocomplete = register ? 'new-password' : 'current-password';
  fields.password.value = '';
  passwordVisibility(false);
  $('#auth-title').textContent = register ? 'Регистрация' : 'Вход в JobJab';
  $('#credentials [role=alert]').textContent = '';
  $('#credentials [type=submit]').textContent = register ? 'Создать аккаунт' : 'Войти';
  $('.switch').textContent = register ? 'Уже есть аккаунт? Войти' : 'Создать аккаунт';
  if (!dialog.open) dialog.showModal();
  (register ? fields.username : fields.email).focus();
}
document.querySelectorAll('[data-auth]').forEach(button => {
  button.onclick = () => openAuth(button.dataset.auth);
});
$('.switch').onclick = () => openAuth(form.dataset.mode === 'register' ? 'login' : 'register');
$('.dismiss').onclick = () => dialog.close();
dialog.onclose = () => {
  pending = null;
  form.reset();
};

async function verifier(password, salt) {
  const encode = value => new TextEncoder().encode(value);
  const material = await crypto.subtle.importKey('raw', encode(password), 'PBKDF2', false, ['deriveBits']);
  const bits = await crypto.subtle.deriveBits({
    name: 'PBKDF2', hash: 'SHA-256', salt: encode(salt), iterations: 600000
  }, material, 256);
  return btoa(String.fromCharCode(...new Uint8Array(bits)));
}

form.onsubmit = async event => {
  event.preventDefault();
  const error = $('#credentials [role=alert]');
  if (!crypto.subtle) {
    error.textContent = 'Для входа откройте сайт через HTTPS или localhost.';
    return;
  }
  const register = form.dataset.mode === 'register';
  const email = fields.email.value.trim().toLowerCase();
  const username = fields.username.value.trim();
  const submit = $('#credentials [type=submit]');
  submit.disabled = $('.switch').disabled = true;
  try {
    const existing = read(email);
    if (register && existing) {
      error.textContent = 'Эта почта уже зарегистрирована. Войдите в аккаунт.';
      return;
    }
    const salt = existing?.salt || crypto.randomUUID();
    const hash = await verifier(fields.password.value, salt);
    if (!dialog.open) return;
    if (!register && existing?.hash !== hash) {
      error.textContent = 'Неверная почта или пароль.';
      return;
    }
    const next = existing || {username, email, salt, hash, saved: []};
    if (register) localStorage.setItem(key(email), JSON.stringify(next));
    sessionStorage.setItem(sessionKey, email);
    user = next;
    render();
    if (pending && !user.saved.some(item => item.id === pending.id)) {
      if (update({saved: [pending, ...user.saved]})) notify('Вакансия добавлена в избранное');
    } else notify(register ? 'Аккаунт создан' : 'Вы вошли в JobJab');
    dialog.close();
  } catch {
    error.textContent = 'Не удалось открыть аккаунт. Проверьте доступ к хранилищу браузера.';
  } finally {
    submit.disabled = $('.switch').disabled = false;
  }
};

document.querySelectorAll('[data-save]').forEach(button => {
  button.onclick = () => {
    const {save: id, title, company} = button.dataset;
    const item = {id, title, company};
    if (!user) {
      pending = item;
      openAuth('login');
      return;
    }
    const rest = user.saved.filter(entry => entry.id !== id);
    const added = rest.length === user.saved.length;
    if (update({saved: added ? [item, ...rest] : rest})) {
      notify(added ? 'Вакансия добавлена в избранное' : 'Вакансия убрана из избранного');
    }
  };
});
if ($('#member')) {
  $('#edit').onsubmit = event => {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(event.target));
    if (update(data)) notify('Профиль сохранён');
  };
  $('#logout').onclick = () => {
    sessionStorage.removeItem(sessionKey);
    user = null;
    $('#edit').reset();
    $('#saved ul').replaceChildren();
    $('#member-name').textContent = $('#member-email').textContent = '';
    render();
  };
  window.addEventListener('hashchange', render);
}
render();
