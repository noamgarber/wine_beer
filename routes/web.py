import os

from flask import Blueprint, jsonify, send_from_directory

web_blueprint = Blueprint("web", __name__)
react_dist_dir = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dist"
)


@web_blueprint.get("/health")
def health():
  return jsonify({"status": "healthy"}), 200


@web_blueprint.get("/app/favicons/<path:filename>")
def serve_bundled_favicon(filename: str):
  return send_from_directory(
      os.path.join(react_dist_dir, "favicons"), filename
  )


@web_blueprint.route("/", defaults={"path": ""})
@web_blueprint.route("/<path:path>")
def serve_react_app(path: str):
  if path == "api" or path.startswith("api/"):
    return jsonify({"error": "Not found."}), 404
  if path == "app" or path.startswith("app/"):
    return jsonify({"error": "Not found."}), 404
  if path != "" and os.path.exists(os.path.join(react_dist_dir, path)):
    return send_from_directory(react_dist_dir, path)
  return send_from_directory(react_dist_dir, "index.html")
