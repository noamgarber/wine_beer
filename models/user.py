from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()


class Role(db.Model):
  __tablename__ = "roles"

  id = db.Column(db.Integer, primary_key=True)
  name = db.Column(db.String(50), unique=True, nullable=False)
  users = db.relationship("User", back_populates="role", lazy=True)

  def __repr__(self) -> str:
    return f"<Role {self.name}>"


class User(db.Model):
  __tablename__ = "users"

  id = db.Column(db.Integer, primary_key=True)
  name = db.Column(db.String(100), nullable=False)
  last_name = db.Column(db.String(100), nullable=False)
  email = db.Column(db.String(255), unique=True, nullable=False, index=True)
  password_hash = db.Column(db.String(255), nullable=False)
  role_id = db.Column(db.Integer, db.ForeignKey("roles.id"), nullable=False)
  company_id = db.Column(
      db.String(36),
      db.ForeignKey("companies.id"),
      nullable=False,
      index=True,
  )

  role = db.relationship("Role", back_populates="users")
  company = db.relationship("Company", back_populates="users")

  def set_password(self, password: str) -> None:
    self.password_hash = generate_password_hash(password)

  def check_password(self, password: str) -> bool:
    return check_password_hash(self.password_hash, password)

  def __repr__(self) -> str:
    return f"<User {self.email}>"


def seed_default_roles() -> None:
  default_roles = ("Admin", "IEP", "Remediator")
  for role_name in default_roles:
    if not Role.query.filter_by(name=role_name).first():
      db.session.add(Role(name=role_name))
  db.session.commit()
