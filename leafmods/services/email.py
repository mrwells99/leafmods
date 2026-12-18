import requests
import os
import hashlib
import secrets
import datetime as dt
from flask import current_app


SMTP_HOST = os.getenv("SMTP_HOST")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER")
SMTP_PASS = os.getenv("SMTP_PASS")
BASE_URL = os.getenv("BASE_URL", "http://localhost:5000")
SITE_NAME = os.getenv("SITE_NAME", "LeafMods")


def send_email_mailjet_api(to_addr: str, subject: str, html_body: str, text_body: str = None,
                          reply_to: str = "no.reply@leafmods.com") -> bool:
    """Send email via Mailjet HTTP API - no SMTP ports needed"""
    
    api_key = os.getenv("MAILJET_API_KEY")
    secret_key = os.getenv("MAILJET_SECRET_KEY")
    
    if not api_key or not secret_key:
        current_app.logger.error("❌ Mailjet API keys not set!")
        return False
    
    try:
        current_app.logger.info(f"🔄 Sending email via Mailjet API to {to_addr}")
        
        payload = {
            "Messages": [
                {
                    "From": {
                        "Email": reply_to,
                        "Name": SITE_NAME
                    },
                    "To": [
                        {
                            "Email": to_addr,
                            "Name": to_addr.split('@')[0]
                        }
                    ],
                    "Subject": subject,
                    "TextPart": text_body or "Please view this message in an HTML-capable client.",
                    "HTMLPart": html_body,
                    "ReplyTo": {
                        "Email": reply_to,
                        "Name": SITE_NAME
                    }
                }
            ]
        }
        
        response = requests.post(
            "https://api.mailjet.com/v3.1/send",
            json=payload,
            auth=(api_key, secret_key),
            timeout=30
        )
        
        if response.status_code == 200:
            current_app.logger.info("✅ Email sent successfully via Mailjet API!")
            return True
        else:
            current_app.logger.error(f"❌ Mailjet API error: {response.status_code} - {response.text}")
            return False
            
    except Exception as e:
        current_app.logger.error(f"❌ Error sending email via Mailjet: {e}")
        return False

send_email = send_email_mailjet_api


def make_verification_token():
    raw = secrets.token_urlsafe(32)                         # send to user
    hashed = hashlib.sha256(raw.encode()).hexdigest()       # store in DB
    return raw, hashed

def verification_link_pending(pending_id: int, raw_token: str):
    return f"{BASE_URL}/verify-pending?pid={pending_id}&token={raw_token}"

def send_verification_email_pending(pending_row) -> bool:
    from db import get_db_connection
    raw, hashed = make_verification_token()
    now = dt.datetime.utcnow()
    expires = now + dt.timedelta(hours=24)

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        """
        UPDATE pending_registrations
        SET token_hash=%s, sent_at=%s, expires_at=%s
        WHERE id=%s
        """,
        (hashed, now, expires, pending_row["id"]),
    )
    conn.commit()
    conn.close()

    link = verification_link_pending(pending_row["id"], raw)
    subject = f"Verify your {SITE_NAME} email"
    html = f"""
    <div style="font-family:system-ui,-apple-system,Segoe UI,Roboto">
      <h2>Verify your email</h2>
      <p>Hi {pending_row['username']}, click the button below to verify your address for {SITE_NAME}.</p>
      <p><a href="{link}" style="background:#10b981;color:#fff;padding:10px 16px;border-radius:8px;text-decoration:none;">Verify email</a></p>
      <p>If the button doesn’t work, paste this URL into your browser:</p>
      <code>{link}</code>
      <p>This link expires in 24 hours.</p>
      <hr><small>Replies go to Admin@leafmods.com</small>
    </div>
    """
    ok = send_email(pending_row["email"], subject, html, text_body=f"Verify your email: {link}\n(Expires in 24 hours)")
    if not ok:
        current_app.logger.warning("Verification email queued but SMTP send failed. User may need to use Resend.")
    return ok
