import json
import re
from html import unescape
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen

from auth_smoke_test import main as auth_smoke_test
from favorites_smoke_test import account, browser, request, main as favorites_smoke_test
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

    # These three demo vacancies have distinct publication dates.
    for sort, titles in [
        ("newest", ["Go-разработчик", "Frontend-разработчик", "Python-разработчик"]),
        ("oldest", ["Python-разработчик", "Frontend-разработчик", "Go-разработчик"]),
        ("title", ["Frontend-разработчик", "Go-разработчик", "Python-разработчик"]),
    ]:
        results = get(f"/catalog?sort={sort}&published_from=2026-12-01")
        positions = [results.index(title) for title in titles]
        assert positions == sorted(positions), f"Incorrect order for {sort}"

    filters = dict(region="Красноярск", schedule="5/2", hours_per_day=8,
                   experience_level="middle", work_format="remote", salary_min=180000,
                   salary_max=190000, employment_type="Полная занятость",
                   specialization="Backend", education="Высшее", exclude="Kafka, продажи")
    filtered = get("/catalog?" + urlencode(filters))
    assert "Python-разработчик" in filtered and "Go-разработчик" not in filtered
    for key, value in [("schedule", "Сменный график"), ("hours_per_day", 4),
                       ("salary_min", 210001), ("education", "Не требуется"),
                       ("specialization", "Frontend"), ("employment_type", "Частичная занятость"),
                       ("exclude", "Kafka, postgresql")]:
        query = urlencode({**filters, key: value, "salary_max": 300000})
        assert "Вакансии не найдены" in get("/catalog?" + query), key

    ids = re.findall(r'data-compare-id="(\d+)"', get("/catalog"))[:4]
    assert len(ids) == 4
    guest = browser()
    assert "Войдите, чтобы сравнить" in get("/compare")
    for path in ("/api/compare", "/api/compare/pdf?ids=1&ids=2", "/api/favorites"):
        request(guest, path, expected=401)
    user, _ = account()
    for path in ("/docs", "/redoc", "/openapi.json"):
        request(guest, path, expected=401)
        request(user, path, expected=403)
    assert "Скачать PDF" in request(user, "/compare")
    assert "vacancies" in json.loads(request(user, "/api/compare"))
    for selection in (ids[:2], ids):
        params = urlencode({"ids": selection, "differences": len(selection) == 2}, doseq=True)
        with user.open(f"{BASE_URL}/api/compare/pdf?{params}", timeout=15) as result:
            assert result.headers.get_content_type() == "application/pdf"
            assert result.headers.get_content_disposition() == "attachment"
            assert result.read().startswith(b"%PDF-")
    auth_smoke_test()
    favorites_smoke_test()
    personalization_smoke_test()
    admin_smoke_test()


if __name__ == "__main__":
    main()
