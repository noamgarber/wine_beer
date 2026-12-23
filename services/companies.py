import json
import logging
import os
import uuid

from sqlalchemy.exc import SQLAlchemyError

from models import Company, EntityType, Role, User, db

from . import ServiceError

logger = logging.getLogger(__name__)

MAX_COMPANY_LOGO_BYTES = 5 * 1024 * 1024
ADDRESS_FIELDS = {
    "line_1": ("address_line_1", 255),
    "line_2": ("address_line_2", 255),
    "city": ("city", 100),
    "region": ("region", 100),
    "postal_code": ("postal_code", 32),
    "country": ("country", 100),
}


def register_company_admin(
    company_name: str,
    entity_type_code: str,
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

  entity_type = EntityType.query.filter_by(code=entity_type_code).first()
  if entity_type is None or not entity_type.enabled:
    raise ServiceError("Please select an enabled entity type.")

  admin_role = next(
      (role for role in entity_type.roles if role.name == "Admin"), None
  )
  if admin_role is None:
    raise ServiceError(
        "The Admin role is not configured for this entity type.", 500
    )

  company = Company(name=company_name, entity_type_id=entity_type.id)
  db.session.add(company)
  db.session.flush()

  user = User(
      name=name,
      last_name=last_name,
      email=email,
      company_id=company.id,
      roles=[admin_role],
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


def list_entity_types() -> list[EntityType]:
  entity_types = EntityType.query.all()
  order = {"iep": 0, "remediator": 1, "doctor": 2, "client": 3}
  return sorted(
      entity_types, key=lambda entity_type: order.get(entity_type.code, 99)
  )


def get_company(company_id: str) -> Company | None:
  return db.session.get(Company, company_id)


def _optional_text(value, field_name: str, max_length: int) -> str | None:
  if value is None:
    return None
  if not isinstance(value, str):
    raise ServiceError(f"{field_name} must be a string or null.")
  value = value.strip()
  if len(value) > max_length:
    raise ServiceError(
        f"{field_name} must be {max_length} characters or fewer."
    )
  return value or None


def _reject_json_constant(value: str) -> None:
  raise ValueError(f"{value} is not a valid JSON constant.")


def update_company_settings(company_id: str, updates: dict) -> Company:
  company = get_company(company_id)
  if company is None:
    raise ServiceError("Company not found.", 404)

  remediator_fields = {
      "remediator_estimate_introduction",
      "remediator_estimate_notes",
      "remediator_general_comments",
  }
  if (
      remediator_fields.intersection(updates)
      and company.entity_type.code != "remediator"
  ):
    raise ServiceError(
        "Remediator estimate settings are only available to remediator "
        "companies."
    )

  allowed_fields = {
      "name",
      "address",
      "phone",
      "contact_email",
      "registration_id",
  } | remediator_fields
  unknown_fields = set(updates) - allowed_fields
  if unknown_fields:
    raise ServiceError(
        f"Unsupported company setting: {sorted(unknown_fields)[0]}."
    )
  if not updates:
    raise ServiceError("At least one company setting must be provided.")

  normalized_name = None
  if "name" in updates:
    normalized_name = _optional_text(updates["name"], "Company name", 200)
    if not normalized_name:
      raise ServiceError("Company name cannot be empty.")

  normalized_address = None
  if "address" in updates:
    address = updates["address"]
    if address is None:
      address = {field: None for field in ADDRESS_FIELDS}
    if not isinstance(address, dict):
      raise ServiceError("Address must be an object or null.")
    unknown_address_fields = set(address) - set(ADDRESS_FIELDS)
    if unknown_address_fields:
      raise ServiceError(
          "Unsupported address field: "
          f"{sorted(unknown_address_fields)[0]}."
      )
    normalized_address = {}
    for api_field, (_, max_length) in ADDRESS_FIELDS.items():
      if api_field in address:
        normalized_address[api_field] = _optional_text(
            address[api_field], api_field, max_length
        )

  normalized_fields = {}
  for field_name, max_length in (
      ("phone", 50),
      ("contact_email", 255),
      ("registration_id", 100),
  ):
    if field_name in updates:
      value = _optional_text(updates[field_name], field_name, max_length)
      if field_name == "contact_email" and value:
        value = value.lower()
        if "@" not in value or any(char.isspace() for char in value):
          raise ServiceError("Contact email must be a valid email address.")
      normalized_fields[field_name] = value

  if "remediator_estimate_introduction" in updates:
    value = updates["remediator_estimate_introduction"]
    if value is not None and not isinstance(value, str):
      raise ServiceError(
          "remediator_estimate_introduction must be a string or null."
      )
    normalized_fields["remediator_estimate_introduction"] = (
        value.strip() or None if value is not None else None
    )

  if "remediator_general_comments" in updates:
    value = updates["remediator_general_comments"]
    if value is not None and not isinstance(value, str):
      raise ServiceError(
          "remediator_general_comments must be a string or null."
      )
    normalized_fields["remediator_general_comments"] = (
        value.strip() or None if value is not None else None
    )

  if "remediator_estimate_notes" in updates:
    notes = updates["remediator_estimate_notes"]
    if notes is not None:
      if not isinstance(notes, str):
        raise ServiceError(
            "remediator_estimate_notes must be a JSON string or null."
        )
      try:
        json.loads(notes, parse_constant=_reject_json_constant)
      except ValueError as exc:
        raise ServiceError(
            "remediator_estimate_notes must contain valid JSON."
        ) from exc
      normalized_fields["remediator_estimate_notes"] = notes
    else:
      normalized_fields["remediator_estimate_notes"] = None

  if normalized_name is not None:
    company.name = normalized_name

  if normalized_address is not None:
    for api_field, value in normalized_address.items():
      model_field = ADDRESS_FIELDS[api_field][0]
      setattr(company, model_field, value)
  for field_name, value in normalized_fields.items():
    setattr(company, field_name, value)

  try:
    db.session.commit()
  except SQLAlchemyError as exc:
    db.session.rollback()
    raise ServiceError("Could not save company settings.", 500) from exc
  return company


def _logo_directory(upload_base_dir: str, company_id: str) -> str:
  return os.path.join(
      os.path.abspath(upload_base_dir), company_id, "company"
  )


def _path_is_inside(path: str, root: str) -> bool:
  try:
    return os.path.commonpath(
        [os.path.realpath(path), os.path.realpath(root)]
    ) == os.path.realpath(root)
  except ValueError:
    return False


def _detect_logo_type(content: bytes) -> tuple[str, str]:
  if content.startswith(b"\x89PNG\r\n\x1a\n"):
    return ".png", "image/png"
  if content.startswith(b"\xff\xd8\xff"):
    return ".jpg", "image/jpeg"
  if (
      len(content) >= 12
      and content[:4] == b"RIFF"
      and content[8:12] == b"WEBP"
  ):
    return ".webp", "image/webp"
  raise ServiceError("Logo must be a PNG, JPEG, or WebP image.")


def save_company_logo(
    company_id: str, file_storage, upload_base_dir: str
) -> None:
  company = get_company(company_id)
  if company is None:
    raise ServiceError("Company not found.", 404)
  if file_storage is None or not file_storage.filename:
    raise ServiceError("Please choose a logo to upload.")

  try:
    content = file_storage.stream.read(MAX_COMPANY_LOGO_BYTES + 1)
  except OSError as exc:
    raise ServiceError("Could not read the uploaded logo.") from exc
  if not content:
    raise ServiceError("The uploaded logo is empty.")
  if len(content) > MAX_COMPANY_LOGO_BYTES:
    raise ServiceError("Logo must be 5 MB or smaller.")
  extension, _ = _detect_logo_type(content)

  directory = _logo_directory(upload_base_dir, company_id)
  logo_path = os.path.join(
      directory, f"logo-{uuid.uuid4().hex}{extension}"
  )
  try:
    os.makedirs(directory, exist_ok=True)
    with open(logo_path, "xb") as logo_file:
      logo_file.write(content)
  except OSError as exc:
    try:
      os.remove(logo_path)
    except FileNotFoundError:
      pass
    except OSError:
      logger.exception(
          "Could not clean up incomplete company logo %s", logo_path
      )
    raise ServiceError("Could not store the company logo.") from exc

  previous_logo_path = company.logo_path
  company.logo_path = logo_path
  db.session.add(company)
  try:
    db.session.commit()
  except SQLAlchemyError as exc:
    db.session.rollback()
    try:
      os.remove(logo_path)
    except FileNotFoundError:
      pass
    except OSError:
      logger.exception(
          "Could not clean up uncommitted company logo %s", logo_path
      )
    raise ServiceError("Could not save the company logo.") from exc

  if (
      previous_logo_path
      and previous_logo_path != logo_path
      and _path_is_inside(
          previous_logo_path, _logo_directory(upload_base_dir, company_id)
      )
  ):
    try:
      os.remove(previous_logo_path)
    except FileNotFoundError:
      pass
    except OSError:
      logger.exception(
          "Could not remove previous company logo %s", previous_logo_path
      )


def get_company_logo(
    company_id: str, upload_base_dir: str
) -> tuple[str, str]:
  company = get_company(company_id)
  logo_path = company.logo_path if company else None
  if (
      not logo_path
      or not _path_is_inside(
          logo_path, _logo_directory(upload_base_dir, company_id)
      )
      or not os.path.isfile(logo_path)
  ):
    raise ServiceError("Company logo not found.", 404)

  try:
    with open(logo_path, "rb") as logo_file:
      content_type = _detect_logo_type(
          logo_file.read(MAX_COMPANY_LOGO_BYTES + 1)
      )[1]
  except ServiceError as exc:
    raise ServiceError("Stored company logo is invalid.", 500) from exc
  except OSError as exc:
    raise ServiceError("Could not read the company logo.", 500) from exc
  return logo_path, content_type


def delete_company_logo(company_id: str, upload_base_dir: str) -> None:
  company = get_company(company_id)
  if company is None:
    raise ServiceError("Company not found.", 404)
  if not company.logo_path:
    raise ServiceError("Company logo not found.", 404)

  logo_path = company.logo_path
  company.logo_path = None
  try:
    db.session.commit()
  except SQLAlchemyError as exc:
    db.session.rollback()
    raise ServiceError("Could not remove the company logo.", 500) from exc

  if _path_is_inside(
      logo_path, _logo_directory(upload_base_dir, company_id)
  ):
    try:
      os.remove(logo_path)
    except FileNotFoundError:
      pass
    except OSError:
      logger.exception("Could not remove company logo %s", logo_path)


def list_company_users(company_id: str) -> list[User]:
  return (
      User.query.filter_by(company_id=company_id)
      .order_by(User.id.asc())
      .all()
  )


def _company_user(company_id: str, user_id: str) -> User | None:
  return User.query.filter_by(id=user_id, company_id=company_id).first()


def create_company_user(
    company_id: str,
    name: str,
    last_name: str,
    email: str,
    password: str,
    role_ids: list[int],
) -> User:
  if not name or not last_name or not email or not password:
    raise ServiceError("Please complete all required fields.")
  if User.query.filter_by(email=email).first():
    raise ServiceError("An account with this email already exists.")

  company = get_company(company_id)
  if company is None:
    raise ServiceError("Company not found.", 404)
  roles = _company_roles(company, role_ids)

  user = User(
      name=name,
      last_name=last_name,
      email=email,
      company_id=company_id,
      roles=roles,
  )
  user.set_password(password)
  db.session.add(user)
  db.session.commit()
  logger.info("Added user '%s' to company %s", user.email, company_id)
  return user


def update_company_user(
    company_id: str,
    user_id: str,
    name: str | None = None,
    last_name: str | None = None,
    email: str | None = None,
    password: str | None = None,
    role_ids: list[int] | None = None,
) -> User:
  user = _company_user(company_id, user_id)
  if user is None:
    raise ServiceError("User not found in this company.", 404)
  if role_ids is not None:
    roles = _company_roles(user.company, role_ids)
    if (
        _has_admin_role(user)
        and not any(role.name == "Admin" for role in roles)
        and _company_admin_count(company_id) <= 1
    ):
      raise ServiceError("A company must have at least one Admin.")
  else:
    roles = None
  if all(
      value is None
      for value in (name, last_name, email, password)
  ) and role_ids is None:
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
  if roles is not None:
    user.roles = roles

  db.session.commit()
  return user


def delete_company_user(
    company_id: str, user_id: str, acting_user_id: str
) -> None:
  user = _company_user(company_id, user_id)
  if user is None:
    raise ServiceError("User not found in this company.", 404)
  if user.id == acting_user_id:
    raise ServiceError("You cannot delete your own account.")
  if _has_admin_role(user) and _company_admin_count(company_id) <= 1:
    raise ServiceError("A company must have at least one Admin.")

  db.session.delete(user)
  db.session.commit()
  logger.info("Removed user %s from company %s", user_id, company_id)


def _company_roles(company: Company, role_ids: list[int]) -> list[Role]:
  if not isinstance(role_ids, list) or not role_ids:
    raise ServiceError("At least one role must be selected.")
  if any(
      not isinstance(role_id, int) or isinstance(role_id, bool)
      for role_id in role_ids
  ):
    raise ServiceError("Role IDs must be integers.")
  if len(set(role_ids)) != len(role_ids):
    raise ServiceError("Duplicate role IDs are not allowed.")

  roles = (
      Role.query.join(Role.entity_types)
      .filter(
          Role.id.in_(role_ids),
          EntityType.id == company.entity_type_id,
      )
      .all()
  )
  if len(roles) != len(role_ids):
    raise ServiceError("Select roles available to this company.")
  return roles


def _has_admin_role(user: User) -> bool:
  return any(role.name == "Admin" for role in user.roles)


def _company_admin_count(company_id: str) -> int:
  return (
      User.query.filter(
          User.company_id == company_id,
          User.roles.any(Role.name == "Admin"),
      )
      .count()
  )
