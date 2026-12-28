#!/usr/bin/env python3
"""Production RFQ STEP upload smoke test. Runs on the Hostinger VPS.

Uses SUPABASE_SERVICE_ROLE_KEY from /opt/muju-rocket/.env to create a confirmed
buyer, then exercises the live nginx → FastAPI path. Prints no secrets.
"""

from __future__ import annotations

import json
import os
import sys
import time
import uuid
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path("/opt/muju-rocket")
ENV_FILE = ROOT / ".env"
API = os.environ.get("SMOKE_API_URL", "http://127.0.0.1").rstrip("/")
STEP_NAME = "Contenedor redondo CHICO.step"
STEP_BODY = (
    b"ISO-10303-21;\nHEADER;\n"
    b"FILE_DESCRIPTION(('MUJU Rocket production smoke'),'2;1');\n"
    b"FILE_NAME('Contenedor redondo CHICO.step','2026-08-24T00:00:00',('MUJU'),('MUJU'),'','','');\n"
    b"FILE_SCHEMA(('AUTOMOTIVE_DESIGN'));\nENDSEC;\nDATA;\n"
    b"#1=APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,#2);\n"
    b"ENDSEC;\nEND-ISO-10303-21;\n"
)
PROCESS_TERMINAL = {
    "pending_review",
    "analysis_failed",
    "specs_approved",
    "cost_ready",
    "matching",
    "discovery_unlocked",
    "rfq_dispatched",
    "quotes_received",
    "normalized",
    "recommended",
    "completed",
    "cancelled",
}


def load_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("'").strip('"')
    return values


def http(method: str, url: str, headers: dict[str, str] | None = None, body: bytes | None = None, timeout: int = 60):
    req = Request(url, data=body, method=method)
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, raw
    except HTTPError as exc:
        return exc.code, exc.read()
    except URLError as exc:
        raise SystemExit(f"NETWORK_ERROR {url}: {exc}") from exc


def decode(status: int, raw: bytes):
    text = raw.decode("utf-8", "replace")
    try:
        return json.loads(text or "null")
    except json.JSONDecodeError:
        return {"_non_json": True, "status": status, "body": text[:500]}


def multipart(field: str, filename: str, data: bytes, content_type: str) -> tuple[bytes, str]:
    boundary = f"----muju{uuid.uuid4().hex}"
    blob = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode() + data + f"\r\n--{boundary}--\r\n".encode()
    return blob, f"multipart/form-data; boundary={boundary}"


