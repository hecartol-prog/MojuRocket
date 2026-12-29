from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Header, HTTPException, Request, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel, Field, ValidationError, field_validator

from app.core.auth import (
    CurrentUser,
    assert_provider_email_confirmed,
    get_current_user,
    require_active_buyer,
    require_staff,
    require_supplier,
)
from app.core.errors import APIError
from app.core.rate_limit import (
    rate_limit_register,
    rate_limit_resend_verification,
    rate_limit_webhook,
    check_project_create_limit,
    check_ai_analyze_limit,
    check_cost_estimate_limit,
)
from app.core.logging import logger
from app.db.client import table
from app.i18n.catalog import translate
from app.i18n.locales import is_supported_locale, normalize_locale
from app.models.engineering_cost import (
    EngineeringCostRequest,
    EngineeringFxObservationIn,
    EngineeringRateApprovalIn,
    EngineeringRateIn,
)
from app.services import registration as registration_service
from app.services import workflow
from app.services import engineering_cost as engineering_cost_service
from app.services.engineering_cost_engine import validate_rate_payload
from app.services.analysis_diagnostics import (
    MAX_ANALYSIS_ATTEMPTS,
    can_retry_analysis,
    scenario_api_error,
)
from app.services.documents.extract import ingest_file
from app.services.payments.stripe_service import verify_webhook
from app.services.uploads import (
    UploadValidationError,
    drawing_object_key,
    new_upload_reference,
    storage_api_error,
    storage_content_type,
    storage_object_key,
    unknown_upload_error,
    validate_upload,
)
from app.services.translation import translation_service

router = APIRouter()


class BootstrapIn(BaseModel):
    company_name: str
    full_name: str


class RegisterIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=72)
    full_name: str = Field(min_length=2, max_length=200)
    company_name: str = Field(min_length=2, max_length=200)
    role: Literal["buyer", "supplier"] = "buyer"

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        email = value.strip().lower()
        if "@" not in email or "." not in email.split("@")[-1] or email.startswith("@") or email.endswith("@"):
            raise ValueError("Invalid email.")
        return email

    @field_validator("full_name", "company_name")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        text = value.strip()
        if len(text) < 2:
            raise ValueError("Must be at least 2 characters.")
        return text


class ProjectIn(BaseModel):
    title: str
    process_code: str = "injection_mold"


class ProjectPatchIn(BaseModel):
    title: str | None = None


class SpecPatch(BaseModel):
    spec: dict


class ScenarioDraftIn(BaseModel):
    name: str | None = None
    description: str | None = None
    overrides: dict
    sort_order: int = 0


class AnalyzeIn(BaseModel):
    notes: str = ""
    spec: dict | None = None
    buyer_confirmed: bool = False
    scenarios: list[ScenarioDraftIn] | None = None


class ScenariosIn(BaseModel):
    scenarios: list[ScenarioDraftIn] = Field(default_factory=list)


class ScenarioQuoteIn(BaseModel):
    quotation_scenario_id: str
    mold_price: float | None = None
    part_price: float | None = None
    lead_time_days: int | None = None
    currency: str | None = None
    hot_runner: str | None = None
    cavities: int | None = None
    steel: str | None = None
    excluded_operations: list[str] | None = None
    included_operations: list[str] | None = None


class QuoteIn(BaseModel):
    supplier_id: str
    source_type: str = "manual"
    raw_text: str = ""
    raw_payload: dict | None = None
    normalized: dict | None = None
    scenario_quotes: list[ScenarioQuoteIn] | None = None


class CheckoutIn(BaseModel):
    plan_code: str
    success_path: str = "/projects"


class SelectIn(BaseModel):
    supplier_ids: list[str]


class ProfilePatch(BaseModel):
    preferred_language: str | None = None
    communication_language: str | None = None
    country: str | None = None
    currency: str | None = None
    timezone: str | None = None
    full_name: str | None = None


class CommunicationDraftIn(BaseModel):
    original_text: str
    source_language: str = "en"
    target_language: str = "en"
    direction: str = "muju_to_supplier"
    context: str = ""
    supplier_id: str | None = None


class CommunicationReviewIn(BaseModel):
    status: str = Field(pattern="^(drafted|reviewed|approved)$")


@router.post("/auth/register", dependencies=[Depends(rate_limit_register)])
def register(body: RegisterIn, request: Request):
    locale = request.headers.get("x-muju-locale") or "en"
    return registration_service.register_account(
        email=body.email.strip().lower(),
        password=body.password,
        full_name=body.full_name.strip(),
        company_name=body.company_name.strip(),
        role=body.role,
        locale=locale,
    )


@router.post("/auth/bootstrap")
def bootstrap(body: BootstrapIn, user: CurrentUser = Depends(get_current_user)):
    # Legacy no-op — profile is now completed via /auth/complete-profile
    if user.company_id:
        return {"ok": True}
    return {"ok": True, "needs_profile_completion": True}


class ResendVerificationIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        email = value.strip().lower()
        if "@" not in email or "." not in email.split("@")[-1] or email.startswith("@") or email.endswith("@"):
            raise ValueError("Invalid email.")
        return email


@router.post("/auth/resend-verification", dependencies=[Depends(rate_limit_resend_verification)])
def resend_verification(body: ResendVerificationIn, request: Request):
    locale = request.headers.get("x-muju-locale") or "en"
    return registration_service.resend_verification_email(body.email, locale)


@router.get("/auth/onboarding-status")
def onboarding_status(user: CurrentUser = Depends(get_current_user)):
    return {
        "onboarding_status": user.onboarding_status,
        "needs_email_verification": user.needs_email_verification,
        "needs_profile_completion": user.needs_profile_completion,
        "is_active_buyer": user.is_active_buyer,
        "is_suspended": user.is_suspended,
        "is_deleted": user.onboarding_status == "deleted",
        "is_supplier": user.is_supplier,
        "role": user.role,
        "email": user.email,
    }


class CompleteProfileIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)
    company_name: str = Field(min_length=2, max_length=200)
    job_title: str | None = None
    phone: str | None = None
    whatsapp: str | None = None
    industry: str | None = None
    website: str | None = None
    country: str | None = None
    city: str | None = None
    sourcing_categories: list[str] | None = None
    preferred_language: str | None = None
    currency: str | None = None


def _ensure_supplier_profile(user: CurrentUser, company_id: str, company_name: str) -> None:
    """Create the lean factory identity; qualification remains a later portal task."""
    if not user.is_supplier:
        return
    existing = table("suppliers").select("id").eq("company_id", company_id).limit(1).execute().data
    if existing:
        return
    try:
        table("suppliers").insert(
            {
                "company_id": company_id,
                "company_name": company_name,
                "manufacturing_processes": ["injection_mold"],
            }
        ).execute()
    except Exception:
        # A concurrent profile-completion retry may have won the unique
        # suppliers(company_id) race. Only accept that specific end state.
        existing = table("suppliers").select("id").eq("company_id", company_id).limit(1).execute().data
        if not existing:
            raise


