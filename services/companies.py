import logging

from models import Company, Role, User, db

from . import ServiceError

logger = logging.getLogger(__name__)


def register_company_admin(
    company_name: str,
    name: str,
    last_name: str,
    email: str,
    password: str,
) -> Company:
  company_name = company_name.strip()
  if not company_name or len(company_name) > 200:
    raise ServiceError("A company name of 200 characters or fewer is required.")
  if not name or not last_name or not email or not password:
    raise ServiceError("Please complete all required fields.")
  if User.query.filter_by(email=email).first():
    raise ServiceError("An account with this email already exists.")

  admin_role = Role.query.filter_by(name="Admin").first()
  if admin_role is None:
    raise ServiceError("The Admin role is not configured.", 500)

  company = Company(name=company_name)
  db.session.add(company)
  db.session.flush()

  user = User(
      name=name,
      last_name=last_name,
      email=email,
      role_id=admin_role.id,
      company_id=company.id,
  )
  user.set_password(password)
  db.session.add(user)
  db.session.commit()

  logger.info(
      "Registered company '%s' and Admin user '%s'",
      company.name,
      user.email,
  )
  return company


def get_company(company_id: str) -> Company | None:
  return db.session.get(Company, company_id)


def list_company_users(company_id: str) -> list[User]:
  return (
      User.query.filter_by(company_id=company_id)
      .order_by(User.id.asc())
      .all()
  )


def _company_user(company_id: str, user_id: int) -> User | None:
  return User.query.filter_by(id=user_id, company_id=company_id).first()


def create_company_user(
    company_id: str,
    name: str,
    last_name: str,
    email: str,
    password: str,
    role_id: int | None,
) -> User:
  if not name or not last_name or not email or not password:
    raise ServiceError("Please complete all required fields.")
  if User.query.filter_by(email=email).first():
    raise ServiceError("An account with this email already exists.")

  role = db.session.get(Role, role_id) if role_id is not None else None
  if role is None:
    raise ServiceError("Please select a valid role.")
  if get_company(company_id) is None:
    raise ServiceError("Company not found.", 404)

  user = User(
      name=name,
      last_name=last_name,
      email=email,
      role_id=role.id,
      company_id=company_id,
  )
  user.set_password(password)
  db.session.add(user)
  db.session.commit()
  logger.info("Added user '%s' to company %s", user.email, company_id)
  return user


def update_company_user(
    company_id: str,
    user_id: int,
    name: str | None = None,
    last_name: str | None = None,
    email: str | None = None,
    password: str | None = None,
    role_id: int | None = None,
    update_role: bool = False,
) -> User:
  user = _company_user(company_id, user_id)
  if user is None:
    raise ServiceError("User not found in this company.", 404)
  if all(
      value is None
      for value in (name, last_name, email, password)
  ) and not update_role:
    raise ServiceError("At least one user field must be provided.")

  if name is not None:
    if not name:
      raise ServiceError("Name cannot be empty.")
    user.name = name
  if last_name is not None:
    if not last_name:
      raise ServiceError("Last name cannot be empty.")
    user.last_name = last_name
  if email is not None:
    if not email:
      raise ServiceError("Email cannot be empty.")
    other_user = User.query.filter(
        User.email == email, User.id != user.id
    ).first()
    if other_user:
      raise ServiceError("An account with this email already exists.")
    user.email = email
  if password is not None:
    if not password:
      raise ServiceError("Password cannot be empty.")
    user.set_password(password)
  if update_role:
    role = db.session.get(Role, role_id) if role_id is not None else None
    if role is None:
      raise ServiceError("Please select a valid role.")
    if user.role.name == "Admin" and role.name != "Admin":
      admin_count = User.query.filter_by(
          company_id=company_id, role_id=user.role_id
      ).count()
      if admin_count <= 1:
        raise ServiceError("A company must have at least one Admin.")
    user.role_id = role.id

  db.session.commit()
  return user


def delete_company_user(
    company_id: str, user_id: int, acting_user_id: int
) -> None:
  user = _company_user(company_id, user_id)
  if user is None:
    raise ServiceError("User not found in this company.", 404)
  if user.id == acting_user_id:
    raise ServiceError("You cannot delete your own account.")
  if user.role.name == "Admin":
    admin_count = User.query.filter_by(
        company_id=company_id, role_id=user.role_id
    ).count()
    if admin_count <= 1:
      raise ServiceError("A company must have at least one Admin.")

  db.session.delete(user)
  db.session.commit()
  logger.info("Removed user %s from company %s", user_id, company_id)
