from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.schemas.auth import _validate_email

QuestionId = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,47}$")]
Choice = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Skill = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Interest = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
Answer = (
    Annotated[str, Field(max_length=2000)]
    | StrictBool
    | StrictInt
    | Annotated[float, Field(strict=True, allow_inf_nan=False)]
    | Annotated[list[Choice], Field(max_length=20)]
)


class ApplicationQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: QuestionId
    label: str = Field(min_length=1, max_length=160)
    type: Literal[
        "short_text", "long_text", "number", "boolean", "single_choice", "multiple_choice"
    ]
    required: StrictBool = False
    options: list[Choice] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def check_options(self) -> ApplicationQuestion:
        if self.type in {"single_choice", "multiple_choice"}:
            if len(self.options) < 2 or len({s.casefold() for s in self.options}) != len(
                self.options
            ):
                raise ValueError("Give each choice question at least two distinct options.")
        elif self.options:
            raise ValueError("Only choice questions can have options.")
        return self


Questions = Annotated[list[ApplicationQuestion], Field(max_length=20)]


class ApplicationQuestionsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    questions: Questions
    previous_questions: Questions | None = None

    @field_validator("questions")
    @classmethod
    def distinct_questions(cls, value: Questions) -> Questions:
        if len({q.id for q in value}) != len(value):
            raise ValueError("Each question needs its own ID.")
        return value


class ApplicationPreferences(BaseModel):
    skills: list[Skill] = Field(default_factory=list, max_length=20)
    ranked_project_interests: list[Interest] = Field(default_factory=list, max_length=10)
    publish_profile: StrictBool = False
    publish_portrait: StrictBool = False
    answers: dict[QuestionId, Answer] = Field(default_factory=dict, max_length=20)

    @field_validator("skills", "ranked_project_interests")
    @classmethod
    def require_distinct(cls, value: list[str]) -> list[str]:
        if len({s.casefold() for s in value}) != len(value):
            raise ValueError("List each skill or project only once.")
        return value


class ApplicationCreate(ApplicationPreferences):
    # The browser echoes the questions it displayed. This can only detect
    # a stale form. The server supplies the authoritative snapshot.
    presented_questions: Questions | None = None
    name: str = Field(min_length=1, max_length=120)
    email: str
    team: str | None = Field(default=None, max_length=80)
    project_interest: str | None = Field(default=None, max_length=2000)

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        return _validate_email(v)

    @field_validator("name", "team", mode="before")
    @classmethod
    def strip_text(cls, v: str | None) -> str | None:
        return v.strip() if isinstance(v, str) else v


class ApplicationUserOut(BaseModel):
    """The user created on approval. Safe to list again."""

    id: str
    email: str
    display_name: str | None = None

    model_config = {"from_attributes": True}


class IssuedApplicationUser(ApplicationUserOut):
    access_password: str = Field(repr=False)
    is_waiting: bool


class ApplicationOut(ApplicationPreferences):
    question_snapshot: Questions = Field(default_factory=list)
    id: str
    name: str
    email: str
    team: str | None = None
    project_interest: str | None = None
    status: str
    source: str
    user_id: str | None = None
    created_at: datetime
    decided_at: datetime | None = None
    user: ApplicationUserOut | None = None


class ApplicationApprovedResponse(ApplicationOut):
    """The only application response that carries a delivery key."""

    user: IssuedApplicationUser


class ApplicationCreatedResponse(BaseModel):
    id: str
    status: str


class ApplicationListResponse(BaseModel):
    applications: list[ApplicationOut]
    total: int
    counts: dict[str, int]
