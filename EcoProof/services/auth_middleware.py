"""Authentication and RBAC decorators for Flask routes backed by Firebase Auth."""

from __future__ import annotations

from functools import wraps
from typing import Any, Callable, Dict, Optional

from flask import current_app, g, jsonify, redirect, request, url_for


def _wants_json() -> bool:
    if request.path.startswith("/api/"):
        return True
    best = request.accept_mimetypes.best_match(["application/json", "text/html"])
    return best == "application/json" and request.accept_mimetypes[best] > request.accept_mimetypes["text/html"]


def _extract_bearer_token() -> Optional[str]:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        return token or None
    return None


def resolve_current_user() -> Optional[Dict[str, Any]]:
    """Verify Firebase Bearer ID token OR HttpOnly session cookie and attach profile to `g`."""
    if hasattr(g, "_user_resolved"):
        return getattr(g, "user", None)

    g._user_resolved = True
    g.user = None
    g.firebase_claims = None

    fb = current_app.extensions.get("firebase")
    if not fb or not fb.available:
        return None

    decoded = None
    bearer = _extract_bearer_token()
    session_cookie = request.cookies.get(current_app.config["SESSION_COOKIE_NAME"])

    try:
        if bearer:
            decoded = fb.verify_id_token(bearer)
        elif session_cookie:
            decoded = fb.verify_session_cookie(session_cookie)
    except Exception:
        return None

    if not decoded:
        return None

    g.firebase_claims = decoded
    try:
        profile = fb.sync_user_profile(decoded)
    except Exception:
        claim_role = decoded.get("role") if decoded.get("role") in {"user", "recycler", "admin"} else "user"
        profile = {
            "uid": decoded["uid"],
            "email": decoded.get("email", ""),
            "phoneNumber": decoded.get("phone_number", ""),
            "displayName": decoded.get("name") or decoded.get("email") or "EcoProof Member",
            "role": claim_role,
            "organization": "",
        }
    g.user = profile
    return profile


def login_required(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Require a valid Firebase ID token or verified session cookie."""

    @wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        fb = current_app.extensions.get("firebase")
        if not fb or not fb.available:
            if _wants_json():
                return jsonify({
                    "error": "firebase_not_configured",
                    "message": "Firebase Admin SDK is not configured on the server.",
                }), 503
            return redirect(url_for("auth.login_page", next=request.path))

        user = resolve_current_user()
        if not user:
            if _wants_json():
                return jsonify({
                    "error": "unauthorized",
                    "message": "Authentication required. Provide a valid Firebase ID token or sign in.",
                }), 401
            return redirect(url_for("auth.login_page", next=request.path))
        return fn(*args, **kwargs)

    return wrapper


def role_required(*allowed_roles: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Require authenticated user with one of `allowed_roles`."""

    allowed = frozenset(allowed_roles)

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(fn)
        @login_required
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            user = g.user or {}
            role = user.get("role", "user")
            if role not in allowed:
                if _wants_json():
                    return jsonify({
                        "error": "forbidden",
                        "message": f"Role '{role}' is not authorized. Required: {sorted(allowed)}.",
                    }), 403
                return (
                    "Access denied: your account role does not have permission for this page.",
                    403,
                )
            return fn(*args, **kwargs)

        return wrapper

    return decorator
