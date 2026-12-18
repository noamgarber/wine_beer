from functools import wraps
import logging
import mimetypes
import os
from ai_client import AIClient, AIClientError, AIConfig
from app_helpers import (
    api_login_required,
    apply_processed_report,
    owned_project,
    path_is_inside,
    project_to_dict,
)
from file_manager import FileManager, FileManagerError
from flask import (
    Flask,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    send_from_directory,
    session,
    url_for,
)
from models import Project, Role, User, db, seed_default_roles
from werkzeug.utils import secure_filename

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

UPLOAD_BASE_DIR = "/root/files"


def login_required(view_func):
  @wraps(view_func)
  def wrapped(*args, **kwargs):
    if not session.get("user"):
      return redirect(url_for("login"))
    return view_func(*args, **kwargs)

  return wrapped


def create_app() -> Flask:
  app = Flask(__name__)

  base_dir = os.path.abspath(os.path.dirname(__file__))
  default_db_uri = f"sqlite:///{os.path.join(base_dir, 'wine_beer.db')}"

  app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "dev-secret-change-me")
  app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv(
      "DATABASE_URL", default_db_uri
  )
  app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
  app.config["SESSION_COOKIE_HTTPONLY"] = True
  app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
  app.config["UPLOAD_BASE_DIR"] = os.getenv("UPLOAD_BASE_DIR", UPLOAD_BASE_DIR)
  app.config["AI_CONFIG_FILE"] = os.getenv(
      "AI_CONFIG_FILE", os.path.join(base_dir, "config", "ai_config.json")
  )

  db.init_app(app)

  with app.app_context():
    db.create_all()
    seed_default_roles()

  ai_config = AIConfig.from_file(app.config["AI_CONFIG_FILE"], base_dir=base_dir)
  ai_client = AIClient(ai_config)
  file_manager = FileManager(
      upload_base_dir=app.config["UPLOAD_BASE_DIR"],
      ai_client=ai_client,
  )

  @app.get("/")
  @login_required
  def index():
    user = session["user"]
    file_entries = (
        file_manager.list_user_files(user["id"])
        if user.get("role") == "IEP"
        else []
    )
    return render_template("index.html", user=user, file_entries=file_entries)

  @app.post("/upload")
  @login_required
  def upload_file():
    user = session["user"]
    if user.get("role") != "IEP":
      flash("Only IEP users are allowed to upload files.", "error")
      return redirect(url_for("index"))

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
      flash(f"File '{safe_name}' uploaded successfully.", "success")
    except FileManagerError as exc:
      flash(str(exc), "error")

    return redirect(url_for("index"))

  @app.post("/process/<filename>")
  @login_required
  def process_file(filename: str):
    user = session["user"]
    if user.get("role") != "IEP":
      flash("Only IEP users are allowed to process files.", "error")
      return redirect(url_for("index"))

    try:
      out_name = file_manager.process_user_file(user["id"], filename)
      logger.info(
          "User '%s' processed '%s' -> '%s'", user["email"], filename, out_name
      )
      flash(f"Processed '{filename}' and generated '{out_name}'.", "success")
    except (FileManagerError, AIClientError) as exc:
      logger.error("File processing failed for '%s': %s", filename, exc)
      flash(f"Processing failed: {exc}", "error")

    return redirect(url_for("index"))

  @app.get("/download/<output_filename>")
  @login_required
  def download_file(output_filename: str):
    user = session["user"]
    if user.get("role") != "IEP":
      flash("Access denied.", "error")
      return redirect(url_for("index"))

    try:
      processed_dir, safe_out_name = file_manager.resolve_download_file(
          user["id"], output_filename
      )
      return send_from_directory(
          processed_dir, safe_out_name, as_attachment=True
      )
    except FileManagerError as exc:
      flash(str(exc), "error")
      return redirect(url_for("index"))

  @app.route("/login", methods=["GET", "POST"])
  def login():
    if session.get("user"):
      return redirect(url_for("index"))

    if request.method == "POST":
      email = request.form.get("email", "").strip().lower()
      password = request.form.get("password", "")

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
        return redirect(url_for("index"))

      flash("Invalid email or password.", "error")

    return render_template("login.html")

  @app.route("/register", methods=["GET", "POST"])
  def register():
    if session.get("user"):
      return redirect(url_for("index"))

    roles = Role.query.order_by(Role.name.asc()).all()
    form_data = {}

    if request.method == "POST":
      name = request.form.get("name", "").strip()
      last_name = request.form.get("last_name", "").strip()
      email = request.form.get("email", "").strip().lower()
      role_id_raw = request.form.get("role_id", "").strip()
      password = request.form.get("password", "")

      form_data = {
          "name": name,
          "last_name": last_name,
          "email": email,
          "role_id": role_id_raw,
      }

      selected_role = (
          db.session.get(Role, int(role_id_raw))
          if role_id_raw.isdigit()
          else None
      )

      if not name or not last_name or not email or not password or not selected_role:
        flash("Please complete all fields and select a valid role.", "error")
      elif User.query.filter_by(email=email).first():
        flash("An account with this email already exists.", "error")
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

        session["user"] = {
            "id": new_user.id,
            "name": new_user.name,
            "last_name": new_user.last_name,
            "email": new_user.email,
            "role": selected_role.name,
        }

        logger.info(
            "Registered new user '%s' with role '%s'",
            new_user.email,
            selected_role.name,
        )
        flash("Account created successfully. Please sign in.", "success")
        return redirect(url_for("login"))

    return render_template("register.html", roles=roles, form_data=form_data)

  @app.get("/logout")
  def logout():
    session.pop("user", None)
    return redirect(url_for("login"))

  @app.get("/health")
  def health():
    return jsonify({"status": "healthy"}), 200

  # Ariel stuff
  # Path to your copied React dist folder
  react_dist_dir = os.path.join(
      os.path.dirname(os.path.abspath(__file__)), "dist"
  )

  @app.route("/app")
  @app.route("/app/")
  @app.route("/app/<path:path>")
  def serve_react_app(path=""):
    if path != "" and os.path.exists(os.path.join(react_dist_dir, path)):
      return send_from_directory(react_dist_dir, path)
    return send_from_directory(react_dist_dir, "index.html")

  @app.get("/api/user")
  def get_current_user():
    user = session.get("user")
    if not user:
      return jsonify({"authenticated": False, "user": None}), 401

    return jsonify({"authenticated": True, "user": user}), 200

  @app.get("/api/files")
  @login_required
  def get_files():
    user = session.get("user")
    if not user:
      return jsonify({"authenticated": False}), 401
    return jsonify(file_manager.list_user_files(user["id"])), 200
  
  
  @app.route("/api/login", methods=["POST"])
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


  @app.route("/api/roles", methods=["GET"])
  def api_roles():
    roles = Role.query.order_by(Role.name.asc()).all()
    return jsonify([{"id": role.id, "name": role.name} for role in roles]), 200

  @app.route("/api/register", methods=["POST"])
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
      return jsonify({"error": "Please complete all fields and select a valid role."}), 400
    elif User.query.filter_by(email=email).first():
      return jsonify({"error": "An account with this email already exists."}), 400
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


  @app.route("/api/logout", methods=["POST"])
  @login_required
  def api_logout():
    session.pop("user", None)
    return jsonify({"authenticated": False}), 200


  @app.get("/api/download/<output_filename>")
  @login_required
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


  @app.post("/api/process/<filename>")
  @login_required
  def api_process_file(filename: str):
    user = session["user"]
    if user.get("role") != "IEP":
      return jsonify({"error": "Only IEP users are allowed to process files."}), 403

    try:
      out_name = file_manager.process_user_file(user["id"], filename)
      logger.info(
          "User '%s' processed '%s' -> '%s'", user["email"], filename, out_name
      )
      return jsonify({"message": f"Processed '{filename}' and generated '{out_name}'."}), 200
    except (FileManagerError, AIClientError) as exc:
      logger.error("File processing failed for '%s': %s", filename, exc)
      return jsonify({"error": f"Processing failed: {exc}"}), 400


  @app.post("/api/upload")
  @login_required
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

  @app.get("/api/projects")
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

  @app.post("/api/projects")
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
          app.config["UPLOAD_BASE_DIR"],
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

  @app.get("/api/projects/<project_id>")
  @api_login_required
  def get_project(project_id: str):
    project = owned_project(project_id)
    if project is None:
      return jsonify({"error": "Project not found."}), 404
    return jsonify({
        "project": project_to_dict(project, include_processed=True)
    }), 200

  @app.get("/api/projects/<project_id>/report")
  @api_login_required
  def get_project_report(project_id: str):
    project = owned_project(project_id)
    if project is None or not project.report_path:
      return jsonify({"error": "Report not found."}), 404
    if not path_is_inside(project.report_path, app.config["UPLOAD_BASE_DIR"]):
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

  return app


app = create_app()

if __name__ == "__main__":
  port = int(os.getenv("PORT", "8000"))
  app.run(host="0.0.0.0", port=port, debug=False)
