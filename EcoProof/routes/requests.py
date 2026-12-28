"""E-waste collection request routes (HTML view + Firebase-token-guarded JSON API)."""

from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, render_template, request

from services.auth_middleware import login_required
from services.repository import CATEGORIES, REQUEST_STATUSES

requests_bp = Blueprint("requests", __name__)


@requests_bp.get("/requests")
@login_required
def requests_page():
    repo = current_app.extensions["repo"]
    items = repo.list_requests_for_actor(g.user, limit=100)
    recyclers = repo.list_users(role="recycler", limit=100) if g.user.get("role") == "admin" else []
    return render_template(
        "requests.html",
        requests_list=items,
        recyclers=recyclers,
        categories=CATEGORIES,
        statuses=REQUEST_STATUSES,
    )


@requests_bp.get("/api/requests")
@login_required
def api_list_requests():
    repo = current_app.extensions["repo"]
    return jsonify({"requests": repo.list_requests_for_actor(g.user, limit=100)})


@requests_bp.post("/api/requests")
@login_required
def api_create_request():
    repo = current_app.extensions["repo"]
    data = request.get_json(silent=True) or {}
    try:
        created = repo.create_request(g.user, data)
    except ValueError as exc:
        return jsonify({"error": "validation_error", "message": str(exc)}), 400
    return jsonify({"ok": True, "request": created}), 201


@requests_bp.patch("/api/requests/<request_id>")
@login_required
def api_update_request(request_id: str):
    repo = current_app.extensions["repo"]
    data = request.get_json(silent=True) or {}
    clean_id = request_id.strip()
    try:
        updated = repo.update_request(g.user, clean_id, data)
    except LookupError as exc:
        return jsonify({"error": "not_found", "message": str(exc)}), 404
    except PermissionError as exc:
        return jsonify({"error": "forbidden", "message": str(exc)}), 403
    except ValueError as exc:
        return jsonify({"error": "validation_error", "message": str(exc)}), 400
    return jsonify({"ok": True, "request": updated})
