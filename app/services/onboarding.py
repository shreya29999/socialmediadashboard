"""Shared first login onboarding for managed accounts."""
import secrets
import string
from datetime import datetime, timedelta, timezone
from app.core.utils import hash_password
from app.repositories.user_repository import create_user
from app.services.email import send_onboarding_credentials_email


def create_managed_account(email: str, *, role: str, admin_id: int | None = None,
                           invite_code: str | None = None, personal_name: str | None = None,
                           org_name: str | None = None, address: str | None = None,
                           can_self_approve_posts: bool = False) -> dict:
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*"
    temporary_password = "".join(secrets.choice(alphabet) for _ in range(24))
    temporary_password_expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)
    user = create_user(email, hash_password(temporary_password), role=role, admin_id=admin_id,
                       invite_code=invite_code, personal_name=personal_name,
                       org_name=org_name, address=address, must_change_password=True,
                       temporary_password_expires_at=temporary_password_expires_at,
                       can_self_approve_posts=can_self_approve_posts)
    if not send_onboarding_credentials_email(user["email"], temporary_password, role=role):
        # Do not return the credential to an API caller; surface delivery failure clearly.
        raise RuntimeError("Account created but credential email delivery failed")
    return user


def generate_temporary_password() -> str:
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*"
    return "".join(secrets.choice(alphabet) for _ in range(24))
