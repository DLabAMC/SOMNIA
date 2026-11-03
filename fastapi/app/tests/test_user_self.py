"""
Integration Tests — PATCH /user/profile, PATCH /user/password, POST /user/account/quit
========================================================================================
Requirements Covered:
    RQ-API-54  PATCH /user/profile shall return 200 when valid update data is provided
    RQ-API-55  PATCH /user/profile shall return 400 when neither new_tel nor new_email is provided
    RQ-API-56  PATCH /user/profile shall return 422 when phone number format is invalid
    RQ-API-57  PATCH /user/profile shall return 409 when phone number already exists
    RQ-API-58  PATCH /user/password shall return 200 when valid current/new password is provided
    RQ-API-59  PATCH /user/password shall return 400 when required fields are missing
    RQ-API-60  PATCH /user/password shall return 422 when new password is invalid format
    RQ-API-61  POST /user/account/quit shall return 200 on successful account deletion
    RQ-API-62  POST /user/account/quit shall return 401 when password is incorrect
"""

from unittest.mock import AsyncMock, MagicMock, patch
from fastapi.testclient import TestClient
from app.main import app
from app.core.auth import get_current_user
from app.utils.password_utils import hash_password

PATCH_DB = "app.api.v2.user.user.get_database"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-54: PATCH /user/profile — 정상 업데이트 → 200
# ─────────────────────────────────────────────────────────────────────────────
def test_patch_user_profile_success():
    """유효한 새 전화번호로 업데이트 → 200."""
    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value=None)   # 중복 없음
    mock_db.users.update_one = AsyncMock()

    app.dependency_overrides[get_current_user] = lambda: {"user_id": "testuser1"}

    # Pydantic v2: Optional[str] without default requires explicit key (can be null)
    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.patch("/user/profile", json={"new_tel": "01099998888", "new_email": None})

    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["status"] == 200


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-55: PATCH /user/profile — 필드 누락 → 400
# ─────────────────────────────────────────────────────────────────────────────
def test_patch_user_profile_missing_fields_returns_400():
    """new_tel, new_email 둘 다 null → 400 (라우트 직접 처리)."""
    app.dependency_overrides[get_current_user] = lambda: {"user_id": "testuser1"}

    # Pydantic v2: Optional[str] without default must be explicitly null to pass schema
    with TestClient(app) as client:
        response = client.patch("/user/profile", json={"new_tel": None, "new_email": None})

    app.dependency_overrides.clear()

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "MISSING_REQUIRED_FIELDS"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-56: PATCH /user/profile — 잘못된 전화번호 형식 → 422
# ─────────────────────────────────────────────────────────────────────────────
def test_patch_user_profile_invalid_tel_returns_422():
    """11자리 숫자가 아닌 전화번호 → 422 (라우트 직접 처리)."""
    app.dependency_overrides[get_current_user] = lambda: {"user_id": "testuser1"}

    with TestClient(app) as client:
        response = client.patch("/user/profile", json={"new_tel": "0100000", "new_email": None})

    app.dependency_overrides.clear()

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_INPUT"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-57: PATCH /user/profile — 전화번호 중복 → 409
# ─────────────────────────────────────────────────────────────────────────────
def test_patch_user_profile_duplicate_tel_returns_409():
    """이미 다른 사용자가 사용 중인 전화번호 → 409."""
    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value={"login_id": "otheruser", "phone_number": "01011112222"})

    app.dependency_overrides[get_current_user] = lambda: {"user_id": "testuser1"}

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.patch("/user/profile", json={"new_tel": "01011112222", "new_email": None})

    app.dependency_overrides.clear()

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ALREADY_EXISTS"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-58: PATCH /user/password — 정상 변경 → 200
# ─────────────────────────────────────────────────────────────────────────────
def test_patch_user_password_success():
    """유효한 새 비밀번호 → 200."""
    mock_db = AsyncMock()
    mock_db.users.update_one = AsyncMock()

    app.dependency_overrides[get_current_user] = lambda: {"user_id": "testuser1"}

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.patch(
                "/user/password",
                json={"current_password": "Old!pass1", "new_password": "New!pass1"},
            )

    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["status"] == 200


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-59: PATCH /user/password — 필드 누락 → 400
# ─────────────────────────────────────────────────────────────────────────────
def test_patch_user_password_missing_fields_returns_400():
    """current_password, new_password 빈 문자열 → 400 (라우트 직접 처리)."""
    app.dependency_overrides[get_current_user] = lambda: {"user_id": "testuser1"}

    # PasswordChangeRequest requires str (not Optional), so {} → Pydantic 422.
    # Empty strings pass Pydantic but fail the route's `if not current_password` check → 400.
    with TestClient(app) as client:
        response = client.patch("/user/password", json={"current_password": "", "new_password": ""})

    app.dependency_overrides.clear()

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "MISSING_REQUIRED_FIELDS"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-60: PATCH /user/password — 잘못된 새 비밀번호 형식 → 422
# ─────────────────────────────────────────────────────────────────────────────
def test_patch_user_password_invalid_new_password_returns_422():
    """validate_password 조건 미충족 새 비밀번호 → 422."""
    mock_db = AsyncMock()

    app.dependency_overrides[get_current_user] = lambda: {"user_id": "testuser1"}

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.patch(
                "/user/password",
                json={"current_password": "Old!pass1", "new_password": "weak"},
            )

    app.dependency_overrides.clear()

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_INPUT"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-61: POST /user/account/quit — 정상 탈퇴 → 200
# ─────────────────────────────────────────────────────────────────────────────
def test_post_user_account_quit_success():
    """올바른 비밀번호로 탈퇴 → 200."""
    hashed_pw = hash_password("Test!pass1")
    mock_user = {"login_id": "testuser1", "login_pw": hashed_pw}

    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value=mock_user)
    mock_db.users.delete_one = AsyncMock()
    mock_db.submits.find = MagicMock(return_value=AsyncMock(**{"to_list": AsyncMock(return_value=[])}))
    mock_db.logs.find = MagicMock(return_value=AsyncMock(**{"to_list": AsyncMock(return_value=[])}))
    mock_db.notifications.find = MagicMock(return_value=AsyncMock(**{"to_list": AsyncMock(return_value=[])}))

    app.dependency_overrides[get_current_user] = lambda: {"user_id": "testuser1"}

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.post("/user/account/quit", json={"login_pw": "Test!pass1"})

    app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["status"] == 200


# ─────────────────────────────────────────────────────────────────────────────
# RQ-API-62: POST /user/account/quit — 잘못된 비밀번호 → 401
# ─────────────────────────────────────────────────────────────────────────────
def test_post_user_account_quit_wrong_password_returns_401():
    """비밀번호 불일치 → 401."""
    hashed_pw = hash_password("Test!pass1")
    mock_user = {"login_id": "testuser1", "login_pw": hashed_pw}

    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value=mock_user)

    app.dependency_overrides[get_current_user] = lambda: {"user_id": "testuser1"}

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.post("/user/account/quit", json={"login_pw": "WrongPass1!"})

    app.dependency_overrides.clear()

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTHENTICATION_FAILED"
