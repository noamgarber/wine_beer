import json
import logging
from uuid import UUID

from flask import (
    Blueprint,
    current_app,
    jsonify,
    request,
    send_file,
    send_from_directory,
    session,
)
from werkzeug.exceptions import RequestEntityTooLarge

from integrations.ai_client import AIClientError
from services.files import FileManager, FileManagerError
from services import ServiceError
from services.auth import authenticate_user, get_user, list_roles
from services.companies import (
    MAX_COMPANY_LOGO_BYTES,
    create_company_user,
    delete_company_logo,
    delete_company_user,
    get_company_logo,
    get_company as get_company_by_id,
    list_entity_types,
    list_company_users,
    register_company_admin,
    save_company_logo,
    update_company_settings,
    update_company_user,
)
from services.projects import ProjectService
from .decorators import (
    api_login_required,
    company_admin_required,
    remediator_company_required,
)
from .serializers import (
    company_to_dict,
    entity_type_to_dict,
    project_file_to_dict,
    project_company_to_dict,
    project_to_dict,
    estimate_to_dict,
    user_to_dict,
)

logger = logging.getLogger(__name__)


def _json_object() -> dict | None:
  data = request.get_json(silent=True)
  return data if isinstance(data, dict) else None


def _string_value(
    data: dict,
    key: str,
    *,
    default: str = "",
    strip: bool = True,
    lowercase: bool = False,
) -> str:
  value = data.get(key, default)
  if not isinstance(value, str):
    raise ServiceError(f"{key} must be a string.")
  if strip:
    value = value.strip()
  if lowercase:
    value = value.lower()
  return value


def _role_ids_value(data: dict) -> list[int]:
  value = data.get("role_ids")
  if not isinstance(value, list) or any(
      not isinstance(role_id, int) or isinstance(role_id, bool)
      for role_id in value
  ):
    raise ServiceError("role_ids must be an array of integer IDs.")
  return value


