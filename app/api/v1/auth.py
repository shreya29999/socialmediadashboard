from datetime import datetime, timezone, timedelta
import secrets
from html import escape
from urllib.parse import quote
import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse

from app.api.dependencies import get_current_user
from app.core.config import (
    LINKEDIN_CLIENT_ID,
    LINKEDIN_CLIENT_SECRET,
    LINKEDIN_REDIRECT_URI,
    META_APP_ID,
    META_APP_SECRET,
    META_REDIRECT_URI,
    META_LOGIN_CONFIG_ID,
)
from app.core.helpers import normalize_email
from app.core.config import BASE_URL, FRONTEND_URL
from app.core.logging import logger
from app.core.utils import (
    create_access_token,
    generate_confirmation_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.services.activity_log import record_activity

from app.repositories.social_account_repository import (
    get_social_account,
    get_brand_social_accounts,
    save_social_account,
    save_brand_social_account,
)
from app.repositories.brand_repository import (
    get_brand_by_id,
    get_default_brand,
)
from app.repositories.user_repository import (
    create_user,
    get_user_by_email,
    get_user_by_id,
    update_last_login,
    get_admins,
    get_superadmin,
    save_password_reset_token,
    save_password_reset_approval_request,
    approve_password_reset_request,
    approve_temporary_password_request,
    reject_password_reset_request,
    reset_user_password,
    get_password_reset_target,
    save_onboarding_otp, save_onboarding_otp_if_resend_allowed,
    verify_onboarding_otp, complete_onboarding_by_token,
)
from app.services.email import (
    send_password_reset_email,
    send_password_reset_approval_email,
    send_temporary_password_approval_email,
    send_onboarding_otp_email,
    send_onboarding_credentials_email,
)
from app.services.onboarding import generate_temporary_password
from app.integrations.admin_utils import resolve_admin_for_signup

from app.schemas.auth import (
    ForgotPasswordRequest,
    LoginRequest,
    RegisterRequest,
    ResetPasswordRequest,
    VerifyOnboardingOTPRequest, ResendOnboardingOTPRequest, CompleteOnboardingRequest,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])
PASSWORD_RESET_EXPIRES_MINUTES = 30
PASSWORD_RESET_APPROVAL_EXPIRES_HOURS = 24
ONBOARDING_OTP_MINUTES = 2
ONBOARDING_TOKEN_MINUTES = 15
ONBOARDING_OTP_RESEND_SECONDS = 120


# ═══════════════════════════════════════════════════════════
# STATE PARSING HELPER (used by all callbacks)
# ═══════════════════════════════════════════════════════════

def _parse_oauth_state(state: str) -> tuple[int, int | None]:
    """
    Parse OAuth state parameter.

    Supports:
      - "user_id"             → (user_id, None)      [user-scoped]
      - "user_id:brand_id"    → (user_id, brand_id)  [brand-scoped]

    Raises HTTPException on invalid format.
    """
    try:
        if ":" in state:
            user_id_str, brand_id_str = state.split(":", 1)
            user_id = int(user_id_str)
            brand_id = int(brand_id_str)
            return user_id, brand_id
        else:
            user_id = int(state)
            return user_id, None
    except (ValueError, AttributeError, TypeError):
        raise HTTPException(
            status_code=400,
            detail="Invalid OAuth state parameter",
        )




@router.post("/register")
def register(req: RegisterRequest):
    if req.role == "superadmin":
        return bootstrap_superadmin(req)

    email = normalize_email(req.email)

    existing = get_user_by_email(email)
    if existing:
        raise HTTPException(
            status_code=400,
            detail="Email already registered"
        )

    hashed = hash_password(req.password)

    admins = get_admins() or []

    resolved_admin = resolve_admin_for_signup(
        email=email,
        invite_code=req.invite_code,
        admin_email=req.admin_email,
        admins=admins,
        domain_mapping={
            "shilsha.com": "admin@shilsha.com"
        },
    )

    admin_id = resolved_admin["id"] if resolved_admin else None

    user = create_user(
        email,
        hashed,
        admin_id=admin_id,
        org_name=resolved_admin.get("org_name") if resolved_admin else None,
        role=req.role,
        timezone=req.timezone or "UTC",
    )

    token = create_access_token(
        user["id"],
        user["email"],
        user.get("auth_version", 0),
    )

    return {
        "message": "Registered successfully",
        "access_token": token,
        "user_id": user["id"],
        "email": user["email"],
        "role": user["role"],
        "admin_id": admin_id,
        "assigned_admin": bool(admin_id),
    }


@router.post("/bootstrap")
def bootstrap_superadmin(req: RegisterRequest):
    """Create the platform's first SuperAdmin account."""
    if get_superadmin():
        raise HTTPException(
            status_code=400,
            detail="SuperAdmin already exists",
        )

    email = normalize_email(req.email)
    if get_user_by_email(email):
        raise HTTPException(status_code=400, detail="Email already registered")

    user = create_user(
        email,
        hash_password(req.password),
        role="superadmin",
        timezone=req.timezone or "UTC",
    )
    token = create_access_token(
        user["id"],
        user["email"],
        user.get("auth_version", 0),
    )
    return {
        "message": "SuperAdmin created successfully",
        "access_token": token,
        "user_id": user["id"],
        "email": user["email"],
        "role": "superadmin",
    }