@router.post("/auth/complete-profile")
def complete_profile(
    body: CompleteProfileIn,
    user: CurrentUser = Depends(get_current_user),
    authorization: str | None = Header(default=None),
):
    """Complete a buyer's profile: create company, link user, activate onboarding.

    FORENSIC FIX: Uses the ``complete_profile_atomic`` PostgreSQL function so
    that company creation + user linking + onboarding activation happen in a
    single transaction.  On any failure the company is rolled back — no
    orphan companies remain.  The onboarding_status is ALWAYS set to
    ``active`` (no silent incomplete state).
    """
    from app.db.client import rpc_call
    from app.db.schema_compat import is_unknown_column

    if user.is_suspended:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Your account has been suspended. Contact support for assistance.")

    token = ""
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
    assert_provider_email_confirmed(token or None)

    # --- Guard: do not create a second company (idempotency) ---
    if user.company_id:
        _ensure_supplier_profile(user, user.company_id, body.company_name.strip())
        return {"ok": True, "company_id": user.company_id, "already_complete": True}

    # Validate language before calling RPC (cheap, avoids a round-trip)
    preferred_lang = None
    comm_lang = None
    if body.preferred_language:
        if not is_supported_locale(body.preferred_language):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Unsupported language.")
        preferred_lang = normalize_locale(body.preferred_language)
        comm_lang = preferred_lang

    # Build the RPC parameters — all enrichment fields are always sent.
    # The atomic function ALWAYS creates a NEW company (never looks up by name)
    # and ALWAYS sets onboarding_status = 'active'.
    rpc_params: dict = {
        "p_user_id": user.id,
        "p_full_name": body.full_name.strip(),
        "p_company_name": body.company_name.strip(),
        "p_industry": body.industry.strip() if body.industry else None,
        "p_website": body.website.strip() if body.website else None,
        "p_country": body.country.strip()[:8] if body.country else None,
        "p_city": body.city.strip()[:120] if body.city else None,
        "p_contact_phone": body.phone.strip()[:40] if body.phone else None,
        "p_whatsapp": body.whatsapp.strip()[:40] if body.whatsapp else None,
        "p_sourcing_categories": body.sourcing_categories if body.sourcing_categories else None,
        "p_job_title": body.job_title.strip()[:120] if body.job_title else None,
        "p_preferred_language": preferred_lang,
        "p_communication_language": comm_lang,
        "p_currency": body.currency.strip().upper()[:8] if body.currency else None,
        "p_user_country": body.country.strip().upper()[:8] if body.country else None,
    }

    try:
        result = rpc_call("complete_profile_atomic", rpc_params)
    except Exception as exc:
        # If the RPC is missing (migration not applied), provide a clear error
        # instead of a generic 500 or falling through to the old non-atomic path.
        if is_unknown_column(exc, "onboarding_status") or "complete_profile_atomic" in str(exc).lower():
            logger.error("complete_profile_atomic_rpc_missing user_id=%s", user.id, exc_info=True)
            raise APIError(
                503,
                "migration_required",
                "Profile service is unavailable. Please try again later or contact support.",
            ) from exc
        logger.error("complete_profile_atomic_failed user_id=%s", user.id, exc_info=True)
        raise APIError(
            502,
            "profile_save_failed",
            "Failed to save profile. Please try again.",
        ) from exc

    # Parse the JSONB result from the atomic function
    data = result.data if hasattr(result, "data") else result
    if not isinstance(data, dict):
        raise APIError(502, "profile_save_failed", "Failed to save profile. Please try again.")

    if data.get("ok") is not True:
        error_code = data.get("error", "unknown")
        if error_code == "user_suspended":
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Your account has been suspended. Contact support for assistance.")
        if error_code == "user_not_found":
            raise HTTPException(status.HTTP_403_FORBIDDEN, "User not found or account deleted.")
        if error_code == "user_update_failed":
            raise APIError(502, "profile_save_failed", "Failed to save profile. Please try again.")
        raise APIError(502, "profile_save_failed", "Failed to save profile. Please try again.")

    company_id = data.get("company_id")
    if company_id:
        try:
            _ensure_supplier_profile(user, company_id, body.company_name.strip())
        except Exception as exc:
            logger.error("supplier_profile_provision_failed user_id=%s company_id=%s", user.id, company_id, exc_info=True)
            raise APIError(
                502,
                "supplier_profile_save_failed",
                "Your account was created, but the manufacturer profile could not be initialized. Please retry.",
            ) from exc

    return {
        "ok": True,
        "company_id": company_id,
        "already_complete": data.get("already_complete", False),
    }


class MeResponse(BaseModel):
    """P1 FIX: Explicit response model for /me endpoint.
    Prevents internal state leakage (e.g., _email_confirmed_at) and is
    resilient to future field additions on CurrentUser.
    """
    id: str
    email: str
    full_name: str | None
    role: str
    company_id: str | None
    company_name: str | None
    preferred_language: str = "en"
    communication_language: str = "en"
    country: str | None = None
    currency: str = "USD"
    timezone: str = "UTC"
    onboarding_status: str = "active"
    is_suspended: bool = False
    is_staff: bool = False
    is_admin: bool = False
    is_supplier: bool = False
    is_active_buyer: bool = False
    needs_email_verification: bool = False
    needs_profile_completion: bool = False


def _me_response(user: CurrentUser) -> MeResponse:
    """Build an explicit /me response from CurrentUser, no __dict__ leakage."""
    return MeResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        company_id=user.company_id,
        company_name=user.company_name,
        preferred_language=user.preferred_language,
        communication_language=user.communication_language,
        country=user.country,
        currency=user.currency,
        timezone=user.timezone,
        onboarding_status=user.onboarding_status,
        is_suspended=user.is_suspended,
        is_staff=user.is_staff,
        is_admin=user.is_admin,
        is_supplier=user.is_supplier,
        is_active_buyer=user.is_active_buyer,
        needs_email_verification=user.needs_email_verification,
        needs_profile_completion=user.needs_profile_completion,
    )


@router.get("/me")
def me(user: CurrentUser = Depends(get_current_user)):
    return _me_response(user)


@router.patch("/me")
def patch_me(body: ProfilePatch, user: CurrentUser = Depends(get_current_user)):
    patch: dict = {}
    if body.preferred_language is not None:
        if not is_supported_locale(body.preferred_language):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Unsupported language.")
        patch["preferred_language"] = normalize_locale(body.preferred_language)
    if body.communication_language is not None:
        if not is_supported_locale(body.communication_language):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Unsupported language.")
        patch["communication_language"] = normalize_locale(body.communication_language)
    if body.country is not None:
        patch["country"] = body.country.strip().upper()[:8] or None
    if body.currency is not None:
        patch["currency"] = body.currency.strip().upper()[:8] or "USD"
    if body.timezone is not None:
        patch["timezone"] = body.timezone.strip()[:64] or "UTC"
    if body.full_name is not None:
        patch["full_name"] = body.full_name.strip()
    if not patch:
        return _me_response(user)
    from app.db.client import table

    table("users").update(patch).eq("id", user.id).execute()
    # Re-derive the response with patched values applied
    updated = _me_response(user)
    for k, v in patch.items():
        if hasattr(updated, k):
            setattr(updated, k, v)
    return updated


@router.get("/pricing")
def pricing():
    return workflow.list_pricing()


@router.get("/processes")
def processes():
    from app.processes import list_processes

    return {"processes": list_processes()}


@router.post("/projects")
def create_project(
    body: ProjectIn,
    user: CurrentUser = Depends(require_active_buyer),
    x_muju_locale: str | None = Header(default=None),
):
    check_project_create_limit(user.id)
    locale = x_muju_locale or user.preferred_language or "en"
    try:
        return workflow.create_project(user, body.title, body.process_code)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise APIError(
            502,
            "project_create_failed",
            translate("errors.project.createFailed", locale),
        ) from exc


@router.patch("/projects/{project_id}")
def patch_project(
    project_id: str,
    body: ProjectPatchIn,
    user: CurrentUser = Depends(require_active_buyer),
    x_muju_locale: str | None = Header(default=None),
):
    locale = x_muju_locale or user.preferred_language or "en"
    if body.title is None:
        return workflow.get_project(project_id, user)
    try:
        return workflow.update_project(user, project_id, body.title)
    except HTTPException as exc:
        if exc.status_code == 400:
            not_editable = "no longer" in str(exc.detail).lower()
            raise APIError(
                400,
                "project_not_editable" if not_editable else "project_title_required",
                translate("errors.project.notEditable" if not_editable else "errors.project.titleRequired", locale),
            ) from exc
        raise
    except Exception as exc:  # noqa: BLE001
        raise APIError(
            502,
            "project_update_failed",
            translate("errors.project.updateFailed", locale),
        ) from exc


@router.get("/projects")
def list_projects(user: CurrentUser = Depends(require_active_buyer)):
    from app.db.client import table

    query = table("rfq_projects").select("*").order("created_at", desc=True)
    if not user.is_staff:
        query = query.eq("company_id", user.require_company())
    return query.execute().data or []


@router.get("/projects/{project_id}")
def get_project(
    project_id: str,
    user: CurrentUser = Depends(require_active_buyer),
    x_muju_locale: str | None = Header(default=None),
):
    locale = x_muju_locale or user.preferred_language or "en"
    return workflow.project_bundle(user, project_id, locale=locale)


@router.post("/projects/{project_id}/files")
async def upload_file(
    project_id: str,
    file: UploadFile = File(...),
    user: CurrentUser = Depends(require_active_buyer),
    x_muju_locale: str | None = Header(default=None),
):
    import asyncio

    locale = x_muju_locale or user.preferred_language or "en"
    reference_id = new_upload_reference()
    filename = file.filename or "file"
    project = workflow.get_project(project_id, user)
    data = await file.read()
    try:
        filename = validate_upload(filename, data, locale)
        extracted = await asyncio.to_thread(ingest_file, filename, data, file.content_type)
        path, filename = storage_object_key(project["company_id"], project_id, filename)
        content_type = storage_content_type(filename, file.content_type)
        from app.db.client import get_supabase

        try:
            storage = get_supabase().storage.from_("rfq-files")
            storage.upload(path, data, {"content-type": content_type})
        except Exception as exc:  # noqa: BLE001
            raise storage_api_error(exc, locale, filename, reference_id) from exc
        sidecar_paths = []
        for index, (_label, png) in enumerate(extracted.drawing_images[:4], start=1):
            side = drawing_object_key(project["company_id"], project_id, index)
            try:
                storage.upload(side, png, {"content-type": "image/png"})
                sidecar_paths.append(side)
            except Exception:  # noqa: BLE001
                logger.warning(
                    "rfq_drawing_sidecar_failed reference_id=%s project_id=%s index=%s",
                    reference_id,
                    project_id,
                    index,
                )
                continue
        extracted.metadata["drawing_storage_paths"] = sidecar_paths
        extracted.metadata["file_kind"] = extracted.file_kind
        extracted.metadata["original_file_name"] = filename
        extracted.metadata["storage_object_key"] = path
        return workflow.add_file(user, project_id, filename, data, content_type, path, extracted)
    except HTTPException:
        raise
    except UploadValidationError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise unknown_upload_error(exc, locale, filename, reference_id) from exc


