"""Keeper-only roster projections and day-of actions."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class RosterMember(BaseModel):
    member_id: str
    role_in_team: str
    user_id: str | None = None
    agent_id: str | None = None
    display_name: str | None = None
    email: str | None = None
    application_id: str | None = None
    application_status: str | None = None


class RosterEntry(BaseModel):
    id: str
    type: str
    display_name: str
    status: str
    is_waiting: bool
    members: list[RosterMember] = Field(default_factory=list)
    final_count: int = 0
    draft_count: int = 0


class RosterCounts(BaseModel):
    confirmed: int = 0
    waiting: int = 0
    teams: int = 0
    agents: int = 0


class Roster(BaseModel):
    entries: list[RosterEntry]
    totals: RosterCounts


class AttendanceChange(BaseModel):
    action: Literal["drop", "reinstate"]
    reason: Reason


class MemberMove(BaseModel):
    member_id: str
    team_id: str
    reason: Reason
