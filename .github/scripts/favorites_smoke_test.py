"""Check favorite ownership and mutation protection against the running app."""
import json
import re
import secrets
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener

BASE_URL = 'http://127.0.0.1:8000'


def request(browser, path, method='GET', fields=None, token=None, expected=200):
    headers = {'X-CSRF-Token': token} if token is not None else {}
    req = Request(BASE_URL + path, data=urlencode(fields).encode() if fields is not None else None, headers=headers, method=method)
    try:
        with browser.open(req, timeout=15) as response:
            code, body = response.status, response.read().decode()
    except HTTPError as error:
        code, body = error.code, error.read().decode()
    assert code == expected, f'{method} {path}: expected {expected}, got {code}'
    return body


def browser():
    return build_opener(HTTPCookieProcessor(CookieJar()))


def account():
    b = browser()
    page = request(b, '/register')
    csrf = re.search(r'name="csrf_token" value="([A-Za-z0-9_-]+)"', page).group(1)
    password = secrets.token_urlsafe(24)
    page = request(b, '/register', 'POST', {'email': f'favorites-{secrets.token_hex(8)}@gmail.com', 'password': password, 'password_confirm': password, 'csrf_token': csrf})
    token = re.search(r'name="favorites-csrf" content="([A-Za-z0-9_-]+)"', page).group(1)
    return b, token


def main():
    guest = browser()
    page = request(guest, '/catalog')
    vacancy_id = re.search(r'data-compare-id="(\d+)"', page).group(1)
    assert 'favorite-toggle' not in page
    assert 'favorite-toggle' not in request(guest, '/vacancies/' + vacancy_id)
    path = '/api/favorites/' + vacancy_id
    request(guest, '/api/favorites', expected=401)
    request(guest, path, 'POST', expected=401)
    request(guest, path, 'DELETE', expected=401)
    a, ta = account()
    assert 'data-favorite-id=' in request(a, '/catalog')
    assert 'data-favorite-id=' in request(a, '/vacancies/' + vacancy_id)
    b, tb = account()
    def ids(who):
        return json.loads(request(who, '/api/favorites'))['ids']
    assert ids(a) == ids(b) == []
    request(a, path, 'POST', expected=403)
    request(a, path, 'POST', token=tb, expected=403)
    request(a, '/api/favorites/0', 'POST', token=ta, expected=404)
    request(a, path, 'POST', token=ta)
    request(a, path, 'POST', token=ta)
    assert ids(a) == [vacancy_id] and ids(b) == []
    assert f'data-favorite-row="{vacancy_id}"' in request(a, '/favorites')
    assert f'data-favorite-row="{vacancy_id}"' not in request(b, '/favorites')
    request(b, path, 'DELETE', token=tb)
    assert ids(a) == [vacancy_id]
    request(b, path, 'POST', token=tb)
    request(a, path, 'DELETE', expected=403)
    request(a, path, 'DELETE', token=ta)
    assert ids(a) == [] and ids(b) == [vacancy_id]
    request(b, path, 'DELETE', token=tb)
    print('Favorites smoke test passed')


if __name__ == '__main__':
    main()
