// Shared UI helpers + authenticated API fetch wrapper (Bearer token + session cookie fallback)
import { auth, isConfigured } from "./firebase-init.js";

export function showToast(message, variant = "success") {
  const container = document.getElementById("eco-toast-container");
  if (!container) {
    alert(message);
    return;
  }
  const el = document.createElement("div");
  el.className = `toast align-items-center text-bg-${variant} border-0`;
  el.setAttribute("role", "alert");
  el.setAttribute("aria-live", "assertive");
  el.setAttribute("aria-atomic", "true");
  el.innerHTML = `
    <div class="d-flex">
      <div class="toast-body">${escapeHtml(message)}</div>
      <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast" aria-label="Close"></button>
    </div>
  `;
  container.appendChild(el);
  const toast = new bootstrap.Toast(el, { delay: 4500 });
  el.addEventListener("hidden.bs.toast", () => el.remove());
  toast.show();
}

export function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

export async function apiFetch(url, options = {}) {
  const headers = {
    ...(options.headers || {}),
  };
  if (options.body && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }

  if (isConfigured && auth) {
    try {
      if (typeof auth.authStateReady === "function") {
        await auth.authStateReady();
      }
      if (auth.currentUser) {
        const idToken = await auth.currentUser.getIdToken();
        headers.Authorization = `Bearer ${idToken}`;
      }
    } catch {
      // Fallback to HttpOnly session cookie if client token refresh is unavailable
    }
  }

  const response = await fetch(url, {
    credentials: "same-origin",
    ...options,
    headers,
  });

  const data = response.status === 204 ? {} : await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.message || data.error || `Request failed (${response.status})`);
  }
  return data;
}

// Wire navbar sign-out button if present
document.addEventListener("DOMContentLoaded", () => {
  const logoutBtn = document.getElementById("eco-logout-btn");
  if (logoutBtn) {
    logoutBtn.addEventListener("click", async () => {
      try {
        if (isConfigured && auth) {
          const { signOut } = await import(
            "https://www.gstatic.com/firebasejs/11.1.0/firebase-auth.js"
          );
          await signOut(auth).catch(() => {});
        }
        await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" });
        window.location.href = "/login";
      } catch (err) {
        showToast(err.message || "Logout failed.", "danger");
      }
    });
  }

  // Wire quick QR batch lookup forms
  document.querySelectorAll("[data-qr-lookup-form]").forEach((form) => {
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const input = form.querySelector("input[name='batchId']");
      const id = (input?.value || "").trim().toUpperCase();
      if (!id) {
        showToast("Enter a Batch ID (e.g., ECP-2026-0001).", "warning");
        return;
      }
      window.location.href = `/verify/${encodeURIComponent(id)}`;
    });
  });
});

window.EcoProofUI = { showToast, apiFetch, escapeHtml };
