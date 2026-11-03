"""
Integration Tests — POST /user/account, GET /user/profile,
                    GET /user/list/pending, PATCH /user/pending
=================================================================
Requirements Covered:
    RQ-INT-14  POST /user/account shall register a new personal user
    RQ-INT-15  POST /user/account shall return 409 for duplicate login_id
    RQ-INT-16  POST /user/account shall return 422 for invalid ID/PW/name/phone/email format
    RQ-INT-17  POST /user/account shall return 400 for missing required fields
    RQ-INT-18  GET /user/profile shall return user info and submit counts
    RQ-INT-19  GET /user/list/pending shall return paginated pending users (admin)
    RQ-INT-20  PATCH /user/pending shall approve or reject a pending user
"""

from unittest.mock import AsyncMock, MagicMock, patch
from fastapi.testclient import TestClient
from app.main import app
from app.core.auth import get_current_user, get_current_admin

MOCK_USER  = {"user_id": "testuser01"}
MOCK_ADMIN = {"admin_id": "admin01"}

PATCH_DB     = "app.api.v2.user.user.get_database"
PATCH_SEND   = "app.api.v2.user.user.send_email"
PATCH_EXISTS = "app.api.v2.user.user.os.path.exists"
PATCH_MKDIRS = "app.api.v2.user.user.os.makedirs"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-14: POST /user/account — 개인 회원가입 성공
# ─────────────────────────────────────────────────────────────────────────────
def test_post_user_account_personal_success():
    """유효한 개인 회원 정보 → 200."""
    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value=None)
    mock_db.unapprovedUsers.find_one = AsyncMock(return_value=None)
    mock_db.unapprovedUsers.insert_one = AsyncMock(return_value=MagicMock())

    with patch(PATCH_DB, return_value=mock_db), \
         patch(PATCH_SEND, new_callable=AsyncMock):
        with TestClient(app) as client:
            response = client.post(
                "/user/account",
                data={
                    "login_id": "newuser1",
                    "login_pw": "Password1!",
                    "user_type": "personal",
                    "name": "홍길동",
                    "phone_number": "01012345678",
                    "email": "newuser1@example.com",
                    "organization": "개인",
                },
            )

    assert response.status_code == 200
    assert response.json()["status"] == 200


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-15: POST /user/account — 중복 login_id → 409
# ─────────────────────────────────────────────────────────────────────────────
def test_post_user_account_duplicate_id_returns_409():
    """이미 가입된 login_id → 409 Conflict."""
    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value={"login_id": "newuser1"})
    mock_db.unapprovedUsers.find_one = AsyncMock(return_value=None)

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.post(
                "/user/account",
                data={
                    "login_id": "newuser1",
                    "login_pw": "Password1!",
                    "user_type": "personal",
                    "name": "홍길동",
                    "phone_number": "01012345678",
                    "email": "newuser1@example.com",
                    "organization": "개인",
                },
            )

    assert response.status_code == 409
    # 응답 본문은 JSONResponse content 직접 → {"status":409, "error": {...}}
    assert response.json()["error"]["code"] == "ALREADY_EXISTS"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-16: POST /user/account — 잘못된 ID 형식 → 422
# ─────────────────────────────────────────────────────────────────────────────
def test_post_user_account_invalid_id_format_returns_422():
    """login_id가 영문+숫자 5~20자 규칙 위반 → 422."""
    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value=None)
    mock_db.unapprovedUsers.find_one = AsyncMock(return_value=None)

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.post(
                "/user/account",
                data={
                    "login_id": "ab",          # 5자 미만
                    "login_pw": "Password1!",
                    "user_type": "personal",
                    "name": "홍길동",
                    "phone_number": "01012345678",
                    "email": "test@example.com",
                    "organization": "개인",
                },
            )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_INPUT"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-16 (pw): POST /user/account — 잘못된 비밀번호 형식 → 422
