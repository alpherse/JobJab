"""Exercise the HTML auth flow against the running CI application."""
import re
import secrets
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener

BASE_URL = "http://127.0.0.1:8000"


def main() -> None:
    jar = CookieJar()
    browser = build_opener(HTTPCookieProcessor(jar))
    email = f"ci-{secrets.token_hex(8)}@example.com"
    password = secrets.token_urlsafe(24)

    def request(path, fields=None, expected=200):
        data = urlencode(fields).encode() if fields is not None else None
        req = Request(BASE_URL + path, data=data)
        try:
            with browser.open(req, timeout=15) as response:
                code, url, body = response.status, response.url, response.read().decode()
        except HTTPError as error:
            code, url, body = error.code, error.url, error.read().decode()
        assert code == expected, f"{path}: expected {expected}, got {code}"
        return url, body

    def csrf(body):
        match = re.search(r'name="csrf_token" value="([A-Za-z0-9_-]+)"', body)
        assert match, "CSRF input is missing"
        return match.group(1)

    url, _ = request("/account")
    assert url.endswith("/login")
    request("/admin", expected=401)
    _, page = request("/register")
    fields = {"email": email, "password": password, "password_confirm": password, "role": "admin"}
    request("/register", fields, expected=403)
    fields["csrf_token"] = csrf(page)
    url, page = request("/register", fields)
    assert url.endswith("/account") and email in page and "Пользователь" in page
    request("/admin", expected=403)
    request("/catalog")
    request("/compare")
    request("/logout", {"csrf_token": "wrong"}, expected=403)
    _, page = request("/account")
    request("/logout", {"csrf_token": csrf(page)})
    request("/admin", expected=401)
    _, page = request("/login")
    request("/login", {"email": email, "password": "wrong", "csrf_token": csrf(page)}, expected=401)
    url, page = request("/login", {"email": email.upper(), "password": password, "csrf_token": csrf(page)})
    assert url.endswith("/account") and email in page
    request("/logout", {"csrf_token": csrf(page)})
    _, page = request("/register")
    fields["csrf_token"] = csrf(page)
    request("/register", fields, expected=409)
    print("Auth smoke test passed")


if __name__ == "__main__":
    main()
