import hmac

from flask import Blueprint, current_app, jsonify, render_template_string, request

from models import db
from services.data_migration import MigrationError, migrate_legacy_data

migration_blueprint = Blueprint("migration", __name__)

_CONFIRMATION_PAGE = """
<!doctype html>
<html lang="en">
  <head><meta charset="utf-8"><title>Legacy data migration</title></head>
  <body>
    <h1>Legacy data migration</h1>
    <p>
      This one-time operation creates the default company, assigns existing
      users and projects to it, and copies existing project reports into the
      new project file layout. Existing user-level files are left untouched.
      A database backup is created before changes are made.
    </p>
    <form method="post">
      <label>
        Migration token
        <input type="password" name="token" required autocomplete="off">
      </label>
      <label>
        <input type="checkbox" name="confirm" value="yes" required>
        I have backed up the files directory and want to run this once.
      </label>
      <button type="submit">Run migration</button>
    </form>
  </body>
</html>
"""


@migration_blueprint.get("/admin/data-migration")
def show_data_migration():
  token = current_app.config.get("DATA_MIGRATION_TOKEN", "")
  if not token or len(token) < 32:
    return "Migration endpoint is disabled or misconfigured.", 404
  return render_template_string(_CONFIRMATION_PAGE), 200


@migration_blueprint.post("/admin/data-migration")
def run_data_migration():
  expected_token = current_app.config.get("DATA_MIGRATION_TOKEN", "")
  provided_token = request.form.get("token", "")
  if (
      not expected_token
      or len(expected_token) < 32
      or not hmac.compare_digest(provided_token, expected_token)
  ):
    return jsonify({"error": "Invalid migration token."}), 403
  if request.form.get("confirm") != "yes":
    return jsonify({"error": "Migration confirmation is required."}), 400

  try:
    result = migrate_legacy_data(
        db.engine, current_app.config["UPLOAD_BASE_DIR"]
    )
  except MigrationError as exc:
    current_app.logger.exception("Legacy data migration failed")
    return jsonify({"error": str(exc)}), 400
  return jsonify(result), 200