# ─────────────────────────────────────────────────────────────────────────────
def test_post_user_account_invalid_password_returns_422():
    """비밀번호 복잡도 미충족 → 422."""
    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value=None)
    mock_db.unapprovedUsers.find_one = AsyncMock(return_value=None)

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.post(
                "/user/account",
                data={
                    "login_id": "validuser1",
                    "login_pw": "simplepassword",   # 대문자·특수문자 없음
                    "user_type": "personal",
                    "name": "홍길동",
                    "phone_number": "01012345678",
                    "email": "test@example.com",
                    "organization": "개인",
                },
            )

    assert response.status_code == 422


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-17: POST /user/account — 필수 필드 누락 → 400
# ─────────────────────────────────────────────────────────────────────────────
def test_post_user_account_missing_fields_returns_400():
    """개인 회원인데 organization 누락 → 400."""
    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value=None)
    mock_db.unapprovedUsers.find_one = AsyncMock(return_value=None)

    with patch(PATCH_DB, return_value=mock_db):
        with TestClient(app) as client:
            response = client.post(
                "/user/account",
                data={
                    "login_id": "newuser2",
                    "login_pw": "Password1!",
                    "user_type": "personal",
                    "name": "이순신",
                    "phone_number": "01087654321",
                    "email": "iss@example.com",
                    # organization 누락
                },
            )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "MISSING_REQUIRED_FIELDS"


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-18: GET /user/profile — 사용자 프로필 조회
# ─────────────────────────────────────────────────────────────────────────────
def test_get_user_profile_success():
    """인증된 사용자 → 200 + 프로필·제출 건수 반환."""
    mock_user_doc = {
        "login_id": "testuser01",
        "user_type": "personal",
        "name": "테스트유저",
        "phone_number": "01012345678",
        "email": "test@example.com",
        "organization": "개인",
        "business_info": None,
    }
    # db.submits.aggregate 호출 → MagicMock으로 체인
    mock_agg = MagicMock()
    mock_agg.to_list = AsyncMock(return_value=[{"total_count": 3}])

    mock_db = AsyncMock()
    mock_db.users.find_one = AsyncMock(return_value=mock_user_doc)
    mock_db.notifications.count_documents = AsyncMock(return_value=2)
    mock_db.submits.aggregate = MagicMock(return_value=mock_agg)
    # list_collection_names 필수 — "submits"와 "notifications"가 있어야 분기 진입
    mock_db.list_collection_names = AsyncMock(return_value=["notifications", "submits"])

    app.dependency_overrides[get_current_user] = lambda: MOCK_USER
    try:
        with patch(PATCH_DB, return_value=mock_db):
            with TestClient(app) as client:
                response = client.get("/user/profile")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == 200
        assert data["data"]["user"]["name"] == "테스트유저"
        assert data["data"]["submit"]["total_count"] == 3
        assert data["data"]["submit"]["new_notification_count"] == 2
    finally:
        app.dependency_overrides.pop(get_current_user, None)


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-19: GET /user/list/pending — 관리자 승인 대기 목록
# ─────────────────────────────────────────────────────────────────────────────
def test_get_pending_user_list_success():
    """관리자 → 승인 대기 사용자 목록 200 반환."""
    mock_pending = [
        {
            "login_id": "pending001",
            "name": "신청자",
            "user_type": "personal",
            "phone_number": "01099999999",
            "create_time": "2024-10-01T10:00:00",
            "email": "pending@example.com",
            "organization": "개인",
            "business_info": None,
        }
    ]
    mock_db = AsyncMock()
    mock_db.users.count_documents = AsyncMock(return_value=5)
    mock_db.unapprovedUsers.count_documents = AsyncMock(return_value=1)
    mock_db.unapprovedUsers.find = MagicMock()
    (mock_db.unapprovedUsers.find.return_value
        .skip.return_value
        .limit.return_value
        .to_list) = AsyncMock(return_value=mock_pending)

    app.dependency_overrides[get_current_admin] = lambda: MOCK_ADMIN
    try:
        with patch(PATCH_DB, return_value=mock_db):
            with TestClient(app) as client:
                response = client.get("/user/list/pending")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == 200
        assert data["data"]["total_pending_count"] == 1
        assert len(data["data"]["content"]) == 1
    finally:
        app.dependency_overrides.pop(get_current_admin, None)


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-20: PATCH /user/pending — 사용자 승인 (pending_status=2)
# ─────────────────────────────────────────────────────────────────────────────
def test_patch_user_pending_approve_success():
    """pending_status=2 (승인) → unapprovedUsers 삭제, users 삽입, 200 반환."""
    mock_pending_doc = {
        "login_id": "pending001",
        "login_pw": "hashed_pw",
        "user_type": "personal",
        "name": "신청자",
        "phone_number": "01099999999",
        "email": "pending@example.com",
        "organization": "개인",
        "business_info": None,
        "pending_status": 1,
        "create_time": "2024-10-01T10:00:00",
    }
    mock_db = AsyncMock()
    mock_db.unapprovedUsers.find_one = AsyncMock(return_value=mock_pending_doc)
    mock_db.unapprovedUsers.delete_one = AsyncMock(return_value=MagicMock())
    mock_db.users.insert_one = AsyncMock(return_value=MagicMock())

    app.dependency_overrides[get_current_admin] = lambda: MOCK_ADMIN
    try:
        with patch(PATCH_DB, return_value=mock_db), \
             patch(PATCH_SEND, new_callable=AsyncMock):
            with TestClient(app) as client:
                response = client.patch(
                    "/user/pending",
                    json={"login_id": "pending001", "pending_status": 2},
                )

        assert response.status_code == 200
        assert response.json()["status"] == 200
        mock_db.users.insert_one.assert_called_once()
        mock_db.unapprovedUsers.delete_one.assert_called_once()
    finally:
        app.dependency_overrides.pop(get_current_admin, None)


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-20: PATCH /user/pending — 사용자 거절 (pending_status=0)
# ─────────────────────────────────────────────────────────────────────────────
def test_patch_user_pending_reject_success():
    """pending_status=0 (거절) → unapprovedUsers 상태 업데이트, 200 반환."""
    mock_pending_doc = {
        "login_id": "pending002",
        "email": "reject@example.com",
        "name": "거절대상",
    }
    mock_db = AsyncMock()
    mock_db.unapprovedUsers.find_one = AsyncMock(return_value=mock_pending_doc)
    mock_db.unapprovedUsers.update_one = AsyncMock(return_value=MagicMock())

    app.dependency_overrides[get_current_admin] = lambda: MOCK_ADMIN
    try:
        with patch(PATCH_DB, return_value=mock_db), \
             patch(PATCH_SEND, new_callable=AsyncMock):
            with TestClient(app) as client:
                response = client.patch(
                    "/user/pending",
                    json={"login_id": "pending002", "pending_status": 0},
                )

        assert response.status_code == 200
        mock_db.unapprovedUsers.update_one.assert_called_once()
    finally:
        app.dependency_overrides.pop(get_current_admin, None)


# ─────────────────────────────────────────────────────────────────────────────
# RQ-INT-20 (auth): PATCH /user/pending — 미인증 → 401
# ─────────────────────────────────────────────────────────────────────────────
def test_patch_user_pending_unauthorized_returns_401():
    """관리자 토큰 없이 PATCH /user/pending → 401."""
    with TestClient(app) as client:
        response = client.patch(
            "/user/pending",
            json={"login_id": "pending001", "pending_status": 2},
        )
    assert response.status_code == 401
