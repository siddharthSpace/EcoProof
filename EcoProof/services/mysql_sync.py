"""Optional MySQL relational sync adapter for core transactions & reporting.

When `MYSQL_ENABLED=false` (default), every method is a safe no-op so the app runs
purely on Firebase Auth + Cloud Firestore + Firebase Storage.
When enabled, writes mirror cleanly into the MySQL schema in `sql/schema_mysql.sql`.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from config import Config

logger = logging.getLogger(__name__)


def _to_mysql_dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            return value.astimezone(timezone.utc).replace(tzinfo=None)
        return value
    return datetime.now(timezone.utc).replace(tzinfo=None)


class MySQLSyncAdapter:
    """Non-blocking mirror writer to MySQL for backwards-compatible reporting."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self.enabled = config.MYSQL_ENABLED

    def _connect(self):
        import pymysql

        return pymysql.connect(
            host=self.config.MYSQL_HOST,
            port=self.config.MYSQL_PORT,
            user=self.config.MYSQL_USER,
            password=self.config.MYSQL_PASSWORD,
            database=self.config.MYSQL_DATABASE,
            charset="utf8mb4",
            autocommit=True,
            connect_timeout=5,
        )

    def ping(self) -> Optional[bool]:
        if not self.enabled:
            return None
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
            return True
        except Exception as exc:
            logger.warning("MySQL health check failed: %s", exc)
            return False

    def sync_user(self, profile: Dict[str, Any]) -> None:
        if not self.enabled:
            return
        sql = """
            INSERT INTO users (firebase_uid, email, phone_number, display_name, role, organization)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
              email = VALUES(email),
              phone_number = VALUES(phone_number),
              display_name = VALUES(display_name),
              role = VALUES(role),
              organization = VALUES(organization)
        """
        self._exec(
            sql,
            (
                profile.get("uid"),
                profile.get("email") or None,
                profile.get("phoneNumber") or None,
                (profile.get("displayName") or "EcoProof Member").strip(),
                profile.get("role") or "user",
                profile.get("organization") or None,
            ),
        )

    def sync_request(self, doc: Dict[str, Any]) -> None:
        if not self.enabled:
            return
        geo = doc.get("geo") or {}
        sql = """
            INSERT INTO ewaste_requests (
              request_id, owner_uid, category, description, estimated_weight_kg,
              pickup_address, status, assigned_recycler_uid, assigned_recycler_name,
              batch_id, geo_lat, geo_lng
            )
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON DUPLICATE KEY UPDATE
              status = VALUES(status),
              assigned_recycler_uid = VALUES(assigned_recycler_uid),
              assigned_recycler_name = VALUES(assigned_recycler_name),
              batch_id = VALUES(batch_id),
              estimated_weight_kg = VALUES(estimated_weight_kg),
              pickup_address = VALUES(pickup_address)
        """
        self._exec(
            sql,
            (
                doc["requestId"],
                doc["ownerUid"],
                doc["category"],
                doc["description"],
                doc["estimatedWeightKg"],
                doc["pickupAddress"],
                doc["status"],
                doc.get("assignedRecyclerUid"),
                doc.get("assignedRecyclerName"),
                doc.get("batchId"),
                geo.get("lat"),
                geo.get("lng"),
            ),
        )

    def sync_batch(self, doc: Dict[str, Any]) -> None:
        if not self.enabled:
            return
        sql = """
            INSERT INTO batches (
              batch_id, category, status, collection_weight_kg,
              assigned_recycler_uid, assigned_recycler_name,
              receipt_url, receipt_storage_path, created_by_uid
            )
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON DUPLICATE KEY UPDATE
              status = VALUES(status),
              collection_weight_kg = VALUES(collection_weight_kg),
              assigned_recycler_uid = VALUES(assigned_recycler_uid),
              assigned_recycler_name = VALUES(assigned_recycler_name),
              receipt_url = VALUES(receipt_url),
              receipt_storage_path = VALUES(receipt_storage_path)
        """
        self._exec(
            sql,
            (
                doc["batchId"],
                doc["category"],
                doc["status"],
                doc["collectionWeightKg"],
                doc.get("assignedRecyclerUid"),
                doc.get("assignedRecyclerName", "Unassigned"),
                doc.get("receiptUrl"),
                doc.get("receiptStoragePath"),
                doc["createdByUid"],
            ),
        )
        for req_id in doc.get("requestIds", []):
            self._exec(
                "INSERT IGNORE INTO batch_requests (batch_id, request_id) VALUES (%s, %s)",
                (doc["batchId"], req_id),
            )

    def sync_evidence(self, doc: Dict[str, Any]) -> None:
        if not self.enabled:
            return
        geo = doc.get("geo") or {}
        sql = """
            INSERT INTO evidence_media (
              evidence_id, batch_id, stage, storage_path, download_url,
              content_type, file_size_bytes, geo_lat, geo_lng, caption,
              uploaded_by_uid, uploaded_by_role, captured_at
            )
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON DUPLICATE KEY UPDATE
              caption = VALUES(caption)
        """
        self._exec(
            sql,
            (
                doc["evidenceId"],
                doc["batchId"],
                doc["stage"],
                doc["storagePath"],
                doc["downloadUrl"],
                doc["contentType"],
                int(doc["fileSizeBytes"]),
                geo.get("lat"),
                geo.get("lng"),
                doc.get("caption", ""),
                doc["uploadedByUid"],
                doc["uploadedByRole"],
                _to_mysql_dt(doc.get("capturedAt")),
            ),
        )

    def _exec(self, sql: str, params: tuple[Any, ...]) -> None:
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(sql, params)
        except Exception as exc:
            logger.warning("MySQL sync skipped due to error: %s", exc)