def main() -> int:
    env = {**load_env(ENV_FILE), **os.environ}
    supabase = (env.get("SUPABASE_URL") or env.get("NEXT_PUBLIC_SUPABASE_URL") or "").rstrip("/")
    service = env.get("SUPABASE_SERVICE_ROLE_KEY") or ""
    anon = env.get("NEXT_PUBLIC_SUPABASE_ANON_KEY") or env.get("SUPABASE_ANON_KEY") or service
    if not supabase or not service:
        print("SMOKE_FAIL missing SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY")
        return 2

    stamp = str(int(time.time()))
    email = f"step-smoke-{stamp}@mojurocket.internal"
    password = f"Smoke-{uuid.uuid4().hex}!"
    admin_headers = {
        "apikey": service,
        "Authorization": f"Bearer {service}",
        "Content-Type": "application/json",
    }
    user_id = None
    project_id = None
    company_id = None
    passed = {
        "upload": False,
        "filename": False,
        "storage_key": False,
        "unsupported": False,
        "analyze": False,
        "processed": False,
    }

    try:
        status, raw = http(
            "POST",
            f"{supabase}/auth/v1/admin/users",
            admin_headers,
            json.dumps(
                {
                    "email": email,
                    "password": password,
                    "email_confirm": True,
                    "user_metadata": {"full_name": "STEP Smoke", "company_name": "MUJU Smoke Co"},
                }
            ).encode(),
        )
        created = decode(status, raw)
        if status not in {200, 201} or not isinstance(created, dict) or created.get("_non_json"):
            print("SMOKE_FAIL create_user", status, str(created)[:240])
            return 1
        user_id = created.get("id")
        print("SMOKE_USER", user_id)

        status, raw = http(
            "POST",
            f"{supabase}/auth/v1/token?grant_type=password",
            {"apikey": anon, "Authorization": f"Bearer {anon}", "Content-Type": "application/json"},
            json.dumps({"email": email, "password": password}).encode(),
        )
        token_payload = decode(status, raw)
        token = token_payload.get("access_token") if isinstance(token_payload, dict) else None
        if status != 200 or not token:
            print("SMOKE_FAIL login", status, str(token_payload)[:240])
            return 1
        auth = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "X-Muju-Locale": "en",
        }
        print("SMOKE_AUTH ok")

        status, raw = http(
            "POST",
            f"{API}/api/v1/auth/complete-profile",
            auth,
            json.dumps({"full_name": "STEP Smoke", "company_name": "MUJU Smoke Co"}).encode(),
        )
        profile = decode(status, raw)
        if status != 200 or not isinstance(profile, dict) or not profile.get("ok"):
            print("SMOKE_FAIL complete_profile", status, str(profile)[:400])
            return 1
        print("SMOKE_PROFILE ok")

        status, raw = http(
            "POST",
            f"{API}/api/v1/projects",
            auth,
            json.dumps({"title": "Contenedor redondo CHICO", "process_code": "injection_mold"}).encode(),
        )
        project = decode(status, raw)
        if status != 200 or not isinstance(project, dict) or not project.get("id"):
            print("SMOKE_FAIL create_project", status, str(project)[:400])
            return 1
        project_id = project["id"]
        company_id = project.get("company_id")
        print("SMOKE_PROJECT", project_id)

        body, content_type = multipart("file", STEP_NAME, STEP_BODY, "text/plain")
        status, raw = http(
            "POST",
            f"{API}/api/v1/projects/{project_id}/files",
            {
                "Authorization": f"Bearer {token}",
                "Content-Type": content_type,
                "X-Muju-Locale": "en",
            },
            body,
            timeout=120,
        )
        uploaded = decode(status, raw)
        print("SMOKE_UPLOAD_STATUS", status)
        print("SMOKE_UPLOAD_BODY", json.dumps(uploaded, default=str)[:800])
        if status != 200 or not isinstance(uploaded, dict) or uploaded.get("_non_json"):
            print("SMOKE_FAIL step_upload")
            return 1
        passed["upload"] = True
        if uploaded.get("file_name") == STEP_NAME or uploaded.get("original_file_name") == STEP_NAME:
            passed["filename"] = True
        storage_path = str(uploaded.get("storage_path") or "")
        if storage_path and " " not in storage_path and not storage_path.startswith("unstored/"):
            passed["storage_key"] = True
        print("SMOKE_FILENAME", uploaded.get("file_name"), uploaded.get("original_file_name"))
        print("SMOKE_STORAGE_PATH", storage_path)
        print("SMOKE_CAD_STATUS", uploaded.get("cad_status"), uploaded.get("extraction_status"))
        print("SMOKE_FILE_ID", uploaded.get("id"))

        exe_body, exe_type = multipart("file", "payload.exe", b"MZ", "application/octet-stream")
        status, raw = http(
            "POST",
            f"{API}/api/v1/projects/{project_id}/files",
            {
                "Authorization": f"Bearer {token}",
                "Content-Type": exe_type,
                "X-Muju-Locale": "en",
            },
            exe_body,
            timeout=60,
        )
        rejected = decode(status, raw)
        print("SMOKE_UNSUPPORTED_STATUS", status, json.dumps(rejected, default=str)[:400])
        if status == 415 and isinstance(rejected, dict) and rejected.get("error_code") == "FILE_TYPE_NOT_ALLOWED":
            passed["unsupported"] = True

        status, raw = http(
            "POST",
            f"{API}/api/v1/projects/{project_id}/analyze",
            dict(auth),
            json.dumps(
                {
                    "notes": "Production STEP smoke test.",
                    "buyer_confirmed": True,
                    "spec": {
                        "part_name": "Contenedor redondo CHICO",
                        "plastic_material": "PP",
                        "cavity_count": 2,
                        "mold_steel": "P20",
                    },
                    "scenarios": [],
                }
            ).encode(),
            timeout=60,
        )
        analyze = decode(status, raw)
        print("SMOKE_ANALYZE_STATUS", status, json.dumps(analyze, default=str)[:500])
        if status == 200 and isinstance(analyze, dict) and analyze.get("status") == "extracting":
            passed["analyze"] = True

        deadline = time.time() + 180
        last_status = None
        while time.time() < deadline:
            status, raw = http("GET", f"{API}/api/v1/projects/{project_id}", auth, timeout=30)
            bundle = decode(status, raw)
            proj = bundle.get("project") if isinstance(bundle, dict) else None
            files = bundle.get("files") if isinstance(bundle, dict) else None
            last_status = (proj or {}).get("status") if isinstance(proj, dict) else None
            print("SMOKE_PROJECT_STATUS", last_status)
            print("SMOKE_FILES_COUNT", len(files) if isinstance(files, list) else files)
            if isinstance(files, list) and files:
                print("SMOKE_FILE_ROW", json.dumps(files[0], default=str)[:400])
            if isinstance(proj, dict) and proj.get("analysis_error"):
                print("SMOKE_ANALYSIS_ERROR", json.dumps(proj.get("analysis_error"), default=str)[:500])
            analysis = bundle.get("analysis") if isinstance(bundle, dict) else None
            if analysis:
                print("SMOKE_ANALYSIS_PRESENT", True)
                print("SMOKE_USED_MOCK", analysis.get("used_mock"))
                print("SMOKE_AI_MODEL", analysis.get("ai_model"))
            if last_status in PROCESS_TERMINAL:
                passed["processed"] = last_status != "analysis_failed"
                break
            time.sleep(5)
        else:
            print("SMOKE_PROCESS_TIMEOUT last_status=", last_status)

        print("SMOKE_RESULTS", json.dumps(passed))
        required = ("upload", "filename", "storage_key", "unsupported", "analyze")
        if not all(passed[key] for key in required):
            print("SMOKE_FAIL required upload/submit checks")
            return 1
        print("SMOKE_PASS step upload, filename preserved, storage key sanitized, unsupported rejected, analyze accepted")
        health_status, health_raw = http("GET", f"{API}/health", timeout=15)
        health = decode(health_status, health_raw)
        print("SMOKE_HEALTH_OPENROUTER", health.get("openrouter") if isinstance(health, dict) else None)
        if passed["processed"]:
            print("SMOKE_PROCESS_OK", last_status)
            if isinstance(health, dict) and health.get("openrouter") and last_status == "pending_review":
                print("SMOKE_OPENROUTER_ANALYSIS_EXPECTED pending_review with live provider")
        else:
            print("SMOKE_PROCESS_FAIL", last_status)
            if isinstance(health, dict) and not health.get("openrouter"):
                print("SMOKE_OPENROUTER_MISSING fail-closed analysis is required; add OPENROUTER_API_KEY to /opt/muju-rocket/.env")
        return 0
    finally:
        rest = {
            "apikey": service,
            "Authorization": f"Bearer {service}",
            "Content-Type": "application/json",
            "Prefer": "return=minimal",
        }
        if project_id:
            http("DELETE", f"{supabase}/rest/v1/rfq_files?rfq_project_id=eq.{project_id}", rest, timeout=30)
            http("DELETE", f"{supabase}/rest/v1/rfq_specifications?rfq_project_id=eq.{project_id}", rest, timeout=30)
            http("DELETE", f"{supabase}/rest/v1/rfq_projects?id=eq.{project_id}", rest, timeout=30)
        if company_id:
            http("DELETE", f"{supabase}/rest/v1/users?company_id=eq.{company_id}", rest, timeout=30)
            http("DELETE", f"{supabase}/rest/v1/companies?id=eq.{company_id}", rest, timeout=30)
        if user_id:
            http("DELETE", f"{supabase}/auth/v1/admin/users/{user_id}", admin_headers, timeout=30)
        print("SMOKE_CLEANUP done")


if __name__ == "__main__":
    raise SystemExit(main())
