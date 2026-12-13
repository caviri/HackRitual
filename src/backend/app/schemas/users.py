from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

VALID_ROLES = {"user", "admin", "judge", "mod"}


class UserDetail(BaseModel):
    id: str
    email: str
    display_name: str | None = None
    role: str
    status: str
    created_at: datetime
    last_login_at: datetime | None = None

    model_config = {"from_attributes": True}


class UserKeyIssued(UserDetail):
    """A reissued key is returned only to the keeper who requested it."""

    access_password: str = Field(repr=False)
    is_waiting: bool


class CsvCreatedUser(BaseModel):
    application_id: str
    user_id: str
    name: str
    email: str
    team: str | None
    is_waiting: bool = False
    team_note: str | None = None
    access_password: str = Field(repr=False)


class CsvImportError(BaseModel):
    row: int
    reason: str


class CsvSkippedUser(CsvImportError):
    email: str


class CsvImportResponse(BaseModel):
    created: list[CsvCreatedUser]
    skipped: list[CsvSkippedUser]
    errors: list[CsvImportError]


class UserListResponse(BaseModel):
    users: list[UserDetail]
    total: int
    page: int
    per_page: int


class UpdateRoleInput(BaseModel):
    role: str

    def validate_role(self) -> str:
        if self.role not in VALID_ROLES:
            raise ValueError(f"role must be one of {VALID_ROLES}")
        return self.role
