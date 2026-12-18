from datetime import date, datetime, time, timezone
from decimal import Decimal

from app.import_schema import ImportFile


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
