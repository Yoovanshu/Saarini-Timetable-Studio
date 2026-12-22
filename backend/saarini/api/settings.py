"""Institution and app settings (single row). Anyone using the app can read and change them.

Depends on: db.models.Setting, api.crud, api.deps, services.audit.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from saarini.api.crud import apply_changes, check_rev
from saarini.api.deps import DB, require_admin, require_viewer
from saarini.api.schemas import ORM
from saarini.db.models import Setting, User
from saarini.services import audit

router = APIRouter(prefix="/settings", tags=["settings"])


class SettingsOut(ORM):
    rev: int
    app_name: str
    header_lines: list[str]
    department_name: str
    logo_data_url: str | None
    signatory_lines: list[str]
    title_format: str
    time_format: str
    date_format: str
    timezone: str
    density: str
    backups_keep: int
    setup_completed: bool


class SettingsUpdate(BaseModel):
    rev: int
    app_name: str | None = Field(default=None, min_length=1, max_length=80)
    header_lines: list[str] | None = Field(default=None, max_length=6)
    department_name: str | None = Field(default=None, max_length=200)
    logo_data_url: str | None = Field(default=None, max_length=2_000_000)
    signatory_lines: list[str] | None = Field(default=None, max_length=8)
    title_format: str | None = Field(default=None, min_length=1, max_length=200)
    time_format: Literal["24h", "12h"] | None = None
    density: Literal["comfortable", "compact"] | None = None
    backups_keep: int | None = Field(default=None, ge=5, le=365)


def get_settings_row(session: Session) -> Setting:
    row = session.get(Setting, 1)
    if row is None:
        row = Setting(id=1)
        session.add(row)
        session.flush()
    return row


@router.get("", response_model=SettingsOut)
def read_settings(_: User = Depends(require_viewer), session: Session = DB) -> Setting:
    return get_settings_row(session)


@router.put("", response_model=SettingsOut)
def update_settings(
    body: SettingsUpdate, actor: User = Depends(require_admin), session: Session = DB
) -> Setting:
    row = get_settings_row(session)
    check_rev(row, body.rev)
    data = body.model_dump(exclude_unset=True, exclude={"rev"})
    for key in ("header_lines", "signatory_lines"):
        if key in data and data[key] is not None:
            data[key] = [line.strip() for line in data[key] if line.strip()]
    diff = apply_changes(row, data, actor.id)
    session.flush()
    if diff:
        diff.pop("logo_data_url", None)
        audit.record(session, actor, "update", "settings", 1, "Settings changed", diff)
    return row
