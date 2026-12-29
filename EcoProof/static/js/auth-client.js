// EcoProof Authentication Client: Email/Password, Google Sign-In, and Phone Auth (SMS OTP)
import {
  GoogleAuthProvider,
  RecaptchaVerifier,
  createUserWithEmailAndPassword,
  signInWithEmailAndPassword,
  signInWithPhoneNumber,
  signInWithPopup,
  updateProfile,
} from "https://www.gstatic.com/firebasejs/11.1.0/firebase-auth.js";
import { auth, isConfigured } from "./firebase-init.js";
import { showToast } from "./app-ui.js";

const nextUrl = document.getElementById("auth-next-url")?.value || "/dashboard";
const statusBox = document.getElementById("auth-status-alert");
let recaptchaVerifier = null;
let phoneConfirmationResult = null;

function setStatus(message, type = "info") {
  if (!statusBox) return;
  statusBox.className = `alert alert-${type}`;
  statusBox.textContent = message;
  statusBox.classList.remove("d-none");
}

function friendlyAuthError(err, providerLabel = "This sign-in provider") {
  const code = err?.code || "";
  if (code === "auth/unauthorized-domain") {
    const host = window.location.hostname || "localhost";
    return `Domain '${host}' is not authorized in Firebase Console (Authentication → Settings → Authorized domains). Add '${host}' without http:// or port, or open http://localhost:${window.location.port || "5000"}/login.`;
  }
  if (code === "auth/operation-not-allowed") {
    const rawMsg = err?.message || "";
    if (rawMsg.toLowerCase().includes("region")) {
      return `Phone SMS is blocked for this country code by Firebase SMS Region Policy. Enable your region (e.g., India +91) at https://console.firebase.google.com/project/studio-6295343812-116bc/authentication/settings (SMS region policy). Details: ${rawMsg}`;
    }
    return `${providerLabel} was rejected by Firebase (${rawMsg || code}). If it's already enabled, check SMS Region Policy under Authentication → Settings (for Phone OTP), or wait 1 minute and retry.`;
  }
  if (code === "auth/billing-not-enabled") {
    return "Real SMS OTP requires the Blaze plan in Firebase. For free testing, add test phone numbers under Authentication → Sign-in method → Phone → 'Phone numbers for testing'.";
  }
  if (code === "auth/too-many-requests") {
    return "Firebase temporarily rate-limited SMS requests for this number or device (auth/too-many-requests). Wait a bit before retrying real SMS, or add a test phone number + OTP under Authentication → Sign-in method → Phone → 'Phone numbers for testing' for instant unlimited dev testing.";
  }
  if (code === "auth/invalid-credential" || code === "auth/wrong-password") {
    return "Invalid email or password. Please try again.";
  }
  if (code === "auth/email-already-in-use") {
    return "An account already exists with this email. Switch to Sign In.";
  }
  if (code === "auth/weak-password") {
    return "Password must be at least 6 characters long.";
  }
  if (code === "auth/invalid-phone-number") {
    return "Enter a valid phone number in E.164 format (e.g., +919876543210).";
  }
  if (code === "auth/invalid-verification-code") {
    return "Invalid OTP code. Check the SMS and try again.";
  }
  if (code === "auth/popup-closed-by-user") {
    return "Google Sign-In popup was closed before completing.";
  }
  return err?.message || "Authentication failed. Please try again.";
}

async function exchangeSessionAndRedirect(user, extra = {}) {
  const idToken = await user.getIdToken(/* forceRefresh */ true);
  const res = await fetch("/api/auth/session", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      idToken,
      displayName: extra.displayName || user.displayName || "",
      organization: extra.organization || "",
    }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.message || "Failed to establish backend session.");
  }
  setStatus(`Signed in as ${data.user?.displayName || user.email || user.phoneNumber}. Redirecting...`, "success");
  window.location.href = nextUrl;
}

