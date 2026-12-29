#!/usr/bin/env python3
"""Hotfix deploy: copy changed backend files to the VPS and rebuild the API container.

Authentication is SSH-key only. Password authentication is not supported.

Required environment:
  HOSTINGER_SSH_HOST
  HOSTINGER_SSH_USER          (default: root)
  HOSTINGER_SSH_KEY_PATH      (optional; otherwise ssh-agent / default keys)

If a production password previously existed in this script, treat it as
compromised and rotate it on the VPS. See docs/credential-rotation.md.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

REMOTE_ROOT = "/opt/muju-rocket"

CHANGED_FILES = [
    "backend/app/db/client.py",
    "backend/app/core/auth.py",
    "backend/app/api/admin_extended_routes.py",
    "backend/app/api/routes.py",
]


def _ssh_base() -> list[str]:
    host = (os.environ.get("HOSTINGER_SSH_HOST") or "").strip()
    user = (os.environ.get("HOSTINGER_SSH_USER") or "root").strip()
    key_path = (os.environ.get("HOSTINGER_SSH_KEY_PATH") or "").strip()
    if not host:
        raise SystemExit("HOSTINGER_SSH_HOST is required. Password authentication is not supported.")
    cmd = ["ssh", "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", "-o", "StrictHostKeyChecking=accept-new"]
    if key_path:
        cmd.extend(["-i", key_path])
    cmd.append(f"{user}@{host}")
    return cmd


def _scp_base() -> list[str]:
    host = (os.environ.get("HOSTINGER_SSH_HOST") or "").strip()
    user = (os.environ.get("HOSTINGER_SSH_USER") or "root").strip()
    key_path = (os.environ.get("HOSTINGER_SSH_KEY_PATH") or "").strip()
    cmd = ["scp", "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", "-o", "StrictHostKeyChecking=accept-new"]
    if key_path:
        cmd.extend(["-i", key_path])
    return cmd, f"{user}@{host}"


def _run(cmd: list[str], *, timeout: int = 60) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, check=False, text=True, capture_output=True, timeout=timeout)


def main() -> int:
    repo_root = Path(__file__).resolve().parents[1]
    print(f"Repo root: {repo_root}")
    ssh = _ssh_base()
    scp, remote = _scp_base()
    print(f"Connecting to {remote} with SSH key authentication...")

    probe = _run([*ssh, "true"], timeout=30)
    if probe.returncode != 0:
        print("SSH key authentication failed. Password authentication is disabled.", file=sys.stderr)
        if probe.stderr:
            print(probe.stderr.strip(), file=sys.stderr)
        return 1
    print("Connected.")

    for rel_path in CHANGED_FILES:
        local_path = repo_root / rel_path
        remote_path = f"{REMOTE_ROOT}/{rel_path}"
        print(f"  Uploading {rel_path}...")
        copied = _run([*scp, str(local_path), f"{remote}:{remote_path}"], timeout=60)
        if copied.returncode != 0:
            print(copied.stderr.strip(), file=sys.stderr)
            return 1
        print("    OK")

    print("\nRebuilding API container...")
    build = _run(
        [*ssh, f"cd {REMOTE_ROOT} && docker compose build api --no-cache"],
        timeout=300,
    )
    print(build.stdout)
    if build.returncode != 0:
        print(build.stderr, file=sys.stderr)
        print(f"\nBuild failed with exit code {build.returncode}")
        return 1

    print("\nRestarting API container...")
    up = _run([*ssh, f"cd {REMOTE_ROOT} && docker compose up -d api"], timeout=60)
    print(up.stdout)
    if up.returncode != 0:
        print(up.stderr, file=sys.stderr)
        print(f"\nRestart failed with exit code {up.returncode}")
        return 1

    print("\nWaiting for API health check...")
    for i in range(15):
        time.sleep(3)
        health = _run([*ssh, "curl -sfS http://127.0.0.1:8000/health"], timeout=15)
        output = (health.stdout or "").strip()
        if health.returncode == 0 and output:
            print(f"  API is healthy: {output}")
            break
        print(f"  ...waiting ({(i + 1) * 3}s)")
    else:
        print("  WARNING: API did not pass health check within 45s")
        return 1

    print("\nHotfix deployed successfully.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
