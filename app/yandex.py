"""Public Yandex Jobs catalog and vacancy pages."""
import json
import re
import sys
import time
from datetime import datetime, timezone
from html import unescape
from urllib.error import HTTPError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

from app.import_schema import VacancyInput

ROOT = "https://yandex.ru"
LIST = ROOT + "/jobs/vacancies"
SOURCE = {"code": "yandex", "name": "Яндекс", "website_url": LIST}
FORMATS = {"remote": "remote", "office": "onsite", "mixed": "hybrid"}


def progress(message):
    print(f"Яндекс: {message}", file=sys.stderr, flush=True)


def check_url(url):
    parts = urlsplit(url)
    if parts.scheme == "https" and ".." not in parts.path and "%" not in parts.path:
        if parts.netloc == "yandex.ru" and (
            parts.path in ("/jobs/vacancies", "/jobs/api/jobs/publications")
            or parts.path.startswith("/jobs/vacancies/")
        ):
            return
        if parts.netloc == "komanda.yandex.ru" and parts.path.count("/") >= 2:
            return
        if parts.netloc == "ai-trainers.ya.ru" and parts.path.startswith("/vacancies/"):
            return
    raise ValueError(f"Недопустимый адрес {url}")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Client:
    def __init__(self):
        self.opener = build_opener(NoRedirect())
        self.next_request = 0

    def __call__(self, url):
        for attempt in range(3):
            check_url(url)
            time.sleep(max(0, self.next_request - time.monotonic()))
            self.next_request = time.monotonic() + 3
            try:
                with self.opener.open(url, timeout=30) as response:
                    return response.read().decode("utf-8"), url
            except HTTPError as exc:
                if exc.code in (301, 302, 303, 307, 308) and exc.headers.get("Location"):
                    url = urljoin(url, exc.headers["Location"])
                    continue
                if exc.code in (429, 503) and attempt < 2:
                    delay = exc.headers.get("Retry-After", "30")
                    if delay.isdigit() and int(delay) <= 300:
                        seconds = max(3, int(delay))
                        progress(f"HTTP {exc.code}, повтор через {seconds} с")
                        self.next_request = time.monotonic() + seconds
                        continue
                raise
        raise ValueError("Слишком много перенаправлений")


def catalog(fetch):
    html, _ = fetch(LIST)
    chunks = re.findall(r'self.__next_f.push\((\[1,.*?\])\)</script>', html, re.S)
    data = ''.join(json.loads(c)[1] for c in chunks)
    start = data.index('{"count":', data.index('"pages":[{"count":'))
    page = json.JSONDecoder().raw_decode(data[start:])[0]
    expected = page['count']
    rows, seen = {}, set()
    while True:
        for item in page['results']:
            if item['id'] in rows:
                raise ValueError('Повтор публикации в каталоге')
            rows[item['id']] = item
        if page['count'] != expected or not page['results']:
            raise ValueError('Изменился каталог Яндекса')
        progress(f"каталог — {len(rows)}/{expected} публикаций")
        link = page.get('next')
        if not link:
            break
        if link in seen or not link.startswith('/jobs/api/jobs/publications?'):
            raise ValueError(link)
        seen.add(link)
        page = json.loads(fetch(urljoin(ROOT, link))[0])
    if not expected or len(rows) != expected:
        raise RuntimeError(f'Неполный каталог {len(rows)}/{expected}')
    return list(rows.values())


def plain(source):
    source = re.sub(r'<!--.*?-->|<(script|style|svg|noscript|head)\b.*?</\1>', '', source, flags=re.S | re.I)
    source = re.sub(r'</?(?:p|br|div|li|h[1-6]|section|ul)\b[^>]*>', '\n', source, flags=re.I)
    lines = unescape(re.sub('<[^>]*>', '', source)).splitlines()
    return '\n'.join(' '.join(line.split()) for line in lines if line.strip())


