from .user import db


class EntityType(db.Model):
  __tablename__ = "entity_types"

  id = db.Column(db.Integer, primary_key=True)
  code = db.Column(db.String(32), nullable=False, unique=True)
  name = db.Column(db.String(100), nullable=False, unique=True)
  enabled = db.Column(db.Boolean, nullable=False, default=False)

  companies = db.relationship("Company", back_populates="entity_type", lazy=True)
  roles = db.relationship(
      "Role", secondary="entity_type_roles", back_populates="entity_types",
      lazy=True
  )

  def __repr__(self) -> str:
    return f"<EntityType {self.code} {self.name}>"
