"""Recycling batch routes: list, create (admin), detail + stage updates, evidence metadata attach."""

from __future__ import annotations

from flask import Blueprint, abort, current_app, g, jsonify, render_template, request, url_for

from services.auth_middleware import login_required, role_required
from services.repository import BATCH_STATUSES, CATEGORIES, EVIDENCE_STAGES

batches_bp = Blueprint("batches", __name__)


@batches_bp.get("/batches")
@login_required
def batches_page():
    repo = current_app.extensions["repo"]
    batches = repo.list_batches_for_actor(g.user, limit=100)
    is_admin = g.user.get("role") == "admin"
    recyclers = repo.list_users(role="recycler", limit=100) if is_admin else []
    available_requests = (
        [r for r in repo.list_requests_for_actor(g.user, limit=100) if not r.get("batchId") and r.get("status") != "cancelled"]
        if is_admin
        else []
    )
    return render_template(
        "batches.html",
        batches_list=batches,
        recyclers=recyclers,
        available_requests=available_requests,
        categories=CATEGORIES,
        batch_statuses=BATCH_STATUSES,
    )


@batches_bp.get("/batches/<batch_id>")
@login_required
def batch_detail_page(batch_id: str):
    repo = current_app.extensions["repo"]
    clean_id = batch_id.strip().upper()
    try:
        batch = repo.get_batch_for_actor(g.user, clean_id)
    except PermissionError:
        abort(403)
    if not batch:
        abort(404)

    evidence_list = repo.list_evidence(clean_id)
    can_upload = g.user.get("role") == "admin" or (
        g.user.get("role") == "recycler"
        and batch.get("assignedRecyclerUid") == g.user.get("uid")
    )
    cfg = current_app.extensions["ecoproof_config"]
    verify_url = f"{cfg.APP_BASE_URL}{url_for('main.verify_batch', batch_id=clean_id)}"
    return render_template(
        "batch_detail.html",
        batch=batch,
        evidence_list=evidence_list,
        can_upload=can_upload,
        batch_statuses=BATCH_STATUSES,
        evidence_stages=EVIDENCE_STAGES,
        verify_url=verify_url,
    )


@batches_bp.get("/api/batches")
@login_required
def api_list_batches():
    repo = current_app.extensions["repo"]
    return jsonify({"batches": repo.list_batches_for_actor(g.user, limit=100)})


@batches_bp.post("/api/batches")
@role_required("admin")
def api_create_batch():
    repo = current_app.extensions["repo"]
    data = request.get_json(silent=True) or {}
    try:
        created = repo.create_batch(g.user, data)
    except ValueError as exc:
        return jsonify({"error": "validation_error", "message": str(exc)}), 400
    return jsonify({"ok": True, "batch": created}), 201


@batches_bp.patch("/api/batches/<batch_id>")
@role_required("admin", "recycler")
def api_update_batch(batch_id: str):
    repo = current_app.extensions["repo"]
    data = request.get_json(silent=True) or {}
    clean_id = batch_id.strip().upper()
    try:
        updated = repo.update_batch(g.user, clean_id, data)
    except LookupError as exc:
        return jsonify({"error": "not_found", "message": str(exc)}), 404
    except PermissionError as exc:
        return jsonify({"error": "forbidden", "message": str(exc)}), 403
    except ValueError as exc:
        return jsonify({"error": "validation_error", "message": str(exc)}), 400
    return jsonify({"ok": True, "batch": updated})


@batches_bp.post("/api/batches/<batch_id>/evidence")
@role_required("admin", "recycler")
def api_attach_evidence(batch_id: str):
    repo = current_app.extensions["repo"]
    data = request.get_json(silent=True) or {}
    clean_id = batch_id.strip().upper()
    try:
        attached = repo.attach_evidence(g.user, clean_id, data)
    except LookupError as exc:
        return jsonify({"error": "not_found", "message": str(exc)}), 404
    except PermissionError as exc:
        return jsonify({"error": "forbidden", "message": str(exc)}), 403
    except ValueError as exc:
        return jsonify({"error": "validation_error", "message": str(exc)}), 400
    return jsonify({"ok": True, "evidence": attached}), 201
