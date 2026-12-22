"""Pydantic models shared by several routers.

Depends on: pydantic. Router-specific request/response models live in their router module.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ORM(BaseModel):
    # Response fields that have defaults are always present, so mark them required in the
    # OpenAPI schema (the typed client then needs no "possibly undefined" checks).
    model_config = ConfigDict(
        from_attributes=True, json_schema_serialization_defaults_required=True
    )


class Ok(BaseModel):
    ok: bool = True


class RevBody(BaseModel):
    rev: int = Field(ge=1)
