"""The one built-in local administrator that every request acts as (Saarini has no sign-in).

Depends on: db.models.User. Audit rows and created_by / updated_by columns keep pointing at this
user, so "who changed this" still has an answer. Its password hash is a marker that matches no
password, so nobody can ever sign in as it (there is no sign-in to use it with anyway).
"""

from __future__ import annotations

import hashlib
import secrets
import threading

from sqlalchemy import select
from sqlalchemy.orm import Session

from saarini.db.models import User

LOCAL_USERNAME = "local"
LOCAL_DISPLAY_NAME = "Saarini"
LOCAL_ROLE = "admin"

_create_lock = threading.Lock()


def _unusable_hash() -> str:
    """A random secret, hashed once and thrown away: no input can ever equal it."""
    return "!unusable$" + hashlib.sha256(secrets.token_bytes(32)).hexdigest()


def _find(session: Session) -> User | None:
    return session.scalar(select(User).where(User.username == LOCAL_USERNAME))


def _restore(user: User) -> None:
    """Put the local user back to what it must be if someone edited the database by hand."""
    if user.role != LOCAL_ROLE:
        user.role = LOCAL_ROLE
    if not user.is_active:
        user.is_active = True
    if user.must_change_password:
        user.must_change_password = False


def get_local_user(session: Session) -> User:
    """Return the local administrator, creating it the first time it is needed.

    A new user is saved straight away (not left for the end of the request) so two requests that
    arrive together on a fresh database cannot both try to create it.
    """
    user = _find(session)
    if user is None:
        with _create_lock:
            user = _find(session)
            if user is None:
                user = User(
                    username=LOCAL_USERNAME,
                    display_name=LOCAL_DISPLAY_NAME,
                    password_hash=_unusable_hash(),
                    role=LOCAL_ROLE,
                    is_active=True,
                )
                session.add(user)
                session.commit()
                return user
    _restore(user)
    return user