@router.post("/projects/{project_id}/analyze")
def analyze(
    project_id: str,
    body: AnalyzeIn,
    background_tasks: BackgroundTasks,
    user: CurrentUser = Depends(require_active_buyer),
    x_muju_locale: str | None = Header(default=None),
):
    check_ai_analyze_limit(user.id)
    from app.models.quotation_scenarios import ScenarioValidationError, TooManyScenariosError, validate_scenario_drafts
    from app.models.specs import specification_from_payload

    locale = x_muju_locale or user.preferred_language or "en"
    project = workflow.get_project(project_id, user)
    analysis = workflow.latest("rfq_analysis", project_id)
    if not can_retry_analysis(project, analysis):
        raise APIError(
            409,
            "analyze_conflict",
            translate("errors.analyze.conflict", locale),
            {"status": project.get("status")},
        )
    expected_attempt = int(project.get("analysis_attempt") or 0)
    if expected_attempt + 1 > MAX_ANALYSIS_ATTEMPTS:
        raise APIError(400, "retry_limit", translate("errors.analyze.retryLimit", locale), {"attempt": expected_attempt + 1})

    intake = project.get("analysis_intake") or {}
    buyer_spec = None
    if body.spec:
        try:
            buyer_spec = specification_from_payload(body.spec).model_dump()
        except ValidationError as exc:
            raise APIError(
                400,
                "validation_error",
                translate("errors.spec.invalid", locale),
                {"errors": exc.errors()[:8]},
            ) from exc
    elif intake.get("buyer_spec"):
        buyer_spec = intake.get("buyer_spec")

    notes = body.notes if body.notes else (intake.get("notes") or "")
    buyer_confirmed = body.buyer_confirmed or bool(intake.get("buyer_confirmed"))
    if body.scenarios is not None:
        scenario_payload = [item.model_dump() for item in body.scenarios]
        try:
            if scenario_payload:
                validate_scenario_drafts(scenario_payload)
        except (TooManyScenariosError, ScenarioValidationError) as exc:
            raise scenario_api_error(exc, locale) from exc
    else:
        scenario_payload = None

    try:
        attempt = workflow.claim_analysis_attempt(project_id, expected_attempt)
    except HTTPException as exc:
        if exc.status_code == 409:
            raise APIError(
                409,
                "analyze_conflict",
                translate("errors.analyze.conflict", locale),
                {"status": "extracting"},
            ) from exc
        raise

    workflow.persist_analysis_intake(
        project_id,
        notes=notes,
        buyer_spec=buyer_spec,
        buyer_confirmed=buyer_confirmed,
        locale=locale,
        attempt=attempt,
    )
    background_tasks.add_task(
        workflow.analyze_project_safe,
        user,
        project_id,
        notes,
        locale,
        buyer_spec,
        buyer_confirmed,
        scenario_payload,
    )
    return {"status": "extracting", "project_id": project_id, "attempt": attempt}


@router.post("/webhooks/stripe", dependencies=[Depends(rate_limit_webhook)])
async def stripe_webhook(request: Request):
    payload = await request.body()
    signature = request.headers.get("stripe-signature")
    event = verify_webhook(payload, signature)
    if event is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid or unconfigured Stripe webhook.")
    # Phase 2: Enhanced webhook handling with idempotency
    event_dict = event if isinstance(event, dict) else {
        "id": getattr(event, "id", None),
        "type": getattr(event, "type", None),
        "data": {"object": getattr(getattr(event, "data", None), "object", None)} if hasattr(event, "data") else {},
    }
    from app.services.payments.stripe_service import handle_webhook_event
    return handle_webhook_event(event_dict)


@router.patch("/projects/{project_id}/specification")
def patch_spec(project_id: str, body: SpecPatch, user: CurrentUser = Depends(require_active_buyer)):
    return workflow.correct_specification(user, project_id, body.spec)


@router.put("/projects/{project_id}/quotation-scenarios")
def put_scenarios(project_id: str, body: ScenariosIn, user: CurrentUser = Depends(require_active_buyer)):
    return workflow.save_project_scenarios(user, project_id, [item.model_dump() for item in body.scenarios])


@router.post("/projects/{project_id}/specification/approve")
def approve_spec(project_id: str, user: CurrentUser = Depends(require_active_buyer)):
    return workflow.approve_specification(user, project_id)


@router.post("/projects/{project_id}/cost")
def cost(
    project_id: str,
    user: CurrentUser = Depends(require_active_buyer),
    x_muju_locale: str | None = Header(default=None),
):
    check_cost_estimate_limit(user.id)
    locale = x_muju_locale or user.preferred_language or "en"
    return workflow.compute_cost(user, project_id, locale=locale)


def _buyer_safe_engineering_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    return {
        **{
            key: value
            for key, value in snapshot.items()
            if key not in {
                "engineering_inputs",
                "specification",
                "specification_provenance",
            }
        },
        "rate_snapshots": [],
        "fx_snapshots": [],
        "ledger": [
            {
                key: row.get(key)
                for key in (
                    "component_id",
                    "category",
                    "description",
                    "manufacturing_operation",
                    "applicability",
                    "not_applicable_reason",
                    "quantity",
                    "unit",
                    "unit_rate",
                    "extended_amount",
                    "currency",
                    "input_status",
                    "amount_status",
                    "explanation",
                    "status",
                )
                if key in row
            }
            for row in snapshot.get("ledger", [])
        ],
    }


@router.get("/projects/{project_id}/engineering-cost")
def get_engineering_cost(project_id: str, user: CurrentUser = Depends(require_active_buyer)):
    project = workflow.get_project(project_id, user)
    estimate = engineering_cost_service.latest_for_project(
        project_id,
        project["company_id"],
        is_staff=user.is_staff,
    )
    if estimate is None:
        return {"estimate": None}
    snapshot = estimate.get("calculation_snapshot") or {}
    if not user.is_staff:
        snapshot = _buyer_safe_engineering_snapshot(snapshot)
    return {"estimate": {**estimate, "calculation_snapshot": snapshot}}


