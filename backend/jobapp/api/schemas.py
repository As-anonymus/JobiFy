from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

from jobapp.models import PORTALS

WorkMode = Literal["remote", "hybrid", "office"]
JobType = Literal["full_time", "contract"]


def _clean(items: list[str]) -> list[str]:
    """Trim, drop blanks, de-duplicate case-insensitively (first spelling and order kept)."""
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        item = item.strip()
        if item and item.lower() not in seen:
            seen.add(item.lower())
            out.append(item)
    return out


class ProfileIn(BaseModel):
    name: str
    keywords: list[str]
    block_words: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=list)
    work_modes: list[WorkMode] = Field(default_factory=list)
    job_types: list[JobType] = Field(default_factory=list)
    company_types: list[str] = Field(default_factory=list)
    skip_companies: list[str] = Field(default_factory=list)
    exp_min: int | None = None
    exp_max: int | None = None
    posted_within_days: Annotated[int, Field(ge=1, le=30)] = 3
    min_score: Annotated[int, Field(ge=0, le=100)] = 40
    auto_apply: bool = False
    portal_auto_apply: dict[str, StrictBool | None] = Field(default_factory=lambda: {"workday": False})
    email_template: str = ""

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("name must not be blank")
        return v

    @field_validator("keywords", "block_words", "locations", "work_modes", "job_types",
                     "company_types", "skip_companies")
    @classmethod
    def _lists(cls, v: list[str]) -> list[str]:
        return _clean(v)

    @field_validator("keywords")
    @classmethod
    def _keywords(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("at least one keyword is required")
        return v

    @field_validator("portal_auto_apply")
    @classmethod
    def _portals(cls, v: dict[str, StrictBool | None]) -> dict[str, StrictBool | None]:
        unknown = set(v) - set(PORTALS)
        if unknown:
            raise ValueError(f"unknown portals: {sorted(unknown)}")
        return v

    @model_validator(mode="after")
    def _exp_range(self):
        if self.exp_min is not None and self.exp_max is not None and self.exp_min > self.exp_max:
            raise ValueError("exp_min must be <= exp_max")
        return self


class ProfileOut(ProfileIn):
    model_config = ConfigDict(from_attributes=True)

    id: int
