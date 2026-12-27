"""CLI helper to assign EcoProof roles (user | recycler | admin) via custom claims & Firestore.

Usage:
    python scripts/set_role.py --email lead@example.com --role admin
    python scripts/set_role.py --uid <FIREBASE_UID> --role recycler
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config import Config  # noqa: E402
from services.firebase_admin_service import FirebaseAdminService, VALID_ROLES  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Assign EcoProof RBAC role to a Firebase user.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--email", help="User email address in Firebase Auth")
    group.add_argument("--uid", help="Firebase user UID")
    parser.add_argument("--role", required=True, choices=sorted(VALID_ROLES))
    args = parser.parse_args()
    email = args.email.strip() if args.email else None
    uid = args.uid.strip() if args.uid else None
    if not email and not uid:
        parser.error("--email and --uid cannot be blank.")

    cfg = Config()
    fb = FirebaseAdminService(cfg)
    if not fb.available:
        print(f"ERROR: Firebase Admin SDK not initialized: {fb.init_error}", file=sys.stderr)
        return 1

    try:
        user = fb.auth_client.get_user_by_email(email) if email else fb.auth_client.get_user(uid)
        fb.set_user_role(user.uid, args.role)
    except Exception as exc:
        print(f"ERROR: Unable to update user role: {exc}", file=sys.stderr)
        return 1

    print(f"Updated role for {user.uid} ({user.email or user.phone_number or user.uid}) -> {args.role}")
    print("Note: The user must sign out and back in (or refresh their ID token) to receive the new claim.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
