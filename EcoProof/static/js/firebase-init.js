// Modular Firebase Web SDK v11 initialization using server-injected env config.
// No hardcoded API keys or secrets live in source control.
import { initializeApp } from "https://www.gstatic.com/firebasejs/11.1.0/firebase-app.js";
import { getAuth, connectAuthEmulator } from "https://www.gstatic.com/firebasejs/11.1.0/firebase-auth.js";
import { getFirestore, connectFirestoreEmulator } from "https://www.gstatic.com/firebasejs/11.1.0/firebase-firestore.js";
import { getStorage, connectStorageEmulator } from "https://www.gstatic.com/firebasejs/11.1.0/firebase-storage.js";

const cfg = window.__ECOPROOF_FIREBASE_CONFIG__ || {};
export const isConfigured = Boolean(cfg.apiKey && cfg.projectId && cfg.appId);
export const maxEvidenceBytes = (Number(cfg.maxEvidenceMb) || 10) * 1024 * 1024;

let app = null;
let auth = null;
let db = null;
let storage = null;

function parseHostPort(raw, fallbackHost, fallbackPort) {
  if (!raw || typeof raw !== "string") return [fallbackHost, fallbackPort];
  const [host, portStr] = raw.trim().split(":");
  return [host || fallbackHost, Number(portStr) || fallbackPort];
}

if (isConfigured) {
  const firebaseConfig = {
    apiKey: cfg.apiKey,
    authDomain: cfg.authDomain,
    projectId: cfg.projectId,
    storageBucket: cfg.storageBucket,
    messagingSenderId: cfg.messagingSenderId,
    appId: cfg.appId,
  };
  if (cfg.measurementId) {
    firebaseConfig.measurementId = cfg.measurementId;
  }

  app = initializeApp(firebaseConfig);
  auth = getAuth(app);
  const databaseId = cfg.databaseId && cfg.databaseId !== "(default)" ? cfg.databaseId : undefined;
  db = databaseId ? getFirestore(app, databaseId) : getFirestore(app);
  storage = getStorage(app);

  if (cfg.useEmulators) {
    const [authHost, authPort] = parseHostPort(cfg.emulators?.authHost, "127.0.0.1", 9099);
    const [fsHost, fsPort] = parseHostPort(cfg.emulators?.firestoreHost, "127.0.0.1", 8080);
    const [stHost, stPort] = parseHostPort(cfg.emulators?.storageHost, "127.0.0.1", 9199);

    connectAuthEmulator(auth, `http://${authHost}:${authPort}`, { disableWarnings: true });
    connectFirestoreEmulator(db, fsHost, fsPort);
    connectStorageEmulator(storage, stHost, stPort);
    console.info("[EcoProof] Connected to local Firebase Emulator Suite.");
  }
}

export { app, auth, db, storage, cfg as rawConfig };