@router.post("/admin/projects/{project_id}/engineering-cost")
def calculate_engineering_cost(
    project_id: str,
    body: EngineeringCostRequest,
    user: CurrentUser = Depends(require_staff),
):
    project = workflow.get_project(project_id, user)
    specification = (
        table("rfq_specifications")
        .select("*")
        .eq("rfq_project_id", project_id)
        .single()
        .execute()
        .data
    )
    if not specification or specification.get("status") != "approved":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "An approved specification is required before engineering costing.",
        )
    try:
        confirmed_at = datetime.now(timezone.utc).isoformat()
        components = []
        for item in body.components:
            component = item.model_dump(mode="json")
            if item.input_status == "CONFIRMED":
                component["input_confirmed_by"] = user.id
                component["input_confirmed_at"] = confirmed_at
            components.append(component)
        estimate = engineering_cost_service.calculate_for_project(
            project=project,
            specification_row=specification,
            components=components,
            required_categories=body.required_categories,
            region_code=body.region_code,
            actor_id=user.id,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    return {"estimate": estimate}


@router.get("/admin/engineering-rates")
def get_engineering_rates(
    include_inactive: bool = False,
    user: CurrentUser = Depends(require_staff),
):
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrator access is required.")
    return {"rates": engineering_cost_service.list_rates(include_inactive=include_inactive)}


@router.post("/admin/engineering-rates")
def create_engineering_rate(
    body: EngineeringRateIn,
    user: CurrentUser = Depends(require_staff),
):
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrator access is required.")
    try:
        payload = validate_rate_payload(body.model_dump(mode="json"))
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    return engineering_cost_service.create_rate(payload, user.id)


@router.get("/admin/engineering-rates/{rate_id}/history")
def get_engineering_rate_history(
    rate_id: str,
    user: CurrentUser = Depends(require_staff),
):
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrator access is required.")
    return {"history": engineering_cost_service.rate_history(rate_id)}


@router.post("/admin/engineering-rates/{rate_id}/approve")
def approve_engineering_rate(
    rate_id: str,
    body: EngineeringRateApprovalIn,
    user: CurrentUser = Depends(require_staff),
):
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrator access is required.")
    return engineering_cost_service.approve_rate(rate_id, user.id, body.reason.strip())


@router.post("/admin/engineering-fx-observations")
def create_engineering_fx_observation(
    body: EngineeringFxObservationIn,
    user: CurrentUser = Depends(require_staff),
):
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrator access is required.")
    payload = body.model_dump(mode="json")
    payload["base_currency"] = payload["base_currency"].upper()
    payload["quote_currency"] = payload["quote_currency"].upper()
    return engineering_cost_service.create_fx_observation(payload, user.id)


@router.post("/projects/{project_id}/matches")
def run_match(
    project_id: str,
    user: CurrentUser = Depends(require_active_buyer),
    x_muju_locale: str | None = Header(default=None),
):
    locale = x_muju_locale or user.preferred_language or "en"
    return workflow.match_suppliers(user, project_id, locale=locale)


@router.get("/projects/{project_id}/matches")
def get_matches(
    project_id: str,
    user: CurrentUser = Depends(require_active_buyer),
    x_muju_locale: str | None = Header(default=None),
):
    """Get supplier matches. Redacts supplier identity unless disclosure is unlocked.

    Uses the authoritative can_disclose_rfq_to_buyer() gating function.
    """
    from app.services.disclosure_gating import can_disclose_rfq_to_buyer

    locale = x_muju_locale or user.preferred_language or "en"
    matches_data = workflow.list_matches(user, project_id, locale=locale)

    # Apply authoritative disclosure gate
    if user.company_id and not user.is_staff:
        gate = can_disclose_rfq_to_buyer(
            rfq_project_id=project_id,
            buyer_company_id=user.company_id,
        )
        if not gate.can_disclose:
            from app.services.workflow import redact_match_identity
            if isinstance(matches_data, dict) and "matches" in matches_data:
                matches_data["matches"] = [
                    redact_match_identity(match) if isinstance(match, dict) else match
                    for match in matches_data["matches"]
                ]
            elif isinstance(matches_data, list):
                matches_data = [
                    redact_match_identity(match) if isinstance(match, dict) else match
                    for match in matches_data
                ]

    return matches_data


@router.post("/projects/{project_id}/checkout")
def checkout(project_id: str, body: CheckoutIn, user: CurrentUser = Depends(require_active_buyer)):
    return workflow.checkout(user, project_id, body.plan_code, f"{body.success_path}/{project_id}")


@router.post("/projects/{project_id}/select-factories")
def select_factories(project_id: str, body: SelectIn, user: CurrentUser = Depends(require_staff)):
    return workflow.select_factories(user, project_id, body.supplier_ids)


@router.post("/projects/{project_id}/dispatch")
def dispatch(project_id: str, user: CurrentUser = Depends(require_staff)):
    return workflow.dispatch_rfq(user, project_id)


# ---------------------------------------------------------------------------
# Part 8: Operator-controlled Opportunity Dispatch
# ---------------------------------------------------------------------------

class DispatchOpportunityIn(BaseModel):
    supplier_ids: list[str] = Field(min_length=1, max_length=50, description="Supplier IDs to dispatch to")


@router.post("/projects/{project_id}/dispatch-opportunities")
def dispatch_opportunities(
    project_id: str,
    body: DispatchOpportunityIn,
    user: CurrentUser = Depends(require_staff),
):
    """Dispatch RFQ opportunities to selected qualified suppliers.

    Operator-controlled: MUJU staff selects which matched suppliers
    should receive the opportunity. This does NOT auto-dispatch to all matches.
    """
    from app.services.supplier_opportunities import dispatch_opportunity
    from app.services.intelligence_pipeline import run_supplier_matching

    # Get the project spec from its canonical relation for matching.
    project = (
        table("rfq_projects")
        .select("id, company_id, rfq_specifications(spec)")
        .eq("id", project_id)
        .limit(1)
        .execute()
    )
    if not project.data:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found.")
    specification_relation = project.data[0].get("rfq_specifications") or []
    if isinstance(specification_relation, list):
        specification_row = specification_relation[0] if specification_relation else {}
    else:
        specification_row = specification_relation
    specification = (
        specification_row.get("spec") or {}
        if isinstance(specification_row, dict)
        else {}
    )

    # Get existing match scores for context
    match_results = run_supplier_matching(
        rfq_project_id=project_id,
        spec=specification,
        user_company_id=project.data[0]["company_id"],
    )
    match_scores = {m["supplier_id"]: m for m in match_results.get("matches", [])}

    dispatched = []
    for supplier_id in body.supplier_ids:
        match_info = match_scores.get(supplier_id, {})
        result = dispatch_opportunity(
            rfq_project_id=project_id,
            supplier_id=supplier_id,
            match_score=match_info.get("total_score"),
            match_reasons=match_info.get("match_reasons", []),
            qualification_basis=match_info.get("evidence_tier", "operator_selected"),
            operator_id=user.id,
        )
        dispatched.append({
            "supplier_id": supplier_id,
            "opportunity_id": result["opportunity"]["id"],
            "already_dispatched": result["already_dispatched"],
        })

    return {
        "dispatched": dispatched,
        "total": len(dispatched),
        "new_dispatches": sum(1 for d in dispatched if not d["already_dispatched"]),
        "matching_version": match_results.get("matching_version"),
        "matching_engine": match_results.get("matching_engine"),
        "fallback_used": match_results.get("fallback_used", False),
    }


@router.get("/projects/{project_id}/opportunities")
def list_project_opportunities(
    project_id: str,
    user: CurrentUser = Depends(require_staff),
):
    """List all opportunities for an RFQ (operator view)."""
    opportunities = (
        table("rfq_opportunities")
        .select("*, suppliers(id, company_name, verification_level), supplier_quotations(id, version, amount, currency, status)")
        .eq("rfq_project_id", project_id)
        .order("dispatched_at", desc=True)
        .execute()
    )
    return {"data": opportunities.data}


@router.post("/opportunities/{opportunity_id}/reopen")
def reopen_opportunity_endpoint(
    opportunity_id: str,
    user: CurrentUser = Depends(require_staff),
):
    """Reopen a declined/expired opportunity (operator only)."""
    from app.services.supplier_opportunities import reopen_opportunity
    result = reopen_opportunity(opportunity_id=opportunity_id, operator_id=user.id)
    return {"data": result}


@router.post("/projects/{project_id}/quotes")
def ingest_quote(project_id: str, body: QuoteIn, user: CurrentUser = Depends(require_staff)):
    quote = workflow.ingest_quote(user, project_id, body.supplier_id, body.model_dump(), None, None)
    scenario_quotes = [item.model_dump() for item in body.scenario_quotes] if body.scenario_quotes else None
    if body.normalized:
        return {
            "quote": quote,
            "normalized": workflow.normalize_quote(user, project_id, quote["id"], body.normalized, scenario_quotes),
        }
    return {
        "quote": quote,
        "normalized": workflow.normalize_quote(user, project_id, quote["id"], None, scenario_quotes),
    }


MAX_QUOTE_FILE_SIZE = 25 * 1024 * 1024  # 25 MB
ALLOWED_QUOTE_EXTENSIONS = {".pdf", ".xlsx", ".xls", ".csv", ".docx", ".png", ".jpg", ".jpeg"}


@router.post("/projects/{project_id}/quotes/upload")
async def ingest_quote_file(
    project_id: str,
    supplier_id: str = Form(...),
    source_type: str = Form("pdf"),
    file: UploadFile = File(...),
    user: CurrentUser = Depends(require_staff),
):
    if not file.filename:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Filename is required.")

    from pathlib import Path

    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_QUOTE_EXTENSIONS:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Unsupported quotation file format '{ext}'. Allowed extensions: {', '.join(sorted(ALLOWED_QUOTE_EXTENSIONS))}",
        )

    data = await file.read()
    if len(data) > MAX_QUOTE_FILE_SIZE:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            f"Quotation file exceeds maximum limit of {MAX_QUOTE_FILE_SIZE // (1024 * 1024)}MB.",
        )

    quote = workflow.ingest_quote(
        user,
        project_id,
        supplier_id,
        {"source_type": source_type, "mime_type": file.content_type},
        file.filename,
        data,
    )
    return {"quote": quote, "normalized": workflow.normalize_quote(user, project_id, quote["id"], None)}


@router.post("/projects/{project_id}/recommend")
def recommend(
    project_id: str,
    user: CurrentUser = Depends(require_staff),
    x_muju_locale: str | None = Header(default=None),
):
    locale = x_muju_locale or user.preferred_language or "en"
    return workflow.generate_recommendation(user, project_id, locale=locale)


@router.get("/projects/{project_id}/report.pdf")
def report(
    project_id: str,
    user: CurrentUser = Depends(require_active_buyer),
    x_muju_locale: str | None = Header(default=None),
):
    locale = x_muju_locale or user.preferred_language or "en"
    pdf = workflow.report_pdf(user, project_id, locale=locale)
    return Response(content=pdf, media_type="application/pdf")


