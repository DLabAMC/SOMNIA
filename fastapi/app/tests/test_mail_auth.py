"""
Integration Tests — POST /auth (이메일 인증번호 발송)
======================================================
Requirements Covered:
    RQ-API-79  POST /auth shall return 200 when valid email is provided and not yet registered
    RQ-API-80  POST /auth shall return 422 when email format is invalid
    RQ-API-81  POST /auth shall return 409 when email is already registered
    RQ-API-82  POST /auth shall return 429 when verification code was already sent
    RQ-API-83  POST /auth shall return 400 when email is missing
"""

from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient
from app.main import app

PATCH_DB = "app.api.v2.signup.mail_auth.get_database"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-79: POST /auth — 정상 인증번호 발송 → 200
# ─────────────────────────────────────────────────────────────────────────────
def test_post_auth_send_code_success():
    """새 이메일, 중복 없음 → 인증번호 발송 200."""
    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value=None)           # 미가입
    mock_db.verificationCodes.find_one = AsyncMock(return_value=None)  # 기존 코드 없음
    mock_db.verificationCodes.insert_one = AsyncMock()

    with patch(PATCH_DB, return_value=mock_db):
        with patch("app.api.v2.signup.mail_auth.send_email"):
            with TestClient(app) as client:
                response = client.post("/auth", json={"email": "new@example.com"})

    assert response.status_code == 200
    assert response.json()["status"] == 200


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-80: POST /auth — 잘못된 이메일 형식 → 422
# ─────────────────────────────────────────────────────────────────────────────
def test_post_auth_invalid_email_returns_422():
    """이메일 형식 오류 → 422."""
    with TestClient(app) as client:
        response = client.post("/auth", json={"email": "notanemail"})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_INPUT"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-81: POST /auth — 이미 가입된 이메일 → 409
# ─────────────────────────────────────────────────────────────────────────────
def test_post_auth_already_registered_returns_409():
    """이미 DB에 등록된 이메일 → 409."""
    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value={"email": "existing@example.com"})

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.post("/auth", json={"email": "existing@example.com"})

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ALREADY_EXISTS"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-82: POST /auth — 이미 인증번호 발송됨 → 429
# ─────────────────────────────────────────────────────────────────────────────
def test_post_auth_already_sent_returns_429():
    """verificationCodes에 이미 해당 이메일 항목 존재 → 429."""
    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value=None)
    mock_db.verificationCodes.find_one = AsyncMock(return_value={"email": "new@example.com", "code": "123456"})

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.post("/auth", json={"email": "new@example.com"})

    assert response.status_code == 429
    assert response.json()["error"]["code"] == "TOO_MANY_REQUESTS"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-83: POST /auth — 이메일 누락 → 400
# ─────────────────────────────────────────────────────────────────────────────
def test_post_auth_missing_email_returns_400():
    """email 필드 없음 → 400."""
    with TestClient(app) as client:
        response = client.post("/auth", json={"email": ""})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "MISSING_REQUIRED_FIELDS"