@router.post("/login")
def login(req: LoginRequest):
    email = normalize_email(req.email)
    user = get_user_by_email(email)

    # 1. Verify credentials first.
    if not user or not verify_password(req.password, user["password_hash"]):
        record_activity("auth.login_failed", "authentication", actor_email=email,
                        details={"reason": "invalid_credentials"})
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password",
        )

    # 2. ⭐ THEN check the role — outside the credentials block, at the same level.
    if user["role"] != req.role:
        record_activity("auth.login_failed", "authentication", actor_email=email,
                        actor_role=user.get("role"), details={"reason": "role_mismatch"})
        raise HTTPException(
            status_code=403,
            detail=f"This account is not registered as {req.role}",
        )

    if not user.get("is_active", True) or user.get("deleted_at") is not None:
        record_activity("auth.login_failed", "authentication", actor_email=email,
                        actor_role=user.get("role"), details={"reason": "inactive_account"})
        raise HTTPException(status_code=403, detail="This account is inactive or unavailable")

    if user.get("must_change_password"):
        temporary_password_expires_at = user.get("temporary_password_expires_at")
        if temporary_password_expires_at and temporary_password_expires_at <= datetime.now(timezone.utc):
            raise HTTPException(status_code=401, detail="Temporary password has expired. Contact your administrator.")
        otp = f"{secrets.randbelow(1_000_000):06d}"
        if not save_onboarding_otp(user["id"], hash_token(otp), datetime.now(timezone.utc) + timedelta(minutes=ONBOARDING_OTP_MINUTES)):
            raise HTTPException(status_code=500, detail="Unable to start account verification")
        if not send_onboarding_otp_email(user["email"], otp):
            raise HTTPException(status_code=502, detail="Verification email delivery failed")
        return {"message": "Email verification required", "otp_required": True,
                "email": user["email"], "role": user["role"]}

    update_last_login(user["id"])
    record_activity("auth.login_succeeded", "authentication",
                    actor={"user_id": user["id"], "email": user["email"], "role": user["role"]})

    token = create_access_token(
        user["id"], user["email"], user.get("auth_version", 0)
    )

    default_brand = get_default_brand(user["id"])

    return {
        "message": "Login successful",
        "access_token": token,
        "user_id": user["id"],
        "email": user["email"],
        "role": user["role"],
        "admin_id": user.get("admin_id"),
        "default_brand": default_brand,
    }


@router.post("/onboarding/resend-otp")
def resend_onboarding_email_otp(req: ResendOnboardingOTPRequest):
    generic_response = {"message": "If the account is eligible, a new verification code has been sent."}
    user = get_user_by_email(normalize_email(req.email))
    now = datetime.now(timezone.utc)
    if (
        not user
        or not user.get("must_change_password")
        or not user.get("is_active", True)
        or user.get("deleted_at") is not None
    ):
        return generic_response

    otp = f"{secrets.randbelow(1_000_000):06d}"
    resend_before = now + timedelta(minutes=ONBOARDING_OTP_MINUTES) - timedelta(seconds=ONBOARDING_OTP_RESEND_SECONDS)
    allowed = save_onboarding_otp_if_resend_allowed(
        user["id"], hash_token(otp),
        now + timedelta(minutes=ONBOARDING_OTP_MINUTES), resend_before,
    )
    if allowed:
        send_onboarding_otp_email(user["email"], otp)
    return generic_response


@router.post("/onboarding/verify-otp")
def verify_onboarding_email(req: VerifyOnboardingOTPRequest):
    user = get_user_by_email(normalize_email(req.email))
    setup_token = secrets.token_urlsafe(48)
    if not user or not user.get("must_change_password") or not verify_onboarding_otp(
        user["id"], hash_token(req.otp), hash_token(setup_token),
        datetime.now(timezone.utc) + timedelta(minutes=ONBOARDING_TOKEN_MINUTES),
    ):
        raise HTTPException(status_code=400, detail="Invalid or expired verification code")
    return {"message": "Email verified", "setup_token": setup_token,
            "expires_in_minutes": ONBOARDING_TOKEN_MINUTES}


@router.post("/onboarding/create-password")
def create_onboarding_password(req: CompleteOnboardingRequest):
    # User identity is derived from the one-use random token stored for that account.
    if not complete_onboarding_by_token(hash_token(req.setup_token), hash_password(req.new_password)):
        raise HTTPException(status_code=400, detail="Invalid or expired password setup token")
    return {"message": "Password created. Please sign in with your new password."}


