#!/usr/bin/env python3
"""Deploy the Next.js frontend to Hostinger Node.js hosting via the public API.

Reads HOSTINGER_API_TOKEN from the environment (GitHub Actions secret or local
export). Never prints the token.

Usage:
  python3 scripts/hostinger_nodejs_deploy.py --list
  HOSTINGER_DOMAIN=example.com python3 scripts/hostinger_nodejs_deploy.py
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

API = "https://developers.hostinger.com"
ARCHIVE_NAME = "muju-frontend.zip"
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"


def repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def token() -> str:
    value = os.environ.get("HOSTINGER_API_TOKEN", "").strip()
    if not value:
        print(
            "HOSTINGER_API_TOKEN is not set. Add it as a GitHub Actions secret "
            "or export it locally. Do not commit the token.",
            file=sys.stderr,
        )
        sys.exit(2)
    return value


def api_request(method: str, path: str, *, body: dict | None = None, raw: bytes | None = None, headers: dict | None = None) -> tuple[int, dict | str]:
    url = path if path.startswith("http") else f"{API}{path}"
    data = raw
    req_headers = {
        "Authorization": f"Bearer {token()}",
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    }
    if body is not None:
        data = json.dumps(body).encode()
        req_headers["Content-Type"] = "application/json"
    if headers:
        req_headers.update(headers)
    request = urllib.request.Request(url, data=data, method=method, headers=req_headers)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = response.read().decode()
            status = response.getcode()
    except urllib.error.HTTPError as exc:
        payload = exc.read().decode()
        try:
            parsed = json.loads(payload) if payload else {"error": exc.reason}
        except json.JSONDecodeError:
            parsed = {"error": payload or exc.reason}
        raise SystemExit(f"Hostinger API {method} {path} failed ({exc.code}): {parsed}") from exc
    if not payload:
        return status, {}
    try:
        return status, json.loads(payload)
    except json.JSONDecodeError:
        return status, payload


def list_websites() -> list[dict]:
    sites: list[dict] = []
    page = 1
    while True:
        status, payload = api_request("GET", f"/api/hosting/v1/websites?page={page}&per_page=25")
        if status != 200 or not isinstance(payload, dict):
            raise SystemExit(f"Could not list websites: {payload}")
        batch = payload.get("data") or payload.get("websites") or []
        if isinstance(batch, dict):
            batch = [batch]
        sites.extend(batch)
        meta = payload.get("meta") or {}
        last = int(meta.get("last_page") or meta.get("lastPage") or page)
        if page >= last or not batch:
            break
        page += 1
    return sites


def site_fields(site: dict) -> dict:
    return {
        "domain": site.get("domain") or site.get("name") or "",
        "username": site.get("username") or site.get("user") or "",
        "website_type": site.get("website_type") or site.get("type") or "",
        "enabled": site.get("is_enabled", site.get("enabled", True)),
    }


def resolve_target(domain: str | None, username: str | None) -> tuple[str, str]:
    sites = [site_fields(site) for site in list_websites()]
    if not sites:
        raise SystemExit(
            "No Hostinger websites on this account. In hPanel create a Node.js "
            "web app first, then set HOSTINGER_DOMAIN to that domain."
        )
    if domain:
        match = next((s for s in sites if s["domain"].lower() == domain.lower()), None)
        if not match:
            listing = "\n".join(f"  {s['domain']}  user={s['username']}  type={s['website_type']}" for s in sites)
            raise SystemExit(f"Domain {domain} was not found. Websites:\n{listing}")
        user = username or match["username"]
        if not user:
            raise SystemExit("Website has no username. Set HOSTINGER_USERNAME.")
        return match["domain"], user
    node_sites = [s for s in sites if str(s["website_type"]).lower() == "nodejs"]
    if len(node_sites) == 1:
        s = node_sites[0]
        return s["domain"], username or s["username"]
    listing = "\n".join(f"  {s['domain']}  user={s['username']}  type={s['website_type']}" for s in sites)
    raise SystemExit(
        "Set HOSTINGER_DOMAIN to the Node.js site to deploy. Websites:\n" + listing
    )


def zip_frontend(dest: Path) -> None:
    frontend = repo_root() / "frontend"
    skip = {".next", "node_modules", "out", "dist", ".env", ".env.local"}
    skip_names = {"tsconfig.tsbuildinfo"}
    # Cloud checkouts can have epoch timestamps; ZIP requires 1980+.
    stamp = (2026, 8, 19, 12, 0, 0)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in frontend.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(frontend)
            if any(part in skip for part in rel.parts) or path.name in skip_names:
                continue
            info = zipfile.ZipInfo(rel.as_posix(), stamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, path.read_bytes())
    size_mb = dest.stat().st_size / (1024 * 1024)
    if size_mb > 50:
        raise SystemExit(f"Archive is {size_mb:.1f}MB; Hostinger limit is 50MB.")
    print(f"Packed frontend ({size_mb:.1f}MB)")


def tus_upload(upload: dict, archive: Path) -> None:
    base = str(upload.get("url") or "").rstrip("/")
    auth = upload.get("auth_key") or upload.get("authKey")
    rest = upload.get("rest_auth_key") or upload.get("restAuthKey")
    if not base or not auth or not rest:
        raise SystemExit(f"Upload URL response missing fields: {json.dumps(upload)[:400]}")
    size = archive.stat().st_size
    target = f"{base}/{ARCHIVE_NAME}?override=true"
    common = {
        "X-Auth": str(auth),
        "X-Auth-Rest": str(rest),
        "Tus-Resumable": "1.0.0",
        "User-Agent": USER_AGENT,
    }
    create = urllib.request.Request(
        target,
        method="POST",
        headers={**common, "Upload-Length": str(size), "Upload-Offset": "0"},
    )
    try:
        urllib.request.urlopen(create, timeout=60).read()
    except urllib.error.HTTPError as exc:
        if exc.code not in {201, 204, 409}:
            raise SystemExit(f"TUS create failed ({exc.code}): {exc.read().decode()}") from exc
    with archive.open("rb") as handle:
        body = handle.read()
    patch = urllib.request.Request(
        target,
        data=body,
        method="PATCH",
        headers={
            **common,
            "Content-Type": "application/offset+octet-stream",
            "Upload-Offset": "0",
        },
    )
    try:
        urllib.request.urlopen(patch, timeout=300).read()
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"TUS upload failed ({exc.code}): {exc.read().decode()}") from exc
    print(f"Uploaded {ARCHIVE_NAME}")


def start_build(username: str, domain: str) -> str:
    encoded_domain = urllib.parse.quote(domain, safe="")
    path = f"/api/hosting/v1/accounts/{username}/websites/{encoded_domain}/nodejs/builds"
    _, payload = api_request(
        "POST",
        path,
        body={
            "node_version": 22,
            "app_type": "next",
            "root_directory": "/",
            "output_directory": ".next",
            "build_script": "build",
            "package_manager": "npm",
            "source_type": "archive",
            "source_options": {"archive_path": ARCHIVE_NAME},
        },
    )
    if not isinstance(payload, dict):
        raise SystemExit(f"Unexpected start-build response: {payload}")
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    build_id = str((data or {}).get("uuid") or payload.get("uuid") or "")
    if not build_id:
        raise SystemExit(f"Build started but no uuid in response: {payload}")
    print(f"Build started: {build_id}")
    return build_id


def wait_for_build(username: str, domain: str, build_id: str) -> None:
    encoded_domain = urllib.parse.quote(domain, safe="")
    from_line = 0
    for _ in range(90):
        _, payload = api_request(
            "GET",
            f"/api/hosting/v1/accounts/{username}/websites/{encoded_domain}/nodejs/builds/{build_id}/logs?from_line={from_line}",
        )
        if isinstance(payload, dict):
            logs = str(payload.get("logs") or payload.get("content") or "")
            lines = int(payload.get("lines") or from_line)
            if logs:
                sys.stdout.write(logs if logs.endswith("\n") else logs + "\n")
                sys.stdout.flush()
            from_line = max(from_line, lines)
        _, listing = api_request(
            "GET",
            f"/api/hosting/v1/accounts/{username}/websites/{encoded_domain}/nodejs/builds",
        )
        state = ""
        if isinstance(listing, dict):
            rows = listing.get("data") or []
            match = next((row for row in rows if str(row.get("uuid")) == build_id), None)
            state = str((match or {}).get("state") or "").lower()
        if state in {"completed", "success", "succeeded"}:
            print(f"Hostinger build finished for https://{domain}")
            return
        if state in {"failed", "error"}:
            raise SystemExit(f"Hostinger build {build_id} failed.")
        time.sleep(5)
    raise SystemExit(f"Timed out waiting for Hostinger build {build_id}.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Deploy MUJU Rocket frontend to Hostinger Node.js hosting.")
    parser.add_argument("--list", action="store_true", help="List websites and exit")
    parser.add_argument("--domain", default=os.environ.get("HOSTINGER_DOMAIN", "").strip())
    parser.add_argument("--username", default=os.environ.get("HOSTINGER_USERNAME", "").strip())
    args = parser.parse_args()

    if args.list:
        for site in list_websites():
            fields = site_fields(site)
            print(f"{fields['domain']}\t{fields['username']}\t{fields['website_type']}")
        return 0

    domain, username = resolve_target(args.domain or None, args.username or None)
    print(f"Deploying frontend to {domain} (user {username})")
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / ARCHIVE_NAME
        zip_frontend(archive)
        _, upload = api_request(
            "POST",
            "/api/hosting/v1/files/upload-urls",
            body={"username": username, "domain": domain},
        )
        if not isinstance(upload, dict):
            raise SystemExit(f"Unexpected upload-url response: {upload}")
        data = upload.get("data") if isinstance(upload.get("data"), dict) else upload
        tus_upload(data, archive)
    build_id = start_build(username, domain)
    wait_for_build(username, domain, build_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
