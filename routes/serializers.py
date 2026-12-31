from datetime import datetime, timezone
import json
import os

from models import Company, EntityType, Estimate, Project, ProjectFile, User


def entity_type_to_dict(entity_type: EntityType) -> dict:
  return {
      "id": entity_type.id,
      "code": entity_type.code,
      "name": entity_type.name,
      "enabled": entity_type.enabled,
  }


def company_to_dict(company: Company) -> dict:
  result = {
      "id": company.id,
      "name": company.name,
      "entity_type": entity_type_to_dict(company.entity_type),
      "address": {
          "line_1": company.address_line_1,
          "line_2": company.address_line_2,
          "city": company.city,
          "region": company.region,
          "postal_code": company.postal_code,
          "country": company.country,
      },
      "phone": company.phone,
      "contact_email": company.contact_email,
      "registration_id": company.registration_id,
      "logo_url": (
          "/api/company/logo"
          if company.logo_path
          else None
      ),
  }
  if company.entity_type.code == "remediator":
    result["remediator_estimate_introduction"] = (
        company.remediator_estimate_introduction
    )
    result["remediator_estimate_notes"] = (
        company.remediator_estimate_notes
    )
    result["remediator_general_comments"] = (
        company.remediator_general_comments
    )
  return result


def user_to_dict(user: User, include_company: bool = True) -> dict:
  result = {
      "id": user.id,
      "name": user.name,
      "last_name": user.last_name,
      "email": user.email,
      "roles": [
          role.id for role in sorted(user.roles, key=lambda role: role.name)
      ],
  }
  if include_company:
    result["company"] = company_to_dict(user.company)
  return result


def iso_utc(value: datetime) -> str:
  if value.tzinfo is None:
    value = value.replace(tzinfo=timezone.utc)
  return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def project_to_dict(project: Project) -> dict:
  return {
      "id": project.id,
      "companies": [
          project_company_to_dict(company)
          for company in sorted(
              project.companies, key=lambda company: company.name
          )
      ],
      "name": project.name,
      "created_at": iso_utc(project.created_at),
      "customer_name": project.customer_name,
      "customer_address": project.customer_address,
  }


def project_company_to_dict(company: Company) -> dict:
  return {
      "id": company.id,
      "name": company.name,
      "entity_type": {
          "id": company.entity_type.id,
          "code": company.entity_type.code,
          "name": company.entity_type.name,
      },
  }


def project_file_to_dict(project_file: ProjectFile) -> dict:
  output_name = None
  if (
      project_file.processed_file_path
      and os.path.isfile(project_file.processed_file_path)
  ):
    output_name = os.path.basename(project_file.processed_file_path)

  processed_report = None
  if project_file.processed_report_json:
    try:
      processed_report = json.loads(project_file.processed_report_json)
    except json.JSONDecodeError:
      processed_report = {"text": project_file.processed_report_json}

  return {
      "id": project_file.id,
      "project_id": project_file.project_id,
      "name": project_file.file_name,
      "created_at": iso_utc(project_file.created_at),
      "output_name": output_name,
      "source_url": (
          f"/api/projects/{project_file.project_id}/files/"
          f"{project_file.id}/source"
      ),
      "download_url": (
          f"/api/projects/{project_file.project_id}/files/"
          f"{project_file.id}/download"
          if output_name
          else None
      ),
      "processed_report": processed_report,
  }


def estimate_to_dict(estimate: Estimate) -> dict:
  scope_of_work = None
  if estimate.scope_of_work_json:
    try:
      scope_of_work = json.loads(estimate.scope_of_work_json)
    except json.JSONDecodeError:
      scope_of_work = {"text": estimate.scope_of_work_json}
  return {
      "id": estimate.id,
      "project_id": estimate.project_id,
      "scope_of_work": scope_of_work,
      "status": estimate.status,
      "html": estimate.estimate_html,
      "estimate_group_id": estimate.estimate_group_id,
      "version": estimate.version,
      "created_at": iso_utc(estimate.created_at),
      "updated_at": iso_utc(estimate.updated_at),
  }