def _request_account_recovery(req: ForgotPasswordRequest, *, temporary_password: bool) -> dict:
    user = get_user_by_email(normalize_email(req.email))
    record_activity("auth.password_reset_requested", "authentication",
                    actor_email=normalize_email(req.email),
                    subject_user_id=user["id"] if user else None,
                    subject_email=user["email"] if user else None)
    if user:
        if user.get("role") == "superadmin":
            if not BASE_URL:
                logger.error("Password reset email URL is not configured")
            else:
                token = generate_confirmation_token()
                save_password_reset_token(
                    user["id"],
                    hash_token(token),
                    datetime.now(timezone.utc)
                    + timedelta(minutes=PASSWORD_RESET_EXPIRES_MINUTES),
                )
                reset_url = (
                    f"{FRONTEND_URL.rstrip('/')}/reset-password"
                    f"?token={quote(token)}"
                )
                if not send_password_reset_email(
                    user["email"],
                    reset_url,
                    expires_minutes=PASSWORD_RESET_EXPIRES_MINUTES,
                ):
                    logger.error("Password reset email delivery failed")
        elif user.get("role") in {"user", "admin"}:
            approver = (
                get_user_by_id(user.get("admin_id"))
                if user.get("role") == "user" and user.get("admin_id")
                else get_superadmin()
                if user.get("role") == "admin"
                else None
            )
            expected_role = "admin" if user.get("role") == "user" else "superadmin"
            if not BASE_URL:
                logger.error("Password reset approval URL is not configured")
            elif (
                approver
                and approver.get("role") == expected_role
                and approver.get("is_active", True)
                and approver.get("deleted_at") is None
            ):
                token = generate_confirmation_token()
                save_password_reset_approval_request(
                    user["id"],
                    approver["id"],
                    hash_token(token),
                    datetime.now(timezone.utc)
                    + timedelta(hours=PASSWORD_RESET_APPROVAL_EXPIRES_HOURS),
                )
                approval_path = (
                    "/auth/password-reset-approval"
                    if temporary_password
                    else "/auth/forgot-password-approval"
                )
                approval_url = f"{BASE_URL.rstrip('/')}{approval_path}?token={quote(token)}"
                send_approval_email = (
                    send_temporary_password_approval_email
                    if temporary_password
                    else send_password_reset_approval_email
                )
                if not send_approval_email(approver["email"], user["email"], approval_url):
                    logger.error("Password reset approval email delivery failed")
            else:
                logger.warning(
                    "Password reset requested without an active approver | user_id=%s role=%s",
                    user["id"],
                    user.get("role"),
                )

    return {
        "message": "If an account exists for this email, we will email the next steps."
    }


@router.post("/forgot-password")
def forgot_password(req: ForgotPasswordRequest):
    return _request_account_recovery(req, temporary_password=False)


@router.post("/request-temporary-password")
def request_temporary_password(req: ForgotPasswordRequest):
    return _request_account_recovery(req, temporary_password=True)


@router.get("/password-reset-approval", response_class=HTMLResponse)
def password_reset_approval_page(token: str = Query(..., min_length=1, max_length=128)):
    safe_token = escape(token, quote=True)
    return HTMLResponse(
        f"""<!doctype html>
        <html lang="en">
          <head>
            <meta charset="utf-8">
            <meta name="viewport" content="width=device-width, initial-scale=1">
            <meta name="color-scheme" content="light">
            <title>Password reset approval</title>
            <style>
              * {{ box-sizing: border-box; }}
              body {{
                margin: 0;
                min-height: 100vh;
                display: grid;
                place-items: center;
                padding: 24px;
                color: #172033;
                background:
                  radial-gradient(ellipse at 12% 8%, #dbeafe 0, transparent 40%),
                  radial-gradient(ellipse at 90% 90%, #ede9fe 0, transparent 38%),
                  #f5f7fb;
                font-family: Inter, ui-sans-serif, system-ui, -apple-system,
                  BlinkMacSystemFont, "Segoe UI", sans-serif;
              }}
              main {{
                width: min(100%, 480px);
                padding: 36px;
                border: 1px solid #e7eaf0;
                border-radius: 22px;
                background: rgba(255, 255, 255, .96);
                box-shadow: 0 24px 70px rgba(31, 45, 80, .12);
              }}
              .icon {{
                width: 54px;
                height: 54px;
                display: grid;
                place-items: center;
                margin-bottom: 24px;
                border: 1px solid #dbeafe;
                border-radius: 16px;
                color: #2563eb;
                background: #eff6ff;
              }}
              .eyebrow {{
                margin: 0 0 8px;
                color: #64748b;
                font-size: 12px;
                font-weight: 700;
                letter-spacing: .1em;
                text-transform: uppercase;
              }}
              h1 {{ margin: 0; font-size: clamp(25px, 5vw, 32px); letter-spacing: -.04em; }}
              .description {{
                margin: 12px 0 26px;
                color: #64748b;
                font-size: 15px;
                line-height: 1.65;
              }}
              .actions {{ display: grid; gap: 12px; }}
              button {{
                width: 100%;
                min-height: 48px;
                padding: 12px 18px;
                border: 1px solid transparent;
                border-radius: 11px;
                font: inherit;
                font-size: 15px;
                font-weight: 650;
                cursor: pointer;
                transition: transform .15s ease, box-shadow .15s ease,
                  background .15s ease;
              }}
              button:hover {{ transform: translateY(-1px); }}
              button:focus-visible {{ outline: 3px solid #93c5fd; outline-offset: 3px; }}
              .approve {{ color: white; background: #2563eb; box-shadow: 0 8px 18px #2563eb30; }}
              .approve:hover {{ background: #1d4ed8; }}
              .reject {{ color: #475569; border-color: #e2e8f0; background: white; }}
              .reject:hover {{ background: #f8fafc; }}
              .note {{
                margin: 22px 0 0;
                padding-top: 18px;
                border-top: 1px solid #eef0f4;
                color: #94a3b8;
                font-size: 12px;
                line-height: 1.6;
              }}
              @media (max-width: 480px) {{ main {{ padding: 28px 22px; }} }}
              @media (prefers-reduced-motion: reduce) {{ button {{ transition: none; }} }}
            </style>
          </head>
          <body>
            <main>
              <div class="icon" aria-hidden="true">
                <svg width="26" height="26" viewBox="0 0 24 24" fill="none"
                     stroke="currentColor" stroke-width="1.8" stroke-linecap="round"
                     stroke-linejoin="round">
                  <rect x="3" y="5" width="18" height="14" rx="2"></rect>
                  <path d="m4 7 8 6 8-6"></path>
                  <path d="M8 3.5h8"></path>
                </svg>
              </div>
              <p class="eyebrow">Account security</p>
              <h1>Temporary password request</h1>
              <p class="description">
                An account requested a new temporary password. Choose whether to approve
                or reject this request.
              </p>
              <div class="actions">
                <form method="post" action="/auth/password-reset-approval/approve?token={safe_token}">
                  <button class="approve" type="submit">Approve and send temporary password</button>
                </form>
                <form method="post" action="/auth/password-reset-approval/reject?token={safe_token}">
                  <button class="reject" type="submit">Reject request</button>
                </form>
              </div>
              <p class="note">
                Approving sends a temporary password to the requester. It expires
                after 10 minutes and must be changed at first sign-in.
              </p>
            </main>
          </body>
        </html>"""
    )


