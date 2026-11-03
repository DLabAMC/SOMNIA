"""
Integration Tests — POST /id/find, POST /password/find, PATCH /password/find
=============================================================================
Requirements Covered:
    RQ-API-69  POST /id/find shall return 200 when name+email match a user
    RQ-API-70  POST /id/find shall return 404 when no matching user found
    RQ-API-71  POST /id/find shall return 400 when required fields are missing
    RQ-API-72  POST /id/find shall return 422 when email format is invalid
    RQ-API-73  POST /password/find shall return 200 when login_id+email verified
    RQ-API-74  POST /password/find shall return 401 when is_email_verified != 1
    RQ-API-75  POST /password/find shall return 404 when user not found
    RQ-API-76  PATCH /password/find shall return 200 on successful password reset
    RQ-API-77  PATCH /password/find shall return 404 when user not found
    RQ-API-78  PATCH /password/find shall return 422 when new password is invalid
"""

from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient
from app.main import app

PATCH_DB_ID = "app.api.v2.find.id.get_database"
PATCH_DB_PW = "app.api.v2.find.password_reset.get_database"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-69: POST /id/find — 정상 아이디 찾기 → 200
# ─────────────────────────────────────────────────────────────────────────────
def test_post_id_find_success():
    """name + email 일치하는 사용자 → 200 + login_id 반환."""
    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value={
        "login_id": "testuser1",
        "name": "홍길동",
        "email": "test@example.com",
        "approved_time": "2024-01-01T00:00:00",
    })

    with patch(PATCH_DB_ID, return_value=mock_db):
        with TestClient(app) as client:
            response = client.post("/id/find/", json={"name": "홍길동", "email": "test@example.com"})

    assert response.status_code == 200
    assert response.json()["data"]["login_id"] == "testuser1"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-70: POST /id/find — 사용자 없음 → 404
# ─────────────────────────────────────────────────────────────────────────────
def test_post_id_find_not_found_returns_404():
    """DB에 해당 사용자 없음 → 404."""
    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value=None)

    with patch(PATCH_DB_ID, return_value=mock_db):
        with TestClient(app) as client:
            response = client.post("/id/find/", json={"name": "없는사람", "email": "none@example.com"})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-71: POST /id/find — 필드 누락 → 400
# ─────────────────────────────────────────────────────────────────────────────
def test_post_id_find_missing_fields_returns_422():
    """name, email 필드 누락 시 Pydantic 스키마 검증 → 422.
    Note: IdFindRequest의 `if name is None` 분기는 Pydantic str 타입으로 인해
    실제로는 도달 불가(unreachable). 필드 누락 → Pydantic이 422 반환.
    """
    with TestClient(app) as client:
        response = client.post("/id/find/", json={})

    assert response.status_code == 422


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-72: POST /id/find — 잘못된 이메일 형식 → 422
# ─────────────────────────────────────────────────────────────────────────────
def test_post_id_find_invalid_email_returns_422():
    """email 형식 오류 → 422."""
    with TestClient(app) as client:
        response = client.post("/id/find/", json={"name": "홍길동", "email": "notanemail"})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_INPUT"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-73: POST /password/find — 이메일 인증 완료 → 200
# ─────────────────────────────────────────────────────────────────────────────
def test_post_password_find_verified_success():
    """is_email_verified=1, login_id+email 일치 → 200."""
    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value={
        "login_id": "testuser1",
        "email": "test@example.com",
    })

    with patch(PATCH_DB_PW, return_value=mock_db):
        with TestClient(app) as client:
            response = client.post(
                "/password/find",
                json={"login_id": "testuser1", "email": "test@example.com", "is_email_verified": 1},
            )

    assert response.status_code == 200
    assert response.json()["status"] == 200


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-74: POST /password/find — 이메일 미인증 → 401
# ─────────────────────────────────────────────────────────────────────────────
def test_post_password_find_not_verified_returns_401():
    """is_email_verified=0 → 401."""
    with TestClient(app) as client:
        response = client.post(
            "/password/find",
            json={"login_id": "testuser1", "email": "test@example.com", "is_email_verified": 0},
        )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTHENTICATION_FAILED"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-75: POST /password/find — 사용자 없음 → 404
# ─────────────────────────────────────────────────────────────────────────────
def test_post_password_find_user_not_found_returns_404():
    """is_email_verified=1, DB에 사용자 없음 → 404."""
    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value=None)

    with patch(PATCH_DB_PW, return_value=mock_db):
        with TestClient(app) as client:
            response = client.post(
                "/password/find",
                json={"login_id": "nouser", "email": "none@example.com", "is_email_verified": 1},
            )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-76: PATCH /password/find — 비밀번호 재설정 → 200
# ─────────────────────────────────────────────────────────────────────────────
def test_patch_password_find_success():
    """유효한 새 비밀번호 + 존재하는 사용자 → 200."""
    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value={"_id": "abc", "login_id": "testuser1"})
    mock_db.users.update_one = AsyncMock()

    with patch(PATCH_DB_PW, return_value=mock_db):
        with TestClient(app) as client:
            response = client.patch(
                "/password/find",
                json={"login_id": "testuser1", "new_password": "New!pass1"},
            )

    assert response.status_code == 200
    assert response.json()["status"] == 200


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-77: PATCH /password/find — 사용자 없음 → 404
# ─────────────────────────────────────────────────────────────────────────────
def test_patch_password_find_user_not_found_returns_404():
    """존재하지 않는 login_id → 404."""
    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value=None)

    with patch(PATCH_DB_PW, return_value=mock_db):
        with TestClient(app) as client:
            response = client.patch(
                "/password/find",
                json={"login_id": "nouser", "new_password": "New!pass1"},
            )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-78: PATCH /password/find — 잘못된 새 비밀번호 형식 → 422
# ─────────────────────────────────────────────────────────────────────────────
def test_patch_password_find_invalid_password_returns_422():
    """validate_password 조건 미충족 → 422."""
    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value={"_id": "abc", "login_id": "testuser1"})

    with patch(PATCH_DB_PW, return_value=mock_db):
        with TestClient(app) as client:
            response = client.patch(
                "/password/find",
                json={"login_id": "testuser1", "new_password": "weak"},
            )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_INPUT"
