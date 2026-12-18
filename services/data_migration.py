from contextlib import closing
from datetime import datetime, timezone
import filecmp
import os
import shutil
import sqlite3

from sqlalchemy.engine import Engine
from werkzeug.utils import secure_filename


DEFAULT_COMPANY_ID = "00000000-0000-0000-0000-000000000001"
MIGRATION_KEY = "companies_projects_files_v1"


class MigrationError(Exception):
  """Raised when the legacy data migration cannot safely complete."""


def _database_path(engine: Engine) -> str:
  if engine.dialect.name != "sqlite":
    raise MigrationError("The browser migration currently supports SQLite only.")
  database = engine.url.database
  if not database or database == ":memory:" or database.startswith("file:"):
    raise MigrationError("The migration requires a file-based SQLite database.")
  return os.path.abspath(database)


def _table_exists(connection: sqlite3.Connection, table_name: str) -> bool:
  return connection.execute(
      "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
      (table_name,),
  ).fetchone() is not None


def _columns(connection: sqlite3.Connection, table_name: str) -> set[str]:
  return {
      row["name"]
      for row in connection.execute(f"PRAGMA table_info({table_name})")
  }


def migration_complete(engine: Engine) -> bool:
  database_path = _database_path(engine)
  if not os.path.isfile(database_path):
    return False
  with closing(sqlite3.connect(database_path)) as connection:
    if not _table_exists(connection, "data_migrations"):
      return False
    return connection.execute(
        "SELECT 1 FROM data_migrations WHERE migration_key = ?",
        (MIGRATION_KEY,),
    ).fetchone() is not None


def _create_backup(database_path: str) -> str:
  timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
  backup_path = f"{database_path}.pre-company-migration-{timestamp}.bak"
  try:
    with closing(sqlite3.connect(database_path)) as source:
      with closing(sqlite3.connect(backup_path)) as backup:
        source.backup(backup)
        backup.commit()
  except (OSError, sqlite3.Error) as exc:
    raise MigrationError(f"Could not create database backup: {exc}") from exc
  return backup_path


def _copy_project_reports(
    connection: sqlite3.Connection,
    upload_base_dir: str,
) -> list[tuple[int, str, str, str | None, str]]:
  projects = connection.execute(
      """
      SELECT id, report_file_name, report_path, processed_report_json, created_at
      FROM projects
      ORDER BY id
      """
  ).fetchall()
  migrated_files = []
  for project in projects:
    source_path = project["report_path"]
    if not source_path:
      if project["report_file_name"] or project["processed_report_json"]:
        raise MigrationError(
            f"Project {project['id']} has report metadata but no report path."
        )
      continue
    source_path = os.path.abspath(source_path)
    if (
        not os.path.isfile(source_path)
        or not _path_is_inside(source_path, upload_base_dir)
    ):
      raise MigrationError(
          f"Project {project['id']} report is missing or outside "
          f"UPLOAD_BASE_DIR: {source_path}"
      )

    file_name = secure_filename(
        project["report_file_name"] or os.path.basename(source_path)
    )
    if not file_name:
      raise MigrationError(
          f"Project {project['id']} has an invalid report filename."
      )

    destination_dir = os.path.join(
        upload_base_dir,
        DEFAULT_COMPANY_ID,
        "projects",
        str(project["id"]),
    )
    destination_path = os.path.join(destination_dir, file_name)
    try:
      os.makedirs(destination_dir, exist_ok=True)
      if os.path.abspath(source_path) != os.path.abspath(destination_path):
        if os.path.exists(destination_path):
          if not filecmp.cmp(source_path, destination_path, shallow=False):
            raise MigrationError(
                f"Migration destination already contains a different file: "
                f"{destination_path}"
            )
        else:
          shutil.copy2(source_path, destination_path)
    except OSError as exc:
      raise MigrationError(
          f"Could not copy project {project['id']} report: {exc}"
      ) from exc

    migrated_files.append((
        project["id"],
        file_name,
        destination_path,
        project["processed_report_json"],
        project["created_at"]
        or datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
    ))
  return migrated_files


