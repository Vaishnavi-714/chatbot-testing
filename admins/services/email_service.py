"""SendGrid email service for form submission notifications."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from functools import lru_cache
from html import escape
from pathlib import Path
from typing import Optional

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class EmailSettings:
    api_key: str
    from_email: str
    from_name: str
    admin_emails: tuple[str, ...]


@lru_cache(maxsize=1)
def _load_project_dotenv() -> None:
    """Load project .env for direct imports outside chatbot.config."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return

    env_path = Path(__file__).resolve().parents[2] / ".env"
    if env_path.exists():
        load_dotenv(env_path, override=False)


def _get_settings() -> EmailSettings:
    _load_project_dotenv()
    admin_emails = tuple(
        email.strip()
        for email in os.getenv("SENDGRID_ADMIN_DEFAULT_EMAILS", "info@technossus.com").split(",")
        if email.strip()
    )
    return EmailSettings(
        api_key=os.getenv("SENDGRID_API_KEY", "").strip(),
        from_email=os.getenv("SENDGRID_FROM_EMAIL", "noreply@technossus.com").strip(),
        from_name=os.getenv("SENDGRID_FROM_NAME", "Technossus Website").strip(),
        admin_emails=admin_emails,
    )


def _get_client(api_key: str):  # type: ignore[return]
    """Return an initialized SendGrid client, or raise if configuration is missing."""
    if not api_key:
        raise RuntimeError(
            "SENDGRID_API_KEY environment variable is not set. "
            "Email notifications are disabled."
        )
    try:
        from sendgrid import SendGridAPIClient  # type: ignore[import-untyped]
    except ImportError as exc:
        raise RuntimeError(
            "sendgrid package is not installed. Run: pip install sendgrid==6.11.0"
        ) from exc
    return SendGridAPIClient(api_key)


def _value(form_data: dict, key: str, default: str = "N/A") -> str:
    value = form_data.get(key)
    if value is None or value == "":
        return default
    return str(value)


def _html(value: str) -> str:
    return escape(value, quote=False)


def _attr(value: str) -> str:
    return escape(value, quote=True)


def _build_admin_notification(form_data: dict) -> dict:
    """Build the admin notification email payload."""
    form_type = _value(form_data, "form_type", "Unknown")
    full_name = _value(form_data, "full_name")
    email_id = _value(form_data, "email_id")
    phone = _value(form_data, "phone_number")
    is_career_form = form_type.lower() == "careers"
    heading = (
        "Careers Form Submission"
        if is_career_form
        else "Contact Us Form Submission"
    )

    subject = f"[Technossus] {heading} from {full_name}"

    rows = [
        ("Full Name", _html(full_name)),
        ("Email", f'<a href="mailto:{_attr(email_id)}">{_html(email_id)}</a>'),
        ("Phone", _html(phone)),
    ]

    if is_career_form:
        location = _value(form_data, "location")
        function = _value(form_data, "function")
        rows.extend([
            ("Location", _html(location)),
            ("Function", _html(function)),
        ])
        file_path_val = form_data.get("file_path")
        if file_path_val:
            file_name = os.path.basename(file_path_val)
            rows.append(("Attached Resume", _html(file_name)))
    else:
        area_of_interest = _value(form_data, "area_of_interest")
        how_can_we_help = _value(form_data, "how_can_we_help_you")
        rows.extend([
            ("Area of Interest", _html(area_of_interest)),
            ("How Can We Help", _html(how_can_we_help)),
        ])

    table_rows_html = ""
    for idx, (label, val) in enumerate(rows):
        bg = ' style="background:#fff;"' if idx % 2 == 1 else ""
        table_rows_html += f"""
          <tr{bg}><td style="padding: 8px 4px; color: #666; width: 40%;"><strong>{label}</strong></td>
              <td style="padding: 8px 4px;">{val}</td></tr>"""

    html_body = f"""
    <html>
    <body style="font-family: Arial, sans-serif; color: #333; max-width: 600px; margin: 0 auto;">
      <div style="background-color: #003366; padding: 20px; text-align: center;">
        <h1 style="color: #ffffff; margin: 0;">{_html(heading)}</h1>
        <p style="color: #ccddee; margin: 5px 0 0;">Technossus Website</p>
      </div>
      <div style="padding: 24px; background: #f9f9f9; border: 1px solid #e0e0e0;">
        <table style="width: 100%; border-collapse: collapse;">
          <tr><td colspan="2" style="padding: 8px 0; border-bottom: 2px solid #003366;">
            <strong style="color: #003366; font-size: 16px;">Form Type: {_html(form_type)}</strong>
          </td></tr>
          {table_rows_html}
        </table>
      </div>
      <div style="padding: 16px; background: #eef2f7; text-align: center; font-size: 12px; color: #999;">
        This is an automated notification from the Technossus website.
      </div>
    </body>
    </html>
    """

    text_body = f"New {form_type} Form Submission\n\n"
    for label, val in rows:
        if label == "Email":
            val = email_id
        text_body += f"{label:<18}: {val}\n"

    return {"subject": subject, "html_body": html_body, "text_body": text_body}


