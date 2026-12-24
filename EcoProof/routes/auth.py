"""Authentication routes: login UI, Firebase ID-token session exchange, logout, and admin role management."""

from __future__ import annotations

from flask import (
    Blueprint,
    current_app,
    g,
    jsonify,
    make_response,
    render_template,
    request,
)

from services.auth_middleware import login_required, role_required
from services.firebase_admin_service import VALID_ROLES

auth_bp = Blueprint("auth", __name__)


@auth_bp.get("/login")
def login_page():
    next_url = request.args.get("next", "/dashboard")
    if not next_url.startswith("/") or next_url.startswith("//"):
        next_url = "/dashboard"
    return render_template("login.html", next_url=next_url)


@auth_bp.post("/api/auth/session")
def create_session():
    """Verify a Firebase ID token from the Web SDK and issue an HttpOnly session cookie."""
    fb = current_app.extensions["firebase"]
    if not fb.available:
        return jsonify({
            "error": "firebase_not_configured",
            "message": fb.init_error or "Firebase Admin SDK is not configured.",
        }), 503

    data = request.get_json(silent=True) or {}
    id_token = (data.get("idToken") or "").strip()
    display_name = (data.get("displayName") or "").strip() or None
    organization = (data.get("organization") or "").strip() or None

    if not id_token:
        return jsonify({"error": "missing_token", "message": "idToken is required."}), 400

    try:
        decoded = fb.verify_id_token(id_token)
        profile = fb.sync_user_profile(
            decoded,
            display_name=display_name,
            organization=organization,
        )
        current_app.extensions["mysql_sync"].sync_user(profile)
        session_cookie = fb.create_session_cookie(id_token, days=5)
    except Exception as exc:
        return jsonify({
            "error": "invalid_token",
            "message": f"Firebase token verification failed: {exc}",
        }), 401

    resp = make_response(jsonify({"ok": True, "user": profile}))
    resp.set_cookie(
        current_app.config["SESSION_COOKIE_NAME"],
        session_cookie,
        max_age=5 * 24 * 60 * 60,
        httponly=True,
        secure=current_app.config["SESSION_COOKIE_SECURE"],
        samesite=current_app.config["SESSION_COOKIE_SAMESITE"],
        path="/",
    )
    return resp


@auth_bp.post("/api/auth/logout")
def logout():
    """Clear the HttpOnly Firebase session cookie and optionally revoke refresh tokens."""
    fb = current_app.extensions["firebase"]
    cookie = request.cookies.get(current_app.config["SESSION_COOKIE_NAME"])
    if fb and fb.available and cookie:
        try:
            decoded = fb.verify_session_cookie(cookie)
            if request.get_json(silent=True) and request.get_json(silent=True).get("revokeAll"):
                fb.revoke_refresh_tokens(decoded["uid"])
        except Exception:
            pass

    resp = make_response(jsonify({"ok": True}))
    resp.delete_cookie(current_app.config["SESSION_COOKIE_NAME"], path="/")
    return resp


@auth_bp.get("/api/auth/profile")
@login_required
def get_profile():
    return jsonify({"user": g.user})


@auth_bp.patch("/api/auth/profile")
@login_required
def update_profile():
    fb = current_app.extensions["firebase"]
    data = request.get_json(silent=True) or {}
    decoded = g.firebase_claims or {"uid": g.user["uid"]}
    profile = fb.sync_user_profile(
        decoded,
        display_name=data.get("displayName"),
        organization=data.get("organization"),
    )
    current_app.extensions["mysql_sync"].sync_user(profile)
    return jsonify({"ok": True, "user": profile})


@auth_bp.post("/api/auth/assign-role")
@role_required("admin")
def assign_role():
    """Admin-only endpoint to update a user's Firebase custom claim & Firestore role."""
    data = request.get_json(silent=True) or {}
    target_uid = (data.get("uid") or "").strip()
    new_role = (data.get("role") or "").strip().lower()

    if not target_uid or new_role not in VALID_ROLES:
        return jsonify({
            "error": "invalid_input",
            "message": f"Provide valid uid and role in {sorted(VALID_ROLES)}.",
        }), 400

    fb = current_app.extensions["firebase"]
    repo = current_app.extensions["repo"]
    try:
        updated = fb.set_user_role(target_uid, new_role)
        current_app.extensions["mysql_sync"].sync_user(updated)
        repo.log_audit(
            "user.role_updated",
            g.user,
            "user",
            target_uid,
            {"newRole": new_role},
        )
    except Exception as exc:
        return jsonify({"error": "role_update_failed", "message": str(exc)}), 400

    return jsonify({"ok": True, "user": updated})
