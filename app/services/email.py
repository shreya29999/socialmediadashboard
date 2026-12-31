import smtplib
from html import escape as escape_html
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from app.core.config import FRONTEND_URL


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
import re

load_dotenv()

SMTP_HOST     = os.getenv("SMTP_HOST")
SMTP_PORT     = int(os.getenv("SMTP_PORT", 587))
SMTP_EMAIL    = os.getenv("SMTP_EMAIL")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD")
SMTP_FROM     = os.getenv("SMTP_FROM_NAME", "Social Dashboard")



def _email_document(content: str, preview: str = "") -> str:
    """Wrap an email fragment in a consistent, responsive SocialDesk layout."""
    safe_preview = escape_html(preview)
    # Some existing templates already contain a complete HTML document.
    # Extract their body so the shared wrapper never nests HTML documents.
    body_match = re.search(r"<body\\b[^>]*>(.*?)</body\\s*>", content, flags=re.IGNORECASE | re.DOTALL)
    if body_match:
        content = body_match.group(1)
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="light">
  <meta name="supported-color-schemes" content="light">
  <title>SocialDesk</title>
  <style>
    body {{ margin:0 !important; padding:0 !important; background:#f3f6fb; }}
    table {{ border-spacing:0; }}
    img {{ border:0; max-width:100%; }}
    a {{ -webkit-text-size-adjust:none; }}
    @media only screen and (max-width: 620px) {{
      .sd-outer {{ padding:18px 10px !important; }}
      .sd-card {{ width:100% !important; }}
      .sd-content {{ padding:24px 20px !important; }}
      .sd-header {{ padding:22px 20px !important; }}
      .sd-heading {{ font-size:23px !important; }}
      .sd-button {{ display:block !important; text-align:center !important; margin:10px 0 !important; }}
    }}
  </style>
</head>
<body style="margin:0;padding:0;background:#f3f6fb;font-family:Arial,Helvetica,sans-serif;color:#172033;">
  <div style="display:none!important;visibility:hidden;opacity:0;color:transparent;height:0;width:0;overflow:hidden;">{safe_preview}</div>
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="width:100%;background:#f3f6fb;">
    <tr><td class="sd-outer" align="center" style="padding:36px 14px;">
      <table class="sd-card" role="presentation" width="600" cellpadding="0" cellspacing="0" border="0" style="width:100%;max-width:600px;background:#ffffff;border:1px solid #e5eaf2;border-radius:16px;overflow:hidden;">
        <tr><td style="padding:17px 28px;background:#172554;color:#ffffff;">
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
            <tr>
              <td style="font-size:18px;font-weight:700;letter-spacing:-.3px;color:#ffffff;">SocialDesk</td>
              <td align="right" style="font-size:11px;letter-spacing:1px;text-transform:uppercase;color:#bfdbfe;">Social workspace</td>
            </tr>
          </table>
        </td></tr>
        <tr><td class="sd-content" style="padding:30px 32px;line-height:1.65;color:#334155;">
          {content}
        </td></tr>
        <tr><td style="padding:17px 28px;border-top:1px solid #edf0f5;background:#fbfcfe;text-align:center;font-size:12px;line-height:1.5;color:#8793a5;">
          This is an automated message from SocialDesk. Please do not reply to this email.
        </td></tr>
      </table>
    </td></tr>
  </table>
</body>
</html>"""


def send_email(to_email: str, subject: str, html_body: str):    
    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"]    = f"{SMTP_FROM} <{SMTP_EMAIL}>"
        msg["To"]      = to_email
        html_body = _email_document(html_body, preview=subject)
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


def send_admin_reassignment_email(
    to_email: str,
    user_name: str | None,
    previous_admin: dict | None,
    new_admin: dict,
) -> bool:
    """Tell a managed user which admin previously managed them and who does now."""
    def admin_label(admin: dict | None) -> str:
        if not admin:
            return "No admin assigned"
        name = admin.get("name") or admin.get("personal_name")
        email = admin.get("email") or "Email unavailable"
        safe_email = escape_html(str(email))
        if name:
            return f'<span style="font-weight:600;color:#172033">{escape_html(str(name))}</span><br><span style="font-size:13px;color:#64748b">{safe_email}</span>'
        return f'<span style="font-weight:600;color:#172033">{safe_email}</span>'

    safe_user = escape_html((user_name or "").strip() or to_email)
    previous_label = admin_label(previous_admin)
    new_label = admin_label(new_admin)
    html_body = f"""
    <div style="margin:0;padding:32px 16px;background:#f1f5f9;font-family:Arial,Helvetica,sans-serif;color:#172033;">
      <div style="max-width:600px;margin:0 auto;background:#ffffff;border:1px solid #e2e8f0;border-radius:14px;overflow:hidden;">
        <div style="padding:24px 32px;background:#1d4ed8;color:#ffffff;">
          <div style="font-size:12px;font-weight:700;letter-spacing:1px;text-transform:uppercase;opacity:.85;">Social Dashboard</div>
          <h1 style="margin:8px 0 0;font-size:23px;line-height:1.3;">Your assigned admin has changed</h1>
        </div>
        <div style="padding:28px 32px;">
          <p style="margin:0 0 12px;font-size:16px;">Hello {safe_user},</p>
          <p style="margin:0 0 22px;color:#475569;line-height:1.6;">The admin responsible for your account has changed. Here are the assignment details:</p>
          <table role="presentation" style="width:100%;border-collapse:separate;border-spacing:0;border:1px solid #e2e8f0;border-radius:10px;">
            <tr>
              <td style="width:38%;padding:15px 16px;border-bottom:1px solid #e2e8f0;background:#f8fafc;color:#475569;font-size:14px;">Previous admin</td>
              <td style="padding:15px 16px;border-bottom:1px solid #e2e8f0;font-size:14px;line-height:1.5;">{previous_label}</td>
            </tr>
            <tr>
              <td style="padding:15px 16px;background:#eff6ff;color:#1d4ed8;font-size:14px;font-weight:700;">New admin</td>
              <td style="padding:15px 16px;background:#eff6ff;font-size:14px;line-height:1.5;">{new_label}</td>
            </tr>
          </table>
          <p style="margin:22px 0 0;color:#475569;font-size:14px;line-height:1.6;">Your account and connected social accounts remain available as usual.</p>
        </div>
        <div style="padding:16px 32px;border-top:1px solid #e2e8f0;color:#94a3b8;font-size:12px;">This is an automated account update from Social Dashboard.</div>
      </div>
    </div>
    """
    return send_email(
        to_email=to_email,
        subject="Your Social Desk admin has changed",
        html_body=html_body,
    )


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
        <h2 style="color: #2c3e50;">Password reset requested</h2>
        <p>{escape_html(user_email)} requested to reset their password.</p>
        <p><a href="{escape_html(approval_url, quote=True)}"
           style="background: #2563eb; color: white; padding: 10px 18px;
                  text-decoration: none; border-radius: 6px;">Review request</a></p>
        <p>You can approve or reject the request on the review page. If approved,
           the requester will receive a one-time password reset link.</p>
    </div>
    """
    return send_email(
        to_email=admin_email,
        subject="Password reset request approval",
        html_body=html_body,
    )


def send_temporary_password_approval_email(
    admin_email: str,
    user_email: str,
    approval_url: str,
) -> bool:
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: auto;">
        <h2 style="color: #2c3e50;">Temporary password requested</h2>
        <p>{escape_html(user_email)} requested a new temporary password.</p>
        <p><a href="{escape_html(approval_url, quote=True)}"
           style="background: #2563eb; color: white; padding: 10px 18px;
                  text-decoration: none; border-radius: 6px;">Review request</a></p>
        <p>You can approve or reject the request on the review page. If approved,
           the requester will receive a temporary password that expires after 10 minutes.</p>
    </div>
    """
    return send_email(
        to_email=admin_email,
        subject="Temporary password request approval",
        html_body=html_body,
    )


def send_onboarding_credentials_email(
    to_email: str,
    temporary_password: str,
    role: str = "user",
) -> bool:
    platform_url = escape_html(FRONTEND_URL, quote=True)
    account_email = escape_html(to_email)
    role_label = escape_html(role.replace("_", " ").title())
    html_body = f"""<!doctype html>
    <html lang="en">
      <body style="margin:0;padding:32px 12px;background:#f3f6fb;font-family:Arial,Helvetica,sans-serif;color:#172033;">
        <div style="display:none;max-height:0;overflow:hidden;opacity:0;">Your temporary password expires in 10 minutes.</div>
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:560px;margin:0 auto;background:#ffffff;border:1px solid #e5eaf2;border-radius:16px;">
          <tr><td style="padding:26px 32px;border-bottom:1px solid #edf0f5;">
            <table role="presentation" cellspacing="0" cellpadding="0"><tr>
              <td width="48" height="48" align="center" valign="middle" style="width:48px;height:48px;border-radius:50%;background:#ffe14a;color:#172033;font-size:16px;font-weight:bold;">SD</td>
              <td style="padding-left:14px;"><div style="font-size:17px;font-weight:bold;color:#172033;">SocialDesk</div><div style="padding-top:4px;font-size:13px;color:#68758a;">Your account details</div></td>
            </tr></table>
          </td></tr>
          <tr><td style="padding:32px;">
            <div style="display:inline-block;padding:6px 10px;border-radius:20px;background:#eaf4ff;color:#2463a8;font-size:12px;font-weight:bold;">TEMPORARY PASSWORD</div>
            <h1 style="margin:16px 0 10px;font-size:26px;line-height:1.25;color:#172033;">Your temporary password</h1>
            <p style="margin:0 0 22px;font-size:15px;line-height:1.6;color:#536176;">Your SocialDesk account has been created with the position of <strong>{role_label}</strong>.</p>
            <p style="margin:0 0 22px;font-size:15px;line-height:1.6;color:#536176;">Use this temporary password to sign in. It expires in 10 minutes:</p>
            <div style="margin-bottom:12px;padding:14px 18px;border:1px solid #dbe5f2;border-radius:10px;background:#f7f9fc;">
              <div style="margin-bottom:6px;font-size:12px;font-weight:bold;letter-spacing:.5px;color:#68758a;text-transform:uppercase;">Email address</div>
              <div style="font-size:16px;font-weight:bold;line-height:1.5;overflow-wrap:anywhere;color:#172033;">{account_email}</div>
            </div>
            <div style="padding:16px 18px;border:1px solid #dbe5f2;border-radius:10px;background:#f7f9fc;">
              <div style="margin-bottom:7px;font-size:12px;font-weight:bold;letter-spacing:.5px;color:#68758a;text-transform:uppercase;">Temporary password</div>
              <div style="font-family:Consolas,monospace;font-size:18px;font-weight:bold;line-height:1.5;overflow-wrap:anywhere;color:#172033;">{escape_html(temporary_password)}</div>
            </div>
            <p style="margin:20px 0 0;font-size:14px;line-height:1.65;color:#536176;">After you sign in, we’ll verify your email and ask you to choose a new password.</p>
            <p style="margin:24px 0 0;"><a href="{platform_url}" style="display:inline-block;padding:13px 22px;border-radius:8px;background:#2563eb;color:#ffffff;text-decoration:none;font-size:15px;font-weight:bold;">Open SocialDesk</a></p>
            <p style="margin:10px 0 0;font-size:12px;color:#7a8799;">Or copy this link into your browser: <a href="{platform_url}" style="color:#2563eb;word-break:break-all;">{escape_html(FRONTEND_URL)}</a></p>
            <p style="margin:20px 0 0;padding-top:16px;border-top:1px solid #edf0f5;font-size:12px;line-height:1.6;color:#7a8799;">For your security, keep this password private and change it during your first sign-in.</p>
          </td></tr>
        </table>
        <p style="margin:18px auto 0;max-width:560px;text-align:center;font-size:12px;color:#8a95a5;">This message was sent by SocialDesk.</p>
      </body>
    </html>"""
    return send_email(to_email, "Your SocialDesk account credentials", html_body)


def send_onboarding_otp_email(to_email: str, otp: str) -> bool:
    platform_url = escape_html(FRONTEND_URL, quote=True)
    html_body = f"""<!doctype html>
    <html lang="en">
      <body style="margin:0;padding:32px 12px;background:#f3f6fb;font-family:Arial,Helvetica,sans-serif;color:#172033;">
        <div style="display:none;max-height:0;overflow:hidden;opacity:0;">Your SocialDesk verification code expires in 2 minutes.</div>
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:560px;margin:0 auto;background:#ffffff;border:1px solid #e5eaf2;border-radius:16px;">
          <tr><td style="padding:26px 32px;border-bottom:1px solid #edf0f5;">
            <table role="presentation" cellspacing="0" cellpadding="0"><tr>
              <td width="48" height="48" align="center" valign="middle" style="width:48px;height:48px;border-radius:50%;background:#ffe14a;color:#172033;font-size:16px;font-weight:bold;">SD</td>
              <td style="padding-left:14px;"><div style="font-size:17px;font-weight:bold;color:#172033;">SocialDesk</div><div style="padding-top:4px;font-size:13px;color:#68758a;">Email verification</div></td>
            </tr></table>
          </td></tr>
          <tr><td style="padding:32px;">
            <div style="display:inline-block;padding:6px 10px;border-radius:20px;background:#eaf4ff;color:#2463a8;font-size:12px;font-weight:bold;">VERIFY YOUR EMAIL</div>
            <h1 style="margin:16px 0 10px;font-size:26px;line-height:1.25;color:#172033;">One quick check</h1>
            <p style="margin:0 0 22px;font-size:15px;line-height:1.6;color:#536176;">Enter this verification code in SocialDesk to confirm your email address.</p>
            <div style="padding:18px;border:1px solid #dbe5f2;border-radius:10px;background:#f7f9fc;text-align:center;">
              <div style="font-family:Consolas,monospace;font-size:30px;font-weight:bold;letter-spacing:8px;color:#172033;">{escape_html(otp)}</div>
            </div>
            <p style="margin:18px 0 0;text-align:center;font-size:14px;color:#536176;">This code expires in <strong style="color:#172033;">2 minutes</strong>.</p>
            <p style="margin:24px 0 0;text-align:center;"><a href="{platform_url}" style="display:inline-block;padding:13px 22px;border-radius:8px;background:#2563eb;color:#ffffff;text-decoration:none;font-size:15px;font-weight:bold;">Continue to SocialDesk</a></p>
            <p style="margin:10px 0 0;text-align:center;font-size:12px;color:#7a8799;">Or copy this link: <a href="{platform_url}" style="color:#2563eb;word-break:break-all;">{escape_html(FRONTEND_URL)}</a></p>
            <p style="margin:22px 0 0;padding-top:16px;border-top:1px solid #edf0f5;font-size:12px;line-height:1.6;color:#7a8799;">If you didn’t request this code, you can safely ignore this email. Never share your verification code with anyone.</p>
          </td></tr>
        </table>
        <p style="margin:18px auto 0;max-width:560px;text-align:center;font-size:12px;color:#8a95a5;">This message was sent by SocialDesk.</p>
      </body>
    </html>"""
    return send_email(to_email, "Your SocialDesk verification code", html_body)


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
    published_at: str,
    published_urls: dict | None = None,
):
    
    platforms_text = _format_platforms(platforms)
    published_urls = published_urls or {}
    platform_labels = {
        "facebook": "Facebook",
        "instagram": "Instagram",
        "linkedin": "LinkedIn",
    }
    platform_links = "".join(
        f'<p style="margin: 20px 0;"><a href="{escape_html(published_urls[platform], quote=True)}" '
        'style="display: inline-block; background: #2563eb; color: #ffffff; '
        'padding: 12px 18px; border-radius: 6px; text-decoration: none; '
        f'font-weight: bold;">View post on {platform_labels.get(platform, escape_html(platform.title()))}</a></p>'
        for platform in platforms
        if platform in published_urls and published_urls[platform]
    )

    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: auto;">

        <h2 style="color: #27ae60;">✅ Your post is live!</h2>

        <div style="background: #f4f4f4; padding: 15px; border-radius: 8px; margin: 20px 0;">
            <p><strong>📝 Content:</strong> {escape_html(post_content or "")}</p>
            <p><strong>📱 Published on:</strong> {escape_html(platforms_text)}</p>
            <p><strong>🕐 Published at:</strong> {escape_html(published_at or "")}</p>
        </div>

        <p>Your post has been successfully published. Check your social accounts to see it live.</p>
        {platform_links}

    </div>
    """

    return send_email(
        to_email=to_email,
        subject="✅ Your post is now live!",
        html_body=html_body
    )


def send_admin_post_published_email(
    to_email: str,
    user_email: str,
    post_content: str,
    platforms: list,
    published_at: str,
    published_urls: dict | None = None,
):
    """Tell the assigned admin that a user's post is live."""
    published_urls = published_urls or {}
    platform_labels = {
        "facebook": "Facebook",
        "instagram": "Instagram",
        "linkedin": "LinkedIn",
    }
    platform_links = "".join(
        f'<p style="margin: 20px 0;"><a href="{escape_html(published_urls[platform], quote=True)}" '
        'style="display: inline-block; background: #2563eb; color: #ffffff; '
        'padding: 12px 18px; border-radius: 6px; text-decoration: none; '
        f'font-weight: bold;">View post on {platform_labels.get(platform, escape_html(platform.title()))}</a></p>'
        for platform in platforms
        if platform in published_urls and published_urls[platform]
    )
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: auto;">
        <h2 style="color: #27ae60;">A user's post is live</h2>
        <div style="background: #f4f4f4; padding: 15px; border-radius: 8px; margin: 20px 0;">
            <p><strong>User:</strong> {escape_html(user_email or "")}</p>
            <p><strong>Content:</strong> {escape_html(post_content or "")}</p>
            <p><strong>Published on:</strong> {escape_html(_format_platforms(platforms))}</p>
            <p><strong>Published at:</strong> {escape_html(published_at or "")}</p>
        </div>
        {platform_links}
    </div>
    """
    return send_email(
        to_email=to_email,
        subject="A user's post is now live",
        html_body=html_body,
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
            <p><strong>📝 Content:</strong> {escape_html(post_content or "")}</p>
            <p><strong>📱 Failed on:</strong> {escape_html(platforms_text)}</p>
            <p><strong>⚠️ Reason:</strong> {escape_html(error or "")}</p>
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
            <p><strong>📝 Content:</strong> {escape_html(post_content or "")}</p>
            <p><strong>🕐 Was scheduled for:</strong> {escape_html(scheduled_at or "")}</p>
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
        email_heading = "New Post Submitted - Admin Approval Required"
        status_html = (
            "<p><strong>Post Status:</strong> Pending Admin Review.</p>"
            "<p>The user submitted this post for your approval. "
            "Approve it to publish at the scheduled time.</p>"
        )
        email_subject = f"Post Submitted - Admin Approval Required: {subject_title}"

    decision_actions = (
        f'<p style="margin: 20px 0;">'
        f'<a href="{escape_html(approve_url, quote=True)}" '
        f'style="background:#27ae60;color:white;padding:10px 18px;text-decoration:none;border-radius:6px;margin-right:10px;">Approve</a>'
        f'<a href="{escape_html(reject_url, quote=True)}" '
        f'style="background:#e74c3c;color:white;padding:10px 18px;text-decoration:none;border-radius:6px;">Reject</a>'
        f'</p>'
        if decision_ready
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


def send_superadmin_approval_email(
    to_email: str,
    post_content: str,
    platforms: list,
    scheduled_at: str,
    approve_url: str,
    reject_url: str,
    user_email: str,
    post_url: str = "",
    title: str | None = None,
):
    safe_title = escape_html(" ".join((title or "").split()) or "Admin post approval required")
    safe_user_email = escape_html(user_email)
    safe_platforms = escape_html(_format_platforms(platforms))
    safe_scheduled_at = escape_html(scheduled_at)
    safe_content = escape_html(post_content or "")
    body = f"""
    <div style="font-family:Arial,sans-serif;max-width:600px;margin:auto">
      <h2>Admin post requires your approval</h2>
      <p><strong>{safe_title}</strong></p>
      <p>Submitted by <strong>{safe_user_email}</strong>.</p>
      <p>{safe_content[:4000]}</p>
      <p><strong>Scheduled:</strong> {safe_scheduled_at}<br>
         <strong>Platforms:</strong> {safe_platforms}</p>
      <p>
        <a href="{escape_html(approve_url, quote=True)}" style="background:#15803d;color:white;padding:10px 18px;text-decoration:none;border-radius:6px;margin-right:10px">Approve post</a>
        <a href="{escape_html(reject_url, quote=True)}" style="background:#b91c1c;color:white;padding:10px 18px;text-decoration:none;border-radius:6px">Reject post</a>
      </p>
      {f'<p><a href="{escape_html(post_url, quote=True)}">Review post in dashboard</a></p>' if post_url else ''}
      <p>This approval link can be used once.</p>
    </div>
    """
    return send_email(to_email, f"Admin post approval required: {safe_title}", body)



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
