from datetime import datetime, timezone

from .user import db


def utc_now() -> datetime:
  return datetime.now(timezone.utc).replace(tzinfo=None)


class Project(db.Model):
  __tablename__ = "projects"

  id = db.Column(db.Integer, primary_key=True)
  user_id = db.Column(
      db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
  )
  name = db.Column(db.String(200), nullable=False)
  created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
  customer_name = db.Column(db.String(255), nullable=True)
  customer_address = db.Column(db.Text, nullable=True)
  report_file_name = db.Column(db.String(255), nullable=True)
  report_path = db.Column(db.String(1024), nullable=False)
  processed_report_json = db.Column(db.Text, nullable=True)

  user = db.relationship("User", backref=db.backref("projects", lazy=True))

  def __repr__(self) -> str:
    return f"<Project {self.id} {self.name}>"
