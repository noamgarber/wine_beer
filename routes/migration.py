from flask import Blueprint, current_app, jsonify

from models import db
from services.data_migration import MigrationError, migrate_legacy_data

migration_blueprint = Blueprint("migration", __name__)


@migration_blueprint.get("/admin/data-migration")
def run_data_migration():
  try:
    result = migrate_legacy_data(
        db.engine, current_app.config["UPLOAD_BASE_DIR"]
    )
  except MigrationError as exc:
    current_app.logger.exception("Legacy data migration failed")
    return jsonify({"error": str(exc)}), 400
  return jsonify(result), 200
