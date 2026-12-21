from app.core.config import BASE_URL, FRONTEND_URL
from app.core.utils import format_schedule_for_email, generate_confirmation_token, hash_token
from app.repositories.post_repository import get_post_by_id
from app.repositories.user_repository import get_superadmin, get_user_by_id
from app.repositories.worker_repository import save_admin_token
from app.services.email import send_superadmin_approval_email


def email_superadmin_post_approval(post_id: int) -> bool:
    post = get_post_by_id(post_id)
    owner = get_user_by_id(post["user_id"]) if post else None
    superadmin = get_superadmin()
    if not post or not owner or not superadmin or not BASE_URL:
        return False

    raw_token = generate_confirmation_token()
    if not save_admin_token(post_id, hash_token(raw_token)):
        return False

    approve_url = (
        f"{BASE_URL.rstrip('/')}/approvals/{post_id}/superadmin-approve"
        f"?token={raw_token}"
    )
    reject_url = (
        f"{BASE_URL.rstrip('/')}/approvals/{post_id}/superadmin-reject"
        f"?token={raw_token}"
    )
    scheduled_at = format_schedule_for_email(
        post["scheduled_at"], owner.get("timezone") or "UTC", include_utc=False
    ) if post.get("scheduled_at") else "Immediately after approval"
    return bool(send_superadmin_approval_email(
        to_email=superadmin["email"],
        post_content=post.get("content_text") or "",
        platforms=post.get("platforms") or [],
        scheduled_at=scheduled_at,
        approve_url=approve_url,
        reject_url=reject_url,
        user_email=owner["email"],
        post_url=f"{FRONTEND_URL}/posts/{post_id}/view",
        title=post.get("title"),
    ))
