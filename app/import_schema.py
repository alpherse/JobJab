from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    StringConstraints,
    TypeAdapter,
    model_validator,
)


_http_url = TypeAdapter(HttpUrl)


def _validate_url(value: str) -> str:
    _http_url.validate_python(value)
    return value


NonEmpty = Annotated[str, StringConstraints(min_length=1)]
ExternalId = Annotated[str, StringConstraints(min_length=1, max_length=255)]
ShortText = Annotated[str, StringConstraints(min_length=1, max_length=32)]
OriginalUrl = Annotated[str, AfterValidator(_validate_url)]
Salary = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]


class ImportModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SourceInput(ImportModel):
    code: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")]
    name: NonEmpty
    website_url: OriginalUrl | None = None


class EmployerInput(ImportModel):
    external_id: ExternalId | None = None
    name: NonEmpty | None = None
    confirmed_website: OriginalUrl | None = None


class VacancyInput(ImportModel):
    external_id: ExternalId
    title: NonEmpty
    original_url: OriginalUrl
    employer: EmployerInput | None = None
    description: str | None = None
    region: NonEmpty | None = None
    schedule: NonEmpty | None = None
    hours_per_day: Annotated[int, Field(ge=1, le=24)] | None = None
    employment_type: NonEmpty | None = None
    specialization: NonEmpty | None = None
    education: NonEmpty | None = None
    work_format: ShortText | None = None
    experience_level: ShortText | None = None
    salary_min: Salary | None = None
    salary_max: Salary | None = None
    salary_currency: Currency | None = None
    valid_until: AwareDatetime | None = None
    published_at: AwareDatetime | None = None
    status: Literal["unknown", "active", "closed"] = "unknown"

    @model_validator(mode="after")
    def check_salary_range(self) -> "VacancyInput":
        if self.salary_min is not None and self.salary_max is not None:
            if self.salary_min > self.salary_max:
                raise ValueError("salary_min must be less than or equal to salary_max")
        return self


class SourceBatch(ImportModel):
    source: SourceInput
    vacancies: list[object]


class ImportFile(ImportModel):
    sources: Annotated[list[SourceBatch], Field(min_length=1)]
