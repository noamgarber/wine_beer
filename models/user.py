import uuid

from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()


class User(db.Model):
  __tablename__ = "users"

  id = db.Column(
      db.String(36), primary_key=True, default=lambda: str(uuid.uuid4())
  )
  name = db.Column(db.String(100), nullable=False)
  last_name = db.Column(db.String(100), nullable=False)
  email = db.Column(db.String(255), unique=True, nullable=False, index=True)
  password_hash = db.Column(db.String(255), nullable=False)
  company_id = db.Column(
      db.String(36),
      db.ForeignKey("companies.id"),
      nullable=False,
      index=True,
  )

  roles = db.relationship(
      "Role", secondary="user_roles", back_populates="users", lazy=True
  )
  company = db.relationship("Company", back_populates="users")

  def set_password(self, password: str) -> None:
    self.password_hash = generate_password_hash(password)

  def check_password(self, password: str) -> bool:
    return check_password_hash(self.password_hash, password)

  def __repr__(self) -> str:
    return f"<User {self.email}>"