@router.post("/projects/{project_id}/communications")
def draft_communication(
    project_id: str,
    body: CommunicationDraftIn,
    user: CurrentUser = Depends(require_staff),
):
    workflow.get_project(project_id, user)
    return translation_service.draft(
        user=user,
        rfq_project_id=project_id,
        original_text=body.original_text,
        source_language=body.source_language,
        target_language=body.target_language,
        direction=body.direction,
        context=body.context,
        supplier_id=body.supplier_id,
    )


@router.post("/projects/{project_id}/communications/{communication_id}/review")
def review_communication(
    project_id: str,
    communication_id: str,
    body: CommunicationReviewIn,
    user: CurrentUser = Depends(require_staff),
):
    workflow.get_project(project_id, user)
    return translation_service.advance_review(user, communication_id, body.status)


@router.post("/projects/{project_id}/communications/{communication_id}/send")
def send_communication(
    project_id: str,
    communication_id: str,
    user: CurrentUser = Depends(require_staff),
):
    workflow.get_project(project_id, user)
    return translation_service.mark_sent(user, communication_id)


@router.get("/admin/queue")
def queue(user: CurrentUser = Depends(require_staff)):
    return workflow.admin_queue(user)


@router.get("/admin/dashboard")
def admin_dashboard(user: CurrentUser = Depends(require_staff)):
    from app.services import admin_ops

    return admin_ops.dashboard(user)


@router.get("/admin/rfqs")
def admin_list_rfqs(
    q: str | None = None,
    status: str | None = None,
    company_id: str | None = None,
    owner_id: str | None = None,
    payment_status: str | None = None,
    priority: str | None = None,
    sla: str | None = None,
    created_from: str | None = None,
    created_to: str | None = None,
    limit: int = 100,
    offset: int = 0,
    user: CurrentUser = Depends(require_staff),
):
    from app.services import admin_ops

    return admin_ops.list_rfqs(
        user,
        q=q,
        status_filter=status,
        company_id=company_id,
        owner_id=owner_id,
        payment_status=payment_status,
        priority=priority,
        sla=sla,
        created_from=created_from,
        created_to=created_to,
        limit=limit,
        offset=offset,
    )


class AdminRfqCreateIn(BaseModel):
    company_id: str
    title: str
    process_code: str = "injection_mold"
    customer_user_id: str | None = None
    priority: str = "normal"
    admin_notes: str | None = None


@router.post("/admin/rfqs")
def admin_create_rfq(body: AdminRfqCreateIn, user: CurrentUser = Depends(require_staff)):
    from app.services import admin_ops

    return admin_ops.create_rfq_for_customer(
        user,
        company_id=body.company_id,
        title=body.title,
        process_code=body.process_code,
        customer_user_id=body.customer_user_id,
        priority=body.priority,
        admin_notes=body.admin_notes,
    )


@router.get("/admin/rfqs/{project_id}")
def admin_rfq_detail(project_id: str, user: CurrentUser = Depends(require_staff)):
    from app.services import admin_ops

    return admin_ops.rfq_detail(user, project_id)


class AdminRfqPatchIn(BaseModel):
    title: str | None = None
    process_code: str | None = None
    priority: str | None = None
    admin_notes: str | None = None
    needs_human_review: bool | None = None
    owner_id: str | None = None
    blocked_reason: str | None = None
    qa_required: bool | None = None
    target_date: str | None = None
    customer_update_status: str | None = None
    service_type: str | None = None


@router.patch("/admin/rfqs/{project_id}")
def admin_patch_rfq(project_id: str, body: AdminRfqPatchIn, user: CurrentUser = Depends(require_staff)):
    from app.services import admin_ops

    return admin_ops.patch_rfq(user, project_id, body.model_dump(exclude_unset=True))


class StatusTransitionIn(BaseModel):
    status: str
    note: str | None = None


@router.post("/admin/rfqs/{project_id}/status")
def admin_transition_status(project_id: str, body: StatusTransitionIn, user: CurrentUser = Depends(require_staff)):
    from app.services import admin_ops

    return admin_ops.transition_status(user, project_id, body.status, body.note)


class AssignSupplierIn(BaseModel):
    supplier_id: str
    notes: str | None = None
    status: str = "invited"


@router.post("/admin/rfqs/{project_id}/suppliers")
def admin_assign_supplier(project_id: str, body: AssignSupplierIn, user: CurrentUser = Depends(require_staff)):
    from app.services import admin_ops

    return admin_ops.assign_supplier_to_rfq(
        user, project_id, body.supplier_id, notes=body.notes, status_value=body.status
    )


@router.delete("/admin/rfqs/{project_id}/suppliers/{supplier_id}")
def admin_remove_supplier(project_id: str, supplier_id: str, user: CurrentUser = Depends(require_staff)):
    from app.services import admin_ops

    return admin_ops.remove_supplier_from_rfq(user, project_id, supplier_id)


class SupplierRequestPatchIn(BaseModel):
    status: str | None = None
    reason: str | None = None
    internal_notes: str | None = None
    supplier_assumptions: str | None = None
    supplier_risks: str | None = None
    package_notes: str | None = None
    outreach_at: str | None = None
    response_at: str | None = None
    quote_at: str | None = None


@router.patch("/admin/rfqs/{project_id}/supplier-requests/{request_id}")
def admin_patch_supplier_request(
    project_id: str,
    request_id: str,
    body: SupplierRequestPatchIn,
    user: CurrentUser = Depends(require_staff),
):
    from app.services import admin_ops

    return admin_ops.update_supplier_request(user, project_id, request_id, body.model_dump(exclude_unset=True))


@router.get("/admin/rfqs/{project_id}/comparison")
def admin_comparison(project_id: str, user: CurrentUser = Depends(require_staff)):
    from app.services import admin_ops

    return admin_ops.comparison_workspace(user, project_id)


class NormalizedQuotePatchIn(BaseModel):
    currency: str | None = None
    mold_price: float | None = None
    part_price: float | None = None
    material: str | None = None
    steel: str | None = None
    cavities: int | None = None
    hot_runner: str | None = None
    included_operations: list | None = None
    excluded_operations: list | None = None
    lead_time_days: int | None = None
    payment_terms: str | None = None
    warranty: str | None = None
    tooling_life: str | None = None
    assumptions: list | None = None
    anomalies: list | None = None
    verified: bool | None = None


@router.patch("/admin/rfqs/{project_id}/normalized-quotes/{quote_id}")
def admin_patch_normalized_quote(
    project_id: str,
    quote_id: str,
    body: NormalizedQuotePatchIn,
    user: CurrentUser = Depends(require_staff),
):
    from app.services import admin_ops

    return admin_ops.patch_normalized_quote(user, project_id, quote_id, body.model_dump(exclude_unset=True))


class RecommendationDraftIn(BaseModel):
    recommended_supplier_id: str | None = None
    alternative_supplier_id: str | None = None
    lowest_price_supplier_id: str | None = None
    payload: dict = Field(default_factory=dict)
    scoring_factors: dict | None = None
    comparison: dict | None = None


@router.put("/admin/rfqs/{project_id}/recommendation")
def admin_save_recommendation(project_id: str, body: RecommendationDraftIn, user: CurrentUser = Depends(require_staff)):
    from app.services import admin_ops

    return admin_ops.save_recommendation_draft(user, project_id, body.model_dump())


@router.post("/admin/rfqs/{project_id}/recommendation/approve")
def admin_approve_recommendation(project_id: str, user: CurrentUser = Depends(require_staff)):
    from app.services import admin_ops

    return admin_ops.approve_recommendation(user, project_id)


class InternalNoteIn(BaseModel):
    text: str


@router.post("/admin/rfqs/{project_id}/notes")
def admin_add_note(project_id: str, body: InternalNoteIn, user: CurrentUser = Depends(require_staff)):
    from app.services import admin_ops

    return admin_ops.add_internal_note(user, project_id, body.text)


@router.get("/admin/suppliers")
def suppliers(
    q: str | None = None,
    process: str | None = None,
    location: str | None = None,
    verification: str | None = None,
    provenance: str | None = None,
    preferred: bool | None = None,
    active: bool | None = True,
    user: CurrentUser = Depends(require_staff),
):
    from app.services import admin_ops

    return admin_ops.list_suppliers_admin(
        user,
        q=q,
        process=process,
        location=location,
        verification=verification,
        provenance=provenance,
        preferred=preferred,
        active=active,
    )


