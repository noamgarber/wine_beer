import logging
import mimetypes
import os

from ai_client import AIClient, AIClientError
from app_helpers import (
    apply_processed_report,
    owned_project,
    path_is_inside,
    project_to_dict,
)
from file_manager import FileManager, FileManagerError
from flask import (
    Blueprint,
    current_app,
    jsonify,
    request,
    send_file,
    send_from_directory,
    session,
)
from models import Project, Role, User, db
from .decorators import api_login_required
from werkzeug.utils import secure_filename

logger = logging.getLogger(__name__)


def create_api_blueprint(
    file_manager: FileManager, ai_client: AIClient
) -> Blueprint:
  api_blueprint = Blueprint("api", __name__, url_prefix="/api")

  @api_blueprint.get("/user")
  def get_current_user():
    user = session.get("user")
    if not user:
      return jsonify({"authenticated": False, "user": None}), 401

    return jsonify({"authenticated": True, "user": user}), 200

  @api_blueprint.get("/files")
  @api_login_required
  def get_files():
    user = session.get("user")
    if not user:
      return jsonify({"authenticated": False}), 401
    return jsonify(file_manager.list_user_files(user["id"])), 200

  @api_blueprint.post("/login")
  def api_login():
    if session.get("user"):
      return jsonify({"authenticated": True}), 200

    data = request.get_json(silent=True) or {}
    email = data.get("email", "").strip().lower()
    password = data.get("password", "")

    user = User.query.filter_by(email=email).first()
    if user and user.check_password(password):
      session["user"] = {
          "id": user.id,
          "name": user.name,
          "last_name": user.last_name,
          "email": user.email,
          "role": user.role.name,
      }
      logger.info("User '%s' logged in", user.email)
      return jsonify({"authenticated": True}), 200
    return jsonify({"error": "Invalid email or password."}), 401

  @api_blueprint.get("/roles")
  def api_roles():
    roles = Role.query.order_by(Role.name.asc()).all()
    return jsonify([{"id": role.id, "name": role.name} for role in roles]), 200

  @api_blueprint.post("/register")
  def api_register():
    if session.get("user"):
      return jsonify({"error": "You are already logged in."}), 400

    data = request.get_json(silent=True) or {}
    name = data.get("name", "").strip()
    last_name = data.get("last_name", "").strip()
    email = data.get("email", "").strip().lower()
    role_id_raw = data.get("role_id")
    password = data.get("password", "")

    if isinstance(role_id_raw, int) and not isinstance(role_id_raw, bool):
      role_id = role_id_raw
    elif isinstance(role_id_raw, str) and role_id_raw.isdigit():
      role_id = int(role_id_raw)
    else:
      role_id = None

    selected_role = db.session.get(Role, role_id) if role_id is not None else None

    if not name or not last_name or not email or not password or not selected_role:
      return jsonify({
          "error": "Please complete all fields and select a valid role."
      }), 400
    elif User.query.filter_by(email=email).first():
      return jsonify({
          "error": "An account with this email already exists."
      }), 400
    else:
      new_user = User(
          name=name,
          last_name=last_name,
          email=email,
          role_id=selected_role.id,
      )
      new_user.set_password(password)
      db.session.add(new_user)
      db.session.commit()

      logger.info(
          "Registered new user '%s' with role '%s'",
          new_user.email,
          selected_role.name,
      )
      return jsonify({"authenticated": True}), 200

  @api_blueprint.post("/logout")
  @api_login_required
  def api_logout():
    session.pop("user", None)
    return jsonify({"authenticated": False}), 200

  @api_blueprint.get("/download/<output_filename>")
  @api_login_required
  def api_download_file(output_filename: str):
    user = session["user"]
    if user.get("role") != "IEP":
      return jsonify({"error": "Access denied."}), 403

    try:
      processed_dir, safe_out_name = file_manager.resolve_download_file(
          user["id"], output_filename
      )
      return send_from_directory(
          processed_dir, safe_out_name, as_attachment=True
      )
    except FileManagerError as exc:
      return jsonify({"error": str(exc)}), 400

  @api_blueprint.post("/process/<filename>")
  @api_login_required
  def api_process_file(filename: str):
    user = session["user"]
    if user.get("role") != "IEP":
      return jsonify({"error": "Only IEP users are allowed to process files."}), 403

    try:
      out_name = file_manager.process_user_file(user["id"], filename)
      logger.info(
          "User '%s' processed '%s' -> '%s'", user["email"], filename, out_name
      )
      return jsonify({
          "message": f"Processed '{filename}' and generated '{out_name}'."
      }), 200
    except (FileManagerError, AIClientError) as exc:
      logger.error("File processing failed for '%s': %s", filename, exc)
      return jsonify({"error": f"Processing failed: {exc}"}), 400

  @api_blueprint.post("/upload")
  @api_login_required
  def api_upload_file():
    user = session["user"]
    if user.get("role") != "IEP":
      return jsonify({"error": "Only IEP users are allowed to upload files."}), 403

    try:
      safe_name = file_manager.save_uploaded_file(
          user["id"], request.files.get("file")
      )
      logger.info(
          "User '%s' (id=%s) uploaded file '%s'",
          user["email"],
          user["id"],
          safe_name,
      )
      return jsonify({"message": f"File '{safe_name}' uploaded successfully."}), 200
    except FileManagerError as exc:
      return jsonify({"error": str(exc)}), 400

  @api_blueprint.get("/projects")
  @api_login_required
  def list_projects():
    user = session["user"]
    projects = (
        Project.query.filter_by(user_id=user["id"])
        .order_by(Project.created_at.desc(), Project.id.desc())
        .all()
    )
    return jsonify({
        "projects": [project_to_dict(project) for project in projects]
    }), 200

  @api_blueprint.post("/projects")
  @api_login_required
  def create_project():
    user = session["user"]
    name = (request.form.get("name") or "").strip()
    report = request.files.get("report")
    if not name or report is None or not report.filename:
      return jsonify({
          "error": "A project name and report file are required."
      }), 400
    if len(name) > 200:
      return jsonify({
          "error": "Project name must be 200 characters or fewer."
      }), 400

    safe_name = secure_filename(report.filename)
    if not safe_name:
      return jsonify({"error": "Invalid file name."}), 400

    project = Project(
        user_id=user["id"],
        name=name,
        report_file_name=safe_name,
        report_path="",
    )
    db.session.add(project)
    try:
      db.session.flush()
      dest_dir = os.path.join(
          current_app.config["UPLOAD_BASE_DIR"],
          str(user["id"]),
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
      return jsonify({"error": "Could not store the report file."}), 400

    apply_processed_report(project, project.report_path, ai_client)
    logger.info(
        "User '%s' created project %s '%s'",
        user["email"],
        project.id,
        project.name,
    )
    return jsonify({
        "project": project_to_dict(project, include_processed=True)
    }), 201

  @api_blueprint.get("/projects/<project_id>")
  @api_login_required
  def get_project(project_id: str):
    project = owned_project(project_id)
    if project is None:
      return jsonify({"error": "Project not found."}), 404
    return jsonify({
        "project": project_to_dict(project, include_processed=True)
    }), 200

  @api_blueprint.get("/projects/<project_id>/report")
  @api_login_required
  def get_project_report(project_id: str):
    project = owned_project(project_id)
    if project is None or not project.report_path:
      return jsonify({"error": "Report not found."}), 404
    if not path_is_inside(
        project.report_path, current_app.config["UPLOAD_BASE_DIR"]
    ):
      return jsonify({"error": "Report not found."}), 404
    if not os.path.isfile(project.report_path):
      return jsonify({"error": "Report not found."}), 404

    mime_type = mimetypes.guess_type(project.report_file_name or "")[0]
    if not mime_type:
      mime_type = "application/octet-stream"
    download_name = project.report_file_name or os.path.basename(
        project.report_path
    )
    response = send_file(
        project.report_path,
        mimetype=mime_type,
        as_attachment=False,
        download_name=download_name,
        conditional=True,
    )
    response.headers["Content-Disposition"] = (
        f'inline; filename="{download_name}"'
    )
    return response

  return api_blueprint
