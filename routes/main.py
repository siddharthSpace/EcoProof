"""Main web routes, role-aware dashboard, public QR batch verification, and health check."""

from __future__ import annotations

from flask import (
    Blueprint,
    Response,
    current_app,
    g,
    jsonify,
    render_template,
    request,
    url_for,
)

from services.auth_middleware import login_required
from services.qr_service import generate_qr_png_bytes
from services.repository import BATCH_ID_RE

main_bp = Blueprint("main", __name__)


@main_bp.get("/")
def index():
    return render_template("index.html")


@main_bp.get("/health")
def health():
    fb = current_app.extensions["firebase"]
    mysql = current_app.extensions["mysql_sync"]
    cfg = current_app.extensions["ecoproof_config"]
    return jsonify({
        "status": "ok",
        "projectId": cfg.FIREBASE_PROJECT_ID,
        "firebaseClientConfigured": cfg.is_firebase_client_configured(),
        "firebaseAdminAvailable": fb.available,
        "firebaseAdminError": None if fb.available else fb.init_error,
        "emulatorsEnabled": cfg.USE_FIREBASE_EMULATORS,
        "mysqlEnabled": mysql.enabled,
        "mysqlHealthy": mysql.ping(),
    })


@main_bp.get("/dashboard")
@login_required
def dashboard():
    repo = current_app.extensions["repo"]
    user = g.user
    role = user.get("role", "user")

    requests_list = repo.list_requests_for_actor(user, limit=50)
    batches_list = repo.list_batches_for_actor(user, limit=50)
    total_weight = round(sum(float(b.get("collectionWeightKg") or 0) for b in batches_list), 2)
    recycled_count = sum(1 for b in batches_list if b.get("status") == "recycled")
    pending_requests = sum(1 for r in requests_list if r.get("status") == "pending")

    all_users = repo.list_users(limit=100) if role == "admin" else []
    recyclers = [u for u in all_users if u.get("role") == "recycler"] if role == "admin" else []

    return render_template(
        "dashboard.html",
        requests_list=requests_list[:10],
        batches_list=batches_list[:10],
        all_users=all_users,
        recyclers=recyclers,
        stats={
            "totalRequests": len(requests_list),
            "pendingRequests": pending_requests,
            "totalBatches": len(batches_list),
            "recycledBatches": recycled_count,
            "totalWeightKg": total_weight,
        },
    )


@main_bp.get("/verify/<batch_id>")
def verify_batch(batch_id: str):
    """Public/partner QR verification lookup — strictly PII-free via `publicBatches`."""
    fb = current_app.extensions["firebase"]
    repo = current_app.extensions["repo"]
    batch = None
    error_message = None

    if not fb.available:
        error_message = "Firebase backend is not yet connected on this server."
    else:
        try:
            batch = repo.get_public_batch(batch_id.strip().upper())
        except Exception as exc:
            error_message = f"Unable to look up batch right now: {exc}"

    cfg = current_app.extensions["ecoproof_config"]
    verify_url = f"{cfg.APP_BASE_URL}{url_for('main.verify_batch', batch_id=batch_id.strip().upper())}"
    return render_template(
        "verify.html",
        batch_id=batch_id.strip().upper(),
        batch=batch,
        verify_url=verify_url,
        error_message=error_message,
    )


@main_bp.get("/verify/<batch_id>/qr.png")
def verify_batch_qr(batch_id: str):
    """Generate a QR code PNG pointing to the batch's public verification URL."""
    cfg = current_app.extensions["ecoproof_config"]
    clean_id = batch_id.strip().upper()
    if not BATCH_ID_RE.match(clean_id):
        return jsonify({"error": "invalid_batch_id", "message": "Invalid batch ID format."}), 400
    target_url = f"{cfg.APP_BASE_URL}{url_for('main.verify_batch', batch_id=clean_id)}"
    png_bytes = generate_qr_png_bytes(target_url)
    return Response(png_bytes, mimetype="image/png", headers={"Cache-Control": "public, max-age=3600"})


@main_bp.get("/api/verify/<batch_id>")
def api_verify_batch(batch_id: str):
    fb = current_app.extensions["firebase"]
    if not fb.available:
        return jsonify({"error": "firebase_not_configured"}), 503
    repo = current_app.extensions["repo"]
    batch = repo.get_public_batch(batch_id.strip().upper())
    if not batch:
        return jsonify({"error": "not_found", "message": "Batch not found."}), 404
    return jsonify(batch)
