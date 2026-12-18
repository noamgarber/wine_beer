import logging

from models import Role, User, db

logger = logging.getLogger(__name__)


def authenticate_user(email: str, password: str) -> User | None:
  user = User.query.filter_by(email=email).first()
  if user and user.check_password(password):
    logger.info("User '%s' logged in", user.email)
    return user
  return None


def get_user(user_id: int) -> User | None:
  return db.session.get(User, user_id)


def list_roles() -> list[Role]:
  return Role.query.order_by(Role.name.asc()).all()
