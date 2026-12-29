"""EcoProof Firestore repository + PII-safe public batch projection + audit logging."""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from services.firebase_admin_service import FirebaseAdminService
from services.mysql_sync import MySQLSyncAdapter


def _field_filter(field: str, op: str, value: Any):
    """Lazily import Firestore FieldFilter so Flask boots gracefully before deps install."""
    from google.cloud.firestore_v1.base_query import FieldFilter

    return FieldFilter(field, op, value)

CATEGORIES = ("laptops", "smartphones", "batteries", "appliances", "monitors", "mixed", "other")
REQUEST_STATUSES = ("pending", "assigned", "collected", "batched", "cancelled")
BATCH_STATUSES = (
    "created",
    "collected",
    "before_processing",
    "in_process",
    "after_processing",
    "recycled",
)
EVIDENCE_STAGES = ("before_processing", "in_process", "after_processing", "receipt")
ALLOWED_IMAGE_TYPES = ("image/jpeg", "image/png", "image/webp")
ALLOWED_RECEIPT_TYPES = ("image/jpeg", "image/png", "image/webp", "application/pdf")

BATCH_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,40}$")


def serialize_ts(value: Any) -> str:
    if isinstance(value, datetime):
        normalized = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value
        return normalized.astimezone(timezone.utc).isoformat()
    if value is None:
        return ""
    return str(value)


def _round_coord(val: Any) -> Optional[float]:
    try:
        return round(float(val), 2)  # ~1.1 km precision — safe for public verification
    except (TypeError, ValueError):
        return None