def create_api_blueprint(
    file_manager: FileManager,
    project_service: ProjectService,
) -> Blueprint:
  api_blueprint = Blueprint("api", __name__, url_prefix="/api")

  @api_blueprint.get("/user")
  def get_current_user():
    session_user = session.get("user")
    if not session_user:
      return jsonify({"authenticated": False, "user": None}), 401

    user = get_user(session_user["id"])
    if user is None:
      session.pop("user", None)
      return jsonify({"authenticated": False, "user": None}), 401

    session["user"] = user_to_dict(user)
    return jsonify({"authenticated": True, "user": session["user"]}), 200

  @api_blueprint.get("/company")
  @api_login_required
  def get_current_company():
    user = session["user"]
    company = get_company_by_id(user["company"]["id"])
    if company is None:
      return jsonify({"error": "Company not found."}), 404
    return jsonify({"company": company_to_dict(company)}), 200

  @api_blueprint.patch("/company")
  @api_login_required
  @company_admin_required
  def edit_current_company():
    data = _json_object()
    if data is None:
      return jsonify({"error": "A JSON object is required."}), 400
    try:
      company = update_company_settings(
          session["user"]["company"]["id"], data
      )
    except ServiceError as exc:
      return jsonify({"error": str(exc)}), exc.status_code
    return jsonify({"company": company_to_dict(company)}), 200

  @api_blueprint.post("/company/logo")
  @api_login_required
  @company_admin_required
  def upload_company_logo():
    request.max_content_length = MAX_COMPANY_LOGO_BYTES + 64 * 1024
    try:
      logo = request.files.get("logo")
    except RequestEntityTooLarge:
      return jsonify({"error": "Logo must be 5 MB or smaller."}), 413
    try:
      save_company_logo(
          session["user"]["company"]["id"],
          logo,
          current_app.config["UPLOAD_BASE_DIR"],
      )
    except ServiceError as exc:
      return jsonify({"error": str(exc)}), exc.status_code
    return jsonify({"logo_url": "/api/company/logo"}), 200

  @api_blueprint.get("/company/logo")
  @api_login_required
  def get_current_company_logo():
    try:
      logo_path, content_type = get_company_logo(
          session["user"]["company"]["id"],
          current_app.config["UPLOAD_BASE_DIR"],
      )
    except ServiceError as exc:
      return jsonify({"error": str(exc)}), exc.status_code
    response = send_file(
        logo_path,
        mimetype=content_type,
        as_attachment=False,
        conditional=True,
        max_age=0,
    )
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response

  @api_blueprint.delete("/company/logo")
  @api_login_required
  @company_admin_required
  def remove_company_logo():
    try:
      delete_company_logo(
          session["user"]["company"]["id"],
          current_app.config["UPLOAD_BASE_DIR"],
      )
    except ServiceError as exc:
      return jsonify({"error": str(exc)}), exc.status_code
    return jsonify({"deleted": True}), 200

  @api_blueprint.get("/company/users")
  @api_login_required
  @company_admin_required
  def get_company_users():
    company_id = session["user"]["company"]["id"]
    users = list_company_users(company_id)
    return jsonify({
        "users": [
            user_to_dict(user, include_company=False) for user in users
        ]
    }), 200

  @api_blueprint.post("/company/users")
  @api_login_required
  @company_admin_required
  def add_company_user():
    data = _json_object()
    if data is None:
      return jsonify({"error": "A JSON object is required."}), 400

    try:
      user = create_company_user(
          company_id=session["user"]["company"]["id"],
          name=_string_value(data, "name"),
          last_name=_string_value(data, "last_name"),
          email=_string_value(data, "email", lowercase=True),
          password=_string_value(data, "password", strip=False),
          role_ids=_role_ids_value(data),
      )
    except ServiceError as exc:
      return jsonify({"error": str(exc)}), exc.status_code
    return jsonify({
        "user": user_to_dict(user, include_company=False)
    }), 201

  @api_blueprint.patch("/company/users/<uuid:user_id>")
  @api_login_required
  @company_admin_required
  def edit_company_user(user_id: UUID):
    user_id = str(user_id)
    data = _json_object()
    if data is None:
      return jsonify({"error": "A JSON object is required."}), 400

    try:
      name = (
          _string_value(data, "name") if "name" in data else None
      )
      last_name = (
          _string_value(data, "last_name")
          if "last_name" in data
          else None
      )
      email = (
          _string_value(data, "email", lowercase=True)
          if "email" in data
          else None
      )
      password = (
          _string_value(data, "password", strip=False)
          if "password" in data
          else None
      )
      user = update_company_user(
          company_id=session["user"]["company"]["id"],
          user_id=user_id,
          name=name,
          last_name=last_name,
          email=email,
          password=password,
          role_ids=(
              _role_ids_value(data) if "role_ids" in data else None
          ),
      )
    except ServiceError as exc:
      return jsonify({"error": str(exc)}), exc.status_code
    return jsonify({
        "user": user_to_dict(user, include_company=False)
    }), 200

  @api_blueprint.delete("/company/users/<uuid:user_id>")
  @api_login_required
  @company_admin_required
  def remove_company_user(user_id: UUID):
    user_id = str(user_id)
    try:
      delete_company_user(
          company_id=session["user"]["company"]["id"],
          user_id=user_id,
          acting_user_id=session["user"]["id"],
      )
    except ServiceError as exc:
      return jsonify({"error": str(exc)}), exc.status_code
    return jsonify({"deleted": True}), 200

  @api_blueprint.post("/login")
  def api_login():
    if session.get("user"):
      return jsonify({"authenticated": True}), 200

    data = _json_object()
    if data is None:
      return jsonify({"error": "A JSON object is required."}), 400

    try:
      email = _string_value(data, "email", lowercase=True)
      password = _string_value(data, "password", strip=False)
    except ServiceError as exc:
      return jsonify({"error": str(exc)}), exc.status_code

    user = authenticate_user(email, password)
    if user:
      session["user"] = user_to_dict(user)
      return jsonify({"authenticated": True}), 200
    return jsonify({"error": "Invalid email or password."}), 401

  @api_blueprint.get("/roles")
  def api_roles():
    entity_type_code = request.args.get("entity_type_code")
    if not entity_type_code:
      session_user = session.get("user")
      if session_user:
        entity_type_code = (
            session_user["company"]["entity_type"]["code"]
        )
    if not entity_type_code:
      return jsonify({
          "error": "entity_type_code is required when not authenticated."
      }), 400
    try:
      roles = list_roles(entity_type_code.strip().lower())
    except ServiceError as exc:
      return jsonify({"error": str(exc)}), exc.status_code
    return jsonify({
        "roles": [
            {
                "id": role.id,
                "name": role.name,
                "description": role.description,
            }
            for role in roles
        ]
    }), 200

  @api_blueprint.get("/entity-types")
  def api_entity_types():
    entity_types = list_entity_types()
    return jsonify({
        "entity_types": [
            entity_type_to_dict(entity_type)
            for entity_type in entity_types
        ]
    }), 200

  @api_blueprint.post("/register")
  def api_register():
    if session.get("user"):
      return jsonify({"error": "You are already logged in."}), 400

    data = _json_object()
    if data is None:
      return jsonify({"error": "A JSON object is required."}), 400

    try:
      name = _string_value(data, "name")
      last_name = _string_value(data, "last_name")
      email = _string_value(data, "email", lowercase=True)
      password = _string_value(data, "password", strip=False)
      company_name = _string_value(data, "company_name")
      entity_type_code = _string_value(
          data, "entity_type_code", lowercase=True
      )
      company = register_company_admin(
          company_name, entity_type_code, name, last_name, email, password
      )
    except ServiceError as exc:
      return jsonify({"error": str(exc)}), exc.status_code
    return jsonify({
        "registered": True,
        "company": company_to_dict(company),
    }), 201

  @api_blueprint.post("/logout")
  @api_login_required
  def api_logout():
    session.pop("user", None)
    return jsonify({"authenticated": False}), 200

  @api_blueprint.get("/projects")
  @api_login_required
  def list_projects():
    user = session["user"]
    projects = project_service.list_projects(user["company"]["id"])
    return jsonify({
        "projects": [project_to_dict(project) for project in projects]
    }), 200

  @api_blueprint.post("/projects")
  @api_login_required
  def create_project():
    user = session["user"]
    if request.is_json:
      data = _json_object()
      if data is None:
        return jsonify({"error": "A JSON object is required."}), 400
      try:
        name = _string_value(data, "name")
      except ServiceError as exc:
        return jsonify({"error": str(exc)}), exc.status_code
    else:
      name = (request.form.get("name") or "").strip()
    report = request.files.get("report")
    try:
      project = project_service.create_project(
          user["company"]["id"], name, report
      )
    except ServiceError as exc:
      return jsonify({"error": str(exc)}), exc.status_code
    except FileManagerError as exc:
      return jsonify({"error": str(exc)}), 400
    logger.info(
        "User '%s' created project %s '%s'",
        user["email"],
        project.id,
        project.name,
    )
    return jsonify({
        "project": project_to_dict(project),
        "files": [
            project_file_to_dict(file)
            for file in file_manager.list_project_files(
                user["company"]["id"], project.id
            )
        ],
    }), 201

  @api_blueprint.get("/projects/<uuid:project_id>")
  @api_login_required
  def get_project(project_id: UUID):
    project_id = str(project_id)
    project = project_service.get_project_for_company(
        session["user"]["company"]["id"], project_id
    )
    if project is None:
      return jsonify({"error": "Project not found."}), 404
    return jsonify({
        "project": project_to_dict(project),
    }), 200

  @api_blueprint.get("/projects/<uuid:project_id>/estimates")
  @api_login_required
  def list_project_estimates(project_id: UUID):
    try:
      estimates = project_service.list_estimates(
          session["user"]["company"]["id"], str(project_id)
      )
    except ServiceError as exc:
      return jsonify({"error": str(exc)}), exc.status_code
    return jsonify({
        "estimates": [estimate_to_dict(estimate) for estimate in estimates]
    }), 200

  @api_blueprint.get(
      "/projects/<uuid:project_id>/estimates/<uuid:estimate_id>"
  )
  @api_login_required
  def get_project_estimate(project_id: UUID, estimate_id: UUID):
    try:
      estimate = project_service.get_estimate(
          session["user"]["company"]["id"],
          str(project_id),
          str(estimate_id),
      )
    except ServiceError as exc:
      return jsonify({"error": str(exc)}), exc.status_code
    return jsonify({"estimate": estimate_to_dict(estimate)}), 200

  @api_blueprint.post("/projects/<uuid:project_id>/estimates")
  @api_login_required
  def save_project_estimate(project_id: UUID):
    company_id = session["user"]["company"]["id"]
    project_id = str(project_id)
    if request.is_json:
      data = _json_object()
      if data is None:
        return jsonify({"error": "A JSON object is required."}), 400
      estimate_id = data.get("id")
      scope_of_work = data.get("scope_of_work")
      status = data.get("status")
      html = data.get("html")
    else:
      data = request.form
      estimate_id = data.get("id")
      scope_raw = data.get("scope_of_work")
      scope_of_work = None
      if scope_raw is not None:
        try:
          scope_of_work = json.loads(scope_raw)
        except json.JSONDecodeError:
          return jsonify({"error": "scope_of_work must be valid JSON."}), 400
      status = data.get("status")
      html = data.get("html")

    if estimate_id is not None and (
        not isinstance(estimate_id, str) or not estimate_id.strip()
    ):
      return jsonify({"error": "id must be a non-empty string."}), 400
    if status is not None and not isinstance(status, str):
      return jsonify({"error": "status must be a string."}), 400
    if html is not None and not isinstance(html, str):
      return jsonify({"error": "html must be a string."}), 400
    try:
      estimate = project_service.save_estimate(
          company_id,
          project_id,
          estimate_id=estimate_id,
          scope_of_work=scope_of_work,
          status=status,
          html=html,
      )
    except ServiceError as exc:
      return jsonify({"error": str(exc)}), exc.status_code
    except FileManagerError as exc:
      return jsonify({"error": str(exc)}), exc.status_code
    return jsonify({"estimate": estimate_to_dict(estimate)}), 200

  @api_blueprint.get(
      "/projects/<uuid:project_id>/scope-of-work"
  )
  @api_login_required
  @remediator_company_required
  def get_project_scope_of_work(project_id: UUID):
    project_id = str(project_id)
    company_id = session["user"]["company"]["id"]
    if project_service.get_project_for_company(company_id, project_id) is None:
      return jsonify({"error": "Project not found."}), 404
    return jsonify(
        project_service.get_mock_scope_of_work(project_id)
    ), 200

  @api_blueprint.post(
      "/projects/<uuid:project_id>/scope-of-work"
  )
  @api_login_required
  @remediator_company_required
  def submit_project_scope_of_work(project_id: UUID):
    project_id = str(project_id)
    company_id = session["user"]["company"]["id"]
    if project_service.get_project_for_company(company_id, project_id) is None:
      return jsonify({"error": "Project not found."}), 404
    if not isinstance(request.get_json(silent=True), dict):
      return jsonify({"error": "A JSON object is required."}), 400
    return "", 200

  @api_blueprint.get("/projects/<uuid:project_id>/companies")
  @api_login_required
  def get_project_companies(project_id: UUID):
    project_id = str(project_id)
    project = project_service.get_project_for_company(
        session["user"]["company"]["id"], project_id
    )
    if project is None:
      return jsonify({"error": "Project not found."}), 404
    return jsonify({
        "companies": [
            project_company_to_dict(company)
            for company in sorted(
                project.companies, key=lambda company: company.name
            )
        ]
    }), 200

  @api_blueprint.get(
      "/projects/<uuid:project_id>/available-companies"
  )
  @api_login_required
  @company_admin_required
  def get_available_project_companies(project_id: UUID):
    project_id = str(project_id)
    try:
      companies = project_service.list_available_companies(
          session["user"]["company"]["id"], project_id
      )
    except ServiceError as exc:
      return jsonify({"error": str(exc)}), exc.status_code
    return jsonify({
        "companies": [
            project_company_to_dict(company) for company in companies
        ]
    }), 200

  @api_blueprint.post("/projects/<uuid:project_id>/companies")
  @api_login_required
  @company_admin_required
  def add_project_company(project_id: UUID):
    project_id = str(project_id)
    data = _json_object()
    if data is None:
      return jsonify({"error": "A JSON object is required."}), 400
    try:
      invited_company_id = _string_value(data, "company_id")
      project = project_service.add_company_to_project(
          session["user"]["company"]["id"],
          project_id,
          invited_company_id,
      )
    except ServiceError as exc:
      return jsonify({"error": str(exc)}), exc.status_code
    return jsonify({
        "companies": [
            project_company_to_dict(company)
            for company in sorted(
                project.companies, key=lambda company: company.name
            )
        ]
    }), 200

  @api_blueprint.get("/projects/<uuid:project_id>/files")
  @api_login_required
  def list_project_files(project_id: UUID):
    project_id = str(project_id)
    company_id = session["user"]["company"]["id"]
    project = project_service.get_project_for_company(company_id, project_id)
    if project is None:
      return jsonify({"error": "Project not found."}), 404
    files = file_manager.list_project_files(company_id, project_id)
    return jsonify({
        "files": [project_file_to_dict(file) for file in files]
    }), 200

  @api_blueprint.post("/projects/<uuid:project_id>/files")
  @api_login_required
  def upload_project_file(project_id: UUID):
    project_id = str(project_id)
    company_id = session["user"]["company"]["id"]
    project = project_service.get_project_for_company(company_id, project_id)
    if project is None:
      return jsonify({"error": "Project not found."}), 404
    try:
      project_file = file_manager.save_uploaded_file(
          company_id, project_id, request.files.get("file")
      )
    except FileManagerError as exc:
      return jsonify({"error": str(exc)}), 400
    return jsonify({"file": project_file_to_dict(project_file)}), 201

  @api_blueprint.delete(
      "/projects/<uuid:project_id>/files/<uuid:file_id>"
  )
  @api_login_required
  @company_admin_required
  def delete_project_file(project_id: UUID, file_id: UUID):
    try:
      file_manager.delete_project_file(
          session["user"]["company"]["id"],
          str(project_id),
          str(file_id),
      )
    except FileManagerError as exc:
      return jsonify({"error": str(exc)}), exc.status_code
    return jsonify({"deleted": True}), 200

  @api_blueprint.post(
      "/projects/<uuid:project_id>/files/<uuid:file_id>/process"
  )
  @api_login_required
  def process_project_file(project_id: UUID, file_id: UUID):
    project_id = str(project_id)
    file_id = str(file_id)
    company_id = session["user"]["company"]["id"]
    if project_service.get_project_for_company(company_id, project_id) is None:
      return jsonify({"error": "Project not found."}), 404
    try:
      project_file = project_service.process_file(
          company_id, project_id, file_id
      )
    except FileManagerError as exc:
      return jsonify({"error": str(exc)}), 404
    except AIClientError as exc:
      logger.error("Project file processing failed for %s: %s", file_id, exc)
      return jsonify({"error": f"Processing failed: {exc}"}), 400
    return jsonify({"file": project_file_to_dict(project_file)}), 200

  @api_blueprint.get(
      "/projects/<uuid:project_id>/files/<uuid:file_id>/source"
  )
  @api_login_required
  def get_project_source_file(project_id: UUID, file_id: UUID):
    project_id = str(project_id)
    file_id = str(file_id)
    company_id = session["user"]["company"]["id"]
    if project_service.get_project_for_company(company_id, project_id) is None:
      return jsonify({"error": "Project not found."}), 404
    try:
      source_dir, source_name = file_manager.resolve_source_file(
          company_id, project_id, file_id
      )
    except FileManagerError as exc:
      return jsonify({"error": str(exc)}), 404
    return send_from_directory(
        source_dir, source_name, as_attachment=False
    )

  @api_blueprint.get(
      "/projects/<uuid:project_id>/files/<uuid:file_id>/download"
  )
  @api_login_required
  def download_project_file(project_id: UUID, file_id: UUID):
    project_id = str(project_id)
    file_id = str(file_id)
    company_id = session["user"]["company"]["id"]
    if project_service.get_project_for_company(company_id, project_id) is None:
      return jsonify({"error": "Project not found."}), 404
    try:
      processed_dir, processed_name = file_manager.resolve_download_file(
          company_id, project_id, file_id
      )
    except FileManagerError as exc:
      return jsonify({"error": str(exc)}), 404
    return send_from_directory(
        processed_dir, processed_name, as_attachment=True
    )

  return api_blueprint
