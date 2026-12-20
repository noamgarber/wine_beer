import logging

from models import EntityType, Role, User, db

from . import ServiceError

logger = logging.getLogger(__name__)


def authenticate_user(email: str, password: str) -> User | None:
  user = User.query.filter_by(email=email).first()
  if user and user.check_password(password):
    logger.info("User '%s' logged in", user.email)
    return user
  return None


def get_user(user_id: str) -> User | None:
  return db.session.get(User, user_id)


def list_roles(entity_type_code: str) -> list[Role]:
  entity_type = EntityType.query.filter_by(code=entity_type_code).first()
  if entity_type is None:
    raise ServiceError("Entity type not found.", 404)
  return (
      Role.query.join(Role.entity_types)
      .filter(EntityType.id == entity_type.id)
      .order_by(Role.name.asc())
      .all()
  )
