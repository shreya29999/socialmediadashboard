import smtplib
from html import escape as escape_html
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart


def _format_platforms(platforms) -> str:
    """Format flat or nested platform lists for email templates."""
    flattened = []
    pending = list(platforms or [])
    while pending:
        platform = pending.pop(0)
        if isinstance(platform, (list, tuple, set)):
            pending[0:0] = list(platform)
        elif platform:
            flattened.append(str(platform).upper())
    return " + ".join(flattened)


def _subject_for_post(title: str | None, fallback: str) -> str:
    subject = " ".join((title or "").split())
    return subject or fallback
from dotenv import load_dotenv
import os

load_dotenv()

SMTP_HOST     = os.getenv("SMTP_HOST")
SMTP_PORT     = int(os.getenv("SMTP_PORT", 587))
SMTP_EMAIL    = os.getenv("SMTP_EMAIL")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD")
SMTP_FROM     = os.getenv("SMTP_FROM_NAME", "Social Dashboard")


def send_email(to_email: str, subject: str, html_body: str):    
    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"]    = f"{SMTP_FROM} <{SMTP_EMAIL}>"
        msg["To"]      = to_email
        msg.attach(MIMEText(html_body, "html"))
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            server.ehlo()
            server.starttls()
            server.login(SMTP_EMAIL, SMTP_PASSWORD)
            server.sendmail(SMTP_EMAIL, to_email, msg.as_string())
        print(f"✅ Email sent to {to_email}")
        return True
    except Exception as e:
        print(f"❌ Email failed: {e}")
        return False


def send_password_reset_email(
    to_email: str,
    reset_url: str,
    expires_minutes: int = 30,
) -> bool:
    safe_reset_url = escape_html(reset_url, quote=True)
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: auto;">
        <h2 style="color: #2c3e50;">Reset your password</h2>
        <p>We received a request to reset the password for your account.</p>
        <p>
            <a href="{safe_reset_url}"
               style="background: #2563eb; color: white; padding: 10px 18px;
                      text-decoration: none; border-radius: 6px;">
               Reset password
            </a>
        </p>
        <p>This link expires in {expires_minutes} minutes and can only be used once.</p>
        <p>If you did not request a password reset, you can ignore this email.</p>
    </div>
    """
    return send_email(
        to_email=to_email,
        subject="Reset your Social Dashboard password",
        html_body=html_body,
    )


def send_password_reset_approval_email(
    admin_email: str,
    user_email: str,
    approval_url: str,
) -> bool:
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: auto;">
        <h2 style="color: #2c3e50;">Password reset approval requested</h2>
        <p>{escape_html(user_email)} requested permission to reset their password.</p>
        <p><a href="{escape_html(approval_url, quote=True)}"
           style="background: #2563eb; color: white; padding: 10px 18px;
                  text-decoration: none; border-radius: 6px;">Review request</a></p>
        <p>You can approve or reject the request on the review page. If approved,
           the user will receive a separate password reset link.</p>
    </div>
    """
    return send_email(
        to_email=admin_email,
        subject="Password reset approval requested",
        html_body=html_body,
    )


def send_profile_category_request_email(
    admin_email: str,
    user_email: str,
    category_type: str,
    request_type: str,
    name: str,
    parent_name: str | None = None,
    review_url: str | None = None,
) -> bool:
    parent_description = (
        f" under <strong>{escape_html(parent_name)}</strong>" if parent_name else ""
    )
    item_description = (
        "subcategory" if request_type == "subcategory" else "category"
    )
    review_link = (
        f'<p><a href="{escape_html(review_url, quote=True)}" '
        'style="display:inline-block;background:#2563eb;color:white;padding:11px 18px;'
        'border-radius:8px;text-decoration:none;font-weight:bold;">Review and decide</a></p>'
        if review_url
        else ""
    )
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: auto;">
        <h2 style="color: #2c3e50;">Category request needs review</h2>
        <p><strong>{escape_html(user_email)}</strong> requested a new
           {escape_html(category_type)} {item_description}:
           <strong>{escape_html(name)}</strong>{parent_description}.</p>
        {review_link}
        <p>This review link expires in 7 days. You can approve or reject this request
           from the review page without opening the dashboard.</p>
    </div>
    """
    return send_email(
        to_email=admin_email,
        subject="A user requested a profile category",
        html_body=html_body,
    )


def send_profile_category_decision_email(
    user_email: str,
    category_type: str,
    request_type: str,
    name: str,
    approved: bool,
    rejection_reason: str | None = None,
) -> bool:
    status = "approved" if approved else "rejected"
    item_description = "subcategory" if request_type == "subcategory" else "category"
    reason_html = (
        f"<p>Admin note: {escape_html(rejection_reason)}</p>"
        if rejection_reason
        else ""
    )
    availability_html = (
        "It is now available in your profile category picker."
        if approved
        else "It will not be added to your profile category picker."
    )
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: auto;">
        <h2 style="color: {'#16a34a' if approved else '#b91c1c'};">
            Your category request was {status}
        </h2>
        <p>Your {escape_html(category_type)} {item_description}
           <strong>{escape_html(name)}</strong> was {status}.</p>
        <p>{availability_html}</p>
        {reason_html}
    </div>
    """
    return send_email(
        to_email=user_email,
        subject=f"Your profile category request was {status}",
        html_body=html_body,
    )


