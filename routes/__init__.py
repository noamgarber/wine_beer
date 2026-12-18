from flask import Flask
from services.files import FileManager
from services.projects import ProjectService

from .api import create_api_blueprint
from .migration import migration_blueprint
from .web import web_blueprint


def register_routes(
    app: Flask,
    file_manager: FileManager,
    project_service: ProjectService,
) -> None:
  app.register_blueprint(web_blueprint)
  app.register_blueprint(migration_blueprint)
  app.register_blueprint(
      create_api_blueprint(file_manager, project_service)
  )
