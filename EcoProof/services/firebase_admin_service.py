"""Firebase Admin SDK initialization, token verification, and custom-claim management."""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from config import Config

logger = logging.getLogger(__name__)

VALID_ROLES = frozenset({"user", "recycler", "admin"})


class FirebaseAdminService:
    """Thread-safe wrapper around Firebase Admin Auth, Firestore, and Storage.

    Supports three initialization modes:
    1. Emulator mode (`USE_FIREBASE_EMULATORS=true`) — no service account required.
    2. Service account JSON from `FIREBASE_SERVICE_ACCOUNT_JSON` env var.
    3. Service account file from `GOOGLE_APPLICATION_CREDENTIALS` or ADC.
    """

    def __init__(self, config: Config) -> None:
        self.config = config
        self.app: Any = None
        self.auth_client: Any = None
        self.db: Any = None
        self.bucket: Any = None
        self.available: bool = False
        self.init_error: Optional[str] = None
        self._initialize()

    def _initialize(self) -> None:
        try:
            import firebase_admin
            from firebase_admin import auth, credentials, firestore, storage
        except ImportError as exc:
            self.init_error = (
                "firebase-admin package is not installed. Run: pip install -r requirements.txt"
            )
            logger.warning("%s (%s)", self.init_error, exc)
            return

        if self.config.USE_FIREBASE_EMULATORS:
            os.environ["FIREBASE_AUTH_EMULATOR_HOST"] = self.config.FIREBASE_AUTH_EMULATOR_HOST
            os.environ["FIRESTORE_EMULATOR_HOST"] = self.config.FIRESTORE_EMULATOR_HOST
            os.environ["FIREBASE_STORAGE_EMULATOR_HOST"] = self.config.FIREBASE_STORAGE_EMULATOR_HOST
        else:
            # load_dotenv() populates emulator host vars from .env into os.environ;
            # Firebase Admin SDK routes to local emulators whenever those vars are set,
            # so strip them explicitly when running against live Firebase.
            for var in (
                "FIREBASE_AUTH_EMULATOR_HOST",
                "FIRESTORE_EMULATOR_HOST",
                "FIREBASE_STORAGE_EMULATOR_HOST",
            ):
                os.environ.pop(var, None)

        try:
            if firebase_admin._apps:
                self.app = firebase_admin.get_app()
            else:
                options = {
                    "projectId": self.config.FIREBASE_PROJECT_ID,
                    "storageBucket": self.config.FIREBASE_STORAGE_BUCKET,
                }
                if self.config.FIREBASE_SERVICE_ACCOUNT_JSON.strip():
                    sa_info = json.loads(self.config.FIREBASE_SERVICE_ACCOUNT_JSON)
                    cred = credentials.Certificate(sa_info)
                    self.app = firebase_admin.initialize_app(cred, options)
                elif (
                    self.config.GOOGLE_APPLICATION_CREDENTIALS
                    and os.path.isfile(self.config.GOOGLE_APPLICATION_CREDENTIALS)
                ):
                    cred = credentials.Certificate(self.config.GOOGLE_APPLICATION_CREDENTIALS)
                    self.app = firebase_admin.initialize_app(cred, options)
                elif self.config.USE_FIREBASE_EMULATORS:
                    # Anonymous credentials work smoothly against local Firebase Emulators
                    self.app = firebase_admin.initialize_app(options=options)
                elif self.config.ENV.lower() == "development":
                    self.init_error = (
                        "Firebase Admin is not configured. Set USE_FIREBASE_EMULATORS=true "
                        "or provide GOOGLE_APPLICATION_CREDENTIALS or "
                        "FIREBASE_SERVICE_ACCOUNT_JSON."
                    )
                    logger.info("%s", self.init_error)
                    return
                else:
                    # Fallback to Application Default Credentials (e.g. Cloud Run / GCP)
                    self.app = firebase_admin.initialize_app(options=options)

            self.auth_client = auth
            database_id = self.config.FIRESTORE_DATABASE_ID or "(default)"
            if database_id == "(default)":
                self.db = firestore.client(app=self.app)
            else:
                self.db = firestore.client(app=self.app, database_id=database_id)

            try:
                self.bucket = storage.bucket(app=self.app)
            except Exception as storage_exc:  # pragma: no cover
                logger.warning("Storage bucket client unavailable: %s", storage_exc)
                self.bucket = None

            self.available = True
            logger.info(
                "Firebase Admin initialized (project=%s, db=%s, emulators=%s)",
                self.config.FIREBASE_PROJECT_ID,
                database_id,
                self.config.USE_FIREBASE_EMULATORS,
            )
        except Exception as exc:
            self.init_error = str(exc)
            self.available = False
            logger.warning("Firebase Admin initialization deferred: %s", exc)

    # ------------------------------------------------------------------
    # Token & Session Cookie Verification
    # ------------------------------------------------------------------
    def verify_id_token(self, id_token: str) -> Dict[str, Any]:
        if not self.available or not self.auth_client:
            raise RuntimeError(self.init_error or "Firebase Admin SDK is not configured.")
        check_revoked = not self.config.USE_FIREBASE_EMULATORS
        return self.auth_client.verify_id_token(
            id_token, app=self.app, check_revoked=check_revoked
        )

    def create_session_cookie(self, id_token: str, days: int = 5) -> str:
        if not self.available or not self.auth_client:
            raise RuntimeError(self.init_error or "Firebase Admin SDK is not configured.")
        expires_in = timedelta(days=days)
        return self.auth_client.create_session_cookie(
            id_token, expires_in=expires_in, app=self.app
        )

    def verify_session_cookie(self, cookie: str) -> Dict[str, Any]:
        if not self.available or not self.auth_client:
            raise RuntimeError(self.init_error or "Firebase Admin SDK is not configured.")
        check_revoked = not self.config.USE_FIREBASE_EMULATORS
        return self.auth_client.verify_session_cookie(
            cookie, app=self.app, check_revoked=check_revoked
        )

    def revoke_refresh_tokens(self, uid: str) -> None:
        if self.available and self.auth_client:
            self.auth_client.revoke_refresh_tokens(uid, app=self.app)

    # ------------------------------------------------------------------
    # Roles / Custom Claims & User Profile Bootstrapping
    # ------------------------------------------------------------------
    def set_user_role(self, uid: str, role: str) -> Dict[str, Any]:
        if role not in VALID_ROLES:
            raise ValueError(f"Invalid role '{role}'. Must be one of {sorted(VALID_ROLES)}.")
        if not self.available:
            raise RuntimeError(self.init_error or "Firebase Admin SDK is not configured.")

        user = self.auth_client.get_user(uid, app=self.app)
        claims = dict(user.custom_claims or {})
        claims["role"] = role
        self.auth_client.set_custom_user_claims(uid, claims, app=self.app)

        now = datetime.now(timezone.utc)
        profile_ref = self.db.collection("users").document(uid)
        profile_ref.set(
            {
                "uid": uid,
                "role": role,
                "updatedAt": now,
            },
            merge=True,
        )
        return profile_ref.get().to_dict() or {"uid": uid, "role": role}

    def sync_user_profile(
        self,
        decoded_token: Dict[str, Any],
        display_name: Optional[str] = None,
        organization: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Ensure a Firestore `users/{uid}` profile exists and return resolved role/profile."""
        uid = decoded_token["uid"]
        email = (decoded_token.get("email") or "").strip().lower()
        email_verified = bool(decoded_token.get("email_verified"))
        phone = decoded_token.get("phone_number") or ""
        token_name = decoded_token.get("name") or ""
        claim_role = decoded_token.get("role")

        now = datetime.now(timezone.utc)
        profile_ref = self.db.collection("users").document(uid)
        snapshot = profile_ref.get()
        existing = snapshot.to_dict() if snapshot.exists else {}

        # Bootstrap admin ONLY when email is verified and explicitly allowlisted in env.
        should_bootstrap_admin = (
            bool(email)
            and email_verified
            and email in self.config.BOOTSTRAP_ADMIN_EMAILS
        )

        if should_bootstrap_admin:
            resolved_role = "admin"
            if claim_role != "admin":
                self.set_user_role(uid, "admin")
        elif claim_role in VALID_ROLES:
            resolved_role = claim_role
        elif existing.get("role") in VALID_ROLES:
            resolved_role = existing["role"]
        else:
            resolved_role = "user"

        safe_name = (
            (display_name or "").strip()[:100]
            or existing.get("displayName")
            or token_name[:100]
            or (email.split("@")[0][:100] if email else "")
            or (f"User {phone[-4:]}" if phone else "EcoProof Member")
        )
        payload: Dict[str, Any] = {
            "uid": uid,
            "displayName": safe_name,
            "email": email[:254] if email else None,
            "phoneNumber": phone[:32] if phone else None,
            "role": resolved_role,
            "organization": (
                (organization or "").strip()[:120]
                if organization is not None
                else existing.get("organization", "")
            ) or None,
            "updatedAt": now,
        }
        if not snapshot.exists:
            payload["createdAt"] = now

        profile_ref.set(payload, merge=True)
        return profile_ref.get().to_dict() or payload