@router.get("/forgot-password-approval", response_class=HTMLResponse)
def forgot_password_approval_page(token: str = Query(..., min_length=1, max_length=128)):
    safe_token = escape(token, quote=True)
    return HTMLResponse(
        f"""<!doctype html>
        <html lang="en">
          <head>
            <meta charset="utf-8">
            <meta name="viewport" content="width=device-width, initial-scale=1">
            <meta name="color-scheme" content="light">
            <title>Password reset approval | SocialDesk</title>
            <style>
              * {{ box-sizing: border-box; }}
              body {{
                margin: 0;
                min-height: 100vh;
                display: grid;
                place-items: center;
                padding: 24px;
                color: #172033;
                background: radial-gradient(ellipse at 12% 8%, #dbeafe 0, transparent 40%),
                            radial-gradient(ellipse at 90% 90%, #ede9fe 0, transparent 38%),
                            #f5f7fb;
                font-family: Inter, ui-sans-serif, system-ui, -apple-system,
                  BlinkMacSystemFont, "Segoe UI", sans-serif;
              }}
              main {{
                width: min(100%, 480px);
                padding: 36px;
                border: 1px solid #e7eaf0;
                border-radius: 22px;
                background: rgba(255, 255, 255, .96);
                box-shadow: 0 24px 70px rgba(31, 45, 80, .12);
              }}
              .icon {{
                width: 54px; height: 54px; display: grid; place-items: center;
                margin-bottom: 24px; border: 1px solid #dbeafe;
                border-radius: 16px; color: #2563eb; background: #eff6ff;
              }}
              .eyebrow {{
                margin: 0 0 8px; color: #64748b; font-size: 12px;
                font-weight: 700; letter-spacing: .1em; text-transform: uppercase;
              }}
              h1 {{ margin: 0; font-size: clamp(25px, 5vw, 32px); letter-spacing: -.04em; }}
              .description {{ margin: 12px 0 26px; color: #64748b; font-size: 15px; line-height: 1.65; }}
              .actions {{ display: grid; gap: 12px; }}
              button {{
                width: 100%; min-height: 48px; padding: 12px 18px;
                border: 1px solid transparent; border-radius: 11px;
                font: inherit; font-size: 15px; font-weight: 650; cursor: pointer;
                transition: transform .15s ease, box-shadow .15s ease, background .15s ease;
              }}
              button:hover {{ transform: translateY(-1px); }}
              button:focus-visible {{ outline: 3px solid #93c5fd; outline-offset: 3px; }}
              .approve {{ color: #fff; background: #2563eb; box-shadow: 0 8px 18px #2563eb30; }}
              .approve:hover {{ background: #1d4ed8; }}
              .reject {{ color: #475569; border-color: #e2e8f0; background: #fff; }}
              .reject:hover {{ background: #f8fafc; }}
              .note {{
                margin: 22px 0 0; padding-top: 18px; border-top: 1px solid #eef0f4;
                color: #8793a5; font-size: 12px; line-height: 1.6;
              }}
              @media (max-width: 480px) {{ main {{ padding: 28px 22px; }} }}
              @media (prefers-reduced-motion: reduce) {{ button {{ transition: none; }} }}
            </style>
          </head>
          <body>
            <main>
              <div class="icon" aria-hidden="true">
                <svg width="26" height="26" viewBox="0 0 24 24" fill="none"
                     stroke="currentColor" stroke-width="1.8" stroke-linecap="round"
                     stroke-linejoin="round">
                  <rect x="4" y="10" width="16" height="11" rx="2"></rect>
                  <path d="M8 10V7a4 4 0 0 1 8 0v3"></path>
                  <circle cx="12" cy="15.5" r="1"></circle>
                  <path d="M12 16.5v2"></path>
                </svg>
              </div>
              <p class="eyebrow">Account security</p>
              <h1>Password reset request</h1>
              <p class="description">Review this request. If approved, the account owner will receive a secure link to choose a new password.</p>
              <div class="actions">
                <form method="post" action="/auth/forgot-password-approval/approve?token={safe_token}">
                  <button class="approve" type="submit">Approve and send reset link</button>
                </form>
                <form method="post" action="/auth/forgot-password-approval/reject?token={safe_token}">
                  <button class="reject" type="submit">Reject request</button>
                </form>
              </div>
              <p class="note">The decision link is one-time and expires automatically. Approving sends the reset link only to the requester.</p>
            </main>
          </body>
        </html>"""
    )


