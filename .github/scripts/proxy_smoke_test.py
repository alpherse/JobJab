"""Run inside the API container so the direct connection comes from loopback."""
import json
import re
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener

BASE = "http://127.0.0.1:8000"
PUBLIC = "https://jobs.example.com"
FORWARDED = {
    "X-Forwarded-Proto": "https",
    "X-Forwarded-Host": "jobs.example.com",
    "X-Forwarded-For": "192.0.2.10",
}


def main():
    browser = build_opener(HTTPCookieProcessor(CookieJar()))

    def request(path, headers=FORWARDED, data=None, expected=200):
        req = Request(BASE + path, headers=headers, data=data)
        try:
            with browser.open(req, timeout=10) as response:
                code, body = response.status, response.read().decode()
        except HTTPError as error:
            code, body = error.code, error.read().decode()
        assert code == expected, (path, code)
        return body

    assert f'action="{BASE}/login"' in request("/login", headers={})
    pages = {path: request(path) for path in ("/catalog", "/login", "/register", "/compare")}
    for path, page in pages.items():
        assert f'href="{PUBLIC}/static/jobjab.css"' in page
        assert f'src="{PUBLIC}/static/compare.js' in page
        if path != "/compare":
            assert f'action="{PUBLIC}{path}"' in page

    assert f'data-api="{PUBLIC}/api/compare"' in pages["/compare"]
    assert f'data-compare-pdf="{PUBLIC}/api/compare/pdf"' in pages["/compare"]
    vacancy_id = re.search(r'data-compare-id="(\d+)"', pages["/catalog"]).group(1)
    item = json.loads(request(f"/api/compare?ids={vacancy_id}"))["vacancies"][0]
    assert item["detail_url"] == f"{PUBLIC}/vacancies/{vacancy_id}"

    # Invalid email reaches validation only after the CSRF check passes.
    token = re.search(r'name="csrf_token" value="([^"]+)"', pages["/register"]).group(1)
    data = urlencode({"csrf_token": token, "email": "invalid"}).encode()
    request("/register", {**FORWARDED, "Origin": PUBLIC}, data, expected=422)
    request("/register", {**FORWARDED, "Origin": BASE}, data, expected=403)
    request("/login", {**FORWARDED, "X-Forwarded-Host": "a.example,b.example"}, expected=400)
    print("Proxy smoke test passed")


if __name__ == "__main__":
    main()
