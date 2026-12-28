#!/usr/bin/env python3
"""Production smoke for the RFQ wizard final submit API path.

Creates a confirmed buyer with the service role, then exercises
POST /projects → POST /files (STEP) → POST /analyze, waits for OpenRouter
analysis, checks database persistence, and treats a second analyze as 409.
Prints no secret values.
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
STEP_NAME = "Housing cover.step"
STEP_BODY = (
    b"ISO-10303-21;\nHEADER;\n"
    b"FILE_DESCRIPTION(('MUJU Rocket wizard submit smoke'),'2;1');\n"
    b"FILE_NAME('Housing cover.step','2026-08-24T00:00:00',('MUJU'),('MUJU'),'','','');\n"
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

WIZARD_SPEC = {
    "part_name": "Housing cover",
    "annual_volume": 80000,
    "mold_life_band": "500k",
    "mold_life_shots": 500000,
    "cavity_count": 4,
    "cavity_requirement": "4",
    "runner_system": "hot",
    "hot_runner": True,
    "steel_preference": "p20",
    "mold_steel": "P20",
    "plastic_material": "ABS",
    "part_dimensions": {"length_mm": 120, "width_mm": 80, "height_mm": 40},
    "estimated_part_weight_g": 85,
    "buyer_confirmed_review": True,
    "customer_priorities": ["balance"],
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
            return resp.status, resp.read()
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
    keep = (os.environ.get("SMOKE_KEEP") or "").strip() in {"1", "true", "yes"}
    if not supabase or not service:
        print("SMOKE_FAIL missing SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY")
        return 2

    stamp = str(int(time.time()))
    email = f"wizard-submit-{stamp}@mojurocket.internal"
    password = f"Smoke-{uuid.uuid4().hex}!"
    admin_headers = {
        "apikey": service,
        "Authorization": f"Bearer {service}",
        "Content-Type": "application/json",
    }
    rest = {
        "apikey": service,
        "Authorization": f"Bearer {service}",
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }
    user_id = None
    project_id = None
    company_id = None
    passed = {
        "create": False,
        "upload": False,
        "analyze": False,
        "persisted": False,
        "listed": False,
        "openrouter": False,
        "idempotent_409": False,
        "no_duplicate": False,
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
                    "user_metadata": {"full_name": "Wizard Submit Smoke", "company_name": "MUJU Smoke Co"},
                }
            ).encode(),
        )
        created = decode(status, raw)
        if status not in {200, 201} or not isinstance(created, dict) or not created.get("id"):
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
            json.dumps({"full_name": "Wizard Submit Smoke", "company_name": "MUJU Smoke Co"}).encode(),
        )
        profile = decode(status, raw)
        if status != 200 or not isinstance(profile, dict) or not profile.get("ok"):
            print("SMOKE_FAIL complete_profile", status, str(profile)[:400])
            return 1
        print("SMOKE_PROFILE ok")

        status, raw = http("GET", f"{API}/api/v1/projects", auth)
        before = decode(status, raw)
        before_ids = {row.get("id") for row in before} if isinstance(before, list) else set()
        print("SMOKE_LIST_BEFORE", status, len(before_ids) if isinstance(before, list) else before)

        status, raw = http(
            "POST",
            f"{API}/api/v1/projects",
            auth,
            json.dumps({"title": "P0 Submit Test Housing Mold", "process_code": "injection_mold"}).encode(),
        )
        project = decode(status, raw)
        print("SMOKE_CREATE_STATUS", status, json.dumps(project, default=str)[:400])
        if status != 200 or not isinstance(project, dict) or not project.get("id"):
            print("SMOKE_FAIL create_project")
            return 1
        project_id = project["id"]
        company_id = project.get("company_id")
        passed["create"] = True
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
        print("SMOKE_UPLOAD_STATUS", status, json.dumps(uploaded, default=str)[:400])
        if status == 200 and isinstance(uploaded, dict) and uploaded.get("id"):
            passed["upload"] = True
        else:
            print("SMOKE_FAIL step_upload")
            return 1

        status, raw = http(
            "POST",
            f"{API}/api/v1/projects/{project_id}/analyze",
            auth,
            json.dumps(
                {
                    "notes": "Wizard final submit smoke",
                    "spec": WIZARD_SPEC,
                    "buyer_confirmed": True,
                    "scenarios": [],
                }
            ).encode(),
        )
        analyze = decode(status, raw)
        print("SMOKE_ANALYZE_STATUS", status, json.dumps(analyze, default=str)[:500])
        if status == 200 and isinstance(analyze, dict) and analyze.get("status") == "extracting":
            passed["analyze"] = True
        else:
            print("SMOKE_FAIL analyze")
            return 1

        last_status = None
        analysis = None
        deadline = time.time() + 180
        while time.time() < deadline:
            status, raw = http("GET", f"{API}/api/v1/projects/{project_id}", auth, timeout=30)
            bundle = decode(status, raw)
            proj = bundle.get("project") if isinstance(bundle, dict) else None
            analysis = bundle.get("analysis") if isinstance(bundle, dict) else None
            last_status = (proj or {}).get("status") if isinstance(proj, dict) else None
            print("SMOKE_PROJECT_STATUS", last_status)
            if isinstance(proj, dict) and proj.get("analysis_error"):
                print("SMOKE_ANALYSIS_ERROR", json.dumps(proj.get("analysis_error"), default=str)[:500])
            if last_status in PROCESS_TERMINAL:
                break
            time.sleep(5)
        else:
            print("SMOKE_PROCESS_TIMEOUT last_status=", last_status)

        status, raw = http(
            "GET",
            f"{supabase}/rest/v1/rfq_projects?id=eq.{project_id}&select=id,title,status,company_id",
            rest,
        )
        db_rows = decode(status, raw)
        db_row = db_rows[0] if isinstance(db_rows, list) and db_rows else None
        print("SMOKE_DB_PROJECT", status, json.dumps(db_row, default=str)[:400])
        if status == 200 and isinstance(db_row, dict) and db_row.get("id") == project_id:
            passed["persisted"] = True

        status, raw = http(
            "GET",
            f"{supabase}/rest/v1/rfq_analysis?rfq_project_id=eq.{project_id}&select=id,used_mock,ai_model,needs_human_review",
            rest,
        )
        analysis_rows = decode(status, raw)
        analysis_row = analysis_rows[0] if isinstance(analysis_rows, list) and analysis_rows else None
        print("SMOKE_DB_ANALYSIS", status, json.dumps(analysis_row or analysis, default=str)[:500])

        used_mock = None
        ai_model = None
        if isinstance(analysis_row, dict):
            used_mock = analysis_row.get("used_mock")
            ai_model = analysis_row.get("ai_model")
        elif isinstance(analysis, dict):
            used_mock = analysis.get("used_mock")
            ai_model = analysis.get("ai_model")
        provider = "mock" if used_mock else ("openrouter" if ai_model and ai_model != "mock" else "unknown")
        print("SMOKE_PROVIDER", provider)
        print("SMOKE_USED_MOCK", used_mock)
        print("SMOKE_AI_MODEL", ai_model)
        if (
            last_status
            and last_status != "analysis_failed"
            and used_mock is False
            and provider == "openrouter"
        ):
            passed["openrouter"] = True
        else:
            print("SMOKE_FAIL openrouter_analysis")

        status, raw = http("GET", f"{API}/api/v1/projects", auth)
        listed = decode(status, raw)
        listed_ids = [row.get("id") for row in listed] if isinstance(listed, list) else []
        print("SMOKE_LIST_AFTER", status, len(listed_ids))
        if project_id in listed_ids:
            passed["listed"] = True
            print("SMOKE_LISTED", project_id)

        status, raw = http(
            "POST",
            f"{API}/api/v1/projects/{project_id}/analyze",
            auth,
            json.dumps({"notes": "retry", "spec": WIZARD_SPEC, "buyer_confirmed": True, "scenarios": []}).encode(),
        )
        retry = decode(status, raw)
        print("SMOKE_RETRY_STATUS", status, json.dumps(retry, default=str)[:300])
        if status == 409 and isinstance(retry, dict) and retry.get("error_code") == "analyze_conflict":
            passed["idempotent_409"] = True

        status, raw = http("GET", f"{API}/api/v1/projects", auth)
        after_retry = decode(status, raw)
        after_ids = {row.get("id") for row in after_retry} if isinstance(after_retry, list) else set()
        created_ids = after_ids - before_ids
        print("SMOKE_CREATED_IDS", len(created_ids))
        if created_ids == {project_id}:
            passed["no_duplicate"] = True

        print("SMOKE_RESULTS", json.dumps(passed))
        if not all(passed.values()):
            print("SMOKE_FAIL wizard submit checks")
            return 1
        print("SMOKE_PASS wizard create, upload, analyze, persist, openrouter, retry 409")
        if keep:
            print("SMOKE_KEEP user and RFQ for UI follow-up")
            print("SMOKE_KEEP_EMAIL", email)
            print("SMOKE_KEEP_PASSWORD", password)
            print("SMOKE_KEEP_PROJECT", project_id)
        return 0
    finally:
        if keep:
            print("SMOKE_CLEANUP skipped")
        else:
            rest_del = {
                "apikey": service,
                "Authorization": f"Bearer {service}",
                "Content-Type": "application/json",
                "Prefer": "return=minimal",
            }
            if project_id:
                http("DELETE", f"{supabase}/rest/v1/rfq_files?rfq_project_id=eq.{project_id}", rest_del, timeout=30)
                http("DELETE", f"{supabase}/rest/v1/rfq_specifications?rfq_project_id=eq.{project_id}", rest_del, timeout=30)
                http("DELETE", f"{supabase}/rest/v1/rfq_analysis?rfq_project_id=eq.{project_id}", rest_del, timeout=30)
                http("DELETE", f"{supabase}/rest/v1/rfq_projects?id=eq.{project_id}", rest_del, timeout=30)
            if company_id:
                http("DELETE", f"{supabase}/rest/v1/users?company_id=eq.{company_id}", rest_del, timeout=30)
                http("DELETE", f"{supabase}/rest/v1/companies?id=eq.{company_id}", rest_del, timeout=30)
            if user_id:
                http("DELETE", f"{supabase}/auth/v1/admin/users/{user_id}", admin_headers, timeout=30)
            print("SMOKE_CLEANUP done")


if __name__ == "__main__":
    sys.exit(main())
