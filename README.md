# EcoProof — Traceable E-Waste Recycling Proof

**VS Labs Group 9** &bull; FY MCA Div A, MES IMCC, Pune  
Team: Siddharth Kesralikar (Lead), Vedang Gadge

EcoProof is a Python/Flask + Bootstrap 5 web application wired to **Firebase Authentication** (Email/Password, Google Sign-In, Phone SMS OTP), **Cloud Firestore**, **Firebase Storage**, **QR Batch Verification** (`/verify/<batch_id>`), and an **optional MySQL relational sync adapter** (`sql/schema_mysql.sql`).

- **Firebase Project ID**: `studio-6295343812-116bc`
- **Firebase Web App ID**: `1:881793013142:web:64c0b0a545a56b1286f9b7`

> **Note on Firebase Agent Skills**: Antigravity already has the official Firebase plugin skills installed globally (`firebase-basics`, `firebase-auth-basics`, `firebase-firestore`, `firestore-rules-creation`, `firebase-security-rules-auditor`). You only need to run `npx skills add firebase/agent-skills --agent=antigravity` if you want a separate repo-local copy.

---

## Architecture Overview

| Layer | Technology / File | Purpose |
| --- | --- | --- |
| Backend & SSR | Flask (`app.py`, `routes/`) | Web views (`base.html`, `login`, `dashboard`, `requests`, `batches`, `batch_detail`, `verify`) + JSON APIs |
| Auth & RBAC | Firebase Auth + `services/auth_middleware.py` | Verifies Bearer ID tokens **or** HttpOnly session cookies; enforces `user`, `recycler`, `admin` roles |
| Primary DB | Cloud Firestore + `services/repository.py` | `users`, `requests`, `batches`, `batches/{id}/evidence`, PII-free `publicBatches`, append-only `auditLogs` |
| Media & Proof | Firebase Storage + `static/js/evidence-upload.js` | Direct uploads for `before_processing`, `in_process`, `after_processing` photos & PDF/image receipts |
| Public QR Lookup | `services/qr_service.py` + `/verify/<batch_id>` | Generates QR PNGs & displays sanitized `publicBatches/{batchId}` (no emails, phones, addresses, or exact GPS) |
| Optional MySQL Sync | `services/mysql_sync.py` + `sql/schema_mysql.sql` | Disabled by default (`MYSQL_ENABLED=false`); mirrors writes for existing MySQL reporting workflows when enabled |
| Security Rules | `firestore.rules`, `storage.rules` | Strict RBAC (admin strictly via custom claim), schema/type/range checks, MIME + 10 MB limits, PII isolation |

---

## 1. Local Installation

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Generate a strong Flask `SECRET_KEY` and paste it into `.env`:

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

---

## 2. Wire Your Existing Firebase Project (`studio-6295343812-116bc`)

### A. Authenticate Firebase CLI & Fetch Web Config

```powershell
npx -y firebase-tools@latest login
npx -y firebase-tools@latest apps:sdkconfig WEB 1:881793013142:web:64c0b0a545a56b1286f9b7 --project studio-6295343812-116bc
```

Copy `apiKey`, `authDomain`, `storageBucket`, `messagingSenderId`, and `measurementId` (if present) into `.env`. Never hardcode secrets or commit `.env`.

### B. Configure Backend Admin SDK (Choose One)

1. **Local dev service account (recommended)**: Download a service account JSON from Firebase Console → Project Settings → Service Accounts, save it **outside this repo**, and set:
   ```env
   GOOGLE_APPLICATION_CREDENTIALS=C:\secure\ecoproof-service-account.json
   ```
2. **Environment JSON (hosting platforms)**: Set `FIREBASE_SERVICE_ACCOUNT_JSON` to the raw JSON string.
3. **Emulator mode (no credentials needed)**: Set `USE_FIREBASE_EMULATORS=true` (see Section 3).

Set `BOOTSTRAP_ADMIN_EMAILS=your-verified-email@example.com` in `.env` so your first verified sign-in automatically receives the `admin` custom claim, or run:

```powershell
python scripts/set_role.py --email recycler@example.com --role recycler
python scripts/set_role.py --email admin@example.com --role admin
```

### C. Enable Sign-In Providers & Authorized Domains

Update `supportEmail` in `firebase.json` from `REPLACE_WITH_SUPPORT_EMAIL@example.com` to your real support email, then deploy rules, indexes, and CLI-supported auth providers (Email/Password & Google Sign-In):

```powershell
npx -y firebase-tools@latest deploy --only auth,firestore,storage --project studio-6295343812-116bc
```

> **If you use a named/Enterprise Firestore database**, inspect it with:
> ```powershell
> npx -y firebase-tools@latest firestore:databases:list --project studio-6295343812-116bc
> ```
> and set `FIRESTORE_DATABASE_ID` in `.env` plus `"database": "<database-id>"` in `firebase.json`.

**Manual Firebase Console steps (required for Phone Auth & Domains):**

1. Go to **Firebase Console → Authentication → Sign-in method → Phone** and toggle **Enable**.
   - *(Optional dev setup)* Add test phone numbers under **Phone numbers for testing** (e.g. `+919999900001` → OTP `123456`) so you can test without SMS quota charges.
2. Go to **Authentication → Settings → Authorized domains** and verify `localhost` and `127.0.0.1` are listed (**do NOT include `http://` or port numbers**).
3. Verify **Cloud Storage** is enabled in the Firebase Console (`studio-6295343812-116bc.firebasestorage.app`).

---

## 3. Local Firebase Emulator Suite Setup

Run Auth (`:9099`), Firestore (`:8080`), Storage (`:9199`), and Emulator UI (`:4000`) locally without touching production data:

