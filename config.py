"""Centralized environment-driven configuration for EcoProof."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _as_list(value: str | None) -> List[str]:
    if not value:
        return []
    return [item.strip().lower() for item in value.split(",") if item.strip()]


def _as_positive_int(value: str | None, default: int) -> int:
    try:
        parsed = int(value) if value is not None else default
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default


def _as_base_url(value: str | None) -> str:
    return (value or "").strip().rstrip("/") or "http://localhost:5000"

@dataclass
class Config:
    # Flask
    ENV: str = field(default_factory=lambda: os.getenv("FLASK_ENV", "development"))
    DEBUG: bool = field(default_factory=lambda: _as_bool(os.getenv("FLASK_DEBUG"), True))
    PORT: int = field(default_factory=lambda: _as_positive_int(os.getenv("PORT"), 5000))
    SECRET_KEY: str = field(
        default_factory=lambda: os.getenv("SECRET_KEY") or secrets.token_hex(32)
    )
    SESSION_COOKIE_SECURE: bool = field(
        default_factory=lambda: _as_bool(os.getenv("SESSION_COOKIE_SECURE"), False)
    )
    SESSION_COOKIE_HTTPONLY: bool = True
    SESSION_COOKIE_SAMESITE: str = "Lax"
    SESSION_COOKIE_NAME: str = "ecoproof_session"
    APP_BASE_URL: str = field(
        default_factory=lambda: _as_base_url(os.getenv("APP_BASE_URL"))
    )

    # Firebase Project & Web Client Config (injected safely into templates from env)
    FIREBASE_PROJECT_ID: str = field(
        default_factory=lambda: os.getenv("FIREBASE_PROJECT_ID", "studio-6295343812-116bc")
    )
    FIREBASE_APP_ID: str = field(
        default_factory=lambda: os.getenv(
            "FIREBASE_APP_ID", "1:881793013142:web:64c0b0a545a56b1286f9b7"
        )
    )
    FIREBASE_API_KEY: str = field(default_factory=lambda: os.getenv("FIREBASE_API_KEY", ""))
    FIREBASE_AUTH_DOMAIN: str = field(
        default_factory=lambda: os.getenv(
            "FIREBASE_AUTH_DOMAIN", "studio-6295343812-116bc.firebaseapp.com"
        )
    )
    FIREBASE_STORAGE_BUCKET: str = field(
        default_factory=lambda: os.getenv(
            "FIREBASE_STORAGE_BUCKET", "studio-6295343812-116bc.firebasestorage.app"
        )
    )
    FIREBASE_MESSAGING_SENDER_ID: str = field(
        default_factory=lambda: os.getenv("FIREBASE_MESSAGING_SENDER_ID", "881793013142")
    )
    FIREBASE_MEASUREMENT_ID: str = field(
        default_factory=lambda: os.getenv("FIREBASE_MEASUREMENT_ID", "")
    )
    FIRESTORE_DATABASE_ID: str = field(
        default_factory=lambda: os.getenv("FIRESTORE_DATABASE_ID", "(default)")
    )

    # Firebase Admin SDK
    GOOGLE_APPLICATION_CREDENTIALS: str = field(
        default_factory=lambda: os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "")
    )
    FIREBASE_SERVICE_ACCOUNT_JSON: str = field(
        default_factory=lambda: os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON", "")
    )
    BOOTSTRAP_ADMIN_EMAILS: List[str] = field(
        default_factory=lambda: _as_list(os.getenv("BOOTSTRAP_ADMIN_EMAILS"))
    )

    # Emulators
    USE_FIREBASE_EMULATORS: bool = field(
        default_factory=lambda: _as_bool(os.getenv("USE_FIREBASE_EMULATORS"), False)
    )
    FIREBASE_AUTH_EMULATOR_HOST: str = field(
        default_factory=lambda: os.getenv("FIREBASE_AUTH_EMULATOR_HOST", "127.0.0.1:9099")
    )
    FIRESTORE_EMULATOR_HOST: str = field(
        default_factory=lambda: os.getenv("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8080")
    )
    FIREBASE_STORAGE_EMULATOR_HOST: str = field(
        default_factory=lambda: os.getenv("FIREBASE_STORAGE_EMULATOR_HOST", "127.0.0.1:9199")
    )

    # Optional MySQL relational sync
    MYSQL_ENABLED: bool = field(
        default_factory=lambda: _as_bool(os.getenv("MYSQL_ENABLED"), False)
    )
    MYSQL_HOST: str = field(default_factory=lambda: os.getenv("MYSQL_HOST", "127.0.0.1"))
    MYSQL_PORT: int = field(default_factory=lambda: _as_positive_int(os.getenv("MYSQL_PORT"), 3306))
    MYSQL_USER: str = field(default_factory=lambda: os.getenv("MYSQL_USER", "ecoproof_user"))
    MYSQL_PASSWORD: str = field(default_factory=lambda: os.getenv("MYSQL_PASSWORD", ""))
    MYSQL_DATABASE: str = field(default_factory=lambda: os.getenv("MYSQL_DATABASE", "ecoproof_db"))

    # Uploads
    MAX_EVIDENCE_MB: int = field(
        default_factory=lambda: _as_positive_int(os.getenv("MAX_EVIDENCE_MB"), 10)
    )

    def firebase_web_config(self) -> Dict[str, object]:
        """Return only public Firebase Web SDK configuration for client templates."""
        return {
            "apiKey": self.FIREBASE_API_KEY,
            "authDomain": self.FIREBASE_AUTH_DOMAIN,
            "projectId": self.FIREBASE_PROJECT_ID,
            "storageBucket": self.FIREBASE_STORAGE_BUCKET,
            "messagingSenderId": self.FIREBASE_MESSAGING_SENDER_ID,
            "appId": self.FIREBASE_APP_ID,
            "measurementId": self.FIREBASE_MEASUREMENT_ID or None,
            "databaseId": self.FIRESTORE_DATABASE_ID,
            "useEmulators": self.USE_FIREBASE_EMULATORS,
            "emulators": {
                "authHost": self.FIREBASE_AUTH_EMULATOR_HOST,
                "firestoreHost": self.FIRESTORE_EMULATOR_HOST,
                "storageHost": self.FIREBASE_STORAGE_EMULATOR_HOST,
            },
            "maxEvidenceMb": self.MAX_EVIDENCE_MB,
        }

    def is_firebase_client_configured(self) -> bool:
        key = self.FIREBASE_API_KEY.strip()
        is_placeholder = not key or key.lower().startswith(("your-", "replace-"))
        return bool(not is_placeholder and self.FIREBASE_PROJECT_ID and self.FIREBASE_APP_ID)
