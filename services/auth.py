import logging

from models import Role, User, db
from . import ServiceError

logger = logging.getLogger(__name__)


def authenticate_user(email: str, password: str) -> User | None:
  user = User.query.filter_by(email=email).first()
  if user and user.check_password(password):
    logger.info("User '%s' logged in", user.email)
    return user
  return None


def list_roles() -> list[Role]:
  return Role.query.order_by(Role.name.asc()).all()


def register_user(
    name: str,
    last_name: str,
    email: str,
    password: str,
    role_id: int | None,
) -> User:
  selected_role = db.session.get(Role, role_id) if role_id is not None else None
  if not name or not last_name or not email or not password or not selected_role:
    raise ServiceError("Please complete all fields and select a valid role.")
  if User.query.filter_by(email=email).first():
    raise ServiceError("An account with this email already exists.")

  new_user = User(
      name=name,
      last_name=last_name,
      email=email,
      role_id=selected_role.id,
  )
  new_user.set_password(password)
  db.session.add(new_user)
  db.session.commit()

  logger.info(
      "Registered new user '%s' with role '%s'",
      new_user.email,
      selected_role.name,
  )
  return new_user
