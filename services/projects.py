import json
import logging
import re
import uuid

from integrations.ai_client import AIClientError
from models import Company, Estimate, Project, ProjectFile, db
from sqlalchemy.exc import SQLAlchemyError

from . import ServiceError
from .files import FileManager, FileManagerError

logger = logging.getLogger(__name__)

ESTIMATE_STATUSES = (
    "draft",
    "proposed",
    "changes_requested",
    "approved",
    "declined",
    "superseded",
)


class EstimateStatusError(ServiceError):
  pass


def _normalize_estimate_status(status: str | None) -> str | None:
  if status is None:
    return None
  if not isinstance(status, str):
    raise EstimateStatusError("status must be a string.")
  status = status.strip().lower()
  if not status:
    raise EstimateStatusError("status cannot be empty.")
  if status not in ESTIMATE_STATUSES:
    raise EstimateStatusError("Invalid estimate status.")
  return status


MOCK_SCOPE_OF_WORK = {
    "notes": [
      "some fake notes about the scope of work for this project. This is just a mock example and not real data."
    ],
    "scopes": [
        {
            "name": "Main Floor Living Room Window",
            "notes": (
                "As no demolition of building materials is required in this "
                "room, containment is not necessary, and HEPA air filtration "
                "may be used in place of negative air pressure."
            ),
            "items": ["HEPA vac exposed area", "SPC of window frame"],
            "links": [],
        },
        {
            "name": "Main Floor Kitchen Sink, and Lower Cabinetry",
            "notes": None,
            "items": [
                "Set up containment barrier with a window as needed",
                "Set up decon chamber as needed",
                "Set up negative pressure as needed",
                "Set up door containment if necessary",
                "Tear out baseboard and inspect",
                (
                    "Detach supply lines, garbage disposal, and p-trap under "
                    "kitchen sink if needed (Requires a licensed third-party "
                    "plumber. Not included in this scope of work.)"
                ),
                (
                    "Remove base of lower cabinet underneath sink and perform "
                    "exploratory cut up to 4 linear ft"
                ),
                "Tear out dry wall up to 4 sq ft as need",
                "HEPA vac exposed area",
                "Haul debris",
            ],
            "links": [],
        },
        {
            "name": "Main Floor Hall Bathroom",
            "notes": (
                "This area will be executed from the back of shower in the "
                "adjacent room or behind refrigerator"
            ),
            "items": [
                "Set up door containment if necessary",
                "Set up containment barrier with a window as needed",
                "Set up decon chamber as needed",
                "Set up negative pressure as needed",
                "Tear out baseboard and inspect",
                "Tear out drywall behind shower up to 4 sq ft",
                "HEPA vac exposed area",
                "Haul debris",
            ],
            "links": [],
        },
        {
            "name": "Bottom Floor Hallway",
            "notes": None,
            "items": [
                "Set up door containment if necessary",
                "Set up containment barrier with a window as needed",
                "Set up decon chamber as needed",
                "Set up negative pressure as needed",
                "Tear out baseboard and inspect",
                "Tear out carpet, carpet pad and tack stripes and dispose",
                "Tear out existing built-in cabinetry",
                "Inspect and assess metal duct in the HVAC return",
                "HEPA vac exposed area",
                "Haul debris",
            ],
            "links": [],
        },
        {
            "name": "Bottom Floor Hall Bathroom",
            "notes": None,
            "items": [
                "Set up door containment barrier with a window as needed",
                "Set up decon chamber as needed",
                "Set up negative pressure",
                (
                    "Detach supply lines, and toilet (Requires a licensed "
                    "third-party plumber. Not included in this scope of work)"
                ),
                "Remove drywall behind toilet up to 4 sq ft",
                "Tear out base board and inspect",
                "Tear out vanity/cabinetry",
                "Tear out dry wall under the sink up to 4 sq ft",
                "Tear out drywall flood cut 2 ft throughout the bathroom",
                "Tear out ceiling up to 6 sq ft above the cabinet",
                "HEPA vac exposed area",
                "Haul debris",
            ],
            "links": [],
        },
    ]
}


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


