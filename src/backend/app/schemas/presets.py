"""Portable event settings. Every nested object rejects unknown fields."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _PresetModel(BaseModel):
    model_config = ConfigDict(
        strict=True, extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True
    )


class PublicPreset(_PresetModel):
    """The only preset fields served directly to a browser."""

    theme: Literal["hacker-solarpunk", "paper-grimoire"]
    welcome: str = Field(min_length=1, max_length=400)
    location: str = Field(min_length=1, max_length=140)
    application_intro: str = Field(min_length=1, max_length=600)
    organizer_email: str = Field(
        max_length=254, pattern=r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$"
    )
    credential_subject: str = Field(min_length=1, max_length=120, pattern=r"^[^\r\n]+$")
    credential_intro: str = Field(min_length=1, max_length=400)

    @field_validator("credential_subject", "credential_intro")
    @classmethod
    def event_placeholder_only(cls, value: str) -> str:
        literal = value.replace("{event}", "")
        if "{" in literal or "}" in literal:
            raise ValueError("Only the {event} placeholder is supported.")
        return value


class PresetFeatures(_PresetModel):
    registration_open: bool
    agent_policy: Literal["allowed", "forbidden"]
    auto_score: bool


class PresetPage(_PresetModel):
    slug: str = Field(max_length=80, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=20_000)


class EventPreset(_PresetModel):
    version: int = Field(ge=1, le=1)
    title: str = Field(min_length=1, max_length=200, pattern=r"^[^\r\n]+$")
    public: PublicPreset
    features: PresetFeatures
    pages: list[PresetPage] = Field(max_length=30)

    @field_validator("pages")
    @classmethod
    def unique_page_urls(cls, pages: list[PresetPage]) -> list[PresetPage]:
        if len({page.slug for page in pages}) != len(pages):
            raise ValueError("Each page needs a distinct slug.")
        return pages
