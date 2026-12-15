from datetime import datetime, timezone
from functools import wraps
import json
import logging
import os
import re

from ai_client import AIClientError
from flask import jsonify, session
from models import Project, db

logger = logging.getLogger(__name__)


def api_login_required(view_func):
  @wraps(view_func)
  def wrapped(*args, **kwargs):
    if not session.get("user"):
      return jsonify({"error": "Authentication required."}), 401
    return view_func(*args, **kwargs)

  return wrapped


def iso_utc(value: datetime) -> str:
  if value.tzinfo is None:
    value = value.replace(tzinfo=timezone.utc)
  return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def coerce_processed_report(raw: str):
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


def customer_from_report(value) -> tuple[str | None, str | None]:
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


def path_is_inside(path: str, root: str) -> bool:
  try:
    real_path = os.path.realpath(path)
    real_root = os.path.realpath(root)
    return os.path.commonpath([real_path, real_root]) == real_root
  except ValueError:
    return False


def owned_project(project_id: str) -> Project | None:
  if not str(project_id).isdigit():
    return None
  user = session["user"]
  return Project.query.filter_by(
      id=int(project_id), user_id=user["id"]
  ).first()


def apply_processed_report(project: Project, source_path: str, ai_client) -> None:
  try:
    raw = ai_client.process_file_path(source_path)
  except AIClientError as exc:
    logger.error(
        "Project %s report processing failed: %s", project.id, exc
    )
    return

  processed = coerce_processed_report(raw)
  customer_name, customer_address = customer_from_report(processed)
  project.processed_report_json = json.dumps(processed)
  if customer_name:
    project.customer_name = customer_name
  if customer_address:
    project.customer_address = customer_address
  db.session.commit()
