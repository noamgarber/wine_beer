from datetime import datetime, timezone
import uuid

from sqlalchemy import UniqueConstraint

from .user import db


project_companies = db.Table(
    "project_companies",
    db.Column(
        "project_id",
        db.String(36),
        db.ForeignKey("projects.id"),
        primary_key=True,
    ),
    db.Column(
        "company_id",
        db.String(36),
        db.ForeignKey("companies.id"),
        primary_key=True,
    ),
)


def utc_now() -> datetime:
  return datetime.now(timezone.utc).replace(tzinfo=None)


class Project(db.Model):
  __tablename__ = "projects"

  id = db.Column(
      db.String(36), primary_key=True, default=lambda: str(uuid.uuid4())
  )
  creator_company_id = db.Column(
      "company_id",
      db.String(36),
      db.ForeignKey("companies.id"),
      nullable=False,
      index=True,
  )
  name = db.Column(db.String(200), nullable=False)
  created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
  customer_name = db.Column(db.String(255), nullable=True)
  customer_address = db.Column(db.Text, nullable=True)

  creator_company = db.relationship(
      "Company", back_populates="created_projects"
  )
  companies = db.relationship(
      "Company",
      secondary=project_companies,
      back_populates="projects",
      lazy=True,
  )
  files = db.relationship("ProjectFile", back_populates="project", lazy=True)
  estimates = db.relationship(
      "Estimate", back_populates="project", lazy=True
  )

  def __repr__(self) -> str:
    return f"<Project {self.id} {self.name}>"


class ProjectFile(db.Model):
  __tablename__ = "project_files"
  __table_args__ = (
      UniqueConstraint("project_id", "file_name", name="uq_project_file_name"),
  )

  id = db.Column(
      db.String(36), primary_key=True, default=lambda: str(uuid.uuid4())
  )
  project_id = db.Column(
      db.String(36), db.ForeignKey("projects.id"), nullable=False, index=True
  )
  file_name = db.Column(db.String(255), nullable=False)
  file_path = db.Column(db.String(1024), nullable=False)
  processed_file_path = db.Column(db.String(1024), nullable=True)
  processed_report_json = db.Column(db.Text, nullable=True)
  created_at = db.Column(db.DateTime, nullable=False, default=utc_now)

  project = db.relationship("Project", back_populates="files")

  def __repr__(self) -> str:
    return f"<ProjectFile {self.id} {self.file_name}>"


class Estimate(db.Model):
  __tablename__ = "estimates"

  id = db.Column(
      db.String(36), primary_key=True, default=lambda: str(uuid.uuid4())
  )
  project_id = db.Column(
      db.String(36), db.ForeignKey("projects.id"), nullable=False, index=True
  )
  scope_of_work_json = db.Column(db.Text, nullable=False, default="{}")
  status = db.Column(db.String(50), nullable=False, default="draft")
  estimate_html = db.Column(db.Text, nullable=False, default="")
  estimate_group_id = db.Column(
      db.String(36), nullable=False, index=True
  )
  version = db.Column(db.Integer, nullable=False, default=1)
  created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
  updated_at = db.Column(
      db.DateTime, nullable=False, default=utc_now, onupdate=utc_now
  )

  project = db.relationship("Project", back_populates="estimates")

  def __repr__(self) -> str:
    return f"<Estimate {self.id} {self.status}>"