def send_confirmation_email(
    to_email: str,
    post_content: str,
    platforms: list,
    scheduled_at: str,
    approve_url: str,
    reject_url: str,
    post_url: str = "",
    title: str | None = None,
):    
    platforms_text = _format_platforms(platforms)
    safe_title = escape_html(title.strip()) if title and title.strip() else "Post approval required"
    safe_scheduled_at = escape_html(scheduled_at)
    safe_platforms = escape_html(platforms_text)
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: auto;">
        <h2 style="color: #2c3e50;">Post awaiting your approval</h2>
        <p><strong>{safe_title}</strong></p>
        <p><strong>Scheduled:</strong> {safe_scheduled_at}<br>
           <strong>Platforms:</strong> {safe_platforms}</p>
        {f'<p><a href="{escape_html(post_url, quote=True)}">View post in dashboard</a></p>' if post_url else ''}
        <p>Choose an action:</p>
        <p style="margin: 20px 0;">
            <a href="{escape_html(approve_url, quote=True)}"
               style="background: #27ae60; color: white; padding: 10px 18px;
                      text-decoration: none; border-radius: 6px; margin-right: 10px;">
               Approve
            </a>
            <a href="{escape_html(reject_url, quote=True)}"
               style="background: #e74c3c; color: white; padding: 10px 18px;
                      text-decoration: none; border-radius: 6px;">
               Reject
            </a>
        </p>
        <p style="color: #666; font-size: 13px;">Approval expires at the scheduled time.</p>
    </div>
    """

    return send_email(
        to_email=to_email,
        subject=_subject_for_post(
            title,
            f"✅ Confirm your post for {scheduled_at}",
        ),
        html_body=html_body
    )


def send_success_email(
    to_email: str,
    post_content: str,
    platforms: list,
    published_at: str
):
    
    platforms_text = _format_platforms(platforms)

    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: auto;">

        <h2 style="color: #27ae60;">✅ Your post is live!</h2>

        <div style="background: #f4f4f4; padding: 15px; border-radius: 8px; margin: 20px 0;">
            <p><strong>📝 Content:</strong> {post_content}</p>
            <p><strong>📱 Published on:</strong> {platforms_text}</p>
            <p><strong>🕐 Published at:</strong> {published_at}</p>
        </div>

        <p>Your post has been successfully published. Check your social accounts to see it live.</p>

    </div>
    """

    return send_email(
        to_email=to_email,
        subject="✅ Your post is now live!",
        html_body=html_body
    )


def send_failure_email(
    to_email: str,
    post_content: str,
    failed_platforms: list,
    error: str
):
    
    platforms_text = _format_platforms(failed_platforms)

    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: auto;">

        <h2 style="color: #e74c3c;">❌ Post publishing failed</h2>

        <div style="background: #f4f4f4; padding: 15px; border-radius: 8px; margin: 20px 0;">
            <p><strong>📝 Content:</strong> {post_content}</p>
            <p><strong>📱 Failed on:</strong> {platforms_text}</p>
            <p><strong>⚠️ Reason:</strong> {error}</p>
        </div>

        <p>Please check your connected accounts and try again from your dashboard.</p>

    </div>
    """

    return send_email(
        to_email=to_email,
        subject="❌ Your post failed to publish",
        html_body=html_body
    )

def send_expired_email(
    to_email: str,
    post_content: str,
    scheduled_at: str
):  
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: auto;">
        <h2 style="color: #e67e22;">⚠️ Post expired without approval</h2>
        <div style="background: #f4f4f4; padding: 15px; border-radius: 8px; margin: 20px 0;">
            <p><strong>📝 Content:</strong> {post_content}</p>
            <p><strong>🕐 Was scheduled for:</strong> {scheduled_at}</p>
        </div>
        <p>This post was not approved in time and has been cancelled. </p>
        <p>You can reschedule it from your dashboard.</p>
    </div>
    """

    return send_email(
        to_email=to_email,
        subject="⚠️ Your scheduled post expired",
        html_body=html_body
    )


