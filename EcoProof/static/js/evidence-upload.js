// Direct Firebase Storage upload for geo-tagged e-waste evidence photos & collection receipts.
import {
  getDownloadURL,
  ref,
  uploadBytesResumable,
} from "https://www.gstatic.com/firebasejs/11.1.0/firebase-storage.js";
import { auth, isConfigured, maxEvidenceBytes, storage } from "./firebase-init.js";
import { apiFetch, showToast } from "./app-ui.js";

const IMAGE_MIME_TYPES = ["image/jpeg", "image/png", "image/webp"];
const RECEIPT_MIME_TYPES = [...IMAGE_MIME_TYPES, "application/pdf"];

function sanitizeFileName(name) {
  return name.replace(/[^a-zA-Z0-9._-]/g, "_").slice(0, 100);
}

function captureGeolocation(statusEl) {
  return new Promise((resolve) => {
    if (!navigator.geolocation) {
      if (statusEl) statusEl.textContent = "Geolocation API unavailable in this browser.";
      resolve(null);
      return;
    }
    if (statusEl) statusEl.textContent = "Requesting GPS coordinates...";
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const geo = {
          lat: Number(pos.coords.latitude.toFixed(6)),
          lng: Number(pos.coords.longitude.toFixed(6)),
          accuracyMeters: Math.round(pos.coords.accuracy || 0),
        };
        if (statusEl) {
          statusEl.textContent = `GPS locked: ${geo.lat}, ${geo.lng} (±${geo.accuracyMeters}m)`;
        }
        resolve(geo);
      },
      (err) => {
        if (statusEl) statusEl.textContent = `GPS skipped (${err.message}).`;
        resolve(null);
      },
      { enableHighAccuracy: true, timeout: 8000, maximumAge: 60000 }
    );
  });
}

document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("evidence-upload-form");
  if (!form) return;

  const batchId = form.dataset.batchId;
  const stageSelect = document.getElementById("evidence-stage");
  const fileInput = document.getElementById("evidence-file");
  const captionInput = document.getElementById("evidence-caption");
  const geoCheckbox = document.getElementById("evidence-attach-geo");
  const geoBtn = document.getElementById("capture-geo-btn");
  const geoStatus = document.getElementById("geo-status");
  const progressWrap = document.getElementById("upload-progress-wrap");
  const progressBar = document.getElementById("upload-progress-bar");
  const submitBtn = document.getElementById("evidence-submit-btn");

  let cachedGeo = null;

  geoBtn?.addEventListener("click", async () => {
    cachedGeo = await captureGeolocation(geoStatus);
  });

  stageSelect?.addEventListener("change", () => {
    const isReceipt = stageSelect.value === "receipt";
    fileInput.accept = isReceipt
      ? "image/jpeg,image/png,image/webp,application/pdf"
      : "image/jpeg,image/png,image/webp";
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (isConfigured && auth && typeof auth.authStateReady === "function") {
      await auth.authStateReady();
    }
    if (!isConfigured || !storage || !auth?.currentUser) {
      showToast(
        "Sign in with Firebase Client SDK before uploading to Firebase Storage (ensure .env Firebase Web config is set).",
        "warning"
      );
      return;
    }

    const stage = stageSelect.value;
    const file = fileInput.files?.[0];
    if (!stage) {
      showToast("Please choose an evidence stage.", "warning");
      return;
    }
    if (!file) {
      showToast("Please select an image or receipt file.", "warning");
      return;
    }

    const allowed = stage === "receipt" ? RECEIPT_MIME_TYPES : IMAGE_MIME_TYPES;
    if (!allowed.includes(file.type)) {
      showToast(`Unsupported file type '${file.type}'. Allowed: ${allowed.join(", ")}.`, "danger");
      return;
    }
    if (file.size <= 0 || file.size > maxEvidenceBytes) {
      showToast(`File must be larger than 0 bytes and no more than ${Math.round(maxEvidenceBytes / 1048576)} MB.`, "danger");
      return;
    }

    submitBtn.disabled = true;
    progressWrap.classList.remove("d-none");
    progressBar.classList.remove("bg-danger");
    progressBar.style.width = "5%";
    progressBar.textContent = "Preparing...";

    try {
      let geo = cachedGeo;
      if (geoCheckbox?.checked && !geo) {
        geo = await captureGeolocation(geoStatus);
      }

      const uniqueName = `${Date.now()}_${sanitizeFileName(file.name)}`;
      const storagePath =
        stage === "receipt"
          ? `receipts/${batchId}/${uniqueName}`
          : `evidence/${batchId}/${stage}/${uniqueName}`;

      const storageRef = ref(storage, storagePath);
      const uploadTask = uploadBytesResumable(storageRef, file, {
        contentType: file.type,
        customMetadata: {
          uploadedByUid: auth.currentUser.uid,
          batchId,
          stage,
        },
      });

      const downloadUrl = await new Promise((resolve, reject) => {
        uploadTask.on(
          "state_changed",
          (snapshot) => {
            const pct = Math.round((snapshot.bytesTransferred / snapshot.totalBytes) * 100);
            progressBar.style.width = `${pct}%`;
            progressBar.textContent = `${pct}%`;
          },
          (error) => reject(error),
          async () => {
            try {
              const url = await getDownloadURL(uploadTask.snapshot.ref);
              resolve(url);
            } catch (err) {
              reject(err);
            }
          }
        );
      });

      progressBar.textContent = "Saving record...";
      await apiFetch(`/api/batches/${encodeURIComponent(batchId)}/evidence`, {
        method: "POST",
        body: JSON.stringify({
          stage,
          storagePath,
          downloadUrl,
          contentType: file.type,
          fileSizeBytes: file.size,
          caption: captionInput.value.trim(),
          geo: geoCheckbox?.checked ? geo : null,
        }),
      });

      showToast("Evidence uploaded and linked to batch!", "success");
      setTimeout(() => window.location.reload(), 650);
    } catch (err) {
      showToast(err.message || "Evidence upload failed.", "danger");
      progressBar.classList.add("bg-danger");
      progressBar.textContent = "Failed";
    } finally {
      submitBtn.disabled = false;
    }
  });
});
