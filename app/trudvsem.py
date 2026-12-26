import json
from datetime import date, datetime, time, timezone
from decimal import Decimal
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import urlopen

from app.import_schema import ImportFile


API_URL = "http://opendata.trudvsem.ru/api/v1/vacancies"

SOURCE = {
    "code": "trudvsem",
    "name": "Работа России",
    "website_url": "https://trudvsem.ru",
}


def parse_response(payload: object) -> ImportFile:
    if not isinstance(payload, dict) or payload.get("status") not in (200, "200"):
        raise ValueError("Работа России: ожидался успешный JSON-ответ API")

    results = payload.get("results")
    if not isinstance(results, dict) or not isinstance(results.get("vacancies"), list):
        raise ValueError("Работа России: в ответе API нет списка results.vacancies")

    return ImportFile.model_validate({
        "sources": [{
            "source": SOURCE,
            "vacancies": [_vacancy(record) for record in results["vacancies"]],
        }],
    })


def _vacancy(record: object) -> dict:
    raw = record.get("vacancy") if isinstance(record, dict) else None
    if not isinstance(raw, dict):
        return {}

    vacancy = {
        "external_id": raw.get("id"),
        "title": raw.get("job-name"),
        "original_url": raw.get("vac_url"),
    }

    if raw.get("status") == "closed":
        vacancy["status"] = "closed"
    if raw.get("valid_until"):
        vacancy["valid_until"] = raw["valid_until"]
    company = raw.get("company")
    if isinstance(company, dict):
        vacancy["employer"] = {
            "external_id": company.get("companycode") or None,
            "name": company.get("name") or None,
        }

    region = raw.get("region")
    if isinstance(region, dict) and region.get("name"):
        vacancy["region"] = region["name"]
    if raw.get("duty"):
        vacancy["description"] = raw["duty"]

    published = raw.get("creation-date")
    if isinstance(published, str):
        vacancy["published_at"] = _publication_date(published)

    employment = raw.get("employment")
    if isinstance(employment, str) and "дистанцион" in employment.casefold():
        vacancy["work_format"] = "remote"

    requirements = raw.get("requirement")
    category = raw.get("category")
    for field, value in {
        "schedule": raw.get("schedule"),
        "employment_type": employment,
        "specialization": category.get("specialisation") if isinstance(category, dict) else None,
        "education": requirements.get("education") if isinstance(requirements, dict) else None,
    }.items():
        if isinstance(value, str) and value.strip():
            vacancy[field] = value.strip()
    hours = raw.get("hours_per_day")
    if str(hours).isdecimal() and len(str(hours)) <= 2 and 1 <= int(hours) <= 24:
        vacancy["hours_per_day"] = int(hours)

    for field in ("salary_min", "salary_max"):
        if field in raw:
            value = raw[field]
            vacancy[field] = None if isinstance(value, (int, Decimal)) and value == 0 else value
    currency = raw.get("currency")
    if isinstance(currency, str):
        label = currency.strip().strip("«»").strip().casefold()
        if label in {"руб.", "руб", "rub", "₽"}:
            vacancy["salary_currency"] = "RUB"
    return vacancy


def _publication_date(value: str) -> datetime | str:
    if len(value) == 10:
        try:
            return datetime.combine(date.fromisoformat(value), time.min, tzinfo=timezone.utc)
        except ValueError:
            pass
    return value


def lookup(company_code: str, external_id: str, timeout: int) -> str:
    """Only a vacancy-specific response can confirm absence; search misses cannot."""
    if any(part in ("", ".", "..") for part in (company_code, external_id)):
        raise ValueError("Некорректный идентификатор")
    path = "/".join(quote(part, safe="") for part in (company_code, external_id))
    try:
        with urlopen(f"{API_URL}/vacancy/{path}", timeout=timeout) as response:
            payload = json.load(response)
    except HTTPError as error:
        error.close()
        if error.code == 404:
            return "missing"
        raise
    except HTTPException as error:
        raise ValueError("Ошибка ответа API вакансии") from error

    if not isinstance(payload, dict) or str(payload.get("status")) != "200":
        raise ValueError("Ошибка API вакансии")
    results = payload.get("results")
    if not isinstance(results, dict):
        raise ValueError("Нет results")
    if "vacancies" in results:
        rows = results["vacancies"]
        if rows == []:
            return "unknown"
        if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
            raise ValueError("Неоднозначный ответ API вакансии")
        results = rows[0]
    raw = results.get("vacancy")
    if not isinstance(raw, dict) or raw.get("id") != external_id:
        raise ValueError("ID вакансии не совпадает")
    company = raw.get("company")
    if not isinstance(company, dict) or company.get("companycode") != company_code:
        raise ValueError("Код работодателя не совпадает")
    if raw.get("status") == "closed":
        return "closed"
    if raw.get("valid_until"):
        if not isinstance(raw["valid_until"], str):
            raise ValueError("Неверный срок отклика")
        deadline = datetime.fromisoformat(raw["valid_until"])
        if deadline.tzinfo is None:
            raise ValueError("Срок отклика без часового пояса")
        if deadline <= datetime.now(timezone.utc):
            return "expired"
    if not raw.get("job-name") or not raw.get("vac_url"):
        raise ValueError("Неполная карточка вакансии")
    return "active"