def _apply_processed_report(project: Project, file: ProjectFile, raw: str) -> None:
  processed = _coerce_processed_report(raw)
  customer_name, customer_address = _customer_from_report(processed)
  file.processed_report_json = json.dumps(processed)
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

  def list_estimates(
      self, company_id: str, project_id: str
  ) -> list[Estimate]:
    project = self.get_project_for_company(company_id, project_id)
    if project is None:
      raise ServiceError("Project not found.", 404)
    return (
        Estimate.query.filter_by(project_id=project_id)
        .order_by(Estimate.updated_at.desc(), Estimate.id.desc())
        .all()
    )

  def get_estimate(
      self, company_id: str, project_id: str, estimate_id: str
  ) -> Estimate:
    project = self.get_project_for_company(company_id, project_id)
    if project is None:
      raise ServiceError("Project not found.", 404)
    estimate = Estimate.query.filter_by(
        id=estimate_id, project_id=project_id
    ).first()
    if estimate is None:
      raise ServiceError("Estimate not found.", 404)
    return estimate

  def create_estimate(
      self,
      company_id: str,
      project_id: str,
      *,
      source_estimate_id: str | None = None,
      scope_of_work=None,
      status: str | None = None,
      html: str | None = None,
  ) -> Estimate:
    project = self.get_project_for_company(company_id, project_id)
    if project is None:
      raise ServiceError("Project not found.", 404)

    status = _normalize_estimate_status(status)

    if source_estimate_id:
      source = Estimate.query.filter_by(
          id=source_estimate_id, project_id=project_id
      ).first()
      if source is None:
        raise ServiceError("Estimate not found.", 404)
      source_status = _normalize_estimate_status(source.status)
      latest = (
          Estimate.query.filter_by(
              estimate_group_id=source.estimate_group_id
          )
          .order_by(Estimate.version.desc())
          .first()
      )
      estimate = Estimate(
          id=str(uuid.uuid4()),
          project_id=project_id,
          estimate_group_id=source.estimate_group_id,
          version=(latest.version + 1) if latest else source.version + 1,
          scope_of_work_json=source.scope_of_work_json,
          status=source_status,
          estimate_html=source.estimate_html,
      )
      if status == "draft" and source_status != "draft":
        raise ServiceError(
            "An estimate version cannot return to draft.", 409
        )
    else:
      estimate_id = str(uuid.uuid4())
      estimate = Estimate(
          id=estimate_id,
          project_id=project_id,
          estimate_group_id=estimate_id,
          version=1,
      )

    scope_of_work_json = None
    if scope_of_work is not None:
      try:
        scope_of_work_json = json.dumps(scope_of_work, allow_nan=False)
      except (TypeError, ValueError) as exc:
        raise ServiceError("scope_of_work must be JSON serializable.") from exc

    if scope_of_work_json is not None:
      estimate.scope_of_work_json = scope_of_work_json
    if status is not None:
      estimate.status = status
    if html is not None:
      estimate.estimate_html = html

    db.session.add(estimate)
    try:
      db.session.commit()
    except SQLAlchemyError:
      db.session.rollback()
      raise

    return estimate

  def update_estimate(
      self,
      company_id: str,
      project_id: str,
      estimate_id: str,
      *,
      scope_of_work=None,
      status: str | None = None,
      html: str | None = None,
  ) -> Estimate:
    estimate = self.get_estimate(company_id, project_id, estimate_id)
    if estimate.status.strip().lower() != "draft":
      raise ServiceError("Only draft estimates can be edited.", 409)

    scope_of_work_json = None
    if scope_of_work is not None:
      try:
        scope_of_work_json = json.dumps(scope_of_work, allow_nan=False)
      except (TypeError, ValueError) as exc:
        raise ServiceError(
            "scope_of_work must be JSON serializable."
        ) from exc

    status = _normalize_estimate_status(status)

    if scope_of_work_json is not None:
      estimate.scope_of_work_json = scope_of_work_json
    if status is not None:
      estimate.status = status
    if html is not None:
      estimate.estimate_html = html

    try:
      db.session.commit()
    except SQLAlchemyError:
      db.session.rollback()
      raise

    return estimate

  def delete_estimate(
      self, company_id: str, project_id: str, estimate_id: str
  ) -> None:
    estimate = self.get_estimate(company_id, project_id, estimate_id)
    if estimate.status.strip().lower() != "draft":
      raise ServiceError("Only draft estimates can be deleted.", 409)

    db.session.delete(estimate)
    try:
      db.session.commit()
    except SQLAlchemyError:
      db.session.rollback()
      raise

  def get_mock_scope_of_work(self, project_id: str) -> dict:
    return {"project_id": project_id, **MOCK_SCOPE_OF_WORK}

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