def serialize_doc(data: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for key, val in data.items():
        if isinstance(val, datetime):
            out[key] = serialize_ts(val)
        elif isinstance(val, list):
            out[key] = [
                serialize_doc(item) if isinstance(item, dict) else item for item in val
            ]
        elif isinstance(val, dict):
            out[key] = serialize_doc(val)
        else:
            out[key] = val
    return out


class EcoProofRepository:
    """Centralized Firestore data access layer with optional MySQL mirroring."""

    def __init__(self, firebase: FirebaseAdminService, mysql_sync: MySQLSyncAdapter) -> None:
        self.fb = firebase
        self.mysql = mysql_sync

    @property
    def db(self):
        if not self.fb.available or self.fb.db is None:
            raise RuntimeError(self.fb.init_error or "Firestore is not configured.")
        return self.fb.db

    # ------------------------------------------------------------------
    # Audit Logging (append-only, server-side)
    # ------------------------------------------------------------------
    def log_audit(
        self,
        action: str,
        actor: Dict[str, Any],
        target_type: str,
        target_id: str,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.db.collection("auditLogs").add(
            {
                "action": action[:80],
                "actorUid": actor.get("uid", ""),
                "actorRole": actor.get("role", "user"),
                "targetType": target_type[:40],
                "targetId": target_id[:80],
                "details": details or {},
                "createdAt": datetime.now(timezone.utc),
            }
        )

    # ------------------------------------------------------------------
    # Users
    # ------------------------------------------------------------------
    def list_users(self, role: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        query = self.db.collection("users")
        if role:
            query = query.where(filter=_field_filter("role", "==", role))
        docs = query.limit(limit).stream()
        return [serialize_doc(d.to_dict() or {}) for d in docs]

    def get_user(self, uid: str) -> Optional[Dict[str, Any]]:
        snap = self.db.collection("users").document(uid).get()
        return serialize_doc(snap.to_dict() or {}) if snap.exists else None

    # ------------------------------------------------------------------
    # E-Waste Requests
    # ------------------------------------------------------------------
    def create_request(self, actor: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
        category = (payload.get("category") or "mixed").strip().lower()
        if category not in CATEGORIES:
            raise ValueError(f"Unsupported category '{category}'.")

        description = (payload.get("description") or "").strip()
        pickup_address = (payload.get("pickupAddress") or "").strip()
        if not description or len(description) > 1000:
            raise ValueError("Description must be 1–1000 characters.")
        if not pickup_address or len(pickup_address) > 300:
            raise ValueError("Pickup address must be 1–300 characters.")

        try:
            weight = float(payload.get("estimatedWeightKg") or 0)
        except (TypeError, ValueError) as exc:
            raise ValueError("Estimated weight must be a number.") from exc
        if weight <= 0 or weight > 50000:
            raise ValueError("Estimated weight must be between 0.01 and 50,000 kg.")

        geo = None
        if isinstance(payload.get("geo"), dict):
            lat = payload["geo"].get("lat")
            lng = payload["geo"].get("lng")
            if lat is not None and lng is not None:
                lat_f, lng_f = float(lat), float(lng)
                if -90 <= lat_f <= 90 and -180 <= lng_f <= 180:
                    geo = {"lat": lat_f, "lng": lng_f}

        request_id = f"REQ-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
        now = datetime.now(timezone.utc)
        doc = {
            "requestId": request_id,
            "ownerUid": actor["uid"],
            "ownerDisplayName": (actor.get("displayName") or "EcoProof Member")[:100],
            "ownerEmail": (actor.get("email") or "")[:254],
            "ownerPhone": (actor.get("phoneNumber") or "")[:32],
            "pickupAddress": pickup_address,
            "category": category,
            "description": description,
            "estimatedWeightKg": round(weight, 2),
            "status": "pending",
            "assignedRecyclerUid": None,
            "assignedRecyclerName": None,
            "batchId": None,
            "geo": geo,
            "createdAt": now,
            "updatedAt": now,
        }
        self.db.collection("requests").document(request_id).set(doc)
        self.mysql.sync_user(actor)
        self.mysql.sync_request(doc)
        self.log_audit("request.created", actor, "request", request_id, {"category": category, "weightKg": doc["estimatedWeightKg"]})
        return serialize_doc(doc)

    def list_requests_for_actor(self, actor: Dict[str, Any], limit: int = 100) -> List[Dict[str, Any]]:
        role = actor.get("role", "user")
        col = self.db.collection("requests")
        if role == "admin":
            query = col.order_by("createdAt", direction="DESCENDING").limit(limit)
        elif role == "recycler":
            query = (
                col.where(filter=_field_filter("assignedRecyclerUid", "==", actor["uid"]))
                .limit(limit)
            )
        else:
            query = col.where(filter=_field_filter("ownerUid", "==", actor["uid"])).limit(limit)

        results = [serialize_doc(d.to_dict() or {}) for d in query.stream()]
        results.sort(key=lambda r: r.get("createdAt", ""), reverse=True)
        return results

    def update_request(
        self, actor: Dict[str, Any], request_id: str, payload: Dict[str, Any]
    ) -> Dict[str, Any]:
        ref = self.db.collection("requests").document(request_id)
        snap = ref.get()
        if not snap.exists:
            raise LookupError("Request not found.")
        current = snap.to_dict() or {}
        role = actor.get("role", "user")
        now = datetime.now(timezone.utc)
        updates: Dict[str, Any] = {"updatedAt": now}

        if role == "admin":
            if "assignedRecyclerUid" in payload:
                r_uid = (payload.get("assignedRecyclerUid") or "").strip() or None
                updates["assignedRecyclerUid"] = r_uid
                if r_uid:
                    recycler = self.get_user(r_uid)
                    updates["assignedRecyclerName"] = (
                        (recycler or {}).get("organization")
                        or (recycler or {}).get("displayName")
                        or payload.get("assignedRecyclerName")
                        or "Assigned Recycler"
                    )[:120]
                    if current.get("status") == "pending":
                        updates["status"] = "assigned"
                else:
                    updates["assignedRecyclerName"] = None
            if "status" in payload:
                st = str(payload["status"]).strip().lower()
                if st not in REQUEST_STATUSES:
                    raise ValueError(f"Invalid request status '{st}'.")
                updates["status"] = st
        elif role == "recycler":
            if current.get("assignedRecyclerUid") != actor["uid"]:
                raise PermissionError("You are not assigned to this request.")
            st = str(payload.get("status", "")).strip().lower()
            if st not in {"assigned", "collected", "batched"}:
                raise ValueError("Recyclers may only set status to assigned, collected, or batched.")
            updates["status"] = st
        else:
            if current.get("ownerUid") != actor["uid"]:
                raise PermissionError("You can only modify your own request.")
            if current.get("status") != "pending":
                raise ValueError("Only pending requests can be cancelled by the owner.")
            if payload.get("status") == "cancelled":
                updates["status"] = "cancelled"
            else:
                raise ValueError("Owners may only cancel pending requests.")

        ref.update(updates)
        merged = ref.get().to_dict() or {}
        self.mysql.sync_request(merged)
        self.log_audit("request.updated", actor, "request", request_id, {"status": merged.get("status")})
        return serialize_doc(merged)

    # ------------------------------------------------------------------
    # Batches & Public PII-Free Mirror
    # ------------------------------------------------------------------
    def create_batch(self, actor: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
        if actor.get("role") != "admin":
            raise PermissionError("Only admins can create recycling batches.")

        raw_id = (payload.get("batchId") or "").strip().upper()
        batch_id = raw_id or f"ECP-{datetime.now(timezone.utc).strftime('%Y')}-{uuid.uuid4().hex[:6].upper()}"
        if not BATCH_ID_RE.match(batch_id):
            raise ValueError("Batch ID must be 3–40 alphanumeric, hyphen, or underscore characters.")

        batch_ref = self.db.collection("batches").document(batch_id)
        if batch_ref.get().exists:
            raise ValueError(f"Batch '{batch_id}' already exists.")

        category = (payload.get("category") or "mixed").strip().lower()
        if category not in CATEGORIES:
            raise ValueError(f"Unsupported category '{category}'.")

        try:
            weight = float(payload.get("collectionWeightKg") or 0)
        except (TypeError, ValueError) as exc:
            raise ValueError("Collection weight must be a number.") from exc
        if weight <= 0 or weight > 100000:
            raise ValueError("Collection weight must be between 0.01 and 100,000 kg.")

        request_ids: List[str] = [
            str(r).strip() for r in (payload.get("requestIds") or []) if str(r).strip()
        ][:100]

        owner_uids: List[str] = []
        for req_id in request_ids:
            req_snap = self.db.collection("requests").document(req_id).get()
            if req_snap.exists:
                req_data = req_snap.to_dict() or {}
                if req_data.get("ownerUid") and req_data["ownerUid"] not in owner_uids:
                    owner_uids.append(req_data["ownerUid"])

        recycler_uid = (payload.get("assignedRecyclerUid") or "").strip() or None
        recycler_name = (payload.get("assignedRecyclerName") or "").strip()[:120]
        if recycler_uid and not recycler_name:
            recycler = self.get_user(recycler_uid)
            recycler_name = (
                (recycler or {}).get("organization")
                or (recycler or {}).get("displayName")
                or "Authorized Recycler"
            )[:120]
        if not recycler_name:
            recycler_name = "Pending Assignment"

        now = datetime.now(timezone.utc)
        doc = {
            "batchId": batch_id,
            "status": "created",
            "category": category,
            "collectionWeightKg": round(weight, 2),
            "requestIds": request_ids,
            "ownerUids": owner_uids,
            "assignedRecyclerUid": recycler_uid,
            "assignedRecyclerName": recycler_name,
            "internalNotes": (payload.get("internalNotes") or "").strip()[:1000],
            "receiptUrl": None,
            "receiptStoragePath": None,
            "createdByUid": actor["uid"],
            "createdAt": now,
            "updatedAt": now,
        }
        batch_ref.set(doc)

        # Link included requests to this batch
        for req_id in request_ids:
            req_ref = self.db.collection("requests").document(req_id)
            if req_ref.get().exists:
                req_updates = {"batchId": batch_id, "status": "batched", "updatedAt": now}
                if recycler_uid:
                    req_updates["assignedRecyclerUid"] = recycler_uid
                    req_updates["assignedRecyclerName"] = recycler_name
                req_ref.update(req_updates)
                self.mysql.sync_request(req_ref.get().to_dict() or {})

        self.mysql.sync_batch(doc)
        self.rebuild_public_batch(batch_id)
        self.log_audit("batch.created", actor, "batch", batch_id, {"weightKg": doc["collectionWeightKg"]})
        return serialize_doc(doc)

    def get_batch_for_actor(self, actor: Dict[str, Any], batch_id: str) -> Optional[Dict[str, Any]]:
        snap = self.db.collection("batches").document(batch_id).get()
        if not snap.exists:
            return None
        data = snap.to_dict() or {}
        role = actor.get("role", "user")
        uid = actor.get("uid")
        if (
            role == "admin"
            or data.get("assignedRecyclerUid") == uid
            or uid in (data.get("ownerUids") or [])
        ):
            return serialize_doc(data)
        raise PermissionError("You do not have access to this batch.")

    def list_batches_for_actor(self, actor: Dict[str, Any], limit: int = 100) -> List[Dict[str, Any]]:
        role = actor.get("role", "user")
        col = self.db.collection("batches")
        if role == "admin":
            query = col.limit(limit)
        elif role == "recycler":
            query = col.where(filter=_field_filter("assignedRecyclerUid", "==", actor["uid"])).limit(limit)
        else:
            query = col.where(filter=_field_filter("ownerUids", "array_contains", actor["uid"])).limit(limit)

        results = [serialize_doc(d.to_dict() or {}) for d in query.stream()]
        results.sort(key=lambda b: b.get("updatedAt", ""), reverse=True)
        return results

    def update_batch(
        self, actor: Dict[str, Any], batch_id: str, payload: Dict[str, Any]
    ) -> Dict[str, Any]:
        ref = self.db.collection("batches").document(batch_id)
        snap = ref.get()
        if not snap.exists:
            raise LookupError("Batch not found.")
        current = snap.to_dict() or {}
        role = actor.get("role", "user")
        is_assigned = current.get("assignedRecyclerUid") == actor["uid"]

        if role != "admin" and not (role == "recycler" and is_assigned):
            raise PermissionError("Only admins or the assigned recycler may update this batch.")

        updates: Dict[str, Any] = {"updatedAt": datetime.now(timezone.utc)}
        if "status" in payload:
            status = str(payload["status"]).strip().lower()
            if status not in BATCH_STATUSES:
                raise ValueError(f"Invalid batch status '{status}'.")
            updates["status"] = status
        if "internalNotes" in payload:
            updates["internalNotes"] = str(payload.get("internalNotes") or "").strip()[:1000]

        if role == "admin":
            if "assignedRecyclerUid" in payload:
                r_uid = (payload.get("assignedRecyclerUid") or "").strip() or None
                updates["assignedRecyclerUid"] = r_uid
                if r_uid:
                    recycler = self.get_user(r_uid)
                    updates["assignedRecyclerName"] = (
                        (recycler or {}).get("organization")
                        or (recycler or {}).get("displayName")
                        or payload.get("assignedRecyclerName")
                        or "Authorized Recycler"
                    )[:120]
            if "collectionWeightKg" in payload:
                w = float(payload["collectionWeightKg"])
                if w <= 0 or w > 100000:
                    raise ValueError("Collection weight must be between 0.01 and 100,000 kg.")
                updates["collectionWeightKg"] = round(w, 2)

        ref.update(updates)
        merged = ref.get().to_dict() or {}
        self.mysql.sync_batch(merged)
        self.rebuild_public_batch(batch_id)
        self.log_audit("batch.updated", actor, "batch", batch_id, {"status": merged.get("status")})
        return serialize_doc(merged)

    # ------------------------------------------------------------------
    # Evidence Metadata (Uploaded to Firebase Storage by client or server)
    # ------------------------------------------------------------------
    def list_evidence(self, batch_id: str) -> List[Dict[str, Any]]:
        docs = (
            self.db.collection("batches")
            .document(batch_id)
            .collection("evidence")
            .stream()
        )
        items = [serialize_doc(d.to_dict() or {}) for d in docs]
        items.sort(key=lambda e: e.get("createdAt", ""), reverse=True)
        return items

    def attach_evidence(
        self, actor: Dict[str, Any], batch_id: str, payload: Dict[str, Any]
    ) -> Dict[str, Any]:
        batch_ref = self.db.collection("batches").document(batch_id)
        batch_snap = batch_ref.get()
        if not batch_snap.exists:
            raise LookupError("Batch not found.")
        batch = batch_snap.to_dict() or {}
        role = actor.get("role", "user")
        if role != "admin" and not (
            role == "recycler" and batch.get("assignedRecyclerUid") == actor["uid"]
        ):
            raise PermissionError("Only admins or the assigned recycler may attach evidence.")

        stage = str(payload.get("stage") or "").strip().lower()
        if stage not in EVIDENCE_STAGES:
            raise ValueError(f"Invalid stage '{stage}'.")

        content_type = str(payload.get("contentType") or "").strip().lower()
        allowed_types = ALLOWED_RECEIPT_TYPES if stage == "receipt" else ALLOWED_IMAGE_TYPES
        if content_type not in allowed_types:
            raise ValueError(f"MIME type '{content_type}' is not allowed for stage '{stage}'.")

        file_size = int(payload.get("fileSizeBytes") or 0)
        if file_size <= 0 or file_size > 10 * 1024 * 1024:
            raise ValueError("File size must be between 1 byte and 10 MB.")

        storage_path = str(payload.get("storagePath") or "").strip()
        download_url = str(payload.get("downloadUrl") or "").strip()
        expected_prefix = f"receipts/{batch_id}/" if stage == "receipt" else f"evidence/{batch_id}/{stage}/"
        if not storage_path.startswith(expected_prefix) or len(storage_path) > 500:
            raise ValueError(f"Invalid storage path; expected prefix '{expected_prefix}'.")
        if not download_url.startswith(("https://", "http://127.0.0.1", "http://localhost")) or len(download_url) > 2048:
            raise ValueError("Invalid download URL.")

        geo = None
        if isinstance(payload.get("geo"), dict):
            lat = payload["geo"].get("lat")
            lng = payload["geo"].get("lng")
            if lat is not None and lng is not None:
                lat_f, lng_f = float(lat), float(lng)
                if -90 <= lat_f <= 90 and -180 <= lng_f <= 180:
                    geo = {
                        "lat": lat_f,
                        "lng": lng_f,
                        "accuracyMeters": float(payload["geo"].get("accuracyMeters") or 0),
                    }

        evidence_id = f"EV-{uuid.uuid4().hex[:10].upper()}"
        now = datetime.now(timezone.utc)
        evidence_doc = {
            "evidenceId": evidence_id,
            "batchId": batch_id,
            "stage": stage,
            "storagePath": storage_path,
            "downloadUrl": download_url,
            "contentType": content_type,
            "fileSizeBytes": file_size,
            "geo": geo,
            "caption": str(payload.get("caption") or "").strip()[:300],
            "uploadedByUid": actor["uid"],
            "uploadedByRole": role,
            "capturedAt": now,
            "createdAt": now,
        }
        batch_ref.collection("evidence").document(evidence_id).set(evidence_doc)

        # Advance batch metadata/status sensibly
        batch_updates: Dict[str, Any] = {"updatedAt": now}
        if stage == "receipt":
            batch_updates["receiptUrl"] = download_url
            batch_updates["receiptStoragePath"] = storage_path
        elif batch.get("status") in {"created", "collected"} and stage == "before_processing":
            batch_updates["status"] = "before_processing"
        elif batch.get("status") in {"created", "collected", "before_processing"} and stage == "in_process":
            batch_updates["status"] = "in_process"
        elif stage == "after_processing" and batch.get("status") != "recycled":
            batch_updates["status"] = "after_processing"

        batch_ref.update(batch_updates)
        self.mysql.sync_batch(batch_ref.get().to_dict() or {})
        self.mysql.sync_evidence(evidence_doc)
        self.rebuild_public_batch(batch_id)
        self.log_audit("evidence.attached", actor, "batch", batch_id, {"evidenceId": evidence_id, "stage": stage})
        return serialize_doc(evidence_doc)

    # ------------------------------------------------------------------
    # PII-Free Public QR Verification Mirror (`publicBatches/{batchId}`)
    # ------------------------------------------------------------------
    def rebuild_public_batch(self, batch_id: str) -> Optional[Dict[str, Any]]:
        """Project a strictly sanitized public document for `/verify/<batch_id>`.

        Explicitly strips: ownerUids, emails, phone numbers, pickup addresses,
        internalNotes, exact GPS coordinates, and uploader UIDs.
        """
        batch_snap = self.db.collection("batches").document(batch_id).get()
        if not batch_snap.exists:
            return None
        batch = batch_snap.to_dict() or {}
        evidence_docs = self.list_evidence(batch_id)

        stages_completed: List[str] = []
        evidence_summary: List[Dict[str, Any]] = []
        for ev in evidence_docs[:50]:
            st = ev.get("stage", "")
            if st and st != "receipt" and st not in stages_completed:
                stages_completed.append(st)
            if st == "receipt":
                continue
            geo = ev.get("geo") or {}
            approx_lat = _round_coord(geo.get("lat"))
            approx_lng = _round_coord(geo.get("lng"))
            approx_area = (
                f"{approx_lat}, {approx_lng} (approx)"
                if approx_lat is not None and approx_lng is not None
                else "Facility Verified"
            )
            evidence_summary.append(
                {
                    "stage": st,
                    "downloadUrl": ev.get("downloadUrl", ""),
                    "contentType": ev.get("contentType", "image/jpeg"),
                    "caption": ev.get("caption", ""),
                    "capturedAtIso": ev.get("capturedAt", ""),
                    "approxArea": approx_area,
                }
            )

        public_doc = {
            "batchId": batch_id,
            "status": batch.get("status", "created"),
            "category": batch.get("category", "mixed"),
            "collectionWeightKg": batch.get("collectionWeightKg", 0),
            "assignedRecyclerName": batch.get("assignedRecyclerName") or "Pending Assignment",
            "stagesCompleted": stages_completed,
            "evidenceCount": len(evidence_summary),
            "hasReceipt": bool(batch.get("receiptUrl")),
            "evidenceSummary": evidence_summary,
            "updatedAt": datetime.now(timezone.utc),
        }
        self.db.collection("publicBatches").document(batch_id).set(public_doc)
        return serialize_doc(public_doc)

    def get_public_batch(self, batch_id: str) -> Optional[Dict[str, Any]]:
        if not BATCH_ID_RE.match(batch_id):
            return None
        snap = self.db.collection("publicBatches").document(batch_id).get()
        if not snap.exists:
            return None
        return serialize_doc(snap.to_dict() or {})
