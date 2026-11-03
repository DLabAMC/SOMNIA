"""
Integration Tests — POST /check/id, POST /check/tel, POST /check/auth
======================================================================
Requirements Covered:
    RQ-INT-21  POST /check/id shall return 200 for available ID
    RQ-INT-22  POST /check/id shall return 409 for duplicate ID
    RQ-INT-23  POST /check/id shall return 422 for invalid ID format
    RQ-INT-24  POST /check/tel shall return 200 for available phone number
    RQ-INT-25  POST /check/tel shall return 409 for duplicate phone number
    RQ-INT-26  POST /check/tel shall return 422 for invalid phone format
    RQ-INT-27  POST /check/auth shall return 200 for correct verification code
    RQ-INT-28  POST /check/auth shall return 401 for wrong verification code
    RQ-INT-29  POST /check/auth shall return 404 for unregistered email
"""

from unittest.mock import AsyncMock, MagicMock, patch
from fastapi.testclient import TestClient
from app.main import app

PATCH_DB = "app.api.v2.signup.check.get_database"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-21: POST /check/id — 사용 가능한 ID → 200
# ─────────────────────────────────────────────────────────────────────────────
def test_check_id_available_returns_200():
    """중복 없는 유효한 login_id → 200."""
    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value=None)

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.post("/check/id", json={"login_id": "newuser1"})

    assert response.status_code == 200
    assert response.json()["status"] == 200


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-22: POST /check/id — 중복 ID → 409
# ─────────────────────────────────────────────────────────────────────────────
def test_check_id_duplicate_returns_409():
    """이미 사용 중인 login_id → 409."""
    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value={"login_id": "newuser1"})

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.post("/check/id", json={"login_id": "newuser1"})

    assert response.status_code == 409
    # 응답은 JSONResponse content 직접 → {"status":409, "error": {...}}
    assert response.json()["error"]["code"] == "ALREADY_EXISTS"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-23: POST /check/id — 잘못된 형식 → 422
# ─────────────────────────────────────────────────────────────────────────────
def test_check_id_invalid_format_returns_422():
    """영문+숫자 5~20자 규칙 위반 ID → 422."""
    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value=None)

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.post("/check/id", json={"login_id": "ab"})  # 5자 미만

    assert response.status_code == 422


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-23 (empty): POST /check/id — 빈 문자열 → 400
# ─────────────────────────────────────────────────────────────────────────────
def test_check_id_empty_returns_400():
    """빈 login_id → 400."""
    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value=None)

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.post("/check/id", json={"login_id": ""})

    assert response.status_code == 400


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-24: POST /check/tel — 사용 가능한 번호 → 200
# ─────────────────────────────────────────────────────────────────────────────
def test_check_tel_available_returns_200():
    """중복 없는 유효한 전화번호 → 200."""
    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value=None)

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.post("/check/tel", json={"phone_number": "01012345678"})

    assert response.status_code == 200


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-25: POST /check/tel — 중복 번호 → 409
# ─────────────────────────────────────────────────────────────────────────────
def test_check_tel_duplicate_returns_409():
    """이미 등록된 전화번호 → 409."""
    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value={"phone_number": "01012345678"})

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.post("/check/tel", json={"phone_number": "01012345678"})

    assert response.status_code == 409


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-26: POST /check/tel — 잘못된 형식 → 422
# ─────────────────────────────────────────────────────────────────────────────
def test_check_tel_invalid_format_returns_422():
    """11자리 숫자 아닌 전화번호 → 422."""
    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value=None)

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.post("/check/tel", json={"phone_number": "0101234"})  # 7자리

    assert response.status_code == 422


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-27: POST /check/auth — 올바른 인증번호 → 200
# NOTE: route stores code under "code" key (not "auth_number")
# NOTE: delete_one is NOT awaited in route (sync call on async mock is fine)
# ─────────────────────────────────────────────────────────────────────────────
def test_check_auth_correct_code_returns_200():
    """저장된 인증번호와 일치 → 200."""
    mock_code_doc = {
        "email": "user@example.com",
        "code": "123456",          # 라우트가 ["code"] 키로 비교
    }
    mock_db = AsyncMock()
    mock_db.verificationCodes.find_one = AsyncMock(return_value=mock_code_doc)
    mock_db.verificationCodes.delete_one = MagicMock()  # route does NOT await delete_one

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.post(
                "/check/auth",
                json={"email": "user@example.com", "auth_number": "123456"},
            )

    assert response.status_code == 200


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-28: POST /check/auth — 틀린 인증번호 → 401
# ─────────────────────────────────────────────────────────────────────────────
def test_check_auth_wrong_code_returns_401():
    """인증번호 불일치 → 401."""
    mock_code_doc = {
        "email": "user@example.com",
        "code": "123456",
    }
    mock_db = AsyncMock()
    mock_db.verificationCodes.find_one = AsyncMock(return_value=mock_code_doc)

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.post(
                "/check/auth",
                json={"email": "user@example.com", "auth_number": "999999"},
            )

    assert response.status_code == 401


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-29: POST /check/auth — 등록되지 않은 이메일 → 404
# ─────────────────────────────────────────────────────────────────────────────
def test_check_auth_email_not_found_returns_404():
    """인증 코드가 없는 이메일 → 404."""
    mock_db = AsyncMock()
    mock_db.verificationCodes.find_one = AsyncMock(return_value=None)

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.post(
                "/check/auth",
                json={"email": "noone@example.com", "auth_number": "123456"},
            )

    assert response.status_code == 404