def _has_logo() -> bool:
    logo_path = Path(__file__).resolve().parents[2] / "uploads" / "logo.png"
    return logo_path.exists() and logo_path.is_file()


def _build_confirmation_email(form_data: dict) -> dict:
    """Build the submitter confirmation email; content varies by form_type."""
    full_name = _value(form_data, "full_name", "there")
    first_name = full_name.split()[0] if full_name else "there"
    form_type = _value(form_data, "form_type", "")

    is_career = form_type.lower() == "careers"

    logo_img_html = ""
    if _has_logo():
        logo_img_html = '<br/><img src="cid:logo_img" alt="Technossus Logo" style="display: block; margin-top: 15px; max-width: 150px; height: auto;" />'

    if is_career:
        subject = "Thank You for Your Interest in Careers at Technossus"
        html_body = f"""
    <html>
    <body style="font-family: Arial, sans-serif; color: #333; max-width: 600px; margin: 0 auto; padding: 20px; line-height: 1.6;">
      <div style="background: #ffffff; border: 1px solid #e0e0e0; border-radius: 8px; padding: 32px; box-shadow: 0 4px 12px rgba(0,0,0,0.05);">
        <p style="margin-top: 0; margin-bottom: 20px; font-size: 16px;">Dear {_html(first_name)},</p>
        <p style="margin-bottom: 20px; font-size: 15px; color: #333;">Thank you for your interest in career opportunities at Technossus. We have successfully received your application and resume.</p>
        <p style="margin-bottom: 20px; font-size: 15px; color: #333;">Our Talent Acquisition team will review your profile against current and upcoming opportunities. We will get in touch with you regarding the next steps in the hiring process.</p>
        <p style="margin-top: 28px; margin-bottom: 0; font-size: 15px; color: #333; line-height: 1.5;">
          Warm regards,<br/>
          Talent Acquisition Team<br/>
          {logo_img_html}
        </p>
      </div>
      <div style="padding: 16px; text-align: center; font-size: 12px; color: #999;">
        &copy; Technossus &nbsp;|&nbsp;
        <a href="https://www.technossus.com" style="color: #666; text-decoration: none;">www.technossus.com</a>
      </div>
    </body>
    </html>
    """
        text_body = (
            f"Dear {first_name},\n\n"
            "Thank you for your interest in career opportunities at Technossus.\n"
            "We have successfully received your application and resume.\n\n"
            "Our Talent Acquisition team will review your profile against "
            "current and upcoming opportunities. We will get in touch with you regarding "
            "the next steps in the hiring process.\n\n"
            "Warm regards,\n"
            "Talent Acquisition Team\n"
            "Technossus"
        )
    else:
        subject = "Thank You for Contacting Technossus"
        html_body = f"""
    <html>
    <body style="font-family: Arial, sans-serif; color: #333; max-width: 600px; margin: 0 auto; padding: 20px; line-height: 1.6;">
      <div style="background: #ffffff; border: 1px solid #e0e0e0; border-radius: 8px; padding: 32px; box-shadow: 0 4px 12px rgba(0,0,0,0.05);">
        <p style="margin-top: 0; margin-bottom: 20px; font-size: 16px;">Dear {_html(first_name)},</p>
        <p style="margin-bottom: 20px; font-size: 15px; color: #333;">Thank you for reaching out to Technossus.</p>
        <p style="margin-bottom: 20px; font-size: 15px; color: #333;">We have received your enquiry and appreciate your interest in partnering with us. Our team will review the details shared and connect with you shortly to better understand your requirements and explore how we can support your business objectives.</p>
        <p style="margin-bottom: 20px; font-size: 15px; color: #333;">We look forward to the opportunity to work with you.</p>
        <p style="margin-top: 28px; margin-bottom: 0; font-size: 15px; color: #333; line-height: 1.5;">
          Warm regards,<br/>
          Team Technossus<br/>
          <span style="color: #666; font-style: italic; font-size: 14px;">Transforming ideas into measurable business outcomes</span>
          {logo_img_html}
        </p>
      </div>
      <div style="padding: 16px; text-align: center; font-size: 12px; color: #999;">
        &copy; Technossus &nbsp;|&nbsp;
        <a href="https://www.technossus.com" style="color: #666; text-decoration: none;">www.technossus.com</a>
      </div>
    </body>
    </html>
    """
        text_body = (
            f"Dear {first_name},\n\n"
            "Thank you for reaching out to Technossus.\n\n"
            "We have received your enquiry and appreciate your interest in partnering "
            "with us. Our team will review the details shared and connect with you "
            "shortly to better understand your requirements and explore how we can "
            "support your business objectives.\n\n"
            "We look forward to the opportunity to work with you.\n\n"
            "Warm regards,\n"
            "Team Technossus\n"
            "Transforming ideas into measurable business outcomes"
        )

    return {"subject": subject, "html_body": html_body, "text_body": text_body}


