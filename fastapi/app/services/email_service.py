import os
import logging
from typing import List

from fastapi import HTTPException
from fastapi_mail import FastMail, MessageSchema, ConnectionConfig
from pydantic import EmailStr

logger = logging.getLogger(__name__)


def _mail_config() -> ConnectionConfig:
    username = os.getenv("MAIL_USERNAME", "").strip()
    password = os.getenv("MAIL_PASSWORD", "").strip()
    mail_from = os.getenv("MAIL_FROM", "").strip() or username
    if not username or not password or not mail_from:
        raise HTTPException(
            status_code=503,
            detail="Mail is not configured. Set MAIL_USERNAME, MAIL_PASSWORD, and MAIL_FROM.",
        )
    return ConnectionConfig(
        MAIL_USERNAME=username,
        MAIL_PASSWORD=password,
        MAIL_FROM=mail_from,
        MAIL_PORT=int(os.getenv("MAIL_PORT", "587")),
        MAIL_SERVER=os.getenv("MAIL_SERVER", "smtp.gmail.com"),
        MAIL_STARTTLS=True,
        MAIL_SSL_TLS=False,
        USE_CREDENTIALS=True,
    )


def _admin_recipients() -> List[str]:
    admin = os.getenv("MAIL_ADMIN", "").strip() or os.getenv("MAIL_FROM", "").strip()
    if not admin:
        raise HTTPException(
            status_code=503,
            detail="Mail admin recipient is not configured. Set MAIL_ADMIN or MAIL_FROM.",
        )
    return [admin]


async def send_email(email: EmailStr, subject: str, body: str):
    try:
        message = MessageSchema(
            subject=subject,
            recipients=[email],
            body=body,
            subtype="plain",
        )
        fm = FastMail(_mail_config())
        await fm.send_message(message)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to send email: %s", e)
        raise HTTPException(status_code=500, detail="Failed to send email")


async def send_contact_email(user_email: EmailStr, subject: str, body: str):
    try:
        message = MessageSchema(
            subject=subject,
            recipients=_admin_recipients(),
            body=body,
            subtype="plain",
            headers={"Reply-To": user_email},
        )
        fm = FastMail(_mail_config())
        await fm.send_message(message)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Failed to send contact email: %s", e)
        raise HTTPException(status_code=500, detail="Failed to send email")