if (!isConfigured || !auth) {
  setStatus(
    "Firebase Web config is not populated yet. Copy .env.example to .env and fill in FIREBASE_API_KEY from Firebase CLI (see README.md).",
    "warning"
  );
} else {
  // 1. Email / Password — Sign In
  document.getElementById("email-signin-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const email = document.getElementById("signin-email").value.trim().toLowerCase();
    const password = document.getElementById("signin-password").value;
    try {
      setStatus("Signing in with Email/Password...", "info");
      const cred = await signInWithEmailAndPassword(auth, email, password);
      await exchangeSessionAndRedirect(cred.user);
    } catch (err) {
      const msg = friendlyAuthError(err, "Email/Password");
      setStatus(msg, "danger");
      showToast(msg, "danger");
    }
  });

  // 2. Email / Password — Register
  document.getElementById("email-signup-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const displayName = document.getElementById("signup-name").value.trim();
    const organization = document.getElementById("signup-org").value.trim();
    const email = document.getElementById("signup-email").value.trim().toLowerCase();
    const password = document.getElementById("signup-password").value;
    try {
      setStatus("Creating your EcoProof account...", "info");
      const cred = await createUserWithEmailAndPassword(auth, email, password);
      if (displayName) {
        await updateProfile(cred.user, { displayName });
      }
      await exchangeSessionAndRedirect(cred.user, { displayName, organization });
    } catch (err) {
      const msg = friendlyAuthError(err, "Email/Password");
      setStatus(msg, "danger");
      showToast(msg, "danger");
    }
  });

  // 3. Google Sign-In (Popup)
  document.getElementById("google-signin-btn")?.addEventListener("click", async () => {
    try {
      setStatus("Opening Google Sign-In...", "info");
      const provider = new GoogleAuthProvider();
      provider.setCustomParameters({ prompt: "select_account" });
      const result = await signInWithPopup(auth, provider);
      await exchangeSessionAndRedirect(result.user);
    } catch (err) {
      const msg = friendlyAuthError(err, "Google Sign-In");
      setStatus(msg, "danger");
      showToast(msg, "danger");
    }
  });

  // 4. Phone Authentication (SMS OTP + reCAPTCHA)
  function ensureRecaptcha() {
    if (!recaptchaVerifier) {
      recaptchaVerifier = new RecaptchaVerifier(auth, "recaptcha-container", {
        size: "normal",
        callback: () => {
          setStatus("reCAPTCHA verified. Sending OTP...", "info");
        },
        "expired-callback": () => {
          setStatus("reCAPTCHA expired. Please verify again.", "warning");
        },
      });
    }
    return recaptchaVerifier;
  }

  document.getElementById("phone-send-otp-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const rawPhone = document.getElementById("phone-number").value;
    const phoneNumber = rawPhone.replace(/[\s\-()]/g, "");
    if (!/^\+[1-9]\d{7,14}$/.test(phoneNumber)) {
      setStatus("Enter a valid E.164 phone number with country code (e.g., +919999900001).", "warning");
      return;
    }
    try {
      const verifier = ensureRecaptcha();
      setStatus(`Sending verification code for ${phoneNumber}...`, "info");
      phoneConfirmationResult = await signInWithPhoneNumber(auth, phoneNumber, verifier);
      document.getElementById("phone-otp-section").classList.remove("d-none");
      setStatus(`OTP ready for ${phoneNumber}. Enter the 6-digit code below.`, "success");
    } catch (err) {
      const msg = `${friendlyAuthError(err, "Phone Authentication")} [Number sent: ${phoneNumber}]`;
      setStatus(msg, "danger");
      showToast(msg, "danger");
      if (recaptchaVerifier) {
        try {
          recaptchaVerifier.clear();
        } catch {
          // ignore
        }
        recaptchaVerifier = null;
      }
    }
  });

  document.getElementById("phone-verify-otp-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!phoneConfirmationResult) {
      setStatus("Request an OTP code first.", "warning");
      return;
    }
    const otp = document.getElementById("phone-otp-code").value.trim();
    const displayName = document.getElementById("phone-display-name").value.trim();
    if (!/^\d{6}$/.test(otp)) {
      setStatus("Enter the 6-digit verification code.", "warning");
      return;
    }
    try {
      setStatus("Verifying OTP code...", "info");
      const result = await phoneConfirmationResult.confirm(otp);
      await exchangeSessionAndRedirect(result.user, { displayName });
    } catch (err) {
      const msg = friendlyAuthError(err);
      setStatus(msg, "danger");
      showToast(msg, "danger");
    }
  });
}
