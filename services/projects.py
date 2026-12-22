import json
import logging
import re

from integrations.ai_client import AIClientError
from models import Company, Project, ProjectFile, db

from . import ServiceError
from .files import FileManager, FileManagerError

logger = logging.getLogger(__name__)


def _coerce_processed_report(raw: str):
  """Return a JSON value. Plain text is wrapped so it is not a JSON string."""
  text = raw.strip()
  logger.info("text: " + text)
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


def _apply_processed_report(project: Project, file: ProjectFile, raw: str) -> None:
  processed = _coerce_processed_report(raw)
  customer_name, customer_address = _customer_from_report(processed)
  file.processed_report_json = json.dumps(processed)
  logger.info("name: " + customer_name + " address " + customer_address)
  if customer_name:
    project.customer_name = customer_name
  if customer_address:
    project.customer_address = customer_address


class ProjectService:
  def __init__(self, file_manager: FileManager) -> None:
    self.file_manager = file_manager

  def list_projects(self, company_id: str) -> list[Project]:
    return (
        Project.query.join(Project.companies)
        .filter(Company.id == company_id)
        .distinct()
        .order_by(Project.created_at.desc(), Project.id.desc())
        .all()
    )

  def create_project(
      self, company_id: str, name: str, report=None
  ) -> Project:
    name = name.strip()
    if not name:
      raise ServiceError("A project name is required.")
    if len(name) > 200:
      raise ServiceError("Project name must be 200 characters or fewer.")

    company = db.session.get(Company, company_id)
    if company is None:
      raise ServiceError("Company not found.", 404)

    project = Project(
        creator_company=company,
        companies=[company],
        name=name,
    )
    db.session.add(project)
    db.session.flush()

    if report is None:
      db.session.commit()
      return project

    try:
      project_file = self.file_manager.save_uploaded_file(
          company_id, project.id, report
      )
    except FileManagerError:
      db.session.rollback()
      raise

    try:
      self.process_file(company_id, project.id, project_file.id)
    except AIClientError as exc:
      logger.error(
          "Project %s initial file processing failed: %s", project.id, exc
      )
    except FileManagerError as exc:
      logger.error(
          "Project %s initial file processing failed: %s", project.id, exc
      )
    return project

  def process_file(
      self, company_id: str, project_id: str, file_id: str
  ) -> ProjectFile:
    project_file, raw = self.file_manager.process_project_file(
        company_id, project_id, file_id
    )
    _apply_processed_report(project_file.project, project_file, raw)
    db.session.commit()
    return project_file

  def get_project_for_company(
      self, company_id: str, project_id: str
  ) -> Project | None:
    return Project.query.filter(
        Project.id == project_id,
        Project.companies.any(Company.id == company_id),
    ).first()

  def list_available_companies(
      self, company_id: str, project_id: str
  ) -> list[Company]:
    if self.get_project_for_company(company_id, project_id) is None:
      raise ServiceError("Project not found.", 404)
    return (
        Company.query.filter(
            Company.id != company_id,
            ~Company.projects.any(Project.id == project_id),
        )
        .order_by(Company.name.asc(), Company.id.asc())
        .all()
    )

  def add_company_to_project(
      self, company_id: str, project_id: str, invited_company_id: str
  ) -> Project:
    project = self.get_project_for_company(company_id, project_id)
    if project is None:
      raise ServiceError("Project not found.", 404)
    invited_company = db.session.get(Company, invited_company_id)
    if invited_company is None:
      raise ServiceError("Company not found.", 404)
    if invited_company not in project.companies:
      project.companies.append(invited_company)
      db.session.commit()
    return project
