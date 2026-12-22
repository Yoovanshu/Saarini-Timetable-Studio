"""All ORM models. Import from here so Alembic sees every table.

Depends on: db.models.core, master, term.
"""

from saarini.db.base import Base
from saarini.db.models.classes import Cohort, ElectiveOption, Group, GroupSet, Section
from saarini.db.models.core import AuditEntry, AuthSession, ImportRecord, Lookup, Setting, User
from saarini.db.models.master import Availability, Building, Course, Hall, Programme, Teacher
from saarini.db.models.offerings import Batch, BatchTeacher, Component, Offering, Session
from saarini.db.models.rules import Rule, SolverRun, SolverSettings, SyncGroup
from saarini.db.models.term import Term, TimeTemplate
from saarini.db.models.timetable import AcknowledgedIssue, Placement, Version

__all__ = [
    "AcknowledgedIssue",
    "AuditEntry",
    "AuthSession",
    "Availability",
    "Base",
    "Batch",
    "BatchTeacher",
    "Building",
    "Cohort",
    "Component",
    "Course",
    "ElectiveOption",
    "Group",
    "GroupSet",
    "Hall",
    "ImportRecord",
    "Lookup",
    "Offering",
    "Placement",
    "Programme",
    "Rule",
    "Section",
    "Session",
    "Setting",
    "SolverRun",
    "SolverSettings",
    "SyncGroup",
    "Teacher",
    "Term",
    "TimeTemplate",
    "User",
    "Version",
]
