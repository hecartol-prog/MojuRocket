#!/usr/bin/env python3
"""Ensure admin@mojurocket.com exists as muju_admin (requires service role).

Usage:
  export SUPABASE_URL=https://....supabase.co
  export SUPABASE_SERVICE_ROLE_KEY=...
  export ADMIN_EMAIL=admin@mojurocket.com
  export ADMIN_PASSWORD='...'
  python3 scripts/ensure_admin_user.py

Does not print the password. Never commit secrets.
"""

from __future__ import annotations

import os
import sys

from supabase import create_client


def main() -> int:
    url = os.environ.get("SUPABASE_URL") or os.environ.get("NEXT_PUBLIC_SUPABASE_URL")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    email = os.environ.get("ADMIN_EMAIL", "admin@mojurocket.com")
    password = os.environ.get("ADMIN_PASSWORD")
    if not url or not key:
        print("Missing SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY", file=sys.stderr)
        return 2
    if not password:
        print("Missing ADMIN_PASSWORD", file=sys.stderr)
        return 2

    sb = create_client(url, key)
    listed = sb.auth.admin.list_users()
    users = getattr(listed, "users", None) or listed or []
    existing = next((u for u in users if getattr(u, "email", None) == email or (isinstance(u, dict) and u.get("email") == email)), None)

    if existing:
        user_id = getattr(existing, "id", None) or existing["id"]
        sb.auth.admin.update_user_by_id(
            user_id,
            {
                "password": password,
                "email_confirm": True,
                "app_metadata": {"role": "muju_admin"},
            },
        )
        print(f"Updated password + app_metadata.role=muju_admin for {email}")
    else:
        created = sb.auth.admin.create_user(
            {
                "email": email,
                "password": password,
                "email_confirm": True,
                "app_metadata": {"role": "muju_admin"},
                "user_metadata": {"full_name": "MUJU Admin"},
            }
        )
        user = getattr(created, "user", None) or created
        user_id = getattr(user, "id", None) or user["id"]
        print(f"Created auth user {email} id={user_id}")

    # Upsert public.users profile as muju_admin
    sb.table("users").upsert(
        {
            "id": user_id,
            "email": email,
            "full_name": "MUJU Admin",
            "role": "muju_admin",
        },
        on_conflict="id",
    ).execute()
    print("public.users.role set to muju_admin")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