def send_admin_approval_email(
    to_email: str,
    post_content: str,
    platforms: list,
    scheduled_at: str,
    approve_url: str,
    reject_url: str,
    hr_status: str,
    hr_reason: str = None,
    user_email: str = "",
    brand_name: str = "",
    post_url: str = "",
    decision_ready: bool = True,
    title: str | None = None,
):
    platforms_text = _format_platforms(platforms)
    subject_title = " ".join((title or "").split()) or "Post awaiting review"
    safe_title = escape_html(subject_title)
    safe_scheduled_at = escape_html(scheduled_at)
    safe_platforms = escape_html(platforms_text)
    safe_user_email = escape_html(user_email)
    safe_brand_name = escape_html(brand_name)

    if hr_status == "approved":
        email_heading = "Post Approved by User – Final Admin Approval Required"
        status_html = (
            "<p><strong>User Review Status:</strong> Approved.</p>"
            "<p><strong>Admin Approval Status:</strong> Pending.</p>"
            "<p>The user has reviewed and approved this post. "
            "Please review it and make the final approval decision.</p>"
        )
        email_subject = f"User Approved Post – Final Admin Approval Required: {subject_title}"
    elif hr_status == "rejected":
        reason_html = f" Reason: {escape_html(hr_reason)}." if hr_reason else ""
        email_heading = "Post Rejected by User – Admin Review Required"
        status_html = (
            f"<p><strong>User Review Status:</strong> Rejected.{reason_html}</p>"
            "<p>The post has been sent to you for the final decision.</p>"
        )
        email_subject = f"Post Rejected by User – Admin Review Required: {subject_title}"
    else:
        email_heading = "New Post Created – Waiting for User Review"
        status_html = (
            "<p><strong>Post Status:</strong> Pending User Review.</p>"
            "<p>The post has been created and is waiting for the user to review it. "
            "<strong>No admin action is required at this stage.</strong> "
            "You will receive another email when the user has reviewed the post "
            "and it is ready for your final approval.</p>"
        )
        email_subject = f"New Post Created – Waiting for User Review: {subject_title}"

    decision_actions = (
        f'<p style="margin: 20px 0;">'
        f'<a href="{escape_html(approve_url, quote=True)}" '
        f'style="background:#27ae60;color:white;padding:10px 18px;text-decoration:none;border-radius:6px;margin-right:10px;">Approve</a>'
        f'<a href="{escape_html(reject_url, quote=True)}" '
        f'style="background:#e74c3c;color:white;padding:10px 18px;text-decoration:none;border-radius:6px;">Reject</a>'
        f'</p>'
        if decision_ready and hr_status in ("approved", "rejected")
        else ""
    )

    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: auto;">
        <h2 style="color: #2c3e50;">{email_heading}</h2>
        <p><strong>{safe_title}</strong></p>
        <p>Submitted by <strong>{safe_user_email}</strong>{f' ({safe_brand_name})' if brand_name else ''}.</p>
        {f'<p><a href="{escape_html(post_url, quote=True)}">View post in dashboard</a></p>' if post_url else ''}
        {status_html}
        <p><strong>Scheduled:</strong> {safe_scheduled_at}<br>
           <strong>Platforms:</strong> {safe_platforms}</p>
        {decision_actions}
    </div>
    """

    return send_email(
        to_email=to_email,
        subject=email_subject,
        html_body=html_body
    )



def send_hr_decision_notify_email(
    to_email: str,
    post_content: str,
    hr_status: str,
    reason: str = None,
    title: str | None = None,
    post_url: str = "",
):
    if hr_status == "approved":
        msg = "User approved your post. It is now with your Admin for final review."
        color = "#27ae60"
    else:
        msg = f"User rejected your post. It has been sent to your Admin for final review.{f' Reason: {escape_html(reason)}' if reason else ''}"
        color = "#e74c3c"

    safe_title = escape_html(title.strip()) if title and title.strip() else "Post review update"
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: auto;">
        <h2 style="color: {color};">{safe_title}</h2>
        <p>{msg}</p>
        {f'<p><a href="{escape_html(post_url, quote=True)}">View post in dashboard</a></p>' if post_url else ''}
    </div>
    """
    return send_email(
        to_email=to_email,
        subject=_subject_for_post(
            title,
            "📋 Your post has been reviewed by User",
        ),
        html_body=html_body
    )
