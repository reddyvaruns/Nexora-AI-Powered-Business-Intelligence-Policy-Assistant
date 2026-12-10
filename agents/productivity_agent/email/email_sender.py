"""email_sender.py - send the approved email over SMTP (STARTTLS on 587, SSL on 465)."""
import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid


class EmailSendError(Exception):
    pass


def send_email(to: list[str], subject: str, body: str, cc: list[str] | None = None, attachments: list[dict] | None = None) -> dict:
    cc = cc or []
    recipients = to + cc
    user = os.getenv("SMTP_EMAIL") or os.getenv("SMTP_USER")
    password = os.getenv("SMTP_PASSWORD")
    sender = os.getenv("EMAIL_FROM") or user

    if os.getenv("EMAIL_DRY_RUN", "").strip().lower() in ("1", "true", "yes"):
        return {"sent": False, "dry_run": True, "recipients": recipients}
    if not (user and password and sender):
        raise EmailSendError("SMTP_EMAIL / SMTP_PASSWORD are not set in .env")

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid()
    msg.set_content(body)
    for attachment in attachments or []:
        msg.add_attachment(
            attachment["data"],
            maintype=attachment["maintype"],
            subtype=attachment["subtype"],
            filename=attachment["filename"],
        )

    host = os.getenv("SMTP_SERVER") or os.getenv("SMTP_HOST", "smtp.gmail.com")
    port = int(os.getenv("SMTP_PORT", 587))
    ctx = ssl.create_default_context()
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=30, context=ctx) as smtp:
                smtp.login(user, password)
                smtp.send_message(msg, to_addrs=recipients)
        else:
            with smtplib.SMTP(host, port, timeout=30) as smtp:
                smtp.starttls(context=ctx)
                smtp.login(user, password)
                smtp.send_message(msg, to_addrs=recipients)
    except (smtplib.SMTPException, OSError, ValueError) as e:
        raise EmailSendError(str(e)) from e
    return {"sent": True, "dry_run": False, "message_id": msg["Message-ID"], "recipients": recipients}


def send_node(state: dict) -> dict:
    try:
        info = send_email(state["to"], state["subject"], state["body"], state.get("cc"))
    except EmailSendError as e:
        return {"status": "failed", "result": f"Sending failed, the email was NOT sent: {e}"}
    names = ", ".join(info["recipients"])
    if info["dry_run"]:
        return {"status": "dry_run", "result": f"DRY RUN: the email was approved but not actually sent (would go to {names})."}
    return {"status": "sent", "result": f"Email sent to {names}."}
