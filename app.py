import logging
import os

from flask import Flask
from integrations.ai_client import AIClient, AIConfig
from models import db, seed_default_roles
from routes import register_routes
from services.files import FileManager
from services.projects import ProjectService

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

UPLOAD_BASE_DIR = "/root/files"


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
  project_service = ProjectService(
      upload_base_dir=app.config["UPLOAD_BASE_DIR"],
      ai_client=ai_client,
  )
  register_routes(app, file_manager, project_service)

  return app


app = create_app()

if __name__ == "__main__":
  port = int(os.getenv("PORT", "8000"))
  app.run(host="0.0.0.0", port=port, debug=False)
