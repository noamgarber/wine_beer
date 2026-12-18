from datetime import datetime, timezone

from sqlalchemy import UniqueConstraint

from .user import db


def utc_now() -> datetime:
  return datetime.now(timezone.utc).replace(tzinfo=None)


class Project(db.Model):
  __tablename__ = "projects"

  id = db.Column(db.Integer, primary_key=True)
  company_id = db.Column(
      db.String(36),
      db.ForeignKey("companies.id"),
      nullable=False,
      index=True,
  )
  name = db.Column(db.String(200), nullable=False)
  created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
  customer_name = db.Column(db.String(255), nullable=True)
  customer_address = db.Column(db.Text, nullable=True)

  company = db.relationship("Company", back_populates="projects")
  files = db.relationship("ProjectFile", back_populates="project", lazy=True)

  def __repr__(self) -> str:
    return f"<Project {self.id} {self.name}>"


class ProjectFile(db.Model):
  __tablename__ = "project_files"
  __table_args__ = (
      UniqueConstraint("project_id", "file_name", name="uq_project_file_name"),
  )

  id = db.Column(db.Integer, primary_key=True)
  project_id = db.Column(
      db.Integer, db.ForeignKey("projects.id"), nullable=False, index=True
  )
  file_name = db.Column(db.String(255), nullable=False)
  file_path = db.Column(db.String(1024), nullable=False)
  processed_file_path = db.Column(db.String(1024), nullable=True)
  processed_report_json = db.Column(db.Text, nullable=True)
  created_at = db.Column(db.DateTime, nullable=False, default=utc_now)

  project = db.relationship("Project", back_populates="files")

  def __repr__(self) -> str:
    return f"<ProjectFile {self.id} {self.file_name}>"
