from ai_client import AIClient
from file_manager import FileManager
from flask import Flask

from .api import create_api_blueprint
from .web import web_blueprint


def register_routes(
    app: Flask, file_manager: FileManager, ai_client: AIClient
) -> None:
  app.register_blueprint(web_blueprint)
  app.register_blueprint(create_api_blueprint(file_manager, ai_client))