class SupplierIn(BaseModel):
    company_name: str | None = None
    legal_name: str | None = None
    location_city: str | None = None
    location_province: str | None = None
    location_country: str | None = None
    website: str | None = None
    manufacturing_processes: list[str] | None = None
    materials: list[str] | None = None
    certifications: list[str] | None = None
    tooling_specialties: list[str] | None = None
    estimated_price_positioning: str | None = None
    lead_time_capability: str | None = None
    machine_capacity: str | None = None
    capacity_notes: str | None = None
    contact_name: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    internal_notes: str | None = None
    source: str | None = None
    evidence: str | None = None
    data_provenance: str | None = None
    verification_status: str | None = None
    preferred: bool | None = None
    is_active: bool | None = None
    last_verified_date: str | None = None
    mold_capabilities: dict | None = None
    force_verification_downgrade: bool | None = None
    capabilities: list[dict] | None = None


@router.post("/admin/suppliers")
def admin_create_supplier(body: SupplierIn, user: CurrentUser = Depends(require_staff)):
    from app.services import admin_ops

    return admin_ops.create_supplier(user, body.model_dump(exclude_unset=True))


@router.get("/admin/suppliers/{supplier_id}")
def admin_supplier_detail(supplier_id: str, user: CurrentUser = Depends(require_staff)):
    from app.services import admin_ops

    return admin_ops.supplier_detail(user, supplier_id)


@router.patch("/admin/suppliers/{supplier_id}")
def admin_patch_supplier(supplier_id: str, body: SupplierIn, user: CurrentUser = Depends(require_staff)):
    from app.services import admin_ops

    return admin_ops.patch_supplier(user, supplier_id, body.model_dump(exclude_unset=True))


@router.get("/admin/payments")
def admin_payments(status: str | None = None, user: CurrentUser = Depends(require_staff)):
    from app.services import admin_ops

    return admin_ops.list_payments_admin(user, status_filter=status)


@router.get("/admin/staff")
def admin_staff(user: CurrentUser = Depends(require_staff)):
    from app.services import admin_ops

    return admin_ops.list_staff(user)


@router.get("/admin/activity")
def admin_activity(entity_id: str | None = None, limit: int = 100, user: CurrentUser = Depends(require_staff)):
    from app.services import admin_ops

    return admin_ops.list_activity(user, entity_id=entity_id, limit=limit)


@router.post("/projects/{project_id}/proceed")
def proceed(project_id: str, user: CurrentUser = Depends(require_active_buyer)):
    return workflow.proceed_with_supplier(user, project_id)


# ═══════════════════════════════════════════════════════════════════════════
# PHASE 2: Commercial Monetization Endpoints
# ═══════════════════════════════════════════════════════════════════════════

class SupplierMembershipCheckoutIn(BaseModel):
    """Supplier initiates $299/year membership checkout."""
    success_path: str = "/portal"


class DisclosureCheckoutIn(BaseModel):
    """Buyer initiates disclosure payment."""
    project_id: str
    success_path: str = "/app/projects"


class BuyerProCheckoutIn(BaseModel):
    """Buyer initiates Buyer Pro subscription checkout."""
    success_path: str = "/app/projects"


# ---------------------------------------------------------------------------
# Supplier Membership Endpoints
# ---------------------------------------------------------------------------


@router.post("/supplier/membership/checkout")
def supplier_membership_checkout(
    body: SupplierMembershipCheckoutIn,
    user: CurrentUser = Depends(require_supplier),
):
    """Initiate $299/year recurring supplier membership via Stripe Checkout (mode=subscription)."""
    import uuid as _uuid
    from app.core.auth import assert_company_access
    from app.services.payments.stripe_service import create_subscription_checkout_session
    from app.services.payments.membership import (
        attach_checkout_session,
        create_checkout_pending_membership,
        mark_payment_failed,
    )
    from app.services.payments.pricing import (
        SUPPLIER_MEMBERSHIP_AMOUNT_CENTS,
        SUPPLIER_MEMBERSHIP_CURRENCY,
        SUPPLIER_MEMBERSHIP_NAME,
        SUPPLIER_MEMBERSHIP_PLAN_CODE,
    )

    if not user.company_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Company profile required.")

    # Get supplier record for this user's company
    from app.api.supplier_portal_routes import _get_supplier_for_user
    import asyncio
    supplier = asyncio.get_event_loop().run_until_complete(_get_supplier_for_user(user))

    from app.core.config import get_settings
    settings = get_settings()

    # Supplier Membership Stripe Price ID must be configured
    price_id = (settings.stripe_supplier_membership_price_id or "").strip()
    if not price_id and not settings.allow_simulated_payments:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Supplier Membership subscription is not configured.",
        )

    success_url = f"{settings.app_url}{body.success_path}?session=ok"
    cancel_url = f"{settings.app_url}{body.success_path}?session=cancel"

    # P1-A FIX: Persist durable checkout_operation_id BEFORE Stripe call.
    from app.services.payments.checkout_operations import (
        get_or_create_checkout_operation,
        update_checkout_operation_stripe_session,
        PRODUCT_MEMBERSHIP,
    )

    proposed_operation_id = str(_uuid.uuid4())
    op = get_or_create_checkout_operation(
        checkout_operation_id=proposed_operation_id,
        product_type=PRODUCT_MEMBERSHIP,
        company_id=user.company_id,
        user_id=user.id,
        supplier_id=supplier["id"],
    )
    checkout_operation_id = str(op["checkout_operation_id"])
    idempotency_key = f"muju_checkout:{checkout_operation_id}"

    # Persist the entitlement before the external Stripe side effect.
    membership = create_checkout_pending_membership(
        supplier_id=supplier["id"],
        company_id=user.company_id,
        stripe_checkout_session_id=None,
        idempotency_key=idempotency_key,
        checkout_operation_id=checkout_operation_id,
    )
    try:
        session = create_subscription_checkout_session(
            price_id=price_id,
            success_url=success_url,
            cancel_url=cancel_url,
            metadata={
                "payment_type": "supplier_membership",
                "supplier_id": supplier["id"],
                "company_id": user.company_id,
                "muju_checkout_operation_id": checkout_operation_id,
            },
            idempotency_key=idempotency_key,
        )
        if not update_checkout_operation_stripe_session(
            checkout_operation_id=checkout_operation_id,
            stripe_checkout_session_id=session["id"],
        ):
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Could not persist Stripe session correlation.")
        membership = attach_checkout_session(membership["id"], session["id"])
    except Exception:
        from app.services.payments.checkout_operations import fail_checkout_operation
        try:
            mark_payment_failed(membership["id"])
        except Exception:
            logger.exception("membership_pending_failure_mark_failed membership=%s", membership["id"])
        try:
            fail_checkout_operation(checkout_operation_id=checkout_operation_id)
        except Exception:
            logger.exception("membership_checkout_operation_failure_mark_failed operation=%s", checkout_operation_id)
        raise

    if session["mode"] == "dev":
        from app.services.payments.membership import activate_membership
        membership = activate_membership(membership_id=membership["id"])

    return {
        "checkout": session,
        "membership": membership,
        "amount_cents": SUPPLIER_MEMBERSHIP_AMOUNT_CENTS,
        "currency": SUPPLIER_MEMBERSHIP_CURRENCY,
        "checkout_operation_id": checkout_operation_id,
    }


@router.get("/supplier/membership")
def supplier_membership_status(user: CurrentUser = Depends(require_supplier)):
    """Get current membership status for the authenticated supplier."""
    from app.services.payments.membership import (
        get_active_membership,
        get_latest_membership,
        is_membership_active,
        get_opportunity_count,
    )
    from app.services.payments.pricing import (
        SUPPLIER_MEMBERSHIP_AMOUNT_CENTS,
        GUARANTEE_OPPORTUNITY_TARGET,
    )

    if not user.company_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Company profile required.")

    from app.api.supplier_portal_routes import _get_supplier_for_user
    import asyncio
    supplier = asyncio.get_event_loop().run_until_complete(_get_supplier_for_user(user))

    active = get_active_membership(supplier["id"])
    latest = get_latest_membership(supplier["id"]) if not active else active
    opportunity_count = get_opportunity_count(supplier["id"])

    return {
        "has_active_membership": is_membership_active(supplier["id"]),
        "membership": latest,
        "opportunity_count": opportunity_count,
        "guarantee_target": GUARANTEE_OPPORTUNITY_TARGET,
        "membership_price_cents": SUPPLIER_MEMBERSHIP_AMOUNT_CENTS,
        "membership_currency": "USD",
    }


@router.post("/supplier/membership/cancel")
def supplier_membership_cancel(user: CurrentUser = Depends(require_supplier)):
    """Cancel the current membership."""
    from app.services.payments.membership import get_active_membership, cancel_membership

    if not user.company_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Company profile required.")

    from app.api.supplier_portal_routes import _get_supplier_for_user
    import asyncio
    supplier = asyncio.get_event_loop().run_until_complete(_get_supplier_for_user(user))

    membership = get_active_membership(supplier["id"])
    if not membership:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No active membership to cancel.")

    result = cancel_membership(membership["id"], reason="user_cancelled")
    return {"membership": result}


