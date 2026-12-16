import json
import re
from html import unescape
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen

from auth_smoke_test import main as auth_smoke_test
from favorites_smoke_test import main as favorites_smoke_test
from personalization_smoke_test import main as personalization_smoke_test

from admin_smoke_test import main as admin_smoke_test

BASE_URL = "http://127.0.0.1:8000"


def get(path: str) -> str:
    with urlopen(f"{BASE_URL}{path}", timeout=10) as response:
        assert response.status == 200, f"Unexpected status {response.status} for {path}"
        return response.read().decode("utf-8")


def main() -> None:
    health = json.loads(get("/health"))
    assert health == {"status": "ok", "database": "ok"}, health

    query = urlencode({"q": "Python", "work_format": "remote"})
    catalog = get(f"/catalog?{query}")
    vacancy_links = [
        href
        for href in re.findall(r'href="([^"]+)"', catalog)
        if re.fullmatch(r"/vacancies/\d+", urlsplit(href).path)
    ]
    assert len(vacancy_links) == 1, f"Expected one result after reimport, got {vacancy_links}"

    detail_url = urlsplit(unescape(vacancy_links[0]))
    detail = get(f"{detail_url.path}?{detail_url.query}")
    assert "Python-разработчик" in detail, "Vacancy title is missing"
    assert 'href="https://board-a.example/vacancies/100"' in detail, "Original link is missing"

    auth_smoke_test()
    favorites_smoke_test()
    personalization_smoke_test()
    admin_smoke_test()


if __name__ == "__main__":
    main()