@router.post("/forgot-password-approval/{decision}", response_class=HTMLResponse)
def decide_forgot_password(decision: str, token: str = Query(..., min_length=1, max_length=128)):
    if decision not in {"approve", "reject"}:
        raise HTTPException(status_code=404, detail="Not found")
    token_hash = hash_token(token)
    if decision == "reject":
        if not reject_password_reset_request(token_hash):
            return HTMLResponse(
                "<h1>Request unavailable</h1><p>This request is invalid, expired, or already handled.</p>",
                status_code=400,
            )
        return HTMLResponse("<h1>Request rejected</h1><p>No reset link was sent.</p>")

    reset_token = generate_confirmation_token()
    user_email = approve_password_reset_request(
        token_hash,
        hash_token(reset_token),
        datetime.now(timezone.utc) + timedelta(minutes=PASSWORD_RESET_EXPIRES_MINUTES),
    )
    if not user_email:
        return HTMLResponse(
            "<h1>Request unavailable</h1><p>This request is invalid, expired, or already handled.</p>",
            status_code=400,
        )
    reset_url = f"{FRONTEND_URL.rstrip('/')}/reset-password?token={quote(reset_token)}"
    if not send_password_reset_email(user_email, reset_url, expires_minutes=PASSWORD_RESET_EXPIRES_MINUTES):
        logger.error("Approved password reset email delivery failed")
        return HTMLResponse(
            "<h1>Approval recorded</h1><p>The reset email could not be delivered. Ask the requester to submit a new request.</p>",
            status_code=502,
        )
    return HTMLResponse("<h1>Request approved</h1><p>A password reset link has been emailed to the requester.</p>")


@router.post("/password-reset-approval/{decision}", response_class=HTMLResponse)
def decide_password_reset(decision: str, token: str = Query(..., min_length=1, max_length=128)):
    if decision not in {"approve", "reject"}:
        raise HTTPException(status_code=404, detail="Not found")

    token_hash = hash_token(token)
    if decision == "reject":
        if not reject_password_reset_request(token_hash):
            return HTMLResponse(
                "<h1>Request unavailable</h1><p>This request is invalid, expired, or already handled.</p>",
                status_code=400,
            )
        return HTMLResponse("<h1>Request rejected</h1><p>No temporary password was sent.</p>")

    temporary_password = generate_temporary_password()
    user_email = approve_temporary_password_request(
        token_hash,
        hash_password(temporary_password),
        datetime.now(timezone.utc) + timedelta(minutes=10),
    )
    if not user_email:
        return HTMLResponse(
            "<h1>Request unavailable</h1><p>This request is invalid, expired, or already handled.</p>",
            status_code=400,
        )

    if not send_onboarding_credentials_email(user_email, temporary_password):
        logger.error("Approved temporary password email delivery failed")
        return HTMLResponse(
            "<h1>Approval recorded</h1><p>The temporary password email could not be delivered. Ask the requester to submit a new request.</p>",
            status_code=502,
        )
    return HTMLResponse("<h1>Request approved</h1><p>A temporary password has been emailed to the requester.</p>")


@router.get("/forgot-password", response_class=HTMLResponse)
def forgot_password_page():
    return HTMLResponse(
        """
        <!doctype html>
        <html lang="en">
          <head>
            <meta charset="utf-8">
            <meta name="viewport" content="width=device-width, initial-scale=1">
            <title>Forgot password</title>
            <style>
              body { font-family: Arial, sans-serif; background: #f3f4f6; margin: 0;
                     min-height: 100vh; display: grid; place-items: center; }
              main { background: white; padding: 2rem; border-radius: 12px;
                     width: min(90%, 400px); box-shadow: 0 8px 30px #0001; }
              label { display: block; margin: 1rem 0 .4rem; }
              input, button { box-sizing: border-box; width: 100%; padding: .8rem;
                              border: 1px solid #d1d5db; border-radius: 6px; }
              button { margin-top: 1.2rem; color: white; background: #2563eb;
                       border: 0; cursor: pointer; }
              #message { min-height: 1.5rem; }
            </style>
          </head>
          <body>
            <main>
              <h1>Forgot your password?</h1>
              <p>Enter your account email to request a password reset link. Your admin or superadmin must approve the request first.</p>
              <form id="forgot-form">
                <label for="email">Email address</label>
                <input id="email" type="email" required autocomplete="email">
                <button type="submit">Request password reset</button>
              </form>
              <p id="message" role="status"></p>
            </main>
            <script>
              const form = document.getElementById("forgot-form");
              const message = document.getElementById("message");
              form.addEventListener("submit", async (event) => {
                event.preventDefault();
                const response = await fetch(window.location.pathname, {
                  method: "POST",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify({
                    email: document.getElementById("email").value
                  })
                });
                const result = await response.json();
                message.textContent = result.message || result.detail ||
                  "Unable to process the request. Please try again.";
              });
            </script>
          </body>
        </html>
        """
    )