# ---------------------------------------------------------------------------
# Buyer Disclosure Endpoints
# ---------------------------------------------------------------------------


@router.get("/projects/{project_id}/disclosure")
def disclosure_status(
    project_id: str,
    user: CurrentUser = Depends(require_active_buyer),
):
    """Get disclosure status for a project (reference cost + fee preview)."""
    from app.services.payments.disclosure import get_disclosure_status, _verify_project_ownership
    from app.services.payments.pricing import (
        BUYER_DISCLOSURE_BPS,
        BUYER_DISCLOSURE_MIN_CENTS,
        BUYER_DISCLOSURE_MAX_CENTS,
    )

    if not user.company_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Company profile required.")
    _verify_project_ownership(user, project_id)

    status_data = get_disclosure_status(
        rfq_project_id=project_id,
        company_id=user.company_id,
    )

    return {
        **status_data,
        "disclosure_bps": BUYER_DISCLOSURE_BPS,
        "min_cents": BUYER_DISCLOSURE_MIN_CENTS,
        "max_cents": BUYER_DISCLOSURE_MAX_CENTS,
    }


@router.post("/projects/{project_id}/disclosure/checkout")
def disclosure_checkout(
    project_id: str,
    body: DisclosureCheckoutIn,
    user: CurrentUser = Depends(require_active_buyer),
):
    """Initiate disclosure payment via Stripe Checkout."""
    import uuid as _uuid
    from app.services.payments.disclosure import (
        attach_checkout_session,
        compute_disclosure_fee_for_project,
        create_disclosure_checkout,
        is_disclosure_unlocked,
        mark_disclosure_failed,
    )
    from app.services.payments.stripe_service import create_checkout_session
    from app.services.payments.pricing import BUYER_DISCLOSURE_PLAN_CODE

    if not user.company_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Company profile required.")
    if body.project_id != project_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Project ID does not match route.")

    # Check if already unlocked (idempotent)
    if is_disclosure_unlocked(rfq_project_id=project_id, company_id=user.company_id):
        return {"already_unlocked": True}

    # Calculate fee server-side
    fee_result = compute_disclosure_fee_for_project(
        rfq_project_id=project_id,
        company_id=user.company_id,
    )

    from app.core.config import get_settings
    settings = get_settings()
    success_url = f"{settings.app_url}{body.success_path}/{project_id}?session=ok"
    cancel_url = f"{settings.app_url}{body.success_path}/{project_id}?session=cancel"

    # P1-A FIX: Persist durable checkout_operation_id BEFORE Stripe call.
    # Step 1: Generate operation ID.
    # Step 2: Persist in checkout_operations table (BEFORE Stripe).
    # Step 3: If a pending operation already exists for this project+company,
    #         reuse its operation ID (retry case).
    from app.services.payments.checkout_operations import (
        get_or_create_checkout_operation,
        update_checkout_operation_stripe_session,
        PRODUCT_DISCLOSURE,
    )

    proposed_operation_id = str(_uuid.uuid4())
    op = get_or_create_checkout_operation(
        checkout_operation_id=proposed_operation_id,
        product_type=PRODUCT_DISCLOSURE,
        company_id=user.company_id,
        user_id=user.id,
        rfq_project_id=project_id,
    )
    checkout_operation_id = str(op["checkout_operation_id"])
    idempotency_key = f"muju_checkout:{checkout_operation_id}"

    payment = create_disclosure_checkout(
        user=user,
        rfq_project_id=project_id,
        fee_result=fee_result,
        stripe_checkout_session_id=None,
        checkout_operation_id=checkout_operation_id,
    )
    try:
        session = create_checkout_session(
            plan={
                "code": BUYER_DISCLOSURE_PLAN_CODE,
                "name": "Supplier Disclosure",
                "amount_cents": fee_result.fee_cents,
                "currency": fee_result.currency,
            },
            success_url=success_url,
            cancel_url=cancel_url,
            metadata={
                "payment_type": "buyer_disclosure",
                "project_id": project_id,
                "company_id": user.company_id,
                "user_id": user.id,
                "muju_checkout_operation_id": checkout_operation_id,
            },
            idempotency_key=idempotency_key,
        )
        if not update_checkout_operation_stripe_session(
            checkout_operation_id=checkout_operation_id,
            stripe_checkout_session_id=session["id"],
        ):
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Could not persist Stripe session correlation.")
        payment = attach_checkout_session(payment["id"], session["id"])
    except Exception:
        from app.services.payments.checkout_operations import fail_checkout_operation
        try:
            mark_disclosure_failed(project_id, user.company_id)
        except Exception:
            logger.exception("disclosure_pending_failure_mark_failed project=%s", project_id)
        try:
            fail_checkout_operation(checkout_operation_id=checkout_operation_id)
        except Exception:
            logger.exception("disclosure_checkout_operation_failure_mark_failed operation=%s", checkout_operation_id)
        raise

    # Dev mode: auto-complete
    if session["mode"] == "dev":
        from app.services.payments.disclosure import complete_disclosure_payment
        payment = complete_disclosure_payment(
            rfq_project_id=project_id,
            company_id=user.company_id,
        )

    return {
        "checkout": session,
        "payment": payment,
        "fee_cents": fee_result.fee_cents,
        "raw_fee_cents": fee_result.raw_fee_cents,
        "reference_cost_cents": fee_result.reference_cost_cents,
        "currency": fee_result.currency,
        "min_applied": fee_result.min_applied,
        "max_applied": fee_result.max_applied,
        "checkout_operation_id": checkout_operation_id,
    }


@router.post("/projects/{project_id}/buyer-pro/unlock")
def buyer_pro_unlock(
    project_id: str,
    user: CurrentUser = Depends(require_active_buyer),
):
    """Explicitly consume one Buyer Pro unlock and reveal this project's matches."""
    from app.services.payments.buyer_subscription import (
        consume_buyer_pro_disclosure,
        get_active_subscription,
    )
    from app.services.payments.disclosure import _verify_project_ownership

    if not user.company_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Company profile required.")
    _verify_project_ownership(user, project_id)
    subscription = get_active_subscription(user.company_id)
    if not subscription:
        raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, "Active Buyer Pro subscription required.")
    result = consume_buyer_pro_disclosure(
        subscription_id=subscription["id"],
        company_id=user.company_id,
        user_id=user.id,
        rfq_project_id=project_id,
    )
    if not result.get("consumed"):
        reason = result.get("reason", "unlock_failed")
        code = status.HTTP_402_PAYMENT_REQUIRED if reason == "no_remaining_allowance" else status.HTTP_503_SERVICE_UNAVAILABLE
        raise HTTPException(code, f"Buyer Pro unlock failed: {reason}")
    return {"unlocked": True, "via_buyer_pro": True, **result}


@router.get("/projects/{project_id}/disclosure/suppliers")
def disclosure_suppliers(
    project_id: str,
    user: CurrentUser = Depends(require_active_buyer),
):
    """Get supplier details for a project (only after disclosure payment).

    Returns protected supplier information ONLY if the buyer has paid.
    Uses the authoritative can_disclose_rfq_to_buyer() gating function.
    """
    from app.services.disclosure_gating import can_disclose_rfq_to_buyer

    if not user.company_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Company profile required.")

    # Verify project ownership
    project = table("rfq_projects").select("id, company_id, status").eq("id", project_id).limit(1).execute()
    if not project.data:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found.")
    if not user.is_staff and project.data[0]["company_id"] != user.company_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Access denied.")

    # Authoritative disclosure gate
    gate = can_disclose_rfq_to_buyer(
        rfq_project_id=project_id,
        buyer_company_id=user.company_id or "",
    )

    if not gate.can_disclose and not user.is_staff:
        # Return limited data without protected information
        matches = (
            table("supplier_matches")
            .select("id, match_score, qualification_score")
            .eq("rfq_project_id", project_id)
            .execute()
            .data
        )
        return {
            "unlocked": False,
            "match_count": len(matches),
            "suppliers": [],
            "message": "Pay disclosure fee to unlock supplier details.",
        }

    # Return full supplier details (disclosure is authorized)
    matches = (
        table("supplier_matches")
        .select("id, supplier_id, match_score, qualification_score, identity_revealed, suppliers(id, company_name, verification_level, capability_score)")
        .eq("rfq_project_id", project_id)
        .execute()
        .data
    )

    # Also get any supplier quotations if disclosure is unlocked
    supplier_quotations = []
    if gate.can_disclose:
        opp_quotes = (
            table("supplier_quotations")
            .select("id, rfq_opportunity_id, supplier_id, version, amount, currency, lead_time_days, validity_days, notes, commercial_terms, quotation_date, status")
            .eq("rfq_project_id", project_id)
            .eq("status", "submitted")
            .order("version", desc=True)
            .execute()
            .data
        )
        supplier_quotations = opp_quotes

    suppliers = []
    for match in matches:
        supplier_data = match.get("suppliers") or {}
        supplier_entry = {
            "match_id": match["id"],
            "supplier_id": supplier_data.get("id") if gate.can_disclose else None,
            "company_name": supplier_data.get("company_name") if gate.can_disclose else None,
            "verification_level": supplier_data.get("verification_level") if gate.can_disclose else None,
            "capability_score": supplier_data.get("capability_score") if gate.can_disclose else None,
            "match_score": match.get("match_score"),
            "qualification_score": match.get("qualification_score"),
        }
        # Attach quotations for this supplier if disclosed
        if gate.can_disclose and supplier_data.get("id"):
            supplier_entry["quotations"] = [
                q for q in supplier_quotations if q["supplier_id"] == supplier_data["id"]
            ]
        suppliers.append(supplier_entry)

    return {
        "unlocked": True,
        "match_count": len(suppliers),
        "suppliers": suppliers,
    }


