"""Ensure admin endpoints are inaccessible without the administrator role."""
from favorites_smoke_test import account, browser, request


def main():
    guest = browser()
    user, token = account()
    for path in ('/admin', '/admin/vacancies', '/admin/imports'):
        request(guest, path, expected=401)
        request(user, path, expected=403)
    path = '/admin/vacancies/1/status'
    request(guest, path, 'POST', {'status': 'closed'}, expected=401)
    request(user, path, 'POST', {'status': 'closed', 'csrf_token': token}, expected=403)
    print('Admin access smoke test passed')


if __name__ == '__main__':
    main()
