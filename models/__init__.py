from .project import Estimate, Project, ProjectFile
from .company import Company
from .entity_type import EntityType
from .role import Role, seed_default_roles
from .user import User, db

__all__ = [
    "Company",
    "Estimate",
    "EntityType",
    "Project",
    "ProjectFile",
    "Role",
    "User",
    "db",
    "seed_default_roles",
    "seed_entity_types",
]


def seed_entity_types() -> None:
  entity_types = (
      ("iep", "IEP - Indoor Environmental Professional", False),
      ("remediator", "Remediator", True),
      ("doctor", "Doctor", False),
      ("client", "Client", False),
  )
  for code, name, enabled in entity_types:
    if EntityType.query.filter_by(code=code).first() is None:
      db.session.add(
          EntityType(code=code, name=name, enabled=enabled)
      )
  db.session.commit()
