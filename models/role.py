from .user import db

user_roles = db.Table(
    "user_roles",
    db.Column(
        "user_id",
        db.String(36),
        db.ForeignKey("users.id"),
        primary_key=True,
    ),
    db.Column("role_id", db.Integer, db.ForeignKey("roles.id"), primary_key=True),
)

entity_type_roles = db.Table(
    "entity_type_roles",
    db.Column(
        "entity_type_id",
        db.Integer,
        db.ForeignKey("entity_types.id"),
        primary_key=True,
    ),
    db.Column("role_id", db.Integer, db.ForeignKey("roles.id"), primary_key=True),
)


class Role(db.Model):
  __tablename__ = "roles"

  id = db.Column(db.Integer, primary_key=True)
  name = db.Column(db.String(100), unique=True, nullable=False)
  description = db.Column(db.Text, nullable=False)
  users = db.relationship(
      "User", secondary=user_roles, back_populates="roles", lazy=True
  )
  entity_types = db.relationship(
      "EntityType",
      secondary=entity_type_roles,
      back_populates="roles",
      lazy=True,
  )

  def __repr__(self) -> str:
    return f"<Role {self.name}>"


def seed_default_roles() -> None:
  from .entity_type import EntityType

  role_definitions = (
      (
          "Admin",
          "System management.",
          ("iep", "remediator", "doctor", "client"),
      ),
      (
          "Project Manager / Operations Manager",
          "Oversees multiple active jobs, manages budgets, assigns crews, "
          "handles equipment inventory, and acts as the main point of contact "
          "for clients and insurance adjusters.",
          ("remediator",),
      ),
      (
          "Lead Remediation Technician (Supervisor)",
          "Runs the on-site job. Sets up containment zones, logs daily "
          "moisture/humidity readings, takes progress photos, and enforces "
          "safety protocols (PPE, negative air pressure).",
          ("remediator",),
      ),
      (
          "Estimator / Inspector",
          "Conducts initial site assessments, uses thermal imaging and "
          "moisture meters to map damage, defines the scope of work, and "
          "generates quotes.",
          ("remediator",),
      ),
      (
          "Dispatcher / Scheduler",
          "Coordinates site visits, crew shifts, and equipment delivery/pickup "
          "across job sites.",
          ("remediator",),
      ),
      (
          "Billing & Insurance Coordinator",
          "Manages invoicing, tracks deductibles, and compiles photo "
          "documentation, psychrometric logs, and estimates into compliant "
          "packages for insurance claims (often using formats like Xactimate).",
          ("remediator",),
      ),
      (
          "Compliance / Safety Officer",
          "Tracks technician certifications (e.g., IICRC AMRT), maintains "
          "Safety Data Sheets (SDS) for chemicals, and logs OSHA/safety "
          "compliance.",
          ("remediator",),
      ),
  )

  entity_types = {
      entity_type.code: entity_type for entity_type in EntityType.query.all()
  }
  for role_name, description, entity_type_codes in role_definitions:
    role = Role.query.filter_by(name=role_name).first()
    if role is None:
      role = Role(name=role_name, description=description)
      db.session.add(role)
    else:
      role.description = description
    for code in entity_type_codes:
      entity_type = entity_types.get(code)
      if entity_type is not None and entity_type not in role.entity_types:
        role.entity_types.append(entity_type)
  db.session.commit()