# ---------------------------------------------------------------------------
# Buyer Pro Subscription Endpoints
# ---------------------------------------------------------------------------


@router.post("/buyer/pro/checkout")
def buyer_pro_checkout(
    body: BuyerProCheckoutIn,
    user: CurrentUser = Depends(require_active_buyer),
):
    """Initiate $199/year Buyer Pro subscription via Stripe Checkout (mode=subscription)."""
    import uuid as _uuid
    from app.services.payments.stripe_service import create_subscription_checkout_session
    from app.services.payments.buyer_subscription import (
        attach_checkout_session,
        create_checkout_pending_subscription,
        is_buyer_pro_active,
        mark_payment_failed,
    )
    from app.services.payments.pricing import (
        BUYER_PRO_AMOUNT_CENTS,
        BUYER_PRO_CURRENCY,
        BUYER_PRO_NAME,
        BUYER_PRO_PLAN_CODE,
    )

    if not user.company_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Company profile required.")

    # Check if already active (idempotent)
    if is_buyer_pro_active(user.company_id):
        return {"already_active": True}

    from app.core.config import get_settings
    settings = get_settings()

    # Stripe Buyer Pro Price ID must be configured
    price_id = (settings.stripe_buyer_pro_price_id or "").strip()
    if not price_id and not settings.allow_simulated_payments:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Buyer Pro subscription is not configured.",
        )

    success_url = f"{settings.app_url}{body.success_path}?session=ok"
    cancel_url = f"{settings.app_url}{body.success_path}?session=cancel"

    # P1-A FIX: Persist durable checkout_operation_id BEFORE Stripe call.
    from app.services.payments.checkout_operations import (
        get_or_create_checkout_operation,
        update_checkout_operation_stripe_session,
        PRODUCT_BUYER_PRO,
    )

    proposed_operation_id = str(_uuid.uuid4())
    op = get_or_create_checkout_operation(
        checkout_operation_id=proposed_operation_id,
        product_type=PRODUCT_BUYER_PRO,
        company_id=user.company_id,
        user_id=user.id,
    )
    checkout_operation_id = str(op["checkout_operation_id"])
    idempotency_key = f"muju_checkout:{checkout_operation_id}"

    subscription = create_checkout_pending_subscription(
        company_id=user.company_id,
        user_id=user.id,
        stripe_checkout_session_id=None,
        idempotency_key=idempotency_key,
        checkout_operation_id=checkout_operation_id,
    )
    try:
        session = create_subscription_checkout_session(
            price_id=price_id,
            success_url=success_url,
            cancel_url=cancel_url,
            metadata={
                "payment_type": "buyer_pro",
                "plan_code": BUYER_PRO_PLAN_CODE,
                "company_id": user.company_id,
                "user_id": user.id,
                "muju_checkout_operation_id": checkout_operation_id,
            },
            idempotency_key=idempotency_key,
        )
        if not update_checkout_operation_stripe_session(
            checkout_operation_id=checkout_operation_id,
            stripe_checkout_session_id=session["id"],
        ):
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Could not persist Stripe session correlation.")
        subscription = attach_checkout_session(subscription["id"], session["id"])
    except Exception:
        from app.services.payments.checkout_operations import fail_checkout_operation
        try:
            mark_payment_failed(subscription["id"])
        except Exception:
            logger.exception("buyer_pro_pending_failure_mark_failed subscription=%s", subscription["id"])
        try:
            fail_checkout_operation(checkout_operation_id=checkout_operation_id)
        except Exception:
            logger.exception("buyer_pro_checkout_operation_failure_mark_failed operation=%s", checkout_operation_id)
        raise

    if session["mode"] == "dev":
        from app.services.payments.buyer_subscription import activate_subscription
        subscription = activate_subscription(subscription_id=subscription["id"])

    return {
        "checkout": session,
        "subscription": subscription,
        "amount_cents": BUYER_PRO_AMOUNT_CENTS,
        "currency": BUYER_PRO_CURRENCY,
        "plan_code": BUYER_PRO_PLAN_CODE,
        "name": BUYER_PRO_NAME,
        "checkout_operation_id": checkout_operation_id,
    }


@router.get("/buyer/pro")
def buyer_pro_status(user: CurrentUser = Depends(require_active_buyer)):
    """Get current Buyer Pro subscription status for the authenticated buyer."""
    from app.services.payments.buyer_subscription import get_buyer_pro_status

    if not user.company_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Company profile required.")

    return get_buyer_pro_status(user.company_id)


@router.post("/buyer/pro/cancel")
def buyer_pro_cancel(user: CurrentUser = Depends(require_active_buyer)):
    """Cancel the current Buyer Pro subscription.

    Access is retained through the current billing period end.
    The subscription will expire at current_period_end.
    """
    from app.services.payments.buyer_subscription import (
        get_active_subscription,
        cancel_subscription,
    )

    if not user.company_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Company profile required.")

    subscription = get_active_subscription(user.company_id)
    if not subscription:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No active Buyer Pro subscription to cancel.")

    # Cancel at period end — retain access through current_period_end
    result = cancel_subscription(subscription["id"], reason="user_cancelled", cancel_at_period_end=True)
    return {"subscription": result}


# ---------------------------------------------------------------------------
# Commercial Pricing Endpoint (updated for Year-1 model)
# ---------------------------------------------------------------------------


@router.get("/pricing")
def pricing():
    """Return the authoritative Year-1 pricing model."""
    from app.services.payments.pricing import (
        SUPPLIER_MEMBERSHIP_AMOUNT_CENTS,
        SUPPLIER_MEMBERSHIP_CURRENCY,
        SUPPLIER_MEMBERSHIP_NAME,
        GUARANTEE_OPPORTUNITY_TARGET,
        BUYER_DISCLOSURE_BPS,
        BUYER_DISCLOSURE_MIN_CENTS,
        BUYER_DISCLOSURE_MAX_CENTS,
        BUYER_PRO_AMOUNT_CENTS,
        BUYER_PRO_CURRENCY,
        BUYER_PRO_NAME,
        BUYER_PRO_DURATION_DAYS,
        BUYER_PRO_DISCLOSURE_ALLOWANCE,
    )
    return {
        "supplier_membership": {
            "name": SUPPLIER_MEMBERSHIP_NAME,
            "amount_cents": SUPPLIER_MEMBERSHIP_AMOUNT_CENTS,
            "currency": SUPPLIER_MEMBERSHIP_CURRENCY,
            "duration_days": 365,
            "guarantee_opportunities": GUARANTEE_OPPORTUNITY_TARGET,
            "includes": "Unlimited RFQ access, 10-opportunity guarantee",
        },
        "buyer_reference_cost": {
            "name": "MUJU Reference Cost",
            "amount_cents": 0,
            "currency": "USD",
            "description": "FREE manufacturing reference cost estimate",
        },
        "buyer_disclosure": {
            "name": "Supplier & Quote Access",
            "bps": BUYER_DISCLOSURE_BPS,
            "min_cents": BUYER_DISCLOSURE_MIN_CENTS,
            "max_cents": BUYER_DISCLOSURE_MAX_CENTS,
            "description": "0.07% of reference cost to unlock competitive sourcing results",
        },
        "buyer_pro": {
            "name": BUYER_PRO_NAME,
            "amount_cents": BUYER_PRO_AMOUNT_CENTS,
            "currency": BUYER_PRO_CURRENCY,
            "duration_days": BUYER_PRO_DURATION_DAYS,
            "disclosure_allowance": BUYER_PRO_DISCLOSURE_ALLOWANCE,
            "description": f"{BUYER_PRO_DISCLOSURE_ALLOWANCE} Supplier & Quote Access unlocks per year for repeat buyers",
        },
    }
