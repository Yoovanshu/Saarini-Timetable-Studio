"""FastAPI dependencies: the database session and the current user.

Depends on: db.engine.Database (on app.state), services.local_user.

Saarini has no sign-in: every request acts as one built-in local administrator. Browser safety
(other websites, DNS rebinding) is handled by api/guard.py, not here.
"""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from saarini.db.engine import Database
from saarini.db.models import User
from saarini.services import local_user


def get_db(request: Request) -> Database:
    return request.app.state.db


def db_session(request: Request) -> Iterator[Session]:
    db: Database = request.app.state.db
    with db.session() as s:
        yield s


# scope="function": commit (or roll back) BEFORE the response is sent, so a client never sees
# success for a change that failed to save. Use `session: Session = DB` everywhere.
DB = Depends(db_session, scope="function")


def current_user(session: Session = DB) -> User:
    """The built-in local administrator (created on first use)."""
    return local_user.get_local_user(session)


# The routers still name the role they need (viewer, editor, admin). With one user who is an
# admin they are all the same check; they are kept as aliases so there is one place to protect
# the app again if sign-in ever comes back.
require_viewer = current_user
require_editor = current_user
require_admin = current_user