@router.get("/request-temporary-password", response_class=HTMLResponse)
def request_temporary_password_page():
    return HTMLResponse(
        """<!doctype html><html lang="en"><head><meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <title>Request temporary password</title></head>
        <body style="font-family:Arial,sans-serif;max-width:420px;margin:12vh auto;padding:24px">
        <h1>Request a temporary password</h1>
        <p>Your admin or superadmin must approve this request.</p>
        <form id="form"><label for="email">Account email</label><br>
        <input id="email" type="email" required autocomplete="email" style="width:100%;padding:10px;margin:10px 0">
        <button type="submit">Request temporary password</button></form><p id="message" role="status"></p>
        <script>document.getElementById('form').addEventListener('submit',async e=>{e.preventDefault();
        const r=await fetch('/auth/request-temporary-password',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({email:document.getElementById('email').value})});const d=await r.json();
        document.getElementById('message').textContent=d.message||d.detail||'Unable to process request.';});</script>
        </body></html>"""
    )


@router.get("/reset-password", response_class=HTMLResponse)
def reset_password_page():
    return HTMLResponse(
        """
        <!doctype html>
        <html lang="en">
          <head>
            <meta charset="utf-8">
            <meta name="viewport" content="width=device-width, initial-scale=1">
            <title>Reset password</title>
            <style>
              body { font-family: Arial, sans-serif; background: #f3f4f6; margin: 0;
                     min-height: 100vh; display: grid; place-items: center; }
              main { background: white; padding: 2rem; border-radius: 12px;
                     width: min(90%, 400px); box-shadow: 0 8px 30px #0001; }
              label { display: block; margin: 1rem 0 .4rem; }
              input, button { box-sizing: border-box; width: 100%; padding: .8rem;
                              border: 1px solid #d1d5db; border-radius: 6px; }
              button { margin-top: 1.2rem; color: white; background: #2563eb;
                       border: 0; cursor: pointer; }
              #message { min-height: 1.5rem; }
            </style>
          </head>
          <body>
            <main>
              <h1>Reset your password</h1>
              <p>Choose a new password with at least 8 characters.</p>
              <form id="reset-form">
                <label for="password">New password</label>
                <input id="password" type="password" minlength="8" required
                       autocomplete="new-password">
                <label for="confirm-password">Confirm new password</label>
                <input id="confirm-password" type="password" minlength="8" required
                       autocomplete="new-password">
                <button type="submit">Update password</button>
              </form>
              <p id="message" role="status"></p>
            </main>
            <script>
              const params = new URLSearchParams(window.location.search);
              const token = params.get("token");
              window.history.replaceState(null, "", window.location.pathname);
              const form = document.getElementById("reset-form");
              const message = document.getElementById("message");
              if (!token) {
                form.hidden = true;
                message.textContent = "This reset link is invalid or has expired.";
              }
              form.addEventListener("submit", async (event) => {
                event.preventDefault();
                const password = document.getElementById("password").value;
                const confirmation = document.getElementById("confirm-password").value;
                if (password !== confirmation) {
                  message.textContent = "The passwords do not match.";
                  return;
                }
                const response = await fetch(window.location.pathname, {
                  method: "POST",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify({ token, new_password: password })
                });
                const result = await response.json();
                message.textContent = result.message || result.detail ||
                  "Unable to reset password. Request a new reset link.";
                if (response.ok) form.hidden = true;
              });
            </script>
          </body>
        </html>
        """
    )


@router.post("/reset-password")
def reset_password(req: ResetPasswordRequest):
    reset_hash = hash_token(req.token)
    target = get_password_reset_target(reset_hash)
    if not reset_user_password(reset_hash, hash_password(req.new_password)):
        raise HTTPException(
            status_code=400,
            detail="This reset link is invalid or has expired. Request a new reset link.",
        )

    if target:
        record_activity("auth.password_reset_completed", "authentication",
                        actor={"user_id": target["id"], "email": target["email"], "role": target["role"]})

    return {"message": "Password reset successfully. You can now sign in."}
# ═══════════════════════════════════════════════════════════
# ME
# ═══════════════════════════════════════════════════════════

@router.get("/me")
def get_me(current_user: dict = Depends(get_current_user)):
    user = get_user_by_id(current_user["user_id"])
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user.get("role") == "user":
        admin = (
            get_user_by_id(user["admin_id"])
            if user.get("admin_id") is not None
            else None
        )
        admin_summary = (
            {
                "id": admin["id"],
                "name": admin.get("personal_name") or admin.get("org_name"),
                "email": admin["email"],
            }
            if admin and admin.get("role") == "admin"
            else None
        )
        return {**user, "admin": admin_summary}
    return user


# ═══════════════════════════════════════════════════════════
# FACEBOOK — CONNECT (2 endpoints for 2 scopes)
# ═══════════════════════════════════════════════════════════

