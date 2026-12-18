from datetime import datetime, timezone
import json

from models import Project


def iso_utc(value: datetime) -> str:
  if value.tzinfo is None:
    value = value.replace(tzinfo=timezone.utc)
  return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def project_to_dict(project: Project, include_processed: bool = False) -> dict:
  payload = {
      "id": project.id,
      "name": project.name,
      "created_at": iso_utc(project.created_at),
      "customer_name": project.customer_name,
      "customer_address": project.customer_address,
      "report_file_name": project.report_file_name,
      "report_url": f"/api/projects/{project.id}/report",
  }
  if include_processed:
    processed = None
    if project.processed_report_json:
      try:
        processed = json.loads(project.processed_report_json)
      except json.JSONDecodeError:
        processed = {"text": project.processed_report_json}
    payload["processed_report"] = processed
  return payload