1. In `.env`, set:
   ```env
   USE_FIREBASE_EMULATORS=true
   FIREBASE_API_KEY=demo-local-key
   ```
   *(Any non-empty dummy `FIREBASE_API_KEY` works in emulator mode so the Web SDK initializes against `127.0.0.1:9099`.)*
2. Start the emulators in Terminal 1:
   ```powershell
   npx -y firebase-tools@latest emulators:start --project studio-6295343812-116bc
   ```
3. Start Flask in Terminal 2:
   ```powershell
   python app.py
   ```
4. Open `http://localhost:5000` (app) and `http://localhost:4000` (Firebase Emulator UI).

> Requires Java (JRE 11+) installed locally for the Firestore & Storage emulators.

---

## 4. Optional MySQL Relational Sync

EcoProof runs out of the box on Firebase only (`MYSQL_ENABLED=false`). To mirror transactions into MySQL for existing reporting queries:

1. Load `sql/schema_mysql.sql` into your MySQL server.
2. Set `MYSQL_ENABLED=true`, `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER`, `MYSQL_PASSWORD`, and `MYSQL_DATABASE` in `.env`.
3. Check `GET /health` to confirm `"mysqlHealthy": true`.

---

## 5. Step-by-Step Verification Checklist

### Health & Public Routing
- [ ] Start Flask (`python app.py`) and open `http://localhost:5000/health` → verify `firebaseClientConfigured: true` and `firebaseAdminAvailable: true`.
- [ ] Open `http://localhost:5000/` → verify landing page & QR lookup form render with zero console errors.
- [ ] Request `GET /api/requests` without auth → expect `401 Unauthorized`.
- [ ] Open `http://localhost:5000/dashboard` while logged out → expect redirect to `/login?next=/dashboard`.

### Authentication (Module 1)
- [ ] **Email/Password**: Register a new account on `/login` → redirected to `/dashboard` with badge `USER`; confirm doc created in Firestore `users/{uid}` with `role: "user"`.
- [ ] **Google Sign-In**: Click *Continue with Google* → popup completes without `auth/unauthorized-domain`, creates HttpOnly cookie `ecoproof_session`.
- [ ] **Phone OTP**: Switch to *Phone OTP* tab → enter E.164 test phone (e.g., `+919999900001`), solve reCAPTCHA, enter test OTP → redirected to `/dashboard`.
- [ ] **Sign Out**: Click *Sign Out* → cookie cleared, `/dashboard` redirects back to `/login`.

### Role Guards (`user` / `recycler` / `admin`)
- [ ] As a `user`: submit a pickup request on `/requests` → `POST /api/batches` returns `403 Forbidden`; `POST /api/auth/assign-role` returns `403 Forbidden`.
- [ ] Promote a test account to `admin` via `scripts/set_role.py --email <admin> --role admin` (then sign out & back in to refresh ID token claim).
- [ ] Promote a second account to `recycler` via the Dashboard Admin Role Management panel (or `scripts/set_role.py`).
- [ ] As `admin`: assign the pickup request to the `recycler`, create batch `ECP-2026-0001` on `/batches`, and verify `publicBatches/ECP-2026-0001` is created in Firestore.
- [ ] As a different unassigned `recycler` or `user`: attempt `GET /batches/ECP-2026-0001` → expect `403 Access Denied`.

### Media & Evidence Storage (Module 3)
- [ ] Sign in as the **assigned recycler** (or `admin`) and open `/batches/ECP-2026-0001`.
- [ ] Upload a `.jpg`/`.png`/`.webp` photo for `before_processing`, `in_process`, and `after_processing` with GPS enabled → confirm upload progress hits 100%, object lands under `evidence/ECP-2026-0001/<stage>/`, and Firestore `batches/ECP-2026-0001/evidence` stores metadata.
- [ ] Upload a `.pdf` receipt under stage `receipt` → lands under `receipts/ECP-2026-0001/`.
- [ ] Negative test: attempt uploading a `.pdf` or `.exe` under `before_processing` or a file > 10 MB → blocked client-side **and** rejected by `storage.rules`.
- [ ] Negative test: attempt uploading to another recycler's batch → rejected by `storage.rules` and `POST /api/batches/<id>/evidence` (`403`).

### QR Batch Verification (PII-Free)
- [ ] Open `http://localhost:5000/verify/ECP-2026-0001/qr.png` → returns crisp `image/png` QR code.
- [ ] Open `http://localhost:5000/verify/ECP-2026-0001` in an **incognito window (logged out)** → displays status, weight, recycler name, stage checkmarks, and stage photos (`approxArea` rounded to ~1.1 km).
- [ ] Call `GET /api/verify/ECP-2026-0001` → confirm **zero** emails, phone numbers, pickup addresses, `ownerUids`, `internalNotes`, or exact GPS coordinates appear in the JSON.

---

## 6. Security Rules Review Note

`firestore.rules` and `storage.rules` are strong **prototype rules** enforcing:
- Admin access strictly via Firebase Auth custom claim (`request.auth.token.role == 'admin'`), never from client-writable Firestore documents.
- Strict `users/{uid}` PII isolation (owner or admin only; non-admins cannot modify `role`, `uid`, `email`, or `createdAt`).
- Monotonic status transitions, type/size/enum validation, strict `hasOnly` schemas, path-traversal guards, and append-only evidence/receipt trails.
- `publicBatches/{batchId}` allows single-doc `get` only (no collection `list`, no client writes).

Before launching to a broad production audience, validate both rulesets against the Firebase Emulator Suite (`@firebase/rules-unit-testing`) and review token-based Storage URL exposure vs. signed URLs with expiry. Set `SESSION_COOKIE_SECURE=true` behind HTTPS.