@router.get("/facebook/connect")
def facebook_connect(
    force: bool = Query(False),
    current_user: dict = Depends(get_current_user),
):
    """User-scoped Facebook connect. Returns OAuth URL with state=user_id."""
    user_id = current_user["user_id"]

    existing = get_social_account(user_id, "facebook")

    if existing and not force:
        return {
            "already_connected": True,
            "message": "Facebook already connected ✅",
            "page_id": existing["page_id"],
        }

    url = (
        "https://www.facebook.com/v26.0/dialog/oauth"
        f"?client_id={META_APP_ID}"
        f"&redirect_uri={META_REDIRECT_URI}"
        f"&config_id={META_LOGIN_CONFIG_ID}"
        f"&state={user_id}"
        f"&response_type=code"
    )

    return {
        "already_connected": False,
        "oauth_url": url,
        "forced": force,
    }


@router.get("/facebook/brands/{brand_id}/connect")
def facebook_brand_connect(
    brand_id: int,
    force: bool = Query(False),
    current_user: dict = Depends(get_current_user),
):
    """Brand-scoped Facebook connect. Returns OAuth URL with state=user_id:brand_id."""
    user_id = current_user["user_id"]

    # Validate brand ownership
    brand = get_brand_by_id(user_id=user_id, brand_id=brand_id)
    if not brand:
        raise HTTPException(status_code=404, detail="Brand not found")

    existing = get_brand_social_accounts(
        user_id=user_id,
        brand_id=brand_id,
        platform="facebook",
    )

    if existing and not force:
        return {
            "already_connected": True,
            "message": "Facebook already connected to this brand",
            "brand_id": brand_id,
            "accounts": existing,
        }

    # Brand-scoped state
    state = f"{user_id}:{brand_id}"

    url = (
        "https://www.facebook.com/v26.0/dialog/oauth"
        f"?client_id={META_APP_ID}"
        f"&redirect_uri={META_REDIRECT_URI}"
        f"&config_id={META_LOGIN_CONFIG_ID}"
        f"&state={state}"
        f"&response_type=code"
    )

    return {
        "already_connected": False,
        "brand_id": brand_id,
        "oauth_url": url,
        "forced": force,
    }


# ═══════════════════════════════════════════════════════════
# FACEBOOK — SINGLE CALLBACK (handles both scopes)
# ═══════════════════════════════════════════════════════════

@router.get("/facebook/callback")
async def facebook_callback(
    code: str = Query(...),
    state: str = Query(...),
):
    """
    Unified Facebook callback.

    Handles:
      - user-scoped:  state = "user_id"
      - brand-scoped: state = "user_id:brand_id"

    Saves account to user OR brand accordingly.
    """
    # ⭐ Flexible state parsing
    user_id, brand_id = _parse_oauth_state(state)

    # Validate brand if present
    if brand_id is not None:
        brand = get_brand_by_id(user_id=user_id, brand_id=brand_id)
        if not brand:
            raise HTTPException(status_code=404, detail="Brand not found")

    async with httpx.AsyncClient() as client:
        # ── Exchange code for short-lived token ──
        token_response = await client.get(
            "https://graph.facebook.com/v26.0/oauth/access_token",
            params={
                "client_id": META_APP_ID,
                "client_secret": META_APP_SECRET,
                "redirect_uri": META_REDIRECT_URI,
                "code": code,
            },
        )
        token_data = token_response.json()
        short_lived_token = token_data.get("access_token")
        if not short_lived_token:
            raise HTTPException(
                status_code=400,
                detail=f"Facebook token error: {token_data}",
            )

        # ── Exchange for long-lived token ──
        long_response = await client.get(
            "https://graph.facebook.com/v26.0/oauth/access_token",
            params={
                "grant_type": "fb_exchange_token",
                "client_id": META_APP_ID,
                "client_secret": META_APP_SECRET,
                "fb_exchange_token": short_lived_token,
            },
        )
        long_data = long_response.json()
        long_lived_token = long_data.get("access_token", short_lived_token)
        expires_in = long_data.get("expires_in", 5184000)
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)

        # ── Fetch user's pages ──
        pages_response = await client.get(
            "https://graph.facebook.com/v26.0/me/accounts",
            params={
                "access_token": long_lived_token,
                "fields": "id,name,access_token,instagram_business_account",
                "limit": 100,
            },
        )
        pages = pages_response.json().get("data", [])

        ig_account = None
        ig_username = None
        page_name = None

        if pages:
            page = pages[0]
            page_id = page["id"]
            page_name = page.get("name")
            page_token = page.get("access_token", long_lived_token)

            ig_resp = await client.get(
                f"https://graph.facebook.com/v26.0/{page_id}",
                params={
                    "fields": "instagram_business_account",
                    "access_token": page_token,
                },
            )
            ig_account = ig_resp.json().get("instagram_business_account")
            if ig_account:
                ig_detail_resp = await client.get(
                    f"https://graph.facebook.com/v26.0/{ig_account['id']}",
                    params={
                        "fields": "username",
                        "access_token": page_token,
                    },
                )
                ig_username = ig_detail_resp.json().get("username")
        else:
            me_data = (
                await client.get(
                    "https://graph.facebook.com/v26.0/me",
                    params={
                        "access_token": long_lived_token,
                        "fields": "id,name",
                    },
                )
            ).json()
            page_id = me_data.get("id")
            page_name = me_data.get("name")
            page_token = long_lived_token

        # ⭐ SAVE — Branch on scope
        if brand_id is not None:
            # ── Brand-scoped save ──
            save_brand_social_account(
                user_id=user_id,
                brand_id=brand_id,
                platform="facebook",
                access_token=page_token,
                page_id=page_id,
                token_expires_at=expires_at,
                account_name=page_name,
            )
            if ig_account:
                save_brand_social_account(
                    user_id=user_id,
                    brand_id=brand_id,
                    platform="instagram",
                    access_token=page_token,
                    page_id=ig_account["id"],
                    account_name=ig_username,
                )
        else:
            # ── User-scoped save ──
            save_social_account(
                user_id=user_id,
                platform="facebook",
                access_token=page_token,
                page_id=page_id,
                token_expires_at=expires_at,
                account_name=page_name,
            )
            if ig_account:
                save_social_account(
                    user_id=user_id,
                    platform="instagram",
                    access_token=page_token,
                    page_id=ig_account["id"],
                    account_name=ig_username,
                )

    record_activity("social_account.connected", "social_account", actor={"user_id": user_id},
                    subject_user_id=user_id, brand_id=brand_id,
                    brand_name=brand.get("name") if brand_id is not None else None,
                    details={"platform": "facebook", "account_name": page_name,
                             "instagram_connected": bool(ig_account)})
    return {
        "message": "Facebook connected ✅",
        "page_id": page_id,
        "instagram": ig_account["id"] if ig_account else "Not found",
        "brand_id": brand_id,       # None for user-scoped
    }



