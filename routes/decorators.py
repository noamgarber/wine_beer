from functools import wraps

from flask import jsonify, session

from services.auth import get_user
from .serializers import user_to_dict


def api_login_required(view_func):
  @wraps(view_func)
  def wrapped(*args, **kwargs):
    session_user = session.get("user")
    if not session_user:
      return jsonify({"error": "Authentication required."}), 401
    user = get_user(session_user.get("id"))
    if user is None:
      session.pop("user", None)
      return jsonify({"error": "Authentication required."}), 401
    session["user"] = user_to_dict(user)
    return view_func(*args, **kwargs)

  return wrapped


def company_admin_required(view_func):
  @wraps(view_func)
  def wrapped(*args, **kwargs):
    session_user = session.get("user")
    if not session_user:
      return jsonify({"error": "Authentication required."}), 401
    user = get_user(session_user.get("id"))
    if user is None:
      session.pop("user", None)
      return jsonify({"error": "Authentication required."}), 401
    if not any(role.name == "Admin" for role in user.roles):
      return jsonify({"error": "Company Admin access required."}), 403
    return view_func(*args, **kwargs)

  return wrapped


def remediator_company_required(view_func):
  @wraps(view_func)
  def wrapped(*args, **kwargs):
    session_user = session.get("user")
    if not session_user:
      return jsonify({"error": "Authentication required."}), 401
    user = get_user(session_user.get("id"))
    if user is None:
      session.pop("user", None)
      return jsonify({"error": "Authentication required."}), 401
    if user.company.entity_type.code != "remediator":
      return jsonify({
          "error": "Remediator company access required."
      }), 403
    return view_func(*args, **kwargs)

  return wrapped
