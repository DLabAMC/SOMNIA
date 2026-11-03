from fastapi.testclient import TestClient
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime
from app.main import app
from app.core.auth import get_current_admin

client = TestClient(app)

mock_users = [
    {
        "login_id": "user123",
        "name": "홍길동",
        "user_type": "personal",
        "phone_number": "01012345678",
        "approved_time": datetime(2024, 10, 11, 10, 4, 3).isoformat(),
        "email": "user123@example.com",
        "membership_level": "Free",
        "organization": "개인",
        "business_info": None,
    },
    {
        "login_id": "user345",
        "name": "가나다",
        "user_type": "business",
        "phone_number": "01098765432",
        "approved_time": datetime(2024, 10, 11, 10, 4, 3).isoformat(),
        "email": "user345@example.com",
        "membership_level": "Pro",
        "organization": None,
        "business_info": {
            "business_name": "기업명",
            "department": "부서명",
            "business_tel": "02-1234-5678",
        },
    },
]


# ── 성공 케이스 ───────────────────────────────────────────────────────────────

@patch("app.api.v2.user.user.get_database")
def test_get_user_list_success(mock_get_database):
    """관리자 사용자 목록 조회 성공 → 200."""
    mock_db = AsyncMock()
    mock_db.users.count_documents = AsyncMock(return_value=len(mock_users))
    mock_db.unapprovedUsers.count_documents = AsyncMock(return_value=0)
    mock_db.users.find = MagicMock()
    (mock_db.users.find.return_value
        .skip.return_value
        .limit.return_value
        .to_list) = AsyncMock(return_value=mock_users)
    mock_db.submits.find_one = AsyncMock(return_value=None)
    mock_get_database.return_value = mock_db

    app.dependency_overrides[get_current_admin] = lambda: {"admin_id": "admin123"}
    try:
        response = client.get(
            "/user/list",
            params={
                "search": "userName",
                "keyword": "홍길동",
                "page": 1,
            },
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    response_data = response.json()
    assert response_data["status"] == 200
    assert response_data["data"]["total_count"] == len(mock_users)


# ── 미인증 케이스 ─────────────────────────────────────────────────────────────

def test_get_user_list_unauthorized():
    """인증 토큰 없이 요청 → 401."""
    response = client.get("/user/list")
    assert response.status_code == 401
    response_data = response.json()
    assert response_data["detail"]["status"] == 401
