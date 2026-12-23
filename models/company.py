import uuid

from .user import db


class Company(db.Model):
  __tablename__ = "companies"

  id = db.Column(
      db.String(36), primary_key=True, default=lambda: str(uuid.uuid4())
  )
  name = db.Column(db.String(200), nullable=False)
  entity_type_id = db.Column(
      db.Integer, db.ForeignKey("entity_types.id"), nullable=False
  )
  address_line_1 = db.Column(db.String(255), nullable=True)
  address_line_2 = db.Column(db.String(255), nullable=True)
  city = db.Column(db.String(100), nullable=True)
  region = db.Column(db.String(100), nullable=True)
  postal_code = db.Column(db.String(32), nullable=True)
  country = db.Column(db.String(100), nullable=True)
  phone = db.Column(db.String(50), nullable=True)
  contact_email = db.Column(db.String(255), nullable=True)
  registration_id = db.Column(db.String(100), nullable=True)
  logo_path = db.Column(db.String(1024), nullable=True)
  remediator_estimate_introduction = db.Column(db.Text, nullable=True)
  remediator_estimate_notes = db.Column(db.Text, nullable=True)
  remediator_general_comments = db.Column(db.Text, nullable=True)

  users = db.relationship("User", back_populates="company", lazy=True)
  created_projects = db.relationship(
      "Project", back_populates="creator_company", lazy=True
  )
  projects = db.relationship(
      "Project",
      secondary="project_companies",
      back_populates="companies",
      lazy=True,
  )
  entity_type = db.relationship("EntityType", back_populates="companies")

  def __repr__(self) -> str:
    return f"<Company {self.id} {self.name}>"