def _send_email(
    client,
    settings: EmailSettings,
    to_email: str,
    to_name: Optional[str],
    subject: str,
    html_body: str,
    text_body: str,
    file_path: Optional[str] = None,
) -> None:
    """Send a single email via SendGrid."""
    from sendgrid.helpers.mail import Content, Email, Mail, To  # type: ignore[import-untyped]

    message = Mail(
        from_email=Email(settings.from_email, settings.from_name),
        to_emails=To(to_email, to_name),
        subject=subject,
        html_content=Content("text/html", html_body),
    )
    message.add_content(Content("text/plain", text_body))

    if "cid:logo_img" in html_body:
        logo_path = Path(__file__).resolve().parents[2] / "uploads" / "logo.png"
        if logo_path.exists() and logo_path.is_file():
            try:
                import base64
                from sendgrid.helpers.mail import Attachment, FileContent, FileName, FileType, Disposition, ContentId
                with open(logo_path, "rb") as f:
                    encoded_file = base64.b64encode(f.read()).decode()
                attachment = Attachment(
                    FileContent(encoded_file),
                    FileName("logo.png"),
                    FileType("image/png"),
                    Disposition("inline"),
                    ContentId("logo_img"),
                )
                message.add_attachment(attachment)
            except Exception as e:
                LOGGER.error("Failed to add logo inline attachment: %s", e, exc_info=True)

    if file_path:
        import base64
        import mimetypes
        from sendgrid.helpers.mail import Attachment, FileContent, FileName, FileType, Disposition

        path = Path(file_path)
        if path.exists() and path.is_file():
            try:
                with open(path, "rb") as f:
                    data = f.read()
                encoded_file = base64.b64encode(data).decode()
                file_name = path.name
                mime_type, _ = mimetypes.guess_type(str(path))
                if mime_type is None:
                    mime_type = "application/octet-stream"

                attachment = Attachment(
                    FileContent(encoded_file),
                    FileName(file_name),
                    FileType(mime_type),
                    Disposition("attachment"),
                )
                message.add_attachment(attachment)
            except Exception as e:
                LOGGER.error("Failed to add attachment %s to email: %s", file_path, e, exc_info=True)

    response = client.send(message)
    status_code = response.status_code
    if status_code not in (200, 201, 202):
        raise RuntimeError(
            f"SendGrid returned unexpected status {status_code} for recipient {to_email}"
        )
    message_id = response.headers.get("X-Message-Id") or response.headers.get("x-message-id")
    LOGGER.info(
        "Email accepted by SendGrid: to=%s subject=%s status=%s message_id=%s",
        to_email,
        subject,
        status_code,
        message_id or "unavailable",
    )


