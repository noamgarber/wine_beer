import uuid

from .user import db


class Company(db.Model):
  __tablename__ = "companies"

  id = db.Column(
      db.String(36), primary_key=True, default=lambda: str(uuid.uuid4())
  )
  name = db.Column(db.String(200), nullable=False)

  users = db.relationship("User", back_populates="company", lazy=True)
  projects = db.relationship("Project", back_populates="company", lazy=True)

  def __repr__(self) -> str:
    return f"<Company {self.id} {self.name}>"