def parse(item, source, url, fetch):
    job = {}
    tags = None
    if urlsplit(url).hostname == 'yandex.ru':
        header = source.partition('</h1>')[2].partition('__vacancyBody')[0]
        tag_list = re.search(r'<ul[^>]*TagsList[^>]*>(.*?)</ul>', header, re.S)
        if tag_list:
            tags = plain(tag_list[1])
        for raw in re.findall(r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>', source, re.S):
            obj = json.loads(raw)
            if isinstance(obj, dict) and obj.get('@type') == 'JobPosting':
                job = obj
                break
        if job and str(job.get('identifier', {}).get('value')) != str(item['id']):
            raise ValueError('Не найден JobPosting с нужным ID')
        body = re.search(r'__vacancyBody">(.+?)<div class="Vacancy-module__[^"]*__mobileUsefulLinks', source, re.S)
        if not job:
            heading = re.search('<h1[^>]*>(.*?)</h1>', source, re.S)
            if not body or not heading or plain(heading[1]) != ' '.join(item['title'].split()):
                raise ValueError('Не совпал заголовок вакансии')
        if 'откликнуться' not in source.casefold():
            raise ValueError('Не найден отклик на вакансию')
        description = plain(body[1]) if body else '\n'.join(plain(job[k]) for k in
            ('description', 'responsibilities', 'qualifications', 'jobBenefits') if job.get(k))
    else:
        description = plain(source)
        if 'komanda.yandex.ru' == urlsplit(url).hostname:
            if 'На эту позицию мы уже нашли человека' in description:
                description = description.split('Главная')[-1].split('Но, как здорово')[0].strip('/ \n')
                return url, description, None, None
            if 'Отклик' not in description:
                raise ValueError('Не найден отклик на вакансию')
            description = re.split(r'4 шага и вы в Команде|Частые вопросы|Другие вакансии', description, flags=re.I)[0]
            description = re.split(r'Главная\s*/\s*Работа\s*/', description)[-1]
        elif 'ai-trainers.ya.ru' == urlsplit(url).hostname:
            if 'Заполните анкету' not in description:
                raise ValueError('Не найдена анкета')
            description = description.split('Блог')[-1].split('Голоса профессии')[0]
        else:
            raise ValueError(url)
    if 'Полное описание вакансии размещено' in description and urlsplit(url).hostname == 'yandex.ru':
        if fetch is None:
            raise ValueError('Повторное перенаправление')
        link = re.search(r'href="(https://komanda\.yandex\.ru/[^"]+)"', job.get('description', ''))
        if not link:
            raise ValueError('Нет ссылки на полное описание')
        url, description, _, _ = parse(item, *fetch(unescape(link[1])), None)
    description = description.strip()
    if len(description) < 100 or 'Я не робот' in description:
        raise ValueError('Не найден текст вакансии')
    return url, description, tags, job.get('datePosted')


def vacancy(item, url, description, tags, posted, *, snapshot=False):
    check_url(url)
    data = item["vacancy"]
    modes = data.get("work_modes", [])
    slugs = {mode["slug"] for mode in modes}
    cities = ", ".join(city["name"] for city in data.get("cities", []))
    skills = ", ".join(skill["name"] for skill in data.get("skills", []))
    service = (item.get("public_service") or {}).get("name")
    extra = [service, tags]
    if not tags:
        extra.append(", ".join(mode["name"] for mode in modes))
        if skills:
            extra.append("Навыки — " + skills)
    published = datetime.fromisoformat(posted) if posted else None
    if published and published.tzinfo is None:
        published = published.replace(tzinfo=timezone.utc)
    fields = {}
    if "На эту позицию мы уже нашли человека" in description or "(в архиве)" in description:
        fields["status"] = "closed"
    elif not snapshot and item.get("status") == "published":
        fields["status"] = "active"
    record = VacancyInput(
        external_id=str(item["id"]), title=item["title"], original_url=url,
        employer={"name": "Яндекс", "external_id": "yandex", "confirmed_website": ROOT},
        description="\n\n".join(filter(None, [*extra, description])),
        region=cities or None, published_at=published,
        work_format=next((FORMATS[key] for key in FORMATS if key in slugs), None),
        **fields,
    )
    return record.model_dump(mode="json", exclude_unset=True)
