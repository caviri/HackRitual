"""Public awards omit voter identities, assignments, totals and unpublished results."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Electorate = Literal["jury", "audience"]
Action = Literal["open", "close", "publish"]


class AwardDraft(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    title: str = Field(min_length=1, max_length=80)
    criteria: str = Field(min_length=1, max_length=500)
    electorate: Electorate
    judge_ids: list[str] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def validate_panel(self) -> AwardDraft:
        if bool(self.judge_ids) != (self.electorate == "jury"):
            raise ValueError(
                "Assign at least one judge for jury awards and none for audience awards."
            )
        if len(set(self.judge_ids)) != len(self.judge_ids):
            raise ValueError("Each judge needs only one assignment.")
        return self


class Nominee(BaseModel):
    submission_id: str
    project_id: str
    title: str
    participant: str
    version: int


class Category(BaseModel):
    id: str
    title: str
    criteria: str
    electorate: Electorate
    state: Literal["draft", "open", "closed", "published"]
    winners: list[Nominee] = Field(default_factory=list)


class Awards(BaseModel):
    enabled: bool
    categories: list[Category]


class Ballot(Category):
    choices: list[Nominee]
    voted_for: str | None


class Vote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    submission_id: str


class VoteReceipt(Vote):
    award_id: str


class AdminCategory(Category):
    judge_ids: list[str]
    nominee_count: int
    vote_count: int


class Judge(BaseModel):
    id: str
    label: str


class AdminAwards(BaseModel):
    categories: list[AdminCategory]
    judges: list[Judge]