def _path_is_inside(path: str, root: str) -> bool:
  try:
    return os.path.commonpath(
        [os.path.realpath(path), os.path.realpath(root)]
    ) == os.path.realpath(root)
  except ValueError:
    return False


def migrate_legacy_data(engine: Engine, upload_base_dir: str) -> dict:
  database_path = _database_path(engine)
  upload_base_dir = os.path.abspath(upload_base_dir)
  if not os.path.isfile(database_path):
    raise MigrationError(f"Database file not found: {database_path}")
  if migration_complete(engine):
    return {"already_migrated": True}

  backup_path = _create_backup(database_path)
  report_files: list[tuple[int, str, str, str | None, str]]
  connection = sqlite3.connect(database_path)
  connection.row_factory = sqlite3.Row
  try:
    connection.execute("PRAGMA foreign_keys = OFF")
    connection.execute("BEGIN IMMEDIATE")

    if not all(
        _table_exists(connection, table)
        for table in ("users", "roles", "projects")
    ):
      raise MigrationError("The legacy users, roles, and projects tables are required.")

    user_columns = _columns(connection, "users")
    project_columns = _columns(connection, "projects")
    if (
        "company_id" in user_columns
        and "company_id" in project_columns
        and "user_id" not in project_columns
        and "report_path" not in project_columns
        and _table_exists(connection, "project_files")
    ):
      connection.rollback()
      return {
          "already_migrated": True,
          "message": "The database already has the company/project schema.",
      }
    if "company_id" in user_columns or "company_id" in project_columns:
      raise MigrationError(
          "The database has a partial migration; restore its backup and inspect "
          "the schema before retrying."
      )
    if not {
        "id", "name", "last_name", "email", "password_hash", "role_id"
    } <= user_columns:
      raise MigrationError("The legacy users table has an unexpected schema.")
    if not {
        "id",
        "user_id",
        "name",
        "created_at",
        "customer_name",
        "customer_address",
        "report_file_name",
        "report_path",
        "processed_report_json",
    } <= project_columns:
      raise MigrationError("The legacy projects table has an unexpected schema.")

    if _table_exists(connection, "project_files"):
      file_count = connection.execute(
          "SELECT COUNT(*) FROM project_files"
      ).fetchone()[0]
      if file_count:
        raise MigrationError(
            "The project_files table already contains data; refusing to replace it."
        )
      connection.execute("DROP TABLE project_files")

    report_files = _copy_project_reports(connection, upload_base_dir)

    if not _table_exists(connection, "companies"):
      connection.execute(
          """
          CREATE TABLE companies (
              id VARCHAR(36) NOT NULL PRIMARY KEY,
              name VARCHAR(200) NOT NULL
          )
          """
      )
    company = connection.execute(
        "SELECT name FROM companies WHERE id = ?", (DEFAULT_COMPANY_ID,)
    ).fetchone()
    if company and company["name"] != "Default Company":
      raise MigrationError(
          f"Company ID {DEFAULT_COMPANY_ID} is already in use."
      )
    connection.execute(
        "INSERT OR IGNORE INTO companies (id, name) VALUES (?, ?)",
        (DEFAULT_COMPANY_ID, "Default Company"),
    )

    admin = connection.execute(
        "SELECT id FROM roles WHERE name = 'Admin'"
    ).fetchone()
    if admin is None:
      cursor = connection.execute(
          "INSERT INTO roles (name) VALUES ('Admin')"
      )
      admin_role_id = cursor.lastrowid
    else:
      admin_role_id = admin["id"]

    user_count = connection.execute(
        "SELECT COUNT(*) FROM users"
    ).fetchone()[0]
    admin_user = connection.execute(
        "SELECT id FROM users ORDER BY id LIMIT 1"
    ).fetchone()

    connection.execute(
        """
        CREATE TABLE users_new (
            id INTEGER NOT NULL PRIMARY KEY,
            name VARCHAR(100) NOT NULL,
            last_name VARCHAR(100) NOT NULL,
            email VARCHAR(255) NOT NULL,
            password_hash VARCHAR(255) NOT NULL,
            role_id INTEGER NOT NULL,
            company_id VARCHAR(36) NOT NULL,
            FOREIGN KEY(role_id) REFERENCES roles(id),
            FOREIGN KEY(company_id) REFERENCES companies(id)
        )
        """
    )
    connection.execute(
        """
        INSERT INTO users_new
            (id, name, last_name, email, password_hash, role_id, company_id)
        SELECT id, name, last_name, email, password_hash, role_id, ?
        FROM users
        """,
        (DEFAULT_COMPANY_ID,),
    )
    connection.execute("DROP TABLE users")
    connection.execute("ALTER TABLE users_new RENAME TO users")
    connection.execute(
        "CREATE UNIQUE INDEX ix_users_email ON users(email)"
    )
    connection.execute(
        "CREATE INDEX ix_users_company_id ON users(company_id)"
    )
    if admin_user is not None:
      connection.execute(
          "UPDATE users SET role_id = ? WHERE id = ?",
          (admin_role_id, admin_user["id"]),
      )

    connection.execute(
        """
        CREATE TABLE projects_new (
            id INTEGER NOT NULL PRIMARY KEY,
            company_id VARCHAR(36) NOT NULL,
            name VARCHAR(200) NOT NULL,
            created_at DATETIME NOT NULL,
            customer_name VARCHAR(255),
            customer_address TEXT,
            FOREIGN KEY(company_id) REFERENCES companies(id)
        )
        """
    )
    connection.execute(
        """
        INSERT INTO projects_new
            (id, company_id, name, created_at, customer_name, customer_address)
        SELECT id, ?, name, created_at, customer_name, customer_address
        FROM projects
        """,
        (DEFAULT_COMPANY_ID,),
    )
    connection.execute("DROP TABLE projects")
    connection.execute("ALTER TABLE projects_new RENAME TO projects")
    connection.execute(
        "CREATE INDEX ix_projects_company_id ON projects(company_id)"
    )

    connection.execute(
        """
        CREATE TABLE project_files (
            id INTEGER NOT NULL PRIMARY KEY,
            project_id INTEGER NOT NULL,
            file_name VARCHAR(255) NOT NULL,
            file_path VARCHAR(1024) NOT NULL,
            processed_file_path VARCHAR(1024),
            processed_report_json TEXT,
            created_at DATETIME NOT NULL,
            CONSTRAINT uq_project_file_name UNIQUE(project_id, file_name),
            FOREIGN KEY(project_id) REFERENCES projects(id)
        )
        """
    )
    connection.execute(
        "CREATE INDEX ix_project_files_project_id ON project_files(project_id)"
    )
    connection.executemany(
        """
        INSERT INTO project_files
            (project_id, file_name, file_path, processed_file_path,
             processed_report_json, created_at)
        VALUES (?, ?, ?, NULL, ?, ?)
        """,
        report_files,
    )

    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS data_migrations (
            migration_key TEXT PRIMARY KEY,
            completed_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        "INSERT INTO data_migrations (migration_key, completed_at) VALUES (?, ?)",
        (
            MIGRATION_KEY,
            datetime.now(timezone.utc).isoformat(),
        ),
    )
    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
      raise MigrationError(
          f"Foreign key validation failed ({len(violations)} violations)."
      )
    project_count = connection.execute(
        "SELECT COUNT(*) FROM projects"
    ).fetchone()[0]
    connection.commit()
  except MigrationError:
    connection.rollback()
    raise
  except sqlite3.Error as exc:
    connection.rollback()
    raise MigrationError(f"Database migration failed: {exc}") from exc
  finally:
    connection.close()

  return {
      "already_migrated": False,
      "company_id": DEFAULT_COMPANY_ID,
      "users_migrated": user_count,
      "admin_user_id": admin_user["id"] if admin_user else None,
      "projects_migrated": project_count,
      "project_files_migrated": len(report_files),
      "backup_path": backup_path,
  }
