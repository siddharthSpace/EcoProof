"""EcoProof — Traceable E-Waste Recycling Proof (VS Labs Group 9, MES IMCC Pune).

Flask application factory integrating Firebase Authentication (Email/Password,
Google Sign-In, Phone Auth), Cloud Firestore, Firebase Storage, QR Batch
Verification, and optional MySQL relational sync.
"""

from __future__ import annotations

import logging

from flask import Flask, g, jsonify, redirect, render_template, request

from config import Config
from routes.auth import auth_bp
from routes.batches import batches_bp
from routes.main import main_bp
from routes.requests import requests_bp
from services.auth_middleware import resolve_current_user
from services.firebase_admin_service import FirebaseAdminService
from services.mysql_sync import MySQLSyncAdapter
from services.repository import EcoProofRepository


def create_app(config: Config | None = None) -> Flask:
    cfg = config or Config()
    logging.basicConfig(
        level=logging.DEBUG if cfg.DEBUG else logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    app = Flask(__name__)
    app.config["SECRET_KEY"] = cfg.SECRET_KEY
    app.config["SESSION_COOKIE_NAME"] = cfg.SESSION_COOKIE_NAME
    app.config["SESSION_COOKIE_SECURE"] = cfg.SESSION_COOKIE_SECURE
    app.config["SESSION_COOKIE_HTTPONLY"] = cfg.SESSION_COOKIE_HTTPONLY
    app.config["SESSION_COOKIE_SAMESITE"] = cfg.SESSION_COOKIE_SAMESITE
    app.config["MAX_CONTENT_LENGTH"] = cfg.MAX_EVIDENCE_MB * 1024 * 1024

    firebase_service = FirebaseAdminService(cfg)
    mysql_sync = MySQLSyncAdapter(cfg)
    repo = EcoProofRepository(firebase_service, mysql_sync)

    app.extensions["ecoproof_config"] = cfg
    app.extensions["firebase"] = firebase_service
    app.extensions["mysql_sync"] = mysql_sync
    app.extensions["repo"] = repo

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(requests_bp)
    app.register_blueprint(batches_bp)

    @app.before_request
    def load_user() -> None:
        if request.endpoint == "static":
            return
        # Firebase authorizes `localhost` by default, not `127.0.0.1`.
        # In local dev, redirect browser GETs from 127.0.0.1 -> localhost so
        # Google Sign-In, Phone reCAPTCHA, and session cookies share one host.
        if (
            cfg.DEBUG
            and request.method == "GET"
            and not request.path.startswith("/api/")
            and request.path != "/health"
            and request.host.split(":")[0] == "127.0.0.1"
        ):
            port_suffix = f":{request.host.split(':')[1]}" if ":" in request.host else ""
            target = f"{request.scheme}://localhost{port_suffix}{request.full_path.rstrip('?')}"
            return redirect(target, code=302)
        resolve_current_user()

    @app.context_processor
    def inject_globals():
        return {
            "current_user": getattr(g, "user", None),
            "firebase_web_config": cfg.firebase_web_config(),
            "firebase_client_ready": cfg.is_firebase_client_configured(),
            "firebase_admin_ready": firebase_service.available,
            "firebase_admin_error": firebase_service.init_error,
            "emulators_enabled": cfg.USE_FIREBASE_EMULATORS,
            "mysql_enabled": cfg.MYSQL_ENABLED,
        }

    @app.after_request
    def apply_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    @app.errorhandler(403)
    def forbidden(_err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "forbidden", "message": "Access denied."}), 403
        return render_template("base.html", error_code=403, error_title="Access Denied", error_message="Your account role does not have permission to view this resource."), 403

    @app.errorhandler(404)
    def not_found(_err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "not_found", "message": "Resource not found."}), 404
        return render_template("base.html", error_code=404, error_title="Not Found", error_message="The requested page or batch record does not exist."), 404

    return app


app = create_app()

if __name__ == "__main__":
    cfg = app.extensions["ecoproof_config"]
    print(f"Open EcoProof at: http://localhost:{cfg.PORT}/login (use localhost for Firebase Google/Phone Auth)")
    app.run(host="0.0.0.0", port=cfg.PORT, debug=cfg.DEBUG)