@router.get("/linkedin/brands/{brand_id}/connect")
def linkedin_brand_connect(
    brand_id: int,
    current_user: dict = Depends(get_current_user),
):
    """Brand-scoped LinkedIn connect."""
    user_id = current_user["user_id"]

    brand = get_brand_by_id(user_id=user_id, brand_id=brand_id)
    if not brand:
        raise HTTPException(status_code=404, detail="Brand not found")

    existing = get_brand_social_accounts(
        user_id=user_id,
        brand_id=brand_id,
        platform="linkedin",
    )

    if existing:
        return {
            "already_connected": True,
            "brand_id": brand_id,
            "accounts": existing,
        }

    state = f"{user_id}:{brand_id}"

    url = (
        f"https://www.linkedin.com/oauth/v2/authorization"
        f"?response_type=code"
        f"&client_id={LINKEDIN_CLIENT_ID}"
        f"&redirect_uri={LINKEDIN_REDIRECT_URI}"
        f"&scope=openid%20profile%20email%20w_member_social"
        f"&state={state}"
    )

    return {
        "already_connected": False,
        "brand_id": brand_id,
        "oauth_url": url,
    }


# ═══════════════════════════════════════════════════════════
# LINKEDIN — SINGLE CALLBACK (handles both scopes)
# ═══════════════════════════════════════════════════════════

@router.get("/linkedin/callback")
async def linkedin_callback(
    code: str = Query(...),
    state: str = Query(...),
):
    """
    Unified LinkedIn callback.

    Handles:
      - user-scoped:  state = "user_id"
      - brand-scoped: state = "user_id:brand_id"

    Saves account to user OR brand accordingly.
    """
    # ⭐ Flexible state parsing
    user_id, brand_id = _parse_oauth_state(state)

    # Validate brand if present
    if brand_id is not None:
        brand = get_brand_by_id(user_id=user_id, brand_id=brand_id)
        if not brand:
            raise HTTPException(status_code=404, detail="Brand not found")

    async with httpx.AsyncClient() as client:
        # ── Exchange code for access token ──
        token_data = (
            await client.post(
                "https://www.linkedin.com/oauth/v2/accessToken",
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "client_id": LINKEDIN_CLIENT_ID,
                    "client_secret": LINKEDIN_CLIENT_SECRET,
                    "redirect_uri": LINKEDIN_REDIRECT_URI,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
        ).json()

        access_token = token_data.get("access_token")
        if not access_token:
            raise HTTPException(
                status_code=400,
                detail=f"LinkedIn token error: {token_data}",
            )

        # ── Fetch profile ──
        profile = (
            await client.get(
                "https://api.linkedin.com/v2/userinfo",
                headers={"Authorization": f"Bearer {access_token}"},
            )
        ).json()

        user_urn = f"urn:li:person:{profile.get('sub')}"

        # ⭐ SAVE — Branch on scope
        if brand_id is not None:
            # ── Brand-scoped save ──
            save_brand_social_account(
                user_id=user_id,
                brand_id=brand_id,
                platform="linkedin",
                access_token=access_token,
                refresh_token=token_data.get("refresh_token"),
                page_id=user_urn,
                account_name=profile.get("name"),
                account_email=profile.get("email"),
            )
        else:
            # ── User-scoped save ──
            save_social_account(
                user_id=user_id,
                platform="linkedin",
                access_token=access_token,
                refresh_token=token_data.get("refresh_token"),
                page_id=user_urn,
                account_name=profile.get("name"),
                account_email=profile.get("email"),
            )

    record_activity("social_account.connected", "social_account", actor={"user_id": user_id},
                    subject_user_id=user_id, brand_id=brand_id,
                    brand_name=brand.get("name") if brand_id is not None else None,
                    details={"platform": "linkedin", "account_name": profile.get("name")})
    return {
        "message": "LinkedIn connected ✅",
        "user_urn": user_urn,
        "brand_id": brand_id,       # None for user-scoped
    }
