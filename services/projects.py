import json
import logging
import os
import re

from integrations.ai_client import AIClient, AIClientError
from models import Project, db
from werkzeug.utils import secure_filename

from . import ServiceError

logger = logging.getLogger(__name__)


def _coerce_processed_report(raw: str):
  """Return a JSON value. Plain text is wrapped so it is not a JSON string."""
  text = raw.strip()
  fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL)
  if fenced:
    text = fenced.group(1).strip()

  try:
    value = json.loads(text)
  except json.JSONDecodeError:
    return {"text": raw.strip()}

  if isinstance(value, str):
    try:
      inner = json.loads(value)
    except json.JSONDecodeError:
      return {"text": value}
    if isinstance(inner, (dict, list)):
      return inner
    return {"text": value}
  return value


def _clean_text(value) -> str | None:
  if not isinstance(value, str):
    return None
  cleaned = value.strip()
  return cleaned or None


def _customer_from_report(value) -> tuple[str | None, str | None]:
  if not isinstance(value, dict):
    return None, None
  name = _clean_text(
      value.get("customer_name")
      or value.get("client_name")
      or value.get("client")
  )
  address = _clean_text(
      value.get("customer_address")
      or value.get("property_address")
      or value.get("address")
  )
  return name, address


def _path_is_inside(path: str, root: str) -> bool:
  try:
    real_path = os.path.realpath(path)
    real_root = os.path.realpath(root)
    return os.path.commonpath([real_path, real_root]) == real_root
  except ValueError:
    return False


def _apply_processed_report(
    project: Project, source_path: str, ai_client: AIClient
) -> None:
  try:
    raw = ai_client.process_file_path(source_path)
  except AIClientError as exc:
    logger.error("Project %s report processing failed: %s", project.id, exc)
    return

  processed = _coerce_processed_report(raw)
  customer_name, customer_address = _customer_from_report(processed)
  project.processed_report_json = json.dumps(processed)
  if customer_name:
    project.customer_name = customer_name
  if customer_address:
    project.customer_address = customer_address
  db.session.commit()


class ProjectService:
  def __init__(self, upload_base_dir: str, ai_client: AIClient) -> None:
    self.upload_base_dir = upload_base_dir
    self.ai_client = ai_client

  def list_projects(self, user_id: int) -> list[Project]:
    return (
        Project.query.filter_by(user_id=user_id)
        .order_by(Project.created_at.desc(), Project.id.desc())
        .all()
    )

  def create_project(self, user_id: int, name: str, report) -> Project:
    name = name.strip()
    if not name or report is None or not report.filename:
      raise ServiceError("A project name and report file are required.")
    if len(name) > 200:
      raise ServiceError("Project name must be 200 characters or fewer.")

    safe_name = secure_filename(report.filename)
    if not safe_name:
      raise ServiceError("Invalid file name.")

    project = Project(
        user_id=user_id,
        name=name,
        report_file_name=safe_name,
        report_path="",
    )
    db.session.add(project)
    try:
      db.session.flush()
      dest_dir = os.path.join(
          self.upload_base_dir,
          str(user_id),
          "projects",
          str(project.id),
      )
      os.makedirs(dest_dir, exist_ok=True)
      dest_path = os.path.join(dest_dir, safe_name)
      report.save(dest_path)
      project.report_path = dest_path
      db.session.commit()
    except OSError as exc:
      db.session.rollback()
      logger.error("Failed to store project report: %s", exc)
      raise ServiceError("Could not store the report file.") from exc

    _apply_processed_report(project, project.report_path, self.ai_client)
    return project

  def get_owned_project(self, user_id: int, project_id: str) -> Project | None:
    if not str(project_id).isdigit():
      return None
    return Project.query.filter_by(
        id=int(project_id), user_id=user_id
    ).first()

  def get_project_report(
      self, user_id: int, project_id: str
  ) -> Project | None:
    project = self.get_owned_project(user_id, project_id)
    if (
        project is None
        or not project.report_path
        or not _path_is_inside(project.report_path, self.upload_base_dir)
        or not os.path.isfile(project.report_path)
    ):
      return None
    return project
