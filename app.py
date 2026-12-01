from functools import wraps
import logging
import os
from flask import (
    Flask,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.utils import secure_filename
from models import Role, User, db, seed_default_roles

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
  app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv("DATABASE_URL", default_db_uri)
  app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
  app.config["SESSION_COOKIE_HTTPONLY"] = True
  app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
  app.config["UPLOAD_BASE_DIR"] = os.getenv("UPLOAD_BASE_DIR", UPLOAD_BASE_DIR)

  db.init_app(app)

  with app.app_context():
    db.create_all()
    seed_default_roles()

  def _user_upload_dir(user_id: int) -> str:
    return os.path.join(app.config["UPLOAD_BASE_DIR"], str(user_id))

  @app.get("/")
  @login_required
  def index():
    user = session["user"]
    uploaded_files = []

    if user.get("role") == "IEP":
      user_dir = _user_upload_dir(user["id"])
      if os.path.isdir(user_dir):
        uploaded_files = sorted(
            f for f in os.listdir(user_dir) if os.path.isfile(os.path.join(user_dir, f))
        )

    return render_template("index.html", user=user, uploaded_files=uploaded_files)

  @app.post("/upload")
  @login_required
  def upload_file():
    user = session["user"]
    if user.get("role") != "IEP":
      flash("Only IEP users are allowed to upload files.", "error")
      return redirect(url_for("index"))

    file = request.files.get("file")
    if not file or not file.filename:
      flash("Please choose a file to upload.", "error")
      return redirect(url_for("index"))

    safe_name = secure_filename(file.filename)
    if not safe_name:
      flash("Invalid file name.", "error")
      return redirect(url_for("index"))

    user_dir = _user_upload_dir(user["id"])
    os.makedirs(user_dir, exist_ok=True)

    destination = os.path.join(user_dir, safe_name)
    file.save(destination)

    logger.info("User '%s' (id=%s) uploaded file to '%s'", user["email"], user["id"], destination)
    flash(f"File '{safe_name}' uploaded successfully.", "success")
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

      selected_role = db.session.get(Role, int(role_id_raw)) if role_id_raw.isdigit() else None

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

        logger.info("Registered new user '%s' with role '%s'", new_user.email, selected_role.name)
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

  return app


app = create_app()

if __name__ == "__main__":
  port = int(os.getenv("PORT", "8000"))
  app.run(host="0.0.0.0", port=port, debug=False)