def get_recipient_emails(form_data: dict) -> list[str]:
    _load_project_dotenv()
    form_type = str(form_data.get("form_type", "")).strip().lower()
    region = str(form_data.get("region", "")).strip().lower()
    if form_type in ("careers", "career", "carreer"):
        env_val = os.getenv("SENDGRID_HR_EMAILS", "technossushr@yopmail.com,puja.kumari@technossus.com")
    elif form_type.replace(" ", "") == "contactus":
        if region == "uk":
            env_val = os.getenv("SENDGRID_SALES_UK_EMAILS", "salesuk@yopmail.com,puja.kumari@technossus.com")
        elif region == "us":
            env_val = os.getenv("SENDGRID_SALES_US_EMAILS", "salesus@yopmail.com,puja.kumari@technossus.com")
        else:
            env_val = os.getenv("SENDGRID_SALES_OTHERS_EMAILS", "salesall@yopmail.com,puja.kumari@technossus.com")
    else:
        env_val = os.getenv("SENDGRID_ADMIN_DEFAULT_EMAILS", "info@technossus.com")
    return [email.strip() for email in env_val.split(",") if email.strip()]


def send_form_submission_emails(form_data: dict) -> None:
    """
    Send emails after a successful form submission.

    Failures are logged but do not raise; email delivery should never cause
    the form submission API to return an error.
    """
    settings = _get_settings()
    try:
        client = _get_client(settings.api_key)
    except RuntimeError as exc:
        LOGGER.warning("Email notifications skipped: %s", exc)
        return

    recipient_emails = get_recipient_emails(form_data)
    if not recipient_emails:
        LOGGER.warning("No recipient emails configured; admin notification skipped")
    else:
        LOGGER.info("Sending admin form notification to: %s", ", ".join(recipient_emails))
        admin_payload = _build_admin_notification(form_data)

        form_type = str(form_data.get("form_type", "")).strip().lower()
        file_path_val = form_data.get("file_path")
        is_careers = form_type in ("careers", "career", "carreer")

        resolved_path = None
        if is_careers and file_path_val:
            cleaned_path = file_path_val
            if cleaned_path.startswith("/"):
                cleaned_path = cleaned_path[1:]
            candidate = Path(cleaned_path)
            if candidate.exists() and candidate.is_file():
                resolved_path = candidate
            else:
                candidate = Path(file_path_val)
                if candidate.exists() and candidate.is_file():
                    resolved_path = candidate

        for admin_email in recipient_emails:
            try:
                _send_email(
                    client,
                    settings=settings,
                    to_email=admin_email,
                    to_name="Technossus Team",
                    subject=admin_payload["subject"],
                    html_body=admin_payload["html_body"],
                    text_body=admin_payload["text_body"],
                    file_path=str(resolved_path) if resolved_path else None,
                )
            except Exception as exc:  # noqa: BLE001
                LOGGER.error(
                    "Failed to send admin notification to %s: %s",
                    admin_email,
                    exc,
                    exc_info=True,
                )

    submitter_email = form_data.get("email_id")
    if not submitter_email:
        LOGGER.warning("Submitter confirmation skipped: form row has no email_id")
        return

    confirm_payload = _build_confirmation_email(form_data)
    try:
        _send_email(
            client,
            settings=settings,
            to_email=str(submitter_email),
            to_name=form_data.get("full_name"),
            subject=confirm_payload["subject"],
            html_body=confirm_payload["html_body"],
            text_body=confirm_payload["text_body"],
        )
    except Exception as exc:  # noqa: BLE001
        LOGGER.error("Failed to send confirmation to %s: %s", submitter_email, exc, exc_info=True)
