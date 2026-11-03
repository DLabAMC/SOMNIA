"""
app/services/email_service.py — send_email / send_contact_email 유닛 테스트
FastMail은 AsyncMock으로 모킹하여 실제 SMTP 없이 실행 가능.
"""
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from fastapi import HTTPException


# ── send_email ────────────────────────────────────────────────────────────────

class TestSendEmail:

    @pytest.mark.asyncio
    async def test_sends_successfully(self):
        """FastMail.send_message 가 정상 호출되는지 확인."""
        from app.services.email_service import send_email

        with patch("app.services.email_service.FastMail") as MockFastMail:
            mock_fm = AsyncMock()
            MockFastMail.return_value = mock_fm

            await send_email("user@example.com", "Test Subject", "Test Body")

        mock_fm.send_message.assert_called_once()

    @pytest.mark.asyncio
    async def test_raises_500_on_smtp_exception(self):
        """FastMail.send_message 예외 시 500 HTTPException 발생."""
        from app.services.email_service import send_email

        with patch("app.services.email_service.FastMail") as MockFastMail:
            mock_fm = AsyncMock()
            mock_fm.send_message.side_effect = Exception("SMTP connection failed")
            MockFastMail.return_value = mock_fm

            with pytest.raises(HTTPException) as exc_info:
                await send_email("user@example.com", "Subject", "Body")

        assert exc_info.value.status_code == 500

    @pytest.mark.asyncio
    async def test_exception_detail_message(self):
        """예외 발생 시 detail이 'Failed to send email' 인지 확인."""
        from app.services.email_service import send_email

        with patch("app.services.email_service.FastMail") as MockFastMail:
            mock_fm = AsyncMock()
            mock_fm.send_message.side_effect = Exception("error")
            MockFastMail.return_value = mock_fm

            with pytest.raises(HTTPException) as exc_info:
                await send_email("user@example.com", "Subject", "Body")

        assert exc_info.value.detail == "Failed to send email"

    @pytest.mark.asyncio
    async def test_message_schema_recipients(self):
        """MessageSchema 의 recipients 가 전달한 email 주소인지 확인."""
        from app.services.email_service import send_email

        with patch("app.services.email_service.FastMail") as MockFastMail, \
             patch("app.services.email_service.MessageSchema") as MockSchema:

            mock_fm = AsyncMock()
            MockFastMail.return_value = mock_fm
            MockSchema.return_value = MagicMock()

            await send_email("target@example.com", "Hello", "World")

        call_kwargs = MockSchema.call_args[1]
        assert call_kwargs["recipients"] == ["target@example.com"]

    @pytest.mark.asyncio
    async def test_message_schema_subject(self):
        """MessageSchema 의 subject 필드가 전달한 값인지 확인."""
        from app.services.email_service import send_email

        with patch("app.services.email_service.FastMail") as MockFastMail, \
             patch("app.services.email_service.MessageSchema") as MockSchema:

            mock_fm = AsyncMock()
            MockFastMail.return_value = mock_fm
            MockSchema.return_value = MagicMock()

            await send_email("user@example.com", "My Subject", "Body text")

        call_kwargs = MockSchema.call_args[1]
        assert call_kwargs["subject"] == "My Subject"


# ── send_contact_email ────────────────────────────────────────────────────────

class TestSendContactEmail:

    @pytest.mark.asyncio
    async def test_sends_successfully(self):
        """FastMail.send_message 가 정상 호출되는지 확인."""
        from app.services.email_service import send_contact_email

        with patch("app.services.email_service.FastMail") as MockFastMail:
            mock_fm = AsyncMock()
            MockFastMail.return_value = mock_fm

            await send_contact_email("user@example.com", "Inquiry", "Hello")

        mock_fm.send_message.assert_called_once()

    @pytest.mark.asyncio
    async def test_recipients_is_admin_email(self):
        """send_contact_email 은 MAIL_ADMIN(또는 MAIL_FROM)으로 전송."""
        import os
        from app.services.email_service import send_contact_email

        expected = os.environ.get("MAIL_ADMIN") or os.environ.get("MAIL_FROM")

        with patch("app.services.email_service.FastMail") as MockFastMail, \
             patch("app.services.email_service.MessageSchema") as MockSchema:

            mock_fm = AsyncMock()
            MockFastMail.return_value = mock_fm
            MockSchema.return_value = MagicMock()

            await send_contact_email("user@example.com", "Inquiry", "Hello")

        call_kwargs = MockSchema.call_args[1]
        assert call_kwargs["recipients"] == [expected]

    @pytest.mark.asyncio
    async def test_reply_to_header_set_to_user_email(self):
        """Reply-To 헤더가 사용자 이메일로 설정되는지 확인."""
        from app.services.email_service import send_contact_email

        with patch("app.services.email_service.FastMail") as MockFastMail, \
             patch("app.services.email_service.MessageSchema") as MockSchema:

            mock_fm = AsyncMock()
            MockFastMail.return_value = mock_fm
            MockSchema.return_value = MagicMock()

            await send_contact_email("user@example.com", "Inquiry", "Hello")

        call_kwargs = MockSchema.call_args[1]
        assert call_kwargs["headers"]["Reply-To"] == "user@example.com"

    @pytest.mark.asyncio
    async def test_raises_500_on_smtp_exception(self):
        """FastMail.send_message 예외 시 500 HTTPException 발생."""
        from app.services.email_service import send_contact_email

        with patch("app.services.email_service.FastMail") as MockFastMail:
            mock_fm = AsyncMock()
            mock_fm.send_message.side_effect = Exception("Connection failed")
            MockFastMail.return_value = mock_fm

            with pytest.raises(HTTPException) as exc_info:
                await send_contact_email("user@example.com", "Subject", "Body")

        assert exc_info.value.status_code == 500

    @pytest.mark.asyncio
    async def test_exception_detail_message(self):
        """예외 발생 시 detail이 'Failed to send email' 인지 확인."""
        from app.services.email_service import send_contact_email

        with patch("app.services.email_service.FastMail") as MockFastMail:
            mock_fm = AsyncMock()
            mock_fm.send_message.side_effect = Exception("error")
            MockFastMail.return_value = mock_fm

            with pytest.raises(HTTPException) as exc_info:
                await send_contact_email("user@example.com", "Subject", "Body")

        assert exc_info.value.detail == "Failed to send email"
